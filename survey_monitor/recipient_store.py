"""Validate and persist UI address edits without changing other contact fields."""

from contextlib import contextmanager, ExitStack
import csv
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import stat
import tempfile

from .config import validate_address
from .models import Contact


class RecipientConflict(ValueError):
    """The source configuration changed after this report was prepared."""


def parse_emails(value: str, *, virtual: bool = False) -> tuple[str, ...]:
    if any(character in value for character in "\r\n"):
        raise ValueError("E-Mail-Adressen dürfen keine Zeilenumbrüche enthalten.")
    emails = tuple(dict.fromkeys(validate_address(part.strip()) for part in value.split(";") if part.strip()))
    if virtual and len(emails) > 1:
        raise ValueError("Eine virtuelle Einheit benötigt genau eine Empfängeradresse.")
    return emails


@dataclass(frozen=True)
class AddressEdit:
    contact: Contact
    previous: tuple[str, ...]


@contextmanager
def file_lock(path: Path):
    """OS locks work across UI processes and are released if a process exits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0, os.SEEK_END)
            if not handle.tell():
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def check_previous(current: tuple[str, ...], edit: AddressEdit):
    if current not in (edit.previous, edit.contact.emails):
        raise RecipientConflict("Eine Empfängeradresse wurde inzwischen außerhalb dieser Freigabeliste geändert. Bitte die Berichte neu erzeugen; die vorhandene Adresse wurde nicht überschrieben.")


def update_csv(original: bytes | None, edits: list[AddressEdit]) -> bytes:
    text = original.decode("utf-8-sig") if original is not None else ""
    reader = csv.DictReader(io.StringIO(text, newline=""))
    headers = reader.fieldnames or ["pipeline", "unit_id", "name", "greeting", "email", "enabled"]
    if not {"pipeline", "unit_id", "email"}.issubset(headers):
        raise ValueError("recipients.csv benötigt die Spalten pipeline, unit_id und email.")
    rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError("recipients.csv enthält eine Zeile mit ungültiger Spaltenzahl.")
    for edit in edits:
        contact = edit.contact
        matches = [row for row in rows if row["pipeline"].strip().lower() == contact.pipeline and row["unit_id"].strip().lstrip("0") == str(contact.unit_id)]
        active = [row for row in matches if (row.get("enabled") or "true").strip().lower() in {"true", "1", "yes"}]
        if len(active) > 1 or (matches and not active):
            raise RecipientConflict("Ein Empfängereintrag wurde deaktiviert oder ist mehrfach vorhanden. Bitte recipients.csv prüfen und die Berichte neu erzeugen.")
        if active:
            row = active[0]
            check_previous(parse_emails(row["email"]), edit)
            row["email"] = ";".join(contact.emails)
        else:
            # A report selected with --unit-id may not have a CSV row yet.
            values = {"pipeline": contact.pipeline, "unit_id": str(contact.unit_id), "name": contact.name, "greeting": contact.greeting, "email": ";".join(contact.emails), "enabled": "true"}
            rows.append({key: values.get(key, "") for key in headers})
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=headers, lineterminator="\r\n" if "\r\n" in text else "\n")
    writer.writeheader()
    writer.writerows(rows)
    result = stream.getvalue().encode("utf-8")
    return b"\xef\xbb\xbf" + result if original and original.startswith(b"\xef\xbb\xbf") else result


def update_virtual(original: bytes | None, edits: list[AddressEdit]) -> bytes:
    if original is None:
        raise RecipientConflict("Die Konfiguration der virtuellen Einheiten fehlt. Bitte die Berichte neu erzeugen.")
    data = json.loads(original.decode("utf-8-sig"))
    if not isinstance(data, dict) or not isinstance(data.get("virtual_units"), list):
        raise ValueError("virtual_units.json benötigt eine virtual_units-Liste.")
    for edit in edits:
        contact = edit.contact
        matches = [entry for entry in data["virtual_units"] if entry.get("pipeline") == contact.pipeline and entry.get("id") == str(contact.unit_id).removeprefix("virtual_") and entry.get("enabled", True)]
        if len(matches) != 1:
            raise RecipientConflict("Eine virtuelle Einheit wurde entfernt, deaktiviert oder ist mehrfach vorhanden. Bitte die Berichte neu erzeugen.")
        entry = matches[0]
        if tuple(entry.get("unit_ids", [])) != contact.source_unit_ids:
            raise RecipientConflict("Die Quell-IDs einer virtuellen Einheit haben sich geändert. Bitte die Berichte neu erzeugen.")
        check_previous(parse_emails(entry.get("email", ""), virtual=True), edit)
        entry["email"] = contact.emails[0] if contact.emails else ""
    return (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def staged_file(path: Path, content: bytes) -> Path:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists() and os.name != "nt":
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        return temporary
    except BaseException:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise


def save_address_edits(edits: list[AddressEdit], *, recipients: Path, virtual_units: Path):
    if not edits:
        return
    grouped = {}
    for virtual, target in ((False, recipients), (True, virtual_units)):
        selected = [edit for edit in edits if edit.contact.is_virtual == virtual]
        if selected:
            grouped[target.resolve()] = (virtual, selected)
    if len(grouped) != len({edit.contact.is_virtual for edit in edits}):
        raise ValueError("Empfängerliste und virtuelle Einheiten benötigen unterschiedliche Dateipfade.")
    originals, staged, replaced = {}, {}, []
    try:
        with ExitStack() as stack:
            for target in sorted(grouped):
                stack.enter_context(file_lock(target))
            for target, (virtual, selected) in grouped.items():
                original = target.read_bytes() if target.exists() else None
                originals[target] = original
                updated = update_virtual(original, selected) if virtual else update_csv(original, selected)
                staged[target] = staged_file(target, updated)
            try:
                for target, temporary in staged.items():
                    os.replace(temporary, target)
                    replaced.append(target)
            except OSError:
                # No SES call happens until every requested file is saved.
                for target in reversed(replaced):
                    if originals[target] is None:
                        target.unlink(missing_ok=True)
                    else:
                        temporary = staged_file(target, originals[target])
                        try:
                            os.replace(temporary, target)
                        finally:
                            temporary.unlink(missing_ok=True)
                raise
    except OSError:
        raise ValueError("Adressänderungen konnten nicht vollständig gespeichert werden. Bitte Schreibrechte für den Konfigurationsordner prüfen; es wurde kein Versand gestartet.") from None
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)
