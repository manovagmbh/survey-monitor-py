from dataclasses import replace
from datetime import date

import pytest

from survey_monitor.analysis import build_report, percent_change, summarize
from survey_monitor.periods import build_periods
from survey_monitor.rendering import render_email


def test_samon_fit_codes_combine_aliases_and_trim_spaces(mappings, response_factory):
    sources = ("w", "fb", "inst", "insta", "instasto", "n", "skiline", "wlan", "nl_wlan", "qr", "QR_MAIL",
               "shop", "app", "app ", "t_wlan", "pano", "pano_piste", "pushpanda", None)
    rows = [response_factory(i, source=source) for i, source in enumerate(sources)]
    distribution = summarize(rows, mappings["samon_winter"])["source"]["distribution"]
    assert {label: stats["count"] for label, stats in distribution.items()} == {
        "Website der Seilbahn": 1, "Facebook": 1, "Instagram": 2, "Instagram Stories": 1,
        "Newsletter": 1, "Skiline": 1, "WLAN": 2, "QR-Code": 2,
        "Webshop-Checkout": 1, "App": 2, "WLAN Therme": 1, "Panorama Tafeln": 1, "Panorama Tafeln Piste": 1,
        "Pushpanda": 1, "Keine Angabe": 1,
    }


def test_tmona_sources_use_fit_and_med(mappings, response_factory):
    sources = [("print", code) for code in range(50, 57)]
    sources.extend([(" WLAN ", "30.0"), ("wlan", 50), ("wlan", None), ("print", 30), ("unknown", 51)])
    rows = [response_factory(i, source=source) for i, source in enumerate(sources)]
    distribution = summarize(rows, mappings["tmona"])["source"]["distribution"]
    mapping = mappings["tmona"]["source"]
    expected = dict.fromkeys(
        (label for code, label in mapping.labels.items() if code not in mapping.missing_values and label not in mapping.seasonal_labels),
        0,
    )
    expected.update({
        "Print": 1, "Website": 1, "Customer Journey": 1, "Newsletter-CRM": 1,
        "Social Media": 1, "Apps": 1, "Partner Hotell": 1, "QR-Code Link": 1,
        "WLAN": 2, "Keine Angabe": 2,
    })
    assert {label: stats["count"] for label, stats in distribution.items()} == expected


@pytest.mark.parametrize("pipeline", ["samon_winter", "samon_sommer"])
def test_samon_optional_sources_require_own_resorts_current_or_prior_season_data(pipeline, mappings, response_factory, contact):
    contact = replace(contact, pipeline=pipeline)
    periods = build_periods("week", date(2025, 12, 8))
    windows = dict(periods.report_items(pipeline))
    rows = [
        response_factory(1, source="app ", day=windows["season"].start),
        response_factory(2, source="pano_piste", day=windows["season_year"].start),
        response_factory(3, source="shop", day=windows["season"].start, unit_id=999),
        response_factory(4, source="t_wlan", day=windows["season_year"].stop),
    ]
    report = build_report(contact, rows, periods, mappings[pipeline])
    sources = {row["label"]: row for row in report["distributions"]["source"]}
    assert {"App", "Panorama Tafeln Piste", "Skiline"} <= sources.keys()
    assert {"Webshop-Checkout", "WLAN Therme", "Panorama Tafeln", "Pushpanda"}.isdisjoint(sources)
    assert sources["App"]["season"]["count"] == 1
    assert sources["Panorama Tafeln Piste"]["season_year"]["count"] == 1
    assert sources["Skiline"]["current"]["count"] == 0
    assert report["stats"]["year"]["source"]["distribution"]["WLAN Therme"]["count"] == 1
    _, html, plain = render_email(report)
    for label in sources:
        assert f">{label}</th>" in html and f"\n{label} | " in plain
    for label in ("Webshop-Checkout", "WLAN Therme", "Panorama Tafeln", "Pushpanda"):
        assert f">{label}</th>" not in html and f"\n{label} | " not in plain


def test_source_comparison_handles_missing_sources_and_empty_periods(mappings, response_factory, contact, periods):
    rows = [
        response_factory(1, source="wlan"),
        response_factory(2, source="wlan"),
        response_factory(3, source="wlan", day=periods.previous.start),
        response_factory(4, source="w", day=periods.previous.start),
    ]
    report = build_report(contact, rows, periods, mappings["samon_winter"])
    by_label = {row["label"]: row for row in report["distributions"]["source"]}
    wlan, website = by_label["WLAN"], by_label["Website der Seilbahn"]
    assert wlan["change_previous_percent"] == 100
    assert wlan["change_previous_pp"] == 50
    assert website["current"]["share"] == 0
    assert website["change_previous_percent"] == -100
    assert wlan["year"]["share"] is None
    assert wlan["change_year_percent"] is None and wlan["change_year_pp"] is None
    assert wlan["change_season_count"] == 2 and wlan["change_season_percent"] is None
    assert report["warnings"] == [
        "Vorjahreszeitraum: Keine Antworten verfügbar.",
        "Vorjahressaison bis zum gleichen Datum: Keine Antworten verfügbar.",
    ]


def test_season_comparison_counts_only_the_matching_calendar_windows(mappings, response_factory, contact):
    periods = build_periods("week", date(2025, 12, 8))
    observations = [
        (date(2025, 10, 31), "wlan"),  # Before the season.
        (date(2025, 11, 1), "wlan"),
        (date(2025, 12, 1), "wlan"),
        (date(2025, 12, 7), "wlan"),
        (date(2025, 12, 8), "wlan"),  # After the cutoff.
        (date(2024, 11, 1), "wlan"),
        (date(2024, 11, 2), "w"),  # Source appears only in the prior season.
        (date(2024, 12, 8), "wlan"),  # In the 52-week window, outside the calendar season cutoff.
    ]
    rows = [response_factory(index, day=day, source=source) for index, (day, source) in enumerate(observations)]
    report = build_report(contact, rows, periods, mappings["samon_winter"])
    by_label = {row["label"]: row for row in report["distributions"]["source"]}
    wlan, website = by_label["WLAN"], by_label["Website der Seilbahn"]
    assert wlan["change_year_percent"] == 100
    assert wlan["change_season_count"] == 2 and wlan["change_season_percent"] == 200
    assert website["change_season_count"] == -1 and website["change_season_percent"] == -100
    assert report["stats"]["season"]["count"] == 3 and report["stats"]["season_year"]["count"] == 2
    assert report["changes"]["change_season_count"] == 1
    assert report["changes"]["change_season_percent"] == 50


def test_other_units_and_end_boundary_are_excluded(mappings, response_factory, contact, periods):
    rows = [response_factory(1), response_factory(2, unit_id=999), response_factory(3, day=periods.current.stop)]
    report = build_report(contact, rows, periods, mappings["samon_winter"])
    assert report["stats"]["current"]["count"] == 1


def test_zero_baseline_has_no_relative_change():
    assert percent_change(5, 0) is None
    assert percent_change(None, 1) is None
