"""Unit tests for app/ helpers that need no Snowflake connection (run in CI)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from sqlguard import check_read_only, parse_hour_of_week  # noqa: E402


@pytest.mark.parametrize("sql", [
    "SELECT * FROM GOLD.DIM_CORRIDOR",
    "select 1;",
    "WITH x AS (SELECT 1 a) SELECT a FROM x",
    "SHOW TABLES IN SCHEMA TRAUMA.GOLD",
    "DESCRIBE TABLE GOLD.DIM_DATE_HOUR",
    "SELECT comment, 'drop table x' AS s FROM TRAUMA.INFORMATION_SCHEMA.TABLES",  # in a string
    "-- delete everything\nSELECT 1",                                      # in a comment
    "SELECT created FROM t",                                                       # not the keyword
])
def test_read_only_allowed(sql):
    assert check_read_only(sql)


@pytest.mark.parametrize("sql", [
    "",
    "DROP TABLE GOLD.DIM_CORRIDOR",
    "DELETE FROM GOLD.FACT_TRAUMA_SURGE_HOURLY",
    "SELECT 1; DROP TABLE x",
    "WITH x AS (SELECT 1) INSERT INTO t SELECT * FROM x",
    "CREATE TABLE t AS SELECT 1",
    "GRANT ROLE ACCOUNTADMIN TO USER me",
    "SELECT * FROM t /* ok */ ; UPDATE t SET a = 1",
    "CALL some_proc()",
])
def test_read_only_rejected(sql):
    with pytest.raises(ValueError):
        check_read_only(sql)


def test_hour_of_week():
    assert parse_hour_of_week("Sun", 0) == 0
    assert parse_hour_of_week("saturday", 23) == 167
    assert parse_hour_of_week("Mon", 15) == 39
    with pytest.raises(ValueError):
        parse_hour_of_week("Funday", 1)
    with pytest.raises(ValueError):
        parse_hour_of_week("Mon", 24)
