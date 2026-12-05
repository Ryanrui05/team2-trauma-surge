-- =====================================================================
-- Part C · SCD Type 2 hospital dimension, as run Dec 5, 2026
-- Source: CMS Provider Data, 4 annual releases (Q1 2023, 2024, 2025, 2026) from
--   gs://team2-trauma-raw/raw/cms/release=<YYYY-Qn>/
--   reshaped to one row per Illinois hospital per release (201 hospitals, 774 rows):
--   star_rating = Hospital overall rating, ed_median_mins = OP_18b, left_without_seen_pct = OP_22
-- Uploaded as @TRAUMA.STAGING.GOLD_STAGE/cms/cms_hospital_quarter.csv
-- =====================================================================
USE ROLE ACCOUNTADMIN;
USE WAREHOUSE TEAM2_WH;
USE SCHEMA TRAUMA.STAGING;

CREATE OR REPLACE TABLE CMS_HOSPITAL_QUARTER (facility_id STRING, facility_name STRING, star_rating INT, ed_median_mins FLOAT, left_without_seen_pct FLOAT, release_start DATE);
COPY INTO CMS_HOSPITAL_QUARTER FROM @GOLD_STAGE/cms/ FILE_FORMAT = (TYPE = CSV SKIP_HEADER = 1 FIELD_OPTIONALLY_ENCLOSED_BY = '"' EMPTY_FIELD_AS_NULL = TRUE) PATTERN = '.*cms_hospital_quarter.*';

USE SCHEMA TRAUMA.GOLD;
CREATE OR REPLACE TABLE DIM_HOSPITAL_FACILITY_SCD2 (hospital_scd2_key INT AUTOINCREMENT PRIMARY KEY, facility_id STRING NOT NULL, facility_name STRING, star_rating INT, ed_median_mins FLOAT, left_without_seen_pct FLOAT, effective_start DATE, effective_end DATE, is_current BOOLEAN);

-- One pass per release, oldest first: (a) close the current version if a tracked value changed,
-- (b) open a new version for changed or new hospitals. Re-running a release changes nothing.
SET q = '2023-01-01';
MERGE INTO DIM_HOSPITAL_FACILITY_SCD2 d USING (SELECT * FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER WHERE release_start = $q) s ON d.facility_id = s.facility_id AND d.is_current WHEN MATCHED AND (NOT EQUAL_NULL(d.star_rating, s.star_rating) OR NOT EQUAL_NULL(d.ed_median_mins, s.ed_median_mins) OR NOT EQUAL_NULL(d.left_without_seen_pct, s.left_without_seen_pct)) THEN UPDATE SET d.effective_end = DATEADD(day, -1, s.release_start), d.is_current = FALSE;
INSERT INTO DIM_HOSPITAL_FACILITY_SCD2 (facility_id, facility_name, star_rating, ed_median_mins, left_without_seen_pct, effective_start, effective_end, is_current) SELECT s.facility_id, s.facility_name, s.star_rating, s.ed_median_mins, s.left_without_seen_pct, s.release_start, '9999-12-31', TRUE FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER s LEFT JOIN DIM_HOSPITAL_FACILITY_SCD2 d ON d.facility_id = s.facility_id AND d.is_current WHERE s.release_start = $q AND d.facility_id IS NULL;

SET q = '2024-01-01';
MERGE INTO DIM_HOSPITAL_FACILITY_SCD2 d USING (SELECT * FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER WHERE release_start = $q) s ON d.facility_id = s.facility_id AND d.is_current WHEN MATCHED AND (NOT EQUAL_NULL(d.star_rating, s.star_rating) OR NOT EQUAL_NULL(d.ed_median_mins, s.ed_median_mins) OR NOT EQUAL_NULL(d.left_without_seen_pct, s.left_without_seen_pct)) THEN UPDATE SET d.effective_end = DATEADD(day, -1, s.release_start), d.is_current = FALSE;
INSERT INTO DIM_HOSPITAL_FACILITY_SCD2 (facility_id, facility_name, star_rating, ed_median_mins, left_without_seen_pct, effective_start, effective_end, is_current) SELECT s.facility_id, s.facility_name, s.star_rating, s.ed_median_mins, s.left_without_seen_pct, s.release_start, '9999-12-31', TRUE FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER s LEFT JOIN DIM_HOSPITAL_FACILITY_SCD2 d ON d.facility_id = s.facility_id AND d.is_current WHERE s.release_start = $q AND d.facility_id IS NULL;

