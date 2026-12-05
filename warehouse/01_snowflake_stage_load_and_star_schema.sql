-- =====================================================================
-- Part C · exactly what was run in Snowflake on Nov 15, 2026
-- Inputs: Part B's Databricks Gold from gs://team2-trauma-raw/gold/, merged into 5 Parquet files
--         (fact_area_hour_2015_2017 / 2018_2020 / 2021_2023 / 2024_2026, approach_speed_corridor_hour)
--         and uploaded to @TRAUMA.STAGING.GOLD_STAGE through Snowsight.
-- Result: TRAUMA.GOLD = 4 dims + 2 facts + 1 view; reconciliation MATCHES_DATABRICKS = TRUE.
-- =====================================================================
CREATE WAREHOUSE IF NOT EXISTS TEAM2_WH WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60;
USE WAREHOUSE TEAM2_WH;
CREATE DATABASE IF NOT EXISTS TRAUMA;
CREATE SCHEMA IF NOT EXISTS TRAUMA.STAGING;
CREATE SCHEMA IF NOT EXISTS TRAUMA.GOLD;
CREATE OR REPLACE FILE FORMAT TRAUMA.STAGING.PQ TYPE = PARQUET;
CREATE OR REPLACE STAGE TRAUMA.STAGING.GOLD_STAGE;

-- ---- staging loads ----
USE SCHEMA TRAUMA.STAGING;
CREATE OR REPLACE TABLE FACT_AREA_HOUR USING TEMPLATE (SELECT ARRAY_AGG(OBJECT_CONSTRUCT(*)) FROM TABLE(INFER_SCHEMA(LOCATION => '@GOLD_STAGE', FILE_FORMAT => 'PQ', FILES => 'fact_area_hour_2015_2017.parquet', IGNORE_CASE => TRUE)));
COPY INTO FACT_AREA_HOUR FROM @GOLD_STAGE FILE_FORMAT = (FORMAT_NAME = 'PQ') MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE PATTERN = '.*fact_area_hour.*[.]parquet';
CREATE OR REPLACE TABLE APPROACH_SPEED_CORRIDOR_HOUR USING TEMPLATE (SELECT ARRAY_AGG(OBJECT_CONSTRUCT(*)) FROM TABLE(INFER_SCHEMA(LOCATION => '@GOLD_STAGE', FILE_FORMAT => 'PQ', FILES => 'approach_speed_corridor_hour.parquet', IGNORE_CASE => TRUE)));
COPY INTO APPROACH_SPEED_CORRIDOR_HOUR FROM @GOLD_STAGE FILE_FORMAT = (FORMAT_NAME = 'PQ') MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE PATTERN = '.*approach_speed.*[.]parquet';
-- hour_ts arrives as epoch microseconds (NUMBER); convert to a timestamp (Chicago wall-clock hour)
CREATE OR REPLACE TABLE FACT_AREA_HOUR_TS AS SELECT * REPLACE (TO_TIMESTAMP_NTZ(hour_ts, 6) AS hour_ts) FROM FACT_AREA_HOUR;
CREATE OR REPLACE TABLE CORRIDOR_HOUR_TS AS SELECT * REPLACE (TO_TIMESTAMP_NTZ(hour_ts, 6) AS hour_ts) FROM APPROACH_SPEED_CORRIDOR_HOUR;

