# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Silver: clean every large source with Spark
# MAGIC Inputs `raw/*` -> outputs `silver/*` (parquet). Logs row counts at each step so notebook 03 can prove the numbers.
# MAGIC Crashes get a community area through a point-in-polygon join (the crash file has no community_area column).

# COMMAND ----------

# MAGIC %pip install shapely

# COMMAND ----------

dbutils.library.restartPython()

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------
# MAGIC %md ## Community areas (77 polygons) + point-in-polygon UDF

# COMMAND ----------

import pandas as pd
from pyspark.sql.functions import pandas_udf

areas_raw = read_csv(f"{RAW}/community_areas/{INGEST}/community_areas.csv")
log_stage("community_areas", "raw", areas_raw.count())
area_pdf = areas_raw.select(F.col("AREA_NUMBE").cast("int").alias("area_number"),
                            F.col("COMMUNITY").alias("community"),
                            F.col("the_geom").alias("wkt")).toPandas()
AREA_WKT = list(zip(area_pdf.area_number.tolist(), area_pdf.wkt.tolist()))
print(len(AREA_WKT), "polygons loaded")


@pandas_udf("int")
def area_of_point(lat: pd.Series, lon: pd.Series) -> pd.Series:
    import numpy as np
    from shapely import wkt, STRtree, points
    geoms = [wkt.loads(w) for _, w in AREA_WKT]
    ids = np.array([a for a, _ in AREA_WKT])
    tree = STRtree(geoms)
    ok = (lat.notna() & lon.notna()).to_numpy()
    res = np.full(len(lat), np.nan)
    if ok.any():
        pts = points(lon.to_numpy()[ok].astype(float), lat.to_numpy()[ok].astype(float))
        pi, ti = tree.query(pts, predicate="within")
        res[np.flatnonzero(ok)[pi]] = ids[ti]
    return pd.Series(res).astype("Int32")

# COMMAND ----------
# MAGIC %md ## Crimes (8.7M rows, 44 parts)

# COMMAND ----------

raw = read_csv(f"{RAW}/crimes/{INGEST}/part-*.csv")
n_raw = raw.count(); log_stage("crimes", "raw", n_raw)

parsed = raw.select(
    F.col("id").cast("long").alias("crime_id"),
    F.to_timestamp("date", TS_FMT).alias("incident_ts"),
    F.upper(F.trim("primary_type")).alias("primary_type"),
    F.upper(F.trim("description")).alias("description"),
    (F.lower("arrest") == "true").alias("arrest"),
    F.col("community_area").cast("int").alias("community_area"),
    F.when(F.col("latitude").cast("double").between(*CHI_LAT), F.col("latitude").cast("double")).alias("lat"),
    F.when(F.col("longitude").cast("double").between(*CHI_LON), F.col("longitude").cast("double")).alias("lon"),
)
good = parsed.filter("incident_ts IS NOT NULL")
log_stage("crimes", "dropped_null_ts", n_raw - good.count())

silver = (good.dropDuplicates(["crime_id"])
          .withColumn("hour_ts", F.date_trunc("hour", "incident_ts"))
          .withColumn("is_violent", F.col("primary_type").isin(VIOLENT_TYPES))
          .withColumn("is_firearm", F.col("description").rlike(FIREARM_REGEX)))
write_parquet(silver, f"{SILVER}/crimes")
n_silver = spark.read.parquet(f"{SILVER}/crimes").count(); log_stage("crimes", "silver", n_silver)
log_stage("crimes", "dropped_duplicates", good.count() - n_silver)

# COMMAND ----------
# MAGIC %md ## Crashes (1.1M rows) + community area by point-in-polygon

# COMMAND ----------

raw = read_csv(f"{RAW}/crashes/{INGEST}/part-*.csv")
n_raw = raw.count(); log_stage("crashes", "raw", n_raw)

def i(c): return F.coalesce(F.col(c).cast("int"), F.lit(0))

parsed = raw.select(
    F.col("crash_record_id"),
    F.to_timestamp("crash_date", TS_FMT).alias("crash_ts"),
    F.col("posted_speed_limit").cast("int"),
    F.upper(F.trim("weather_condition")).alias("weather_condition"),
    F.upper(F.trim("lighting_condition")).alias("lighting_condition"),
    F.upper(F.trim("most_severe_injury")).alias("most_severe_injury"),
    i("injuries_total").alias("injuries_total"),
    i("injuries_fatal").alias("injuries_fatal"),
    i("injuries_incapacitating").alias("injuries_incapacitating"),
    F.when(F.col("latitude").cast("double").between(*CHI_LAT), F.col("latitude").cast("double")).alias("lat"),
    F.when(F.col("longitude").cast("double").between(*CHI_LON), F.col("longitude").cast("double")).alias("lon"),
)
good = parsed.filter("crash_ts IS NOT NULL")
log_stage("crashes", "dropped_null_ts", n_raw - good.count())

silver = (good.dropDuplicates(["crash_record_id"])
          .withColumn("hour_ts", F.date_trunc("hour", "crash_ts"))
          .withColumn("is_injury_crash", F.col("injuries_total") > 0)
          .withColumn("community_area", area_of_point("lat", "lon")))
