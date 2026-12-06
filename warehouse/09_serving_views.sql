-- 09 · Platinum (serving) layer: the views the Streamlit app and the MCP server read.
-- Bronze = raw files in GCS · Silver = cleaned Parquet in Databricks · Gold = star schema in
-- TRAUMA.GOLD · Platinum = these views in TRAUMA.SERVING. No data is copied; every view reads Gold,
-- so a reload of Gold shows up in the app immediately and a formula change needs no reload.
--
-- PART 1 (adapters) is the ONLY place that names Gold columns. If a CREATE fails with
-- "invalid identifier", run the DESCRIBE below for that table and fix the name in PART 1 only.
--   DESCRIBE TABLE TRAUMA.GOLD.FACT_TRAUMA_SURGE_HOURLY;   DESCRIBE TABLE TRAUMA.GOLD.DIM_COMMUNITY_AREA;
--   DESCRIBE TABLE TRAUMA.GOLD.DIM_DATE_HOUR;              DESCRIBE TABLE TRAUMA.GOLD.DIM_WEATHER_HOUR;
--   DESCRIBE TABLE TRAUMA.GOLD.FACT_CORRIDOR_SPEED_HOURLY; DESCRIBE TABLE TRAUMA.GOLD.DIM_CORRIDOR;
-- Safe to re-run (CREATE OR REPLACE).

USE DATABASE TRAUMA;
CREATE SCHEMA IF NOT EXISTS SERVING;
USE SCHEMA SERVING;

-- =================================================================================================
-- PART 1 · Adapters (rename Gold columns to the names the app uses)
-- =================================================================================================

CREATE OR REPLACE VIEW A_SURGE AS                       -- grain: community area x hour (zeros kept)
SELECT date_hour_key,
       community_area_key,
       weather_hour_key,
       violent_incidents  AS violent,
       firearm_incidents  AS firearm,
       injury_crashes     AS crashes
FROM GOLD.FACT_TRAUMA_SURGE_HOURLY;

CREATE OR REPLACE VIEW A_AREA AS                        -- grain: one of 77 community areas
SELECT community_area_key,
       community_area_key AS area_number,               -- the key IS the City's area number (1-77)
       community_name     AS area_name,
       side,
       km_to_ucm,
       in_ucm_catchment
FROM GOLD.DIM_COMMUNITY_AREA;

CREATE OR REPLACE VIEW A_DATE_HOUR AS                   -- grain: one Chicago local hour
SELECT date_hour_key,
       TO_TIMESTAMP_NTZ(TO_VARCHAR(date_hour_key), 'YYYYMMDDHH24')            AS hour_ts,
       -- 0 = Sunday 00:00 ... 167 = Saturday 23:00 (same convention as Databricks and V_SURGE_CALENDAR)
       MOD(DAYOFWEEKISO(hour_ts), 7) * 24 + HOUR(hour_ts)                     AS hour_of_week
FROM GOLD.DIM_DATE_HOUR;

CREATE OR REPLACE VIEW A_WEATHER AS                     -- grain: one hour with weather (Midway)
SELECT weather_hour_key, temp_c, precip_mm, snow_cm
FROM GOLD.DIM_WEATHER_HOUR;

CREATE OR REPLACE VIEW A_CORRIDOR AS                    -- grain: one approach corridor (5)
SELECT corridor_key, corridor AS corridor_name           -- Gold column is CORRIDOR
FROM GOLD.DIM_CORRIDOR;

CREATE OR REPLACE VIEW A_SPEED AS                       -- grain: corridor x hour
SELECT date_hour_key, corridor_key, avg_mph, segments_reporting
FROM GOLD.FACT_CORRIDOR_SPEED_HOURLY;

-- =================================================================================================
-- PART 2 · App views (only adapters below this line)
-- =================================================================================================

-- Surge calendar: rate per hour for every area x hour of week, and an index vs the area's own
-- average hour (1.0 = a normal hour for that area). Zero hours are in the denominator.
CREATE OR REPLACE VIEW V_APP_SURGE_CALENDAR AS
WITH g AS (
    SELECT a.area_number, a.area_name, a.side, a.km_to_ucm, a.in_ucm_catchment, d.hour_of_week,
           COUNT(*)        AS n_hours,
           SUM(f.violent)  AS violent_total,
           SUM(f.firearm)  AS firearm_total,
           SUM(f.crashes)  AS crash_total
    FROM A_SURGE f
    JOIN A_DATE_HOUR d USING (date_hour_key)
    JOIN A_AREA      a USING (community_area_key)
    GROUP BY 1, 2, 3, 4, 5, 6
), r AS (
    SELECT g.*,
           violent_total / n_hours                    AS violent_per_hour,
           crash_total   / n_hours                    AS crash_per_hour,
           (violent_total + crash_total) / n_hours    AS total_per_hour
    FROM g
)
SELECT r.*,
       total_per_hour   / NULLIF(AVG(total_per_hour)   OVER (PARTITION BY area_number), 0) AS surge_index,
       violent_per_hour / NULLIF(AVG(violent_per_hour) OVER (PARTITION BY area_number), 0) AS violent_surge_index,
       crash_per_hour   / NULLIF(AVG(crash_per_hour)   OVER (PARTITION BY area_number), 0) AS crash_surge_index,
       RANK() OVER (PARTITION BY hour_of_week, in_ucm_catchment ORDER BY total_per_hour DESC) AS rank_in_hour
