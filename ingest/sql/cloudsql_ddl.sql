-- Cloud SQL (Postgres 16) OLTP reference tables. Run once:
--   gcloud sql connect team2-oltp --user=team2 --database=trauma
--   \i ingest/sql/cloudsql_ddl.sql
-- Column order here = column order of the *_noheader.csv files.

CREATE TABLE IF NOT EXISTS oltp_community_areas (
  community_area_id INT PRIMARY KEY,
  community_name    TEXT NOT NULL,
  side_of_city      TEXT,
  geojson_boundary  TEXT
);

CREATE TABLE IF NOT EXISTS oltp_hospitals (
  facility_id        TEXT PRIMARY KEY,
  facility_name      TEXT,
  address            TEXT,
  city               TEXT,
  state              TEXT,
  zip_code           TEXT,
  emergency_services BOOLEAN
);

CREATE TABLE IF NOT EXISTS oltp_cms_ed_metrics (
  facility_id     TEXT REFERENCES oltp_hospitals,
  measure_id      TEXT,
  release_quarter TEXT,
  score           NUMERIC,
  sample_size     INT,
  start_date      DATE,
  end_date        DATE,
  PRIMARY KEY (facility_id, measure_id, release_quarter)
);

CREATE TABLE IF NOT EXISTS oltp_weather_hourly (
  weather_ts_utc TIMESTAMP,
  station_id     TEXT,
  temp_c         NUMERIC,
  precip_mm      NUMERIC,
  snow_cm        NUMERIC,
  wind_kmh       NUMERIC,
  PRIMARY KEY (weather_ts_utc, station_id)
);

-- Source row-count table (start of reconciliation)
CREATE TABLE IF NOT EXISTS oltp_source_counts (
  source         TEXT,
  gcs_path       TEXT PRIMARY KEY,
  size_bytes     BIGINT,
  size_mb        NUMERIC,
  rows_in_file   BIGINT,
  counted_at_utc TIMESTAMP
);
