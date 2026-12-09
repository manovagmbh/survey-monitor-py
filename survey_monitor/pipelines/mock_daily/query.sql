-- Synthetic rows. Replace the sample with a read-only query for the real data.
WITH sample(unit_id, activity_date, pending_count) AS (
    VALUES (101, DATE '2026-12-01', 2),
           (101, DATE '2026-12-02', 3),
           (102, DATE '2026-12-02', 0)
)
SELECT unit_id, pending_count
FROM sample
WHERE unit_id IN :unit_ids
  AND activity_date >= :current_start
  AND activity_date < :current_stop
