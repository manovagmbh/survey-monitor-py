SELECT
    gasbet.unitid AS resort_id,
    ga0.unitid AS response_id,
    ga0.timeid AS time_id,
    ga0.my_eingabedatum_c AS answered_at,
    my_fit AS fit,
    my_med AS med
FROM views.my_view_destinationen_gast_time_0_kunde ga0
LEFT JOIN views.my_view_destinationen_gast_time_2_kunde ga2
    ON ga0.unitid = ga2.unitid AND ga0.timeid = ga2.timeid
LEFT JOIN views.my_view_destinationen_gast_static_0_kunde gastat
    ON ga0.unitid = gastat.unitid
LEFT JOIN views.my_view_destinationen_gast_time_1_kunde ga1
    ON ga0.unitid = ga1.unitid AND ga0.timeid = ga1.timeid
INNER JOIN views.my_view_destinationen_gast_static_0_betrieb gasbet
    ON gasbet.unitid = ga0.parentid
INNER JOIN views.my_view_destinationen_gast_static_0_gemeinde gasgem
    ON gasgem.unitid = gasbet.parentid
INNER JOIN views.my_view_destinationen_gast_static_0_gruppe gasgrup
    ON gasgrup.unitid = gasgem.parentid
INNER JOIN views.my_view_destinationen_gast_static_0_region gasreg
    ON gasreg.unitid = gasgrup.parentid
WHERE gasbet.unitid IN :unit_ids
    AND my_bereinigt_c = 1
    AND my_tmona_c = 1
    AND (
        (ga0.my_datum >= :current_start AND ga0.my_datum < :current_stop)
        OR (ga0.my_datum >= :previous_start AND ga0.my_datum < :previous_stop)
        OR (ga0.my_datum >= :year_start AND ga0.my_datum < :year_stop)
        OR (ga0.my_datum >= :season_start AND ga0.my_datum < :season_stop)
        OR (ga0.my_datum >= :season_year_start AND ga0.my_datum < :season_year_stop)
    )
ORDER BY gasbet.unitid, ga0.my_datum DESC, ga0.unitid, ga0.timeid
