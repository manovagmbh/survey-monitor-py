"""LAN-only approval UI. Reading or refreshing a page never sends mail."""

import hmac
from dataclasses import replace
from importlib.resources import files
from ipaddress import ip_address, ip_network
import json
import logging
import os
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

from flask import Flask, Response, abort, jsonify, redirect, render_template, request, url_for

from .analysis import de_number
from .branding import BRAND, logo_bytes
from .mailer import DeliveryLedger, SESSettings, report_key
from .models import is_survey_report
from .review_queue import ReviewConflict, ReviewQueue, unpack_periods
from .recipient_store import AddressEdit, RecipientConflict, parse_emails, save_address_edits
from .rendering import format_change
from .run_logging import RunAudit
from .settings import load_settings

LOGGER = logging.getLogger(__name__)


def row_state(item: dict, context: dict) -> dict:
    mail = item["mail"]
    survey_report = is_survey_report(mail.report)
    status = DeliveryLedger.read_status(Path(context["state_path"]), report_key(mail.report))
    blocked = ""
    if not context["demo"]:
        if status == "sent" and not context["resend"]:
            blocked = "Bereits versendet"
        elif DeliveryLedger.blocks(status, resend=context["resend"]):
            blocked = f"Versandprotokoll: {status}"
    if not blocked and not survey_report and not mail.report["send_eligible"]:
        blocked = mail.report.get("skip_reason") or "Versandbedingung nicht erfüllt."
    return {"id": item["id"], "name": mail.report["name"], "unit_id": mail.contact.unit_id, "pipeline": mail.contact.pipeline, "emails": mail.contact.emails, "email_value": "; ".join(mail.contact.emails), "email_missing": not mail.contact.emails, "virtual": mail.contact.is_virtual, "source_ids": mail.contact.source_unit_ids, "report": mail.report, "blocked": blocked, "survey": survey_report, "no_data": survey_report and not mail.report["send_eligible"]}


