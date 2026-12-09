SELECT
    ku0.parentid AS resort_id,
    ku0.unitid AS response_id,
    ku0.timeid AS time_id,
    ku0.my_eingabedatum AS answered_at,
    my_fit AS source
FROM views.my_view_seilbahnen_ku_time_0_kunde ku0
LEFT JOIN views.my_view_seilbahnen_ku_time_2_kunde ku2
    ON ku0.unitid = ku2.unitid AND ku0.timeid = ku2.timeid
LEFT JOIN views.my_view_seilbahnen_ku_static_0_kunde kustat
    ON ku0.unitid = kustat.unitid
LEFT JOIN views.my_view_seilbahnen_ku_time_1_kunde ku1
    ON ku0.unitid = ku1.unitid AND ku0.timeid = ku1.timeid
WHERE ku0.parentid IN :unit_ids
    AND ku0.my_m_bereinigt = 1
    AND ku0.my_valid_c = 1
    AND (
        (ku0.my_eingabedatum >= :current_start AND ku0.my_eingabedatum < :current_stop)
        OR (ku0.my_eingabedatum >= :previous_start AND ku0.my_eingabedatum < :previous_stop)
        OR (ku0.my_eingabedatum >= :year_start AND ku0.my_eingabedatum < :year_stop)
        OR (ku0.my_eingabedatum >= :season_start AND ku0.my_eingabedatum < :season_stop)
        OR (ku0.my_eingabedatum >= :season_year_start AND ku0.my_eingabedatum < :season_year_stop)
    )
ORDER BY ku0.parentid, ku0.my_eingabedatum, ku0.unitid, ku0.timeid
