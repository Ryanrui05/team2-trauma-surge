# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Config (shared by notebooks 01-03)
# MAGIC Run via `%run ./00_config`. Part B (Transform): bronze `raw/` -> silver -> gold, all in gs://team2-trauma-raw.

# COMMAND ----------

from pyspark.sql import functions as F, Window

# Wall-clock times (crimes, crashes, traffic) are Chicago local time. Keeping the Spark session in UTC
# means those strings are stored exactly as written (no DST gaps or duplicates).
spark.conf.set("spark.sql.session.timeZone", "UTC")
# Bad values become NULL instead of raising errors (serverless compute turns ANSI mode on by default).
spark.conf.set("spark.sql.ansi.enabled", "false")

# Free Edition cannot read gs:// directly, so notebook 00a copies the bucket into this Volume (same folder layout).
BASE = "/Volumes/workspace/default/team2"
INGEST = "ingest_date=2026-11-11"
RAW, SILVER, GOLD, META = f"{BASE}/raw", f"{BASE}/silver", f"{BASE}/gold", f"{BASE}/meta"

# Part A now writes ISO timestamps. ONE place to change if the format changes again.
TS_FMT = "yyyy-MM-dd'T'HH:mm:ss.SSS"
WEATHER_TS_FMT = "yyyy-MM-dd HH:mm:ss"      # weather_hourly.csv is different: space, no millis, in UTC
LOCAL_TZ = "America/Chicago"

SPINE_START = "2015-01-01"                  # crash data starts in 2015; earlier hours would be false zeros
VIOLENT_TYPES = ["HOMICIDE", "BATTERY", "ASSAULT", "ROBBERY", "WEAPONS VIOLATION"]   # trauma-producing proxy
FIREARM_REGEX = "FIREARM|HANDGUN|RIFLE|SHOTGUN|GUN"
CHI_LAT, CHI_LON = (41.6, 42.1), (-88.0, -87.5)   # bounding box; points outside are treated as bad coordinates


def read_csv(path, multiline=True):
    """All columns come in as strings; we cast explicitly in silver (no slow schema inference)."""
    r = spark.read.option("header", True).option("quote", '"').option("escape", '"')
    return (r.option("multiLine", True) if multiline else r).csv(path)


def write_parquet(df, path, partition_by=None):
    w = df.write.mode("overwrite")
    if partition_by:
        w = w.partitionBy(partition_by)
    w.parquet(path)


STAGES = []   # (source, stage, rows) -> saved by notebook 01, checked by notebook 03
def log_stage(source, stage, n):
    STAGES.append((source, stage, int(n)))
    print(f"{source:<14}{stage:<22}{int(n):>14,}")