FROM r;

-- One row per area: totals, rate, and its own peak hour of the week (for the map and the area table).
CREATE OR REPLACE VIEW V_APP_AREA_SUMMARY AS
WITH t AS (
    SELECT area_number, area_name, side, km_to_ucm, in_ucm_catchment,
           SUM(n_hours) AS n_hours, SUM(violent_total) AS violent_total,
           SUM(firearm_total) AS firearm_total, SUM(crash_total) AS crash_total
    FROM V_APP_SURGE_CALENDAR
    GROUP BY 1, 2, 3, 4, 5
), peak AS (
    SELECT area_number, hour_of_week AS peak_hour_of_week, surge_index AS peak_surge_index
    FROM V_APP_SURGE_CALENDAR
    QUALIFY ROW_NUMBER() OVER (PARTITION BY area_number ORDER BY total_per_hour DESC) = 1
)
SELECT t.*,
       (violent_total + crash_total)                 AS total_incidents,
       (violent_total + crash_total) / n_hours       AS incidents_per_hour,
       RATIO_TO_REPORT(violent_total + crash_total) OVER (PARTITION BY in_ucm_catchment)
                                                     AS share_of_group,
       p.peak_hour_of_week, p.peak_surge_index
FROM t JOIN peak p USING (area_number);

-- Weather: incidents per area-hour by temperature band and precipitation (hours with weather only).
-- Association, not cause: hot hours are also summer and daytime hours, so month_group lets the app
-- compare within the warm season only.
CREATE OR REPLACE VIEW V_APP_WEATHER_EFFECT AS
SELECT CASE WHEN w.temp_c <  0 THEN '1: below 0°C'
            WHEN w.temp_c < 10 THEN '2: 0-10°C'
            WHEN w.temp_c < 20 THEN '3: 10-20°C'
            WHEN w.temp_c < 28 THEN '4: 20-28°C'
            ELSE                    '5: 28°C+' END                          AS temp_band,
       w.precip_mm > 0                                                       AS is_precip,
       CASE WHEN MONTH(d.hour_ts) BETWEEN 6 AND 8 THEN 'Jun-Aug' ELSE 'Other months' END AS month_group,
       COUNT(*)                                                              AS area_hours,
       AVG(f.violent)                                                        AS violent_per_area_hour,
       AVG(f.crashes)                                                        AS crashes_per_area_hour,
       AVG(f.violent + f.crashes)                                            AS total_per_area_hour
FROM A_SURGE f
JOIN A_WEATHER   w USING (weather_hour_key)
JOIN A_DATE_HOUR d USING (date_hour_key)
JOIN A_AREA      a USING (community_area_key)
WHERE a.in_ucm_catchment
GROUP BY 1, 2, 3;

-- Approach-corridor speed by hour of week.
CREATE OR REPLACE VIEW V_APP_CORRIDOR_SPEED AS
SELECT c.corridor_name, d.hour_of_week,
       AVG(s.avg_mph)                                   AS avg_mph,
       APPROX_PERCENTILE(s.avg_mph, 0.1)                AS p10_mph,
       COUNT(*)                                         AS hours_observed,
       AVG(s.segments_reporting)                        AS avg_segments_reporting
FROM A_SPEED s
JOIN A_CORRIDOR  c USING (corridor_key)
JOIN A_DATE_HOUR d USING (date_hour_key)
GROUP BY 1, 2;

