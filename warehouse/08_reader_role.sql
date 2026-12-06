-- 08 · Read-only access for the Streamlit app and the Claude MCP server
-- Run as ACCOUNTADMIN (or a role that owns TRAUMA). Safe to re-run.
--
-- Why a service user with a key pair: Snowflake is phasing out password-only sign-in, and human
-- users with passwords now need MFA, which a deployed app can't do. A TYPE = SERVICE user signs in
-- with an RSA key pair instead. Generate the key with `python app/make_keypair.py`, paste the
-- PUBLIC key below, and keep the private key file (rsa_key.p8) out of git.

USE ROLE ACCOUNTADMIN;

CREATE SCHEMA IF NOT EXISTS TRAUMA.SERVING;   -- platinum layer: the views in 09_serving_views.sql
CREATE ROLE IF NOT EXISTS TRAUMA_READER;

GRANT USAGE ON WAREHOUSE TEAM2_WH            TO ROLE TRAUMA_READER;
GRANT USAGE ON DATABASE  TRAUMA              TO ROLE TRAUMA_READER;
GRANT USAGE ON SCHEMA    TRAUMA.GOLD         TO ROLE TRAUMA_READER;
GRANT USAGE ON SCHEMA    TRAUMA.SERVING      TO ROLE TRAUMA_READER;

GRANT SELECT ON ALL TABLES    IN SCHEMA TRAUMA.GOLD    TO ROLE TRAUMA_READER;
GRANT SELECT ON ALL VIEWS     IN SCHEMA TRAUMA.GOLD    TO ROLE TRAUMA_READER;
GRANT SELECT ON FUTURE TABLES IN SCHEMA TRAUMA.GOLD    TO ROLE TRAUMA_READER;
GRANT SELECT ON FUTURE VIEWS  IN SCHEMA TRAUMA.GOLD    TO ROLE TRAUMA_READER;
GRANT SELECT ON ALL VIEWS     IN SCHEMA TRAUMA.SERVING TO ROLE TRAUMA_READER;
GRANT SELECT ON FUTURE VIEWS  IN SCHEMA TRAUMA.SERVING TO ROLE TRAUMA_READER;
-- Nothing else: no INSERT/UPDATE/DELETE/CREATE. The MCP server also rejects non-SELECT SQL,
-- so a bad prompt can't change the warehouse (two layers of protection).

CREATE USER IF NOT EXISTS TRAUMA_APP
  TYPE = SERVICE
  DEFAULT_ROLE = TRAUMA_READER
  DEFAULT_WAREHOUSE = TEAM2_WH
  DEFAULT_NAMESPACE = TRAUMA.SERVING
  COMMENT = 'Streamlit dashboard + Claude MCP server (read-only)';

-- Paste the single-line public key that make_keypair.py prints (no BEGIN/END lines):
ALTER USER TRAUMA_APP SET RSA_PUBLIC_KEY = '<PASTE_PUBLIC_KEY_HERE>';

GRANT ROLE TRAUMA_READER TO USER TRAUMA_APP;
-- Teammates can use the same role from their own logins (e.g. for the MCP demo):
-- GRANT ROLE TRAUMA_READER TO USER <teammate>;

-- Keep the bill small: X-Small, suspends after 60 s idle.
ALTER WAREHOUSE TEAM2_WH SET WAREHOUSE_SIZE = XSMALL AUTO_SUSPEND = 60 AUTO_RESUME = TRUE;

-- Check:
SHOW GRANTS TO ROLE TRAUMA_READER;
DESC USER TRAUMA_APP;   -- RSA_PUBLIC_KEY_FP should be filled in
