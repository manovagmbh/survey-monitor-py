from datetime import datetime, timezone
import sqlite3

import pytest

from survey_monitor.config import PIPELINES
from survey_monitor.database import query_for
from survey_monitor.mailer import DeliveryLedger


def create_legacy_ledger(path, status="sent", current_status=None):
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE deliveries (report_key TEXT PRIMARY KEY, status TEXT NOT NULL, updated_at TEXT NOT NULL)")
        now = datetime.now(timezone.utc).isoformat()
        conn.execute("INSERT INTO deliveries VALUES (?, ?, ?)", ("samon:262552:2026-11-02:2026-11-08", status, now))
        if current_status:
            conn.execute("INSERT INTO deliveries VALUES (?, ?, ?)", ("samon_winter:262552:2026-11-02:2026-11-08", current_status, now))


def test_season_specific_samon_pipelines_share_the_response_query():
    assert PIPELINES == ("samon_winter", "samon_sommer", "tmona")
    assert "my_view_seilbahnen_ku_time_0_kunde" in str(query_for("samon_winter"))
    assert str(query_for("samon_winter")) == str(query_for("samon_sommer"))
    with pytest.raises(ValueError):
        query_for("samon")


@pytest.mark.parametrize("status", ["sent", "uncertain", "sending"])
def test_renamed_pipeline_keeps_existing_delivery_protection(tmp_path, status):
    path = tmp_path / "ledger.sqlite3"
    create_legacy_ledger(path, status)
    before, modified = path.read_bytes(), path.stat().st_mtime_ns
    key = "samon_winter:262552:2026-11-02:2026-11-08"
    assert DeliveryLedger.read_status(path, key) == status
    assert path.read_bytes() == before and path.stat().st_mtime_ns == modified
    ledger = DeliveryLedger(path)
    assert ledger.status(key) == status
    assert not ledger.claim(key)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT report_key FROM deliveries").fetchall() == [(key,)]


@pytest.mark.parametrize("old_status,new_status,expected", [("sent", "uncertain", "uncertain"), ("sending", "sent", "sending"), ("uncertain", "sent", "uncertain")])
def test_history_collision_preserves_conservative_delivery_status(tmp_path, old_status, new_status, expected):
    path = tmp_path / "ledger.sqlite3"
    create_legacy_ledger(path, old_status, new_status)
    key = "samon_winter:262552:2026-11-02:2026-11-08"
    assert DeliveryLedger.read_status(path, key) == expected
    ledger = DeliveryLedger(path)
    assert ledger.status(key) == expected
    assert not ledger.claim(key)
