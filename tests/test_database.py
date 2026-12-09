from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from survey_monitor.database import DataError, fetch_responses, normalize, query_for


def row(**overrides):
    result = dict(resort_id=262552, response_id=1, time_id=1, answered_at=date(2026, 11, 2), source="wlan")
    result.update(overrides)
    return result


def test_normalization_detects_multiplying_joins():
    with pytest.raises(DataError, match="Duplicate"):
        normalize([row(), row()], "Europe/Vienna")


def test_normalization_preserves_separate_timepoints():
    assert len(normalize([row(), row(time_id=2)], "Europe/Vienna")) == 2


def test_dates_are_interpreted_in_report_timezone():
    value = datetime(2026, 11, 1, 23, 30, tzinfo=timezone.utc)
    assert normalize([row(answered_at=value)], "Europe/Vienna")[0].day == date(2026, 11, 2)


@pytest.mark.parametrize("pipeline", ["samon_winter", "samon_sommer", "tmona"])
def test_queries_have_bound_ids_and_all_comparison_windows(pipeline):
    query = query_for(pipeline)
    compiled = query.compile(dialect=postgresql.dialect())
    assert "__[POSTCOMPILE_unit_ids]" in str(compiled)
    expected = {"unit_ids"} | {
        f"{key}_{bound}"
        for key in ("current", "previous", "year", "season", "season_year")
        for bound in ("start", "stop")
    }
    assert set(compiled.params) == expected
    assert "BETWEEN" not in str(query)


def test_tmona_time_condition_is_on_its_own_join():
    query = str(query_for("tmona"))
    assert query.index("ga0.timeid = ga1.timeid") < query.index("INNER JOIN")


@pytest.mark.parametrize("pipeline,source_columns", [
    ("samon_winter", ("my_fit AS source",)),
    ("tmona", ("my_fit AS fit", "my_med AS med")),
])
def test_queries_select_the_pipeline_source_and_omit_retired_columns(pipeline, source_columns):
    query = str(query_for(pipeline))
    assert all(column in query for column in source_columns)
    assert all(f" AS {column}" not in query for column in ("age", "country", "satisfaction", "weight"))


@pytest.mark.parametrize("pipeline,unit_ids", [("samon_winter", [262552, 262510]), ("samon_sommer", [262552]), ("tmona", [20258177, 11535288])])
def test_default_connection_uses_one_read_only_batch_for_all_units_and_periods(monkeypatch, periods, pipeline, unit_ids):
    dbapi = MagicMock()
    helper = MagicMock(return_value=dbapi)
    monkeypatch.setattr("load_data.get_connection_to_insert", helper)
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    conn = engine.connect.return_value.__enter__.return_value
    rows = [
        row(resort_id=unit_id, response_id=index * 10 + offset, answered_at=window.start)
        for index, unit_id in enumerate(unit_ids)
        for offset, (_, window) in enumerate(periods.report_items(pipeline))
    ]
    if pipeline == "tmona":
        for item in rows:
            del item["source"]
            item.update(fit="wlan", med=30)
    conn.execute.return_value.mappings.return_value = rows
    factory = MagicMock(return_value=engine)
    monkeypatch.setattr("survey_monitor.database.create_engine", factory)
    responses = fetch_responses(pipeline, unit_ids, periods, timezone="Europe/Vienna")
    helper.assert_called_once_with(db="zeitauswahl")
    assert str(conn.execute.call_args_list[0].args[0]) == "SET TRANSACTION READ ONLY"
    data_queries = [call for call in conn.execute.call_args_list if len(call.args) > 1 and "unit_ids" in call.args[1]]
    assert len(data_queries) == 1
    params = data_queries[0].args[1]
    assert params["unit_ids"] == unit_ids
    for key, window in periods.report_items(pipeline):
        assert params[f"{key}_start"] == window.start
        assert params[f"{key}_stop"] == window.stop
    assert {response.unit_id for response in responses} == set(unit_ids)
    assert len(responses) == len(unit_ids) * 5
    assert {response.source for response in responses} == ({("wlan", 30)} if pipeline == "tmona" else {"wlan"})
    engine.dispose.assert_called_once()


def test_database_errors_do_not_leak_credentials(monkeypatch, periods):
    helper = MagicMock(side_effect=RuntimeError("password=secret"))
    monkeypatch.setattr("load_data.get_connection_to_insert", helper)
    with pytest.raises(DataError) as exc:
        fetch_responses("samon_winter", [262552], periods, timezone="Europe/Vienna")
    assert "secret" not in str(exc.value)