-- ---- Gold star schema ----
USE SCHEMA TRAUMA.GOLD;
CREATE OR REPLACE TABLE DIM_DATE_HOUR AS SELECT DISTINCT TO_NUMBER(TO_CHAR(hour_ts, 'YYYYMMDDHH24')) AS date_hour_key, hour_ts, hour_ts::DATE AS local_date, YEAR(hour_ts) AS year, month, day_of_week, hour_of_day, hour_of_week, CASE WHEN hour_of_day BETWEEN 7 AND 14 THEN 'Day' WHEN hour_of_day BETWEEN 15 AND 22 THEN 'Evening' ELSE 'Night' END AS shift FROM TRAUMA.STAGING.FACT_AREA_HOUR_TS;
CREATE OR REPLACE TABLE DIM_COMMUNITY_AREA AS SELECT DISTINCT community_area AS community_area_key, community_name, side, km_to_ucm, in_ucm_catchment FROM TRAUMA.STAGING.FACT_AREA_HOUR_TS;
CREATE OR REPLACE TABLE DIM_WEATHER_HOUR AS SELECT DISTINCT TO_NUMBER(TO_CHAR(hour_ts, 'YYYYMMDDHH24')) AS weather_hour_key, temp_c, precip_mm, snow_cm, wind_kmh, temp_bin, is_precip, (temp_c >= 32 OR temp_c <= -18 OR snow_cm >= 2.5) AS is_extreme_weather FROM TRAUMA.STAGING.FACT_AREA_HOUR_TS WHERE has_weather;
CREATE OR REPLACE TABLE DIM_CORRIDOR AS SELECT ROW_NUMBER() OVER (ORDER BY corridor) AS corridor_key, corridor FROM (SELECT DISTINCT corridor FROM TRAUMA.STAGING.CORRIDOR_HOUR_TS);
CREATE OR REPLACE TABLE FACT_TRAUMA_SURGE_HOURLY AS SELECT TO_NUMBER(TO_CHAR(f.hour_ts, 'YYYYMMDDHH24')) AS date_hour_key, f.community_area AS community_area_key, IFF(f.has_weather, TO_NUMBER(TO_CHAR(f.hour_ts, 'YYYYMMDDHH24')), NULL) AS weather_hour_key, f.violent_incidents, f.firearm_incidents, f.injury_crashes, f.crash_injuries, f.crash_fatalities, f.crash_incapacitating FROM TRAUMA.STAGING.FACT_AREA_HOUR_TS f;
CREATE OR REPLACE TABLE FACT_CORRIDOR_SPEED_HOURLY AS SELECT TO_NUMBER(TO_CHAR(s.hour_ts, 'YYYYMMDDHH24')) AS date_hour_key, c.corridor_key, s.avg_mph, s.segments_reporting FROM TRAUMA.STAGING.CORRIDOR_HOUR_TS s JOIN DIM_CORRIDOR c ON c.corridor = s.corridor;
ALTER TABLE DIM_DATE_HOUR ADD PRIMARY KEY (date_hour_key);
ALTER TABLE DIM_COMMUNITY_AREA ADD PRIMARY KEY (community_area_key);
ALTER TABLE DIM_WEATHER_HOUR ADD PRIMARY KEY (weather_hour_key);
ALTER TABLE DIM_CORRIDOR ADD PRIMARY KEY (corridor_key);
ALTER TABLE FACT_TRAUMA_SURGE_HOURLY ADD PRIMARY KEY (date_hour_key, community_area_key);
ALTER TABLE FACT_CORRIDOR_SPEED_HOURLY ADD PRIMARY KEY (date_hour_key, corridor_key);
CREATE OR REPLACE VIEW V_SURGE_CALENDAR AS SELECT a.community_name, a.km_to_ucm, d.hour_of_week, AVG(f.violent_incidents + f.injury_crashes) AS incidents_per_hour, incidents_per_hour / NULLIF(AVG(incidents_per_hour) OVER (PARTITION BY a.community_name), 0) AS surge_index FROM FACT_TRAUMA_SURGE_HOURLY f JOIN DIM_DATE_HOUR d ON d.date_hour_key = f.date_hour_key JOIN DIM_COMMUNITY_AREA a ON a.community_area_key = f.community_area_key WHERE a.in_ucm_catchment GROUP BY a.community_name, a.km_to_ucm, d.hour_of_week;

-- ---- E5 · reconciliation (result: 7988981 | 970056 | 160303 | 7988981 | TRUE) ----
SELECT COUNT(*) AS fact_rows, SUM(violent_incidents) AS violent_total, SUM(injury_crashes) AS injury_crash_total, 77 * (SELECT COUNT(*) FROM DIM_DATE_HOUR) AS expected_grid_rows, (fact_rows = 7988981 AND violent_total = 970056 AND injury_crash_total = 160303 AND fact_rows = expected_grid_rows) AS matches_databricks FROM FACT_TRAUMA_SURGE_HOURLY;

-- ---- E4 · Gold objects (77 | 5 | 103753 | 75927 | 81252 | 7988981 | view) ----
SELECT table_name, row_count, table_type FROM TRAUMA.INFORMATION_SCHEMA.TABLES WHERE table_schema = 'GOLD' ORDER BY table_type, table_name;

-- ---- First answer · busiest catchment hours (Sun 0h = Sat midnight 5.96/hour; weekday 3 PM ~5.6) ----
SELECT DAYNAME(d.hour_ts) AS day, d.hour_of_day, ROUND(SUM(f.violent_incidents + f.injury_crashes) / COUNT(DISTINCT f.date_hour_key), 2) AS catchment_incidents_per_hour FROM TRAUMA.GOLD.FACT_TRAUMA_SURGE_HOURLY f JOIN TRAUMA.GOLD.DIM_DATE_HOUR d ON d.date_hour_key = f.date_hour_key JOIN TRAUMA.GOLD.DIM_COMMUNITY_AREA a ON a.community_area_key = f.community_area_key WHERE a.in_ucm_catchment GROUP BY day, d.hour_of_day ORDER BY catchment_incidents_per_hour DESC LIMIT 6;
