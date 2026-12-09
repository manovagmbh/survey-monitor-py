from importlib.resources import files

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from .analysis import de_number
from .branding import BRAND, SUPPORT_EMAIL, logo_data_uri

MAIL_TEMPLATE_VERSION = 3


def format_change(value: float | None, digits: int = 1, unit: str = "%") -> str:
    if value is None:
        return "–"
    # Keep a rounded zero neutral, including when the input is slightly negative.
    rounded = round(value, digits) or 0
    number = de_number(rounded, digits, signed=bool(rounded))
    return f"{number} {unit}" if unit else number


def render_email(report: dict) -> tuple[str, str, str]:
    environment = Environment(
        loader=FileSystemLoader(str(files("survey_monitor").joinpath("templates"))),
        autoescape=select_autoescape(["html"]), undefined=StrictUndefined,
    )
    environment.filters["number"] = lambda value, digits=1: "–" if value is None else de_number(value, digits)
    environment.filters["change"] = format_change
    season_explanation = "„Saison bis jetzt“ vergleicht die Anzahl der Antworten seit Saisonbeginn mit demselben Kalenderzeitraum der Vorsaison. Angegeben sind die Differenz in Antworten und die prozentuale Veränderung."
    if "season" in report["periods"]:
        season = report["periods"]["season"]["label"]
        prior_season = report["periods"]["season_year"]["label"]
        season_explanation += f" Verglichen werden {season} und {prior_season}."
    pipeline_name = report["pipeline"].replace("_", " ").upper()
    subject = f"{pipeline_name} | Befragungsüberblick {report['periods']['current']['label']} | {report['mail_name']}"
    # The current distribution includes sources configured to show at zero.
    current_sources = report["stats"]["current"]["source"]["distribution"]
    source_rows = [
        row for row in report["distributions"]["source"]
        if row["label"] in current_sources
        or any(row[key]["count"] for key in ("year", "season", "season_year") if key in row)
    ]
    html = environment.get_template("overview.html").render(
        report=report, brand=BRAND, logo_url=logo_data_uri(), season_explanation=season_explanation,
        pipeline_name=pipeline_name, source_rows=source_rows, support_email=SUPPORT_EMAIL,
    )
    lines = [report["greeting"], "", f"Ihr Befragungsüberblick für {report['periods']['current']['label']}.", ""]
    if report.get("demo"):
        lines.insert(0, "DEMO – Synthetische Beispieldaten\n")
    for key, title in (("current", "Aktuell"), ("year", "Vorjahreszeitraum")):
        lines.append(f"{title}: {report['periods'][key]['label']} – {report['stats'][key]['count']} Antworten")
    lines.extend(["", season_explanation, "", "Befragungsquellen", "Quelle | Aktuell (n / Anteil) | Vorjahreszeitraum (n / Anteil) | Δ n zum Vorjahr | Δ n Saison bis jetzt (Anzahl / %)"])

    def deltas(changes):
        year = format_change(changes["change_year_percent"])
        season_count = format_change(changes["change_season_count"], 0, "")
        season_percent = format_change(changes["change_season_percent"])
        return f"{year} | {season_count} / {season_percent}"

    def count_and_share(stats):
        share = "–" if stats["share"] is None else f"{de_number(stats['share'])} %"
        return f"{stats['count']} / {share}"

    for row in source_rows:
        lines.append(" | ".join((row["label"], count_and_share(row["current"]), count_and_share(row["year"]), deltas(row))))
    if not source_rows:
        lines.append("Keine Daten verfügbar.")
    totals = (report["stats"][key]["count"] for key in ("current", "year"))
    total_cells = [count_and_share({"count": count, "share": 100 if count else None}) for count in totals]
    lines.append(" | ".join(("Gesamt", *total_cells, deltas(report["changes"]))))
    lines.extend(["", "Anzahl und Anteile der Quellen sind ungewichtet. Ein Strich steht für fehlende Daten oder eine prozentuale Änderung bei einer Ausgangsanzahl von 0.", "", "Mit freundlichen Grüßen", "Ihr MANOVA-Team", "", "MANOVA GmbH", "Wipplingerstraße 23/23 | 1010 Wien / Vienna | Austria", f"T +43 1 710 75 35 - 0 | {SUPPORT_EMAIL}", "www.manova.at | www.webmark.eu", "UID ATU51814504 | FN 207470d [Handelsgericht Wien / Firmensitz Wien]"])
    return subject, html, "\n".join(lines)
