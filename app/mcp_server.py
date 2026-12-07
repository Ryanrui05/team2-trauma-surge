"""Claude over MCP: read-only access to the Team 2 trauma-surge warehouse (Snowflake TRAUMA).

Claude Desktop starts this file as a local MCP server (stdio). It signs in as the read-only role
TRAUMA_READER and only ever runs one SELECT / WITH / SHOW / DESCRIBE statement at a time, so a
prompt
cannot change the warehouse. Credentials come from the env block in claude_desktop_config.json
(see app/README.md), never from this file.

Tools
  list_tables        tables and views in GOLD and SERVING, with row counts and comments
  describe_table     columns of one table or view
  run_query          any read-only SQL (rows capped)
  surge_at           the surge calendar for an hour of the week (top areas + corridor speeds)
  reconciliation     warehouse totals vs the Databricks gold counts
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:                                             # mcp >= 2.0 renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP
except ImportError:                              # mcp 1.x
    from mcp.server.fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sf  # noqa: E402
from sqlguard import DAYS, check_read_only, parse_hour_of_week  # noqa: E402

MAX_ROWS = 500

mcp = FastMCP(
    "trauma-surge-warehouse",
    instructions=(
        "Snowflake warehouse for 'When does the South Side's trauma surge hit?' (UChicago Medicine "
        "trauma catchment). GOLD is a star schema: FACT_TRAUMA_SURGE_HOURLY (one row per community "
        "area x Chicago-local hour, zero hours kept, 2015-2026), FACT_CORRIDOR_SPEED_HOURLY "
        "(one row per approach corridor x hour, Mar 2024-Apr 2026), "
        "dims DIM_DATE_HOUR (key YYYYMMDDHH), "
        "DIM_COMMUNITY_AREA (77; in_ucm_catchment = 24 South Side areas within 8 km), "
        "DIM_WEATHER_HOUR, DIM_CORRIDOR (5). SERVING holds ready-made views (V_APP_*), e.g. "
        "V_APP_SURGE_CALENDAR (area x hour_of_week; 0 = Sunday 00:00, 167 = Saturday 23:00; "
        "surge_index 1.0 = that area's average hour). Prefer SERVING views; call describe_table "
        "before writing SQL against a table you have not seen. Violent = homicide, battery, "
        "assault, robbery, weapons violation; trauma demand = violent incidents + injury "
        "crashes. Findings are associations, not causes. Always show the SQL you ran."),
)

_con = None


def con():
    global _con
    if _con is None or _con.is_closed():
        _con = sf.connect()
    return _con


def q(sql: str, params=None):
    """Run a query; if Snowflake has expired the session (e.g. after hours idle), sign in
    again once and retry. Safe because every tool here is read-only."""
    global _con
    try:
        return sf.query(con(), sql, params)
    except Exception as exc:  # noqa: BLE001
        if not type(exc).__module__.startswith("snowflake"):
            raise
        try:
            _con.close()
        except Exception:  # noqa: BLE001
            pass
        _con = None
        return sf.query(con(), sql, params)


def as_result(df, seconds: float, sql: str, cap: int = MAX_ROWS) -> str:
    truncated = len(df) > cap
    out = {"sql": sql, "seconds": round(seconds, 2), "row_count": int(min(len(df), cap)),
           "truncated": truncated,
           "rows": json.loads(df.head(cap).to_json(orient="records", date_format="iso"))}
    return json.dumps(out, default=str)


@mcp.tool()
def list_tables() -> str:
    """List the tables and views in TRAUMA.GOLD (star schema) and TRAUMA.SERVING (app views)."""
    sql = """SELECT table_schema, table_name, table_type, row_count, comment
             FROM TRAUMA.INFORMATION_SCHEMA.TABLES
             WHERE table_schema IN ('GOLD', 'SERVING') ORDER BY 1, 2"""
    df, t = q(sql)
    return as_result(df, t, sql)


@mcp.tool()
def describe_table(table: str) -> str:
    """Columns and types of one table or view, e.g. 'GOLD.FACT_TRAUMA_SURGE_HOURLY' or
    'SERVING.V_APP_SURGE_CALENDAR'."""
    if not re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+){0,2}", table.strip()):
        raise ValueError("Give a name like GOLD.DIM_DATE_HOUR")
    parts = table.strip().upper().split(".")
    schema, name = (parts[-2], parts[-1]) if len(parts) >= 2 else ("GOLD", parts[0])
    sql = """SELECT column_name, data_type, is_nullable, comment
             FROM TRAUMA.INFORMATION_SCHEMA.COLUMNS
             WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position"""
    df, t = q(sql, (schema, name))
    if df.empty:
        raise ValueError(f"No table or view {schema}.{name} visible to the read-only role.")
    return as_result(df, t, sql.replace("%s", "'{}'").format(schema, name))


@mcp.tool()
def run_query(sql: str, max_rows: int = 200) -> str:
    """Run ONE read-only Snowflake SQL statement (SELECT / WITH / SHOW / DESCRIBE) against database
    TRAUMA and return up to max_rows rows (cap 500) as JSON, with the SQL and run time."""
    safe = check_read_only(sql)
    cap = max(1, min(int(max_rows), MAX_ROWS))
    df, t = q(safe)
    return as_result(df, t, safe, cap)


@mcp.tool()
def surge_at(day: str, hour: int, catchment_only: bool = True, top_n: int = 10) -> str:
    """For one hour of the week (day = Sun..Sat, hour = 0-23 Chicago time): the community areas
    with the highest expected trauma incidents per hour, their surge index, and how fast each
    approach corridor is in that hour."""
    h = parse_hour_of_week(day, hour)
    n = max(1, min(int(top_n), 77))
    where = "AND in_ucm_catchment" if catchment_only else ""
    sql_areas = f"""SELECT area_name, ROUND(total_per_hour, 3) AS incidents_per_hour,
                           ROUND(surge_index, 2) AS surge_index,
                           ROUND(violent_per_hour, 3) AS violent,
                           ROUND(crash_per_hour, 3) AS injury_crashes, km_to_ucm
                    FROM TRAUMA.SERVING.V_APP_SURGE_CALENDAR
                    WHERE hour_of_week = {h} {where}
                    ORDER BY total_per_hour DESC LIMIT {n}"""
    sql_speed = f"""SELECT corridor_name, ROUND(avg_mph, 1) AS avg_mph, hours_observed
                    FROM TRAUMA.SERVING.V_APP_CORRIDOR_SPEED
                    WHERE hour_of_week = {h} ORDER BY avg_mph"""
    a, t1 = q(sql_areas)
    s, t2 = q(sql_speed)
    return json.dumps({"hour_of_week": h, "label": f"{DAYS[h // 24]} {hour:02d}:00",
                       "areas": json.loads(a.to_json(orient="records")),
                       "corridors": json.loads(s.to_json(orient="records")),
                       "sql": [sql_areas, sql_speed], "seconds": round(t1 + t2, 2)})


@mcp.tool()
def reconciliation() -> str:
    """Warehouse totals next to the Databricks gold counts (the numbers must match)."""
    sql = "SELECT * FROM TRAUMA.SERVING.V_APP_RECON"
    df, t = q(sql)
    r = df.iloc[0]
    expected = {"fact_rows": 7_988_981, "violent_total": 970_056, "crash_total": 160_303,
                "corridor_hours": 81_252}
    checks = [{"check": k, "databricks": v, "snowflake": int(r[k]), "match": int(r[k]) == v}
              for k, v in expected.items()]
    checks.append({"check": "grid = areas x hours", "databricks": int(r["expected_grid_rows"]),
                   "snowflake": int(r["fact_rows"]),
                   "match": int(r["expected_grid_rows"]) == int(r["fact_rows"])})
    return json.dumps({"sql": sql, "seconds": round(t, 2), "checks": checks})


if __name__ == "__main__":
    mcp.run()
