from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import os

import pytest

from survey_monitor.config import load_contacts
from survey_monitor.models import Contact
from survey_monitor.recipient_store import AddressEdit, RecipientConflict, save_address_edits


def test_concurrent_disjoint_address_edits_preserve_both_rows(tmp_path):
    path = tmp_path / "recipients.csv"
    path.write_text("pipeline,unit_id,email,name\nsamon_winter,1,old1@example.com,One\nsamon_winter,2,old2@example.com,Two\n", encoding="utf-8")
    changes = [AddressEdit(Contact("samon_winter", number, emails=(f"new{number}@example.com",)), (f"old{number}@example.com",)) for number in (1, 2)]
    def persist(edit):
        save_address_edits([edit], recipients=path, virtual_units=tmp_path / "virtual.json")
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(persist, changes))
    assert [contact.emails for contact in load_contacts(path)] == [("new1@example.com",), ("new2@example.com",)]


def test_file_failure_rolls_back_other_configuration_file_before_any_send(tmp_path, monkeypatch):
    csv_path, json_path = tmp_path / "recipients.csv", tmp_path / "virtual.json"
    csv_path.write_text("pipeline,unit_id,email\nsamon_winter,1,old@example.com\n", encoding="utf-8")
    json_path.write_text(json.dumps({"virtual_units": [{"id": "group", "pipeline": "samon_winter", "unit_ids": [2, 3], "email": "old@example.com"}]}), encoding="utf-8")
    original_csv, original_json = csv_path.read_bytes(), json_path.read_bytes()
    edits = [AddressEdit(Contact("samon_winter", 1, emails=("new@example.com",)), ("old@example.com",)), AddressEdit(Contact("samon_winter", "virtual_group", emails=("new@example.com",), member_unit_ids=(2, 3)), ("old@example.com",))]
    original_replace = os.replace
    def fail_second_file(source, target):
        if target == json_path:
            raise PermissionError("read-only JSON")
        return original_replace(source, target)
    monkeypatch.setattr("survey_monitor.recipient_store.os.replace", fail_second_file)
    with pytest.raises(ValueError, match="Schreibrechte"):
        save_address_edits(edits, recipients=csv_path, virtual_units=json_path)
    assert csv_path.read_bytes() == original_csv
    assert json_path.read_bytes() == original_json
    assert not list(tmp_path.glob(".*.tmp"))


def test_disabled_contact_is_not_reenabled_by_an_old_form(tmp_path):
    csv_path = tmp_path / "recipients.csv"
    original = "pipeline,unit_id,email,enabled\nsamon_winter,1,old@example.com,false\n"
    csv_path.write_text(original, encoding="utf-8")
    edit = AddressEdit(Contact("samon_winter", 1, emails=("new@example.com",)), ("old@example.com",))
    with pytest.raises(RecipientConflict, match="deaktiviert"):
        save_address_edits([edit], recipients=csv_path, virtual_units=tmp_path / "virtual.json")
    assert csv_path.read_text(encoding="utf-8") == original


def test_retry_after_file_save_is_idempotent(tmp_path):
    path = tmp_path / "recipients.csv"
    previous = Contact("tmona", 3, "Three", emails=("old@example.com",))
    path.write_text("pipeline,unit_id,email\ntmona,3,old@example.com\n", encoding="utf-8")
    edit = AddressEdit(replace(previous, emails=("new@example.com",)), previous.emails)
    for _ in range(2):
        save_address_edits([edit], recipients=path, virtual_units=tmp_path / "virtual.json")
    assert load_contacts(path)[0].emails == ("new@example.com",)
