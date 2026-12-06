-- =====================================================================
-- 10 · Deploy the dashboard as Streamlit in Snowflake (as run Dec 5, 2026)
-- The app runs inside Snowflake with the owner's session, so no key or password is needed.
-- Files on the stage: app.py, sf.py, sqlguard.py, environment.yml, community_areas.geojson
--   (all from app/). Upload them in Snowsight: Data > TRAUMA > APP > Stages > APP_STAGE >
--   Upload Files, folder "dashboard".
-- Notes:
--   * RUNTIME_NAME = warehouse runtime: it reads environment.yml from the Snowflake Anaconda
--     channel. The newer container runtime needs pyproject.toml and internet access to PyPI,
--     which a trial account does not have.
--   * community_areas.geojson is bundled because the app cannot reach the City portal from
--     inside Snowflake without an external access integration.
--   * Paste SQL into Snowsight as UTF-8, or labels such as °C come out garbled.
-- =====================================================================
USE ROLE ACCOUNTADMIN;
CREATE SCHEMA IF NOT EXISTS TRAUMA.APP;
CREATE STAGE IF NOT EXISTS TRAUMA.APP.APP_STAGE DIRECTORY = (ENABLE = TRUE);

-- (upload the five files to @TRAUMA.APP.APP_STAGE/dashboard here)
LIST @TRAUMA.APP.APP_STAGE/dashboard;

CREATE OR REPLACE STREAMLIT TRAUMA.APP.TRAUMA_SURGE_DASHBOARD
  FROM '@TRAUMA.APP.APP_STAGE/dashboard'
  MAIN_FILE = 'app.py'
  QUERY_WAREHOUSE = TEAM2_WH
  RUNTIME_NAME = 'SYSTEM$WAREHOUSE_RUNTIME'
  TITLE = 'Trauma Surge - UChicago Medicine'
  COMMENT = 'Team 2 final project dashboard (reads TRAUMA.SERVING)';

-- Open it: Snowsight > Streamlit Apps > Trauma Surge - UChicago Medicine
-- (the first start takes a minute or two).