def create_app(*, settings: dict | None = None, config_path: Path | None = None, queue_path: Path | None = None) -> Flask:
    if settings is None:
        settings, config_path = load_settings(config_path)
    paths, ui = settings["paths"], settings["review_ui"]
    queue = ReviewQueue(queue_path or paths["review_queue"] or paths["output"] / "state/review_queue.sqlite3")
    app = Flask(__name__, template_folder=str(files("survey_monitor").joinpath("templates/review")), static_folder=str(files("survey_monitor").joinpath("review_static")), static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    app.config["REVIEW_QUEUE"] = queue
    networks = [ip_network(value, strict=False) for value in ui["allowed_networks"]]
    hosts = {value.lower() for value in ui["allowed_hosts"]}
    app.jinja_env.filters["number"] = lambda value, digits=1: "–" if value is None else de_number(value, digits)
    app.jinja_env.filters["change"] = format_change

    @app.before_request
    def local_access_only():
        try:
            remote = ip_address(request.remote_addr or "")
            if remote.version == 6 and remote.ipv4_mapped:
                remote = remote.ipv4_mapped
            if not any(remote.version == network.version and remote in network for network in networks):
                abort(403, description="Zugriff aus diesem Netzwerk ist nicht freigegeben. Bitte die Verbindung zum LAN/VPN und allowed_networks prüfen. Es wurde nichts gespeichert oder versendet.")
            host = (urlsplit("//" + request.host).hostname or "").lower()
            if host not in hosts:
                host_ip = ip_address(host)
                if not any(host_ip.version == network.version and host_ip in network for network in networks):
                    abort(403, description="Diese Serveradresse ist nicht freigegeben. Bitte die private LAN-/VPN-Adresse verwenden oder den internen Hostnamen in allowed_hosts ergänzen. Es wurde nichts gespeichert oder versendet.")
        except ValueError:
            abort(403, description="Netzwerkadresse oder Hostname ist nicht freigegeben. Bitte die private LAN-/VPN-Adresse des Webdienstes verwenden. Es wurde nichts gespeichert oder versendet.")
        # No proxy headers are trusted: the actual peer must be in the LAN.
        if request.method == "POST" and request.headers.get("Origin"):
            if urlsplit(request.headers["Origin"]).netloc.lower() != request.host.lower():
                LOGGER.warning("Review form rejected: %s", "browser sent Origin null" if request.headers["Origin"] == "null" else "different form origin")
                abort(403, description="Das Formular konnte nicht der Mailfreigabe zugeordnet werden. Bitte die Seite neu laden und die Änderungen erneut eingeben. Bei einem alten Browser-Tab zuerst die aktuelle Freigabeliste öffnen. Es wurden keine Adressen gespeichert und keine Mails versendet.")
        if ui["password"] and request.path != "/healthz":
            auth = request.authorization
            if not auth or not hmac.compare_digest((auth.username or "").encode(), ui["username"].encode()) or not hmac.compare_digest((auth.password or "").encode(), ui["password"].encode()):
                return Response("Anmeldung erforderlich", 401, {"WWW-Authenticate": 'Basic realm="MANOVA Mailfreigabe"'})

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        # no-referrer turns Origin into null for native browser form POSTs,
        # causing our same-origin guard to reject legitimate approvals/saves.
        # same-origin keeps same-site forms working without leaking referrers
        # to external sites. CSRF tokens and the origin check remain required.
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self'; frame-ancestors 'self'; form-action 'self'; base-uri 'none'")
        return response

    @app.get("/healthz")
    def health():
        return jsonify(application="survey-monitor-review", queue_id=queue.instance_id)

    @app.get("/api/state")
    def state():
        latest = queue.latest()
        active = latest and latest["status"] in {"pending", "processing"}
        return jsonify(id=latest["id"] if active else "", status=latest["status"] if active else "empty")

    @app.get("/logo.png")
    def logo():
        return Response(logo_bytes(), mimetype="image/png")

    def index_content(error=None, submitted=None):
        latest = queue.latest()
        batch = latest if latest and latest["status"] in {"pending", "processing"} else None
        rows = [row_state(item, batch["context"]) for item in batch["items"]] if batch else []
        selected_ids = set(submitted.getlist("selected")) if submitted is not None else set()
        if submitted is not None:
            for row in rows:
                row["email_value"] = submitted.get("email_" + row["id"], row["email_value"])
        survey_rows = [row for row in rows if row["survey"]]
        totals = {"recipients": len(rows), "recommended": sum(not row["blocked"] and not row["no_data"] and (not row["email_missing"] or batch["context"]["demo"]) for row in rows), "no_data": sum(row["no_data"] for row in survey_rows), "responses": sum(row["report"]["stats"]["current"]["count"] for row in survey_rows)}
        return render_template("index.html", batch=batch, rows=rows, totals=totals, has_surveys=bool(survey_rows), last=latest, brand=BRAND, periods=unpack_periods(batch["context"]) if batch else None, error=error, selected_ids=selected_ids)

    @app.get("/")
    def index():
        return index_content()

    @app.get("/preview/<batch_id>/<item_id>")
    def preview(batch_id, item_id):
        batch = queue.get(batch_id)
        if batch is None or batch["status"] not in {"pending", "processing"}:
            abort(404)
        item = next((item for item in batch["items"] if item["id"] == item_id), None)
        if item is None:
            abort(404)
        return render_template("preview.html", batch=batch, item=item, brand=BRAND)

    @app.get("/mail/<batch_id>/<item_id>")
    def mail_html(batch_id, item_id):
        batch = queue.get(batch_id)
        if batch is None or batch["status"] not in {"pending", "processing"}:
            abort(404)
        item = next((item for item in batch["items"] if item["id"] == item_id), None)
        if item is None:
            abort(404)
        response = Response(item["mail"].html, mimetype="text/html")
        response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
        return response

    @app.post("/batches/<batch_id>/send")
    def approve(batch_id):
        from .runner import send_prepared

        batch = queue.get(batch_id)
        if batch is None or batch["status"] != "pending":
            raise ReviewConflict("Diese Freigabeliste wurde bereits bearbeitet oder durch einen neuen Lauf ersetzt.")
        token = request.form.get("token", "")
        if not hmac.compare_digest(batch["token"].encode(), token.encode()):
            LOGGER.warning("Review form rejected: missing or stale batch token")
            abort(403, description="Diese Freigabeliste wurde inzwischen geändert oder der Formularschlüssel fehlt. Bitte die aktuelle Liste neu laden und erneut prüfen. Es wurden keine Adressen gespeichert und keine Mails versendet.")
        selected = list(dict.fromkeys(request.form.getlist("selected")))
        known = {item["id"]: item for item in batch["items"]}
        if not set(selected).issubset(known):
            abort(400)
        if any(key.startswith("email_") and key.removeprefix("email_") not in known for key in request.form):
            abort(400)
        email_updates, edits = {}, []
        for identifier, item in known.items():
            mail = item["mail"]
            field = "email_" + identifier
            if len(request.form.getlist(field)) > 1:
                abort(400)
            try:
                emails = parse_emails(request.form[field], virtual=mail.contact.is_virtual) if field in request.form else mail.contact.emails
            except ValueError:
                raise ValueError(f"Ungültige Empfängeradresse für {mail.contact.pipeline.upper()}/{mail.contact.unit_id}. Bitte reine E-Mail-Adressen verwenden; mehrere Adressen mit Semikolon trennen, bei virtuellen Einheiten nur eine Adresse.") from None
            if not emails and identifier in selected and not batch["context"]["demo"]:
                raise ValueError(f"Empfängeradresse fehlt für {mail.contact.pipeline.upper()}/{mail.contact.unit_id}. Bitte eine Adresse eingeben oder die Auswahl aufheben.")
            if emails != mail.contact.emails:
                email_updates[identifier] = emails
                edits.append(AddressEdit(replace(mail.contact, emails=emails), mail.contact.emails))
        for identifier in selected:
            if row_state(known[identifier], batch["context"])["blocked"]:
                raise ReviewConflict("Ein ausgewählter Bericht ist gesperrt. Bitte die Liste neu laden.")
        # Save valid address edits even if SES is missing. Such a failure is
        # never an approval and never schedules a future background delivery.
        ses_config, ses_settings = None, None
        ses_error = None
        if selected and not batch["context"]["demo"]:
            try:
                ses_config = load_settings(config_path)[0]["ses"] if config_path else settings["ses"]
                ses_settings = SESSettings.from_config(ses_config)
            except ValueError as error:
                ses_error = str(error)
            except OSError:
                ses_error = "Die Amazon SES-Konfiguration konnte nicht gelesen werden."
        sources = batch["context"].get("recipient_paths", {})
        def persist():
            save_address_edits(edits, recipients=Path(sources.get("recipients", paths["recipients"])), virtual_units=Path(sources.get("virtual_units", paths["virtual_units"])))
        batch = queue.claim(batch_id, token, selected, email_updates=email_updates, persist=persist if edits and not batch["context"]["demo"] else None, approve=ses_error is None)
        if ses_error:
            prefix = "Adressänderungen gespeichert. " if edits else ""
            raise ValueError(prefix + "Kein Versand: " + ses_error + " Bitte die SES-Konfiguration korrigieren und erneut manuell freigeben.")
        context = batch["context"]
        all_mails = [item["mail"] for item in batch["items"]]
        selected_set = set(selected)
        chosen = [item["mail"] for item in batch["items"] if item["id"] in selected_set]
        audit = RunAudit([mail.contact for mail in all_mails], unpack_periods(context), output=Path(context["output"]), timezone=context["timezone"], dry_run=False, log_dir=Path(context["log_dir"]), mode="MANUAL_DEMO" if context["demo"] else "MANUAL_SEND")
        try:
            with audit:
                for item in batch["items"]:
                    mail = item["mail"]
                    audit.prepared(mail.contact, mail.report, mail.path)
                    if item["id"] not in selected_set:
                        audit.outcome(mail.contact, "MANUAL_NOT_SELECTED", "Nicht ausgewählt; keine E-Mail versendet.")
                    elif context["demo"]:
                        audit.outcome(mail.contact, "DEMO_NOT_SENT", "Demo-Freigabe: Es wird keine E-Mail versendet.")
                code = 0 if context["demo"] else send_prepared(chosen, audit=audit, state_path=Path(context["state_path"]), ses_config=ses_config, resend=context["resend"], force_no_data=True, settings=ses_settings)
                audit.exit_code = code
        finally:
            queue.finish(batch_id, {"exit_code": audit.exit_code if audit.exit_code is not None else 1, "log_path": str(audit.log_path), "summary_path": str(audit.json_path), "results": list(audit.results.values())})
        return redirect(url_for("index"), code=303)

    @app.errorhandler(ReviewConflict)
    @app.errorhandler(RecipientConflict)
    def conflict(error):
        return render_template("error.html", message=str(error), brand=BRAND), 409

    @app.errorhandler(ValueError)
    def configuration_error(error):
        # Validation messages contain field names, never credential values.
        if request.endpoint == "approve":
            latest = queue.latest()
            if latest and latest["status"] == "pending":
                return index_content(error=str(error), submitted=request.form), 400
        return render_template("error.html", message=str(error), brand=BRAND), 400

    @app.errorhandler(403)
    def forbidden(error):
        # A denied request has not reached CSV persistence or SES. Do not
        # mislead the operator with Werkzeug's generic file-permission text.
        return render_template("error.html", message=error.description, brand=BRAND), 403

    return app


def serve_review_ui(settings: dict, *, config_path: Path | None, queue_path: Path):
    from waitress import serve

    ui = settings["review_ui"]
    app = create_app(settings=settings, config_path=config_path, queue_path=queue_path)
    display_host = "127.0.0.1" if ui["host"] in {"0.0.0.0", "::"} else ui["host"]
    LOGGER.info("Review UI: http://%s:%s (nur lokale/private Netzwerke)", display_host, ui["port"])
    serve(app, host=ui["host"], port=ui["port"], threads=4)


def ensure_review_ui(settings: dict, *, config_path: Path | None, queue_path: Path):
    ui = settings["review_ui"]
    explicit_url = os.getenv("REVIEW_UI_URL") or ui["service_url"]
    host = "127.0.0.1" if ui["host"] in {"0.0.0.0", "::"} else ui["host"]
    base_url = explicit_url or f"http://{host}:{ui['port']}"
    queue = ReviewQueue(queue_path)
    try:
        with urlopen(base_url.rstrip("/") + "/healthz", timeout=2) as response:
            result = json.load(response)
        if result.get("application") != "survey-monitor-review" or result.get("queue_id") != queue.instance_id:
            raise ValueError("The configured UI address uses a different review queue.")
        LOGGER.info("Manual review ready at %s; batch producer finished.", base_url)
        return
    except (URLError, OSError):
        if explicit_url:
            raise ValueError("Review batch is saved, but the configured review service is unreachable. Start the review-ui service.") from None
    serve_review_ui(settings, config_path=config_path, queue_path=queue_path)
