-- E2 screenshot: row count of every Cloud SQL table
SELECT 'oltp_community_areas' AS table_name, COUNT(*) AS row_count FROM oltp_community_areas
UNION ALL SELECT 'oltp_hospitals',      COUNT(*) FROM oltp_hospitals
UNION ALL SELECT 'oltp_cms_ed_metrics', COUNT(*) FROM oltp_cms_ed_metrics
UNION ALL SELECT 'oltp_weather_hourly', COUNT(*) FROM oltp_weather_hourly
UNION ALL SELECT 'oltp_source_counts',  COUNT(*) FROM oltp_source_counts
ORDER BY 1;

-- sanity checks worth showing
SELECT release_quarter, COUNT(*) FROM oltp_cms_ed_metrics GROUP BY 1 ORDER BY 1;
SELECT * FROM oltp_cms_ed_metrics WHERE facility_id = '140088' AND measure_id = 'OP_18b'
ORDER BY release_quarter;
SELECT MIN(weather_ts_utc), MAX(weather_ts_utc) FROM oltp_weather_hourly;
