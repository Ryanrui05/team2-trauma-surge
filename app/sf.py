"""Snowflake connection shared by the Streamlit app and the MCP server.

Everything comes from environment variables (or Streamlit secrets, which Streamlit also exposes as
environment variables). Nothing secret is ever written in code.

  SF_ACCOUNT            e.g. abc12345.us-central1.gcp   (required)
  SF_USER               e.g. TRAUMA_APP                 (required)
  SF_ROLE               default TRAUMA_READER
  SF_WAREHOUSE          default TEAM2_WH
  SF_DATABASE           default TRAUMA
  SF_SCHEMA             default SERVING
  Authentication, first one set wins:
  SF_PRIVATE_KEY_PATH   path to rsa_key.p8 (key-pair auth, recommended)
  SF_PRIVATE_KEY        the PEM text itself (for Streamlit Cloud / Cloud Run secrets)
  SF_PASSWORD           a password or a programmatic access token (PAT)
  SF_AUTHENTICATOR      e.g. externalbrowser (a teammate's own login, for local use)

Offline rehearsal: set TRAUMA_OFFLINE_DIR to a folder of CSVs written by export_offline.py and
read_view() reads those files instead of Snowflake.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pandas as pd

DEFAULTS = {"SF_ROLE": "TRAUMA_READER", "SF_WAREHOUSE": "TEAM2_WH",
            "SF_DATABASE": "TRAUMA", "SF_SCHEMA": "SERVING"}


def env(name: str) -> str | None:
    v = os.environ.get(name, DEFAULTS.get(name))
    return v.strip() if isinstance(v, str) and v.strip() else None


def offline_dir() -> Path | None:
    d = env("TRAUMA_OFFLINE_DIR")
    return Path(d) if d else None


def _private_key_der() -> bytes | None:
    pem = env("SF_PRIVATE_KEY")
    path = env("SF_PRIVATE_KEY_PATH")
    if not pem and not path:
        return None
    from cryptography.hazmat.primitives import serialization

    data = pem.replace("\\n", "\n").encode() if pem else Path(path).read_bytes()
    passphrase = env("SF_PRIVATE_KEY_PASSPHRASE")
    key = serialization.load_pem_private_key(
        data, password=passphrase.encode() if passphrase else None)
    return key.private_bytes(encoding=serialization.Encoding.DER,
                             format=serialization.PrivateFormat.PKCS8,
                             encryption_algorithm=serialization.NoEncryption())


def snowflake_session_connection():
    """Inside Streamlit in Snowflake, reuse the app's own session (no key or password needed)."""
    try:
        from snowflake.snowpark.context import get_active_session
        return get_active_session().connection
    except Exception:
        return None


def connect():
    con = snowflake_session_connection()
    if con is not None:
        return con

    import snowflake.connector

    missing = [k for k in ("SF_ACCOUNT", "SF_USER") if not env(k)]
    if missing:
        raise RuntimeError(f"Set {', '.join(missing)} (see app/README.md).")
    kw = dict(account=env("SF_ACCOUNT"), user=env("SF_USER"), role=env("SF_ROLE"),
              warehouse=env("SF_WAREHOUSE"), database=env("SF_DATABASE"),
              schema=env("SF_SCHEMA"), application="team2_trauma_surge",
              client_session_keep_alive=False)
    key = _private_key_der()
    if key:
        kw["private_key"] = key
    elif env("SF_PASSWORD"):
        kw["password"] = env("SF_PASSWORD")
    elif env("SF_AUTHENTICATOR"):
        kw["authenticator"] = env("SF_AUTHENTICATOR")
    else:
        raise RuntimeError("Set SF_PRIVATE_KEY_PATH, SF_PRIVATE_KEY, SF_PASSWORD "
                           "or SF_AUTHENTICATOR.")
    con = snowflake.connector.connect(**kw)
    # A runaway query from the app or from Claude stops after 2 minutes.
    con.cursor().execute("ALTER SESSION SET STATEMENT_TIMEOUT_IN_SECONDS = 120")
    return con


def query(con, sql: str, params=None) -> tuple[pd.DataFrame, float]:
    """Run SQL, return (DataFrame with lower-case columns, seconds taken)."""
    t0 = time.perf_counter()
    cur = con.cursor()
    try:
        cur.execute(sql, params)
        cols = [c[0].lower() for c in cur.description]
        df = pd.DataFrame(cur.fetchall(), columns=cols)
    finally:
        cur.close()
    # Snowflake NUMBER columns arrive as Decimal; make them floats/ints so pandas math works.
    for c in df.columns:
        non_null = df[c].dropna()            # an all-NULL column (e.g. table comments) has no first value
        if df[c].dtype == object and len(non_null) and type(non_null.iloc[0]).__name__ == "Decimal":
            df[c] = pd.to_numeric(df[c])
    return df, time.perf_counter() - t0


def read_view(con, view: str) -> tuple[pd.DataFrame, float]:
    """Read a whole serving view (they are all small: at most ~13k rows)."""
    if not view.replace("_", "").isalnum():
        raise ValueError(f"bad view name {view!r}")
    d = offline_dir()
    if d is not None:
        t0 = time.perf_counter()
        f = d / f"{view.lower()}.csv"
        if not f.exists():
            raise FileNotFoundError(f)
        return pd.read_csv(f), time.perf_counter() - t0
    return query(con, f"SELECT * FROM {env('SF_DATABASE')}.{env('SF_SCHEMA')}.{view}")
