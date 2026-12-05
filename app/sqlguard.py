"""Read-only SQL guard for the MCP server (no third-party imports, so CI can test it).

The real protection is the TRAUMA_READER role, which has SELECT only. This guard is the second
layer: it refuses anything but one SELECT / WITH / SHOW / DESCRIBE statement before it reaches
Snowflake, and gives Claude a clear error to correct itself with.
"""
from __future__ import annotations

import re

DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
ALLOWED_START = ("select", "with", "show", "describe", "desc")
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|create|alter|drop|truncate|grant|revoke|copy|put|remove|"
    r"call|execute|undrop|begin|commit|rollback)\b", re.I)


def strip_sql(sql: str) -> str:
    """Remove comments and string literals so keyword checks see only real SQL."""
    s = re.sub(r"--[^\n]*", " ", sql)
    s = re.sub(r"/\*.*?\*/", " ", s, flags=re.S)
    s = re.sub(r"'(?:[^']|'')*'", "''", s)
    return s.strip()


def check_read_only(sql: str) -> str:
    """Return the SQL to run, or raise ValueError if it is not a single read-only statement."""
    body = strip_sql(sql).rstrip(";").strip()
    if not body:
        raise ValueError("Empty query.")
    if ";" in body:
        raise ValueError("Only one statement at a time.")
    if not body.lower().startswith(ALLOWED_START):
        raise ValueError("Only SELECT, WITH, SHOW or DESCRIBE queries are allowed.")
    bad = FORBIDDEN.search(body)
    if bad and body.lower().startswith(("select", "with")):
        raise ValueError(f"'{bad.group(0)}' is not allowed in a read-only query.")
    return sql.strip().rstrip(";").strip()


def parse_hour_of_week(day: str, hour: int) -> int:
    """('Sat', 23) -> 167. 0 = Sunday 00:00, Chicago local time."""
    d = day.strip()[:3].title()
    if d not in DAYS:
        raise ValueError(f"day must be one of {DAYS}")
    if not 0 <= int(hour) <= 23:
        raise ValueError("hour must be 0-23 (Chicago local time)")
    return DAYS.index(d) * 24 + int(hour)