-- Both facts side by side through the shared date-hour dimension: catchment demand per hour of week
-- (over the hours that have road-speed data) next to the average approach speed in those hours.
CREATE OR REPLACE VIEW V_APP_DEMAND_VS_SPEED AS
WITH speed_hours AS (
    SELECT date_hour_key, AVG(avg_mph) AS approach_mph FROM A_SPEED GROUP BY 1
), demand AS (
    SELECT f.date_hour_key, SUM(f.violent) AS violent, SUM(f.crashes) AS crashes
    FROM A_SURGE f JOIN A_AREA a USING (community_area_key)
    WHERE a.in_ucm_catchment
    GROUP BY 1
)
SELECT d.hour_of_week,
       COUNT(*)                         AS hours_observed,
       AVG(dm.violent + dm.crashes)     AS catchment_incidents_per_hour,
       AVG(s.approach_mph)              AS approach_mph,
       NTILE(4) OVER (ORDER BY AVG(dm.violent + dm.crashes)) AS demand_quartile
FROM speed_hours s
JOIN demand      dm USING (date_hour_key)
JOIN A_DATE_HOUR d  USING (date_hour_key)
GROUP BY 1;

-- Daily catchment trend with a 28-day rolling mean, a same-weekday-last-year comparison, and a
-- "surge day" flag (more than 2 standard deviations above the trailing 28 days).
CREATE OR REPLACE VIEW V_APP_DAILY_CATCHMENT AS
WITH daily AS (
    SELECT TO_DATE(d.hour_ts) AS day,
           SUM(f.violent) AS violent, SUM(f.firearm) AS firearm, SUM(f.crashes) AS crashes
    FROM A_SURGE f
    JOIN A_DATE_HOUR d USING (date_hour_key)
    JOIN A_AREA      a USING (community_area_key)
    WHERE a.in_ucm_catchment
    GROUP BY 1
), w AS (
    SELECT day, violent, firearm, crashes, violent + crashes AS total,
           AVG(violent + crashes)    OVER (ORDER BY day ROWS BETWEEN 27 PRECEDING AND CURRENT ROW) AS rolling_28d,
           AVG(violent + crashes)    OVER (ORDER BY day ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING) AS prior_28d_mean,
           STDDEV(violent + crashes) OVER (ORDER BY day ROWS BETWEEN 28 PRECEDING AND 1 PRECEDING) AS prior_28d_sd,
           LAG(violent + crashes, 364) OVER (ORDER BY day)                                          AS same_day_last_year
    FROM daily
)
SELECT w.*, (total > prior_28d_mean + 2 * prior_28d_sd) AS is_surge_day
FROM w;

-- Live reconciliation tile: the grid must be 77 areas x every hour, and the totals must match the
-- Databricks gold counts (970,056 violent in a valid area; 160,303 injury crashes).
CREATE OR REPLACE VIEW V_APP_RECON AS
SELECT COUNT(*)                                  AS fact_rows,
       COUNT(DISTINCT community_area_key)        AS areas,
       COUNT(DISTINCT date_hour_key)             AS hours,
       COUNT(DISTINCT community_area_key) * COUNT(DISTINCT date_hour_key) AS expected_grid_rows,
       SUM(violent)                              AS violent_total,
       SUM(crashes)                              AS crash_total,
       (SELECT COUNT(*) FROM A_SPEED)            AS corridor_hours
FROM A_SURGE;

-- =================================================================================================
-- PART 3 · Hospital SCD2 (run once GOLD.DIM_HOSPITAL_FACILITY_SCD2 is built; the app hides the
-- tab until this view exists)
-- =================================================================================================
-- CREATE OR REPLACE VIEW V_APP_HOSPITAL_SCD2 AS
-- SELECT facility_id, facility_name, star_rating, ed_median_mins,
--        effective_start, effective_end, is_current
-- FROM GOLD.DIM_HOSPITAL_FACILITY_SCD2
-- WHERE facility_id = '140088'          -- The University of Chicago Medical Center
-- ORDER BY effective_start;

-- Check: every view returns rows
SELECT 'V_APP_SURGE_CALENDAR' v, COUNT(*) n FROM V_APP_SURGE_CALENDAR  -- 77 x 168 = 12,936
UNION ALL SELECT 'V_APP_AREA_SUMMARY',    COUNT(*) FROM V_APP_AREA_SUMMARY      -- 77
UNION ALL SELECT 'V_APP_WEATHER_EFFECT',  COUNT(*) FROM V_APP_WEATHER_EFFECT
UNION ALL SELECT 'V_APP_CORRIDOR_SPEED',  COUNT(*) FROM V_APP_CORRIDOR_SPEED    -- 5 x 168 = 840
UNION ALL SELECT 'V_APP_DEMAND_VS_SPEED', COUNT(*) FROM V_APP_DEMAND_VS_SPEED   -- 168
UNION ALL SELECT 'V_APP_DAILY_CATCHMENT', COUNT(*) FROM V_APP_DAILY_CATCHMENT
UNION ALL SELECT 'V_APP_RECON',           COUNT(*) FROM V_APP_RECON;            -- 1