SET q = '2025-01-01';
MERGE INTO DIM_HOSPITAL_FACILITY_SCD2 d USING (SELECT * FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER WHERE release_start = $q) s ON d.facility_id = s.facility_id AND d.is_current WHEN MATCHED AND (NOT EQUAL_NULL(d.star_rating, s.star_rating) OR NOT EQUAL_NULL(d.ed_median_mins, s.ed_median_mins) OR NOT EQUAL_NULL(d.left_without_seen_pct, s.left_without_seen_pct)) THEN UPDATE SET d.effective_end = DATEADD(day, -1, s.release_start), d.is_current = FALSE;
INSERT INTO DIM_HOSPITAL_FACILITY_SCD2 (facility_id, facility_name, star_rating, ed_median_mins, left_without_seen_pct, effective_start, effective_end, is_current) SELECT s.facility_id, s.facility_name, s.star_rating, s.ed_median_mins, s.left_without_seen_pct, s.release_start, '9999-12-31', TRUE FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER s LEFT JOIN DIM_HOSPITAL_FACILITY_SCD2 d ON d.facility_id = s.facility_id AND d.is_current WHERE s.release_start = $q AND d.facility_id IS NULL;

SET q = '2026-01-01';
MERGE INTO DIM_HOSPITAL_FACILITY_SCD2 d USING (SELECT * FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER WHERE release_start = $q) s ON d.facility_id = s.facility_id AND d.is_current WHEN MATCHED AND (NOT EQUAL_NULL(d.star_rating, s.star_rating) OR NOT EQUAL_NULL(d.ed_median_mins, s.ed_median_mins) OR NOT EQUAL_NULL(d.left_without_seen_pct, s.left_without_seen_pct)) THEN UPDATE SET d.effective_end = DATEADD(day, -1, s.release_start), d.is_current = FALSE;
INSERT INTO DIM_HOSPITAL_FACILITY_SCD2 (facility_id, facility_name, star_rating, ed_median_mins, left_without_seen_pct, effective_start, effective_end, is_current) SELECT s.facility_id, s.facility_name, s.star_rating, s.ed_median_mins, s.left_without_seen_pct, s.release_start, '9999-12-31', TRUE FROM TRAUMA.STAGING.CMS_HOSPITAL_QUARTER s LEFT JOIN DIM_HOSPITAL_FACILITY_SCD2 d ON d.facility_id = s.facility_id AND d.is_current WHERE s.release_start = $q AND d.facility_id IS NULL;

-- Serving view for the dashboard's hospital tab (PART 3 of 09_serving_views.sql)
CREATE OR REPLACE VIEW TRAUMA.SERVING.V_APP_HOSPITAL_SCD2 AS SELECT facility_id, facility_name, star_rating, ed_median_mins, left_without_seen_pct, effective_start, effective_end, is_current FROM TRAUMA.GOLD.DIM_HOSPITAL_FACILITY_SCD2 WHERE facility_id = '140088' ORDER BY effective_start;
GRANT SELECT ON VIEW TRAUMA.SERVING.V_APP_HOSPITAL_SCD2 TO ROLE TRAUMA_READER;
GRANT SELECT ON TABLE TRAUMA.GOLD.DIM_HOSPITAL_FACILITY_SCD2 TO ROLE TRAUMA_READER;

-- Checks: version counts, then UChicago Medicine's history (screenshot for the deck)
SELECT COUNT(*) AS versions, COUNT(DISTINCT facility_id) AS hospitals, SUM(IFF(is_current, 1, 0)) AS current_rows FROM DIM_HOSPITAL_FACILITY_SCD2;
SELECT facility_id, facility_name, star_rating, ed_median_mins, left_without_seen_pct, effective_start, effective_end, is_current FROM DIM_HOSPITAL_FACILITY_SCD2 WHERE facility_id = '140088' ORDER BY effective_start;
