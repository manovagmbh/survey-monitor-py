"""Compatibility for persisted delivery records after a pipeline rename.

Legacy names are used only to recognize history, never as selectable pipelines.
"""

RENAMED_PREFIXES = {"samon:": "samon_winter:"}
STATUS_PRIORITY = {"retryable": 0, "sent": 1, "uncertain": 2, "sending": 3}


def historical_keys(key: str) -> list[str]:
    return [old + key[len(new):] for old, new in RENAMED_PREFIXES.items() if key.startswith(new)]


def recorded_status(connection, key: str) -> str | None:
    keys = [key, *historical_keys(key)]
    statuses = []
    for candidate in keys:
        row = connection.execute("SELECT status FROM deliveries WHERE report_key=?", (candidate,)).fetchone()
        if row:
            statuses.append(row[0])
    return max(statuses, key=lambda value: STATUS_PRIORITY.get(value, 4)) if statuses else None


def migrate_delivery_keys(connection) -> None:
    for old, new in RENAMED_PREFIXES.items():
        rows = connection.execute("SELECT report_key, status, updated_at FROM deliveries WHERE report_key LIKE ?", (old + "%",)).fetchall()
        for old_key, old_status, updated_at in rows:
            new_key = new + old_key[len(old):]
            status = recorded_status(connection, new_key)
            connection.execute(
                "INSERT INTO deliveries VALUES (?, ?, ?) ON CONFLICT(report_key) DO UPDATE SET status=excluded.status",
                (new_key, status or old_status, updated_at),
            )
            connection.execute("DELETE FROM deliveries WHERE report_key=?", (old_key,))