write_parquet(silver, f"{SILVER}/crashes")
s = spark.read.parquet(f"{SILVER}/crashes")
n_silver = s.count(); log_stage("crashes", "silver", n_silver)
log_stage("crashes", "dropped_duplicates", good.count() - n_silver)
log_stage("crashes", "silver_no_area", s.filter("community_area IS NULL").count())

# COMMAND ----------
# MAGIC %md ## Crash people (2.4M rows)

# COMMAND ----------

raw = read_csv(f"{RAW}/crash_people/{INGEST}/part-*.csv")
n_raw = raw.count(); log_stage("crash_people", "raw", n_raw)
parsed = raw.select("person_id", "crash_record_id", "person_type",
                    F.upper(F.trim("injury_classification")).alias("injury_classification"),
                    F.col("age").cast("int").alias("age"), "sex",
                    F.col("ems_agency").isNotNull().alias("ems_involved"),
                    F.to_timestamp("crash_date", TS_FMT).alias("crash_ts"))
good = parsed.filter("crash_ts IS NOT NULL")
log_stage("crash_people", "dropped_null_ts", n_raw - good.count())
write_parquet(good.dropDuplicates(["person_id", "crash_record_id"]), f"{SILVER}/crash_people")
n_silver = spark.read.parquet(f"{SILVER}/crash_people").count(); log_stage("crash_people", "silver", n_silver)
log_stage("crash_people", "dropped_duplicates", good.count() - n_silver)

# COMMAND ----------
# MAGIC %md ## Weather: UTC -> Chicago local hour

# COMMAND ----------

raw = read_csv(f"{RAW}/weather/{INGEST}/weather_hourly.csv", multiline=False)
n_raw = raw.count(); log_stage("weather", "raw", n_raw)
parsed = raw.select("station_id",
                    F.to_timestamp("weather_ts_utc", WEATHER_TS_FMT).alias("ts_utc"),
                    F.col("temp_c").cast("double").alias("temp_c"), F.col("precip_mm").cast("double").alias("precip_mm"),
                    F.col("snow_cm").cast("double").alias("snow_cm"), F.col("wind_kmh").cast("double").alias("wind_kmh"))
good = parsed.filter("ts_utc IS NOT NULL")
log_stage("weather", "dropped_null_ts", n_raw - good.count())
silver = (good.dropDuplicates(["station_id", "ts_utc"])
          .withColumn("hour_ts", F.date_trunc("hour", F.from_utc_timestamp("ts_utc", LOCAL_TZ))))
write_parquet(silver, f"{SILVER}/weather")
n_silver = spark.read.parquet(f"{SILVER}/weather").count(); log_stage("weather", "silver", n_silver)
log_stage("weather", "dropped_duplicates", good.count() - n_silver)

# COMMAND ----------
# MAGIC %md ## Traffic (101M rows): keep only the UChicago Medicine approach segments

# COMMAND ----------

seg = (spark.read.parquet(f"{SILVER}/segments_approach/segments_approach.parquet")
       .filter("is_ucm_approach = true")
       .select(F.col("segment_id").cast("int").alias("segment_id"), "corridor", F.col("km_to_ucm").cast("double").alias("km_to_ucm")))
print("approach segments:", seg.count())

# Notebook 00a filtered traffic to the approach segments while copying, and logged the original row counts.
n_source = spark.read.json(f"{RAW}/traffic_download_log").agg(F.sum("rows_in_file")).first()[0]
raw = read_csv(f"{RAW}/traffic_2024_2026/{INGEST}/day=*.csv", multiline=False)
n_raw = raw.count()
log_stage("traffic", "raw", n_source)
log_stage("traffic", "dropped_non_approach_at_download", n_source - n_raw)

t = raw.select(F.to_timestamp("time", TS_FMT).alias("ts"),
               F.col("segment_id").cast("int").alias("segment_id"),
               F.col("speed").cast("double").alias("speed_raw"),
               F.col("bus_count").cast("int").alias("bus_count"))
t_ok = t.filter("ts IS NOT NULL")
log_stage("traffic", "dropped_null_ts", n_raw - t_ok.count())

approach = (t_ok.join(F.broadcast(seg), "segment_id")                      # inner join = approach segments only
            .withColumn("speed_mph", F.when(F.col("speed_raw") >= 0, F.col("speed_raw")))   # -1 means "no data"
            .withColumn("hour_ts", F.date_trunc("hour", "ts"))
            .withColumn("traffic_date", F.to_date("ts")))
write_parquet(approach.repartition("traffic_date"), f"{SILVER}/traffic_approach", partition_by="traffic_date")
s = spark.read.parquet(f"{SILVER}/traffic_approach")
n_silver = s.count(); log_stage("traffic", "silver_approach", n_silver)
log_stage("traffic", "dropped_non_approach", t_ok.count() - n_silver)
log_stage("traffic", "silver_no_speed", s.filter("speed_mph IS NULL").count())

# COMMAND ----------

spark.createDataFrame(STAGES, "source string, stage string, rows long").write.mode("overwrite").parquet(f"{SILVER}/_stage_counts")
print("silver done; stage counts saved")
