# Databricks notebook source
# MAGIC %md
# MAGIC # 03 · EDA, complex queries, and reconciliation
# MAGIC Part 1 EDA (shape, missing values, distributions, outliers) · Part 2 complex queries (joins, windows) ·
# MAGIC Part 3 proof that the numbers reconcile with Part A's source counts. **Write what surprised you in the markdown cells.**

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

for t in ["crimes", "crashes", "crash_people", "weather", "traffic_approach"]:
    spark.read.parquet(f"{SILVER}/{t}").createOrReplaceTempView(t)
for t in ["fact_area_hour", "surge_calendar", "weather_effect", "approach_speed_by_hour_of_week", "approach_speed_corridor_hour"]:
    spark.read.parquet(f"{GOLD}/{t}").createOrReplaceTempView(t)

# COMMAND ----------
# MAGIC %md ## Part 1 · EDA
# MAGIC ### 1.1 Shape and date coverage of every source
# MAGIC **Check this first:** weather and traffic must overlap in time, or the three-way join has no rows with all signals.

# COMMAND ----------

display(spark.sql("""
SELECT 'crimes' src, count(*) n, min(incident_ts) first_ts, max(incident_ts) last_ts FROM crimes UNION ALL
SELECT 'crashes', count(*), min(crash_ts), max(crash_ts) FROM crashes UNION ALL
SELECT 'crash_people', count(*), min(crash_ts), max(crash_ts) FROM crash_people UNION ALL
SELECT 'weather', count(*), min(hour_ts), max(hour_ts) FROM weather UNION ALL
SELECT 'traffic_approach', count(*), min(ts), max(ts) FROM traffic_approach"""))

# COMMAND ----------
# MAGIC %md ### 1.2 Missing values

# COMMAND ----------

def null_report(view, cols):
    exprs = [F.round(F.avg(F.col(c).isNull().cast("int")) * 100, 2).alias(c) for c in cols]
    return spark.table(view).agg(F.count("*").alias("rows"), *exprs)

display(null_report("crimes", ["community_area", "lat", "lon", "primary_type"]))
display(null_report("crashes", ["community_area", "lat", "lon", "weather_condition"]))
display(null_report("traffic_approach", ["speed_mph"]))      # share of -1 "no data" readings
display(null_report("weather", ["temp_c", "precip_mm", "snow_cm", "wind_kmh"]))

# COMMAND ----------
# MAGIC %md ### 1.3 Distributions

# COMMAND ----------

display(spark.sql("SELECT primary_type, is_violent, count(*) n FROM crimes GROUP BY 1,2 ORDER BY n DESC LIMIT 25"))
display(spark.sql("SELECT year(incident_ts) yr, count(*) violent FROM crimes WHERE is_violent GROUP BY 1 ORDER BY 1"))
display(spark.sql("SELECT hour(incident_ts) hr, count(*) violent FROM crimes WHERE is_violent GROUP BY 1 ORDER BY 1"))
display(spark.sql("SELECT hour(crash_ts) hr, count(*) injury_crashes FROM crashes WHERE is_injury_crash GROUP BY 1 ORDER BY 1"))
display(spark.sql("SELECT corridor, round(avg(speed_mph),1) avg_mph, count(*) readings FROM traffic_approach GROUP BY 1 ORDER BY 2"))

# COMMAND ----------
# MAGIC %md ### 1.4 Outliers

# COMMAND ----------

display(spark.sql("""SELECT percentile_approx(speed_mph, array(0.01,0.5,0.99,0.999)) speed_pctiles,
                            min(speed_mph) min_mph, max(speed_mph) max_mph FROM traffic_approach"""))
display(spark.sql("""SELECT min(temp_c) min_c, max(temp_c) max_c, max(precip_mm) max_precip_mm, max(wind_kmh) max_wind FROM weather"""))
display(spark.sql("""SELECT max(injuries_total) max_injuries, sum(injuries_fatal) fatalities,
                            sum(CASE WHEN lat IS NULL THEN 1 ELSE 0 END) crashes_bad_coords FROM crashes"""))

# COMMAND ----------
# MAGIC %md ### What surprised us
# MAGIC * **Traffic speeds are missing a lot, and the gaps follow the clock.** 37.2% of approach-segment readings carry no speed (the City's -1 code). Overnight it is 60-90% (hours 0-7 of the week), falling to about 25-28% by midday. Likely cause: the Traffic Tracker estimates speed from bus GPS, so few buses means few readings. Overnight speeds are therefore not comparable to daytime speeds.
# MAGIC * **Surges and road speed are only weakly tied in practice.** On the 128 hours of the week with reliable traffic data, violent incidents (r = -0.55) and injury crashes (r = -0.50) are moderately negatively correlated with approach speed, but speed only ranges from 28.4 to 30.7 mph (about 8%). This is an association by time of day, not proof that slow roads cause delays.
# MAGIC * **7.07% of crimes have no community area, but almost all are from 2001-2002** (about 612,000 rows). From 2015 on the gap is negligible; the fact table drops only 388 of 970,444 violent incidents (0.04%).
# MAGIC * **The data is smaller than the proposal said.** Traffic covers 2024-03-05 to 2026-04-30 on 688 days (101,139,655 rows; 8,887,149 on the hospital approach segments), with a gap between March and June 2024. Weather has 75,936 hourly rows (2017-08 to 2026-04), far fewer than the ~440,000 in the proposal. The three-source analysis therefore covers about two years; incidents alone cover 2015-2026.
# MAGIC * **Crashes have no community area in the source,** so we assigned one by point-in-polygon against the 77 boundaries (99.2% matched).

# COMMAND ----------
# MAGIC %md ## Part 2 · Complex queries (joins across sources, aggregations, windows)
# MAGIC ### 2.1 Top 5 community areas for each hour of the week (window + rank)

# COMMAND ----------

display(spark.sql("""
SELECT * FROM (
  SELECT hour_of_week, community_area, community_name, round(violent_per_hour,4) violent_per_hour,
         round(violent_surge_index,2) surge_index,
         rank() OVER (PARTITION BY hour_of_week ORDER BY violent_per_hour DESC) rnk
  FROM surge_calendar WHERE in_ucm_catchment) WHERE rnk <= 5 ORDER BY hour_of_week, rnk"""))

# COMMAND ----------
# MAGIC %md ### 2.2 Violent incidents vs weather (join of crimes -> area-hour spine -> weather)

# COMMAND ----------

display(spark.sql("SELECT * FROM weather_effect ORDER BY temp_bin, is_precip"))

# COMMAND ----------
# MAGIC %md ### 2.3 Daily violent incidents with a 7-day rolling average and day-over-day change (windows)

# COMMAND ----------

display(spark.sql("""
WITH daily AS (SELECT to_date(hour_ts) d, sum(violent_incidents) v FROM fact_area_hour GROUP BY 1)
SELECT d, v,
       round(avg(v) OVER (ORDER BY d ROWS BETWEEN 6 PRECEDING AND CURRENT ROW),1) rolling_7d,
       v - lag(v) OVER (ORDER BY d) day_over_day
FROM daily ORDER BY d DESC LIMIT 120"""))

# COMMAND ----------
# MAGIC %md ### 2.4 The payoff: when incidents surge, how slow are the approach roads? (all three sources, hours with traffic data)

# COMMAND ----------

display(spark.sql("""
WITH by_how AS (
  SELECT hour_of_week, sum(violent_incidents) violent, sum(injury_crashes) crashes
  FROM fact_area_hour WHERE has_traffic GROUP BY 1)
SELECT b.hour_of_week, b.violent, b.crashes, round(s.avg_mph,1) avg_mph, round(s.p10_mph,1) p10_mph,
       ntile(4) OVER (ORDER BY b.violent) AS surge_quartile
FROM by_how b JOIN approach_speed_by_hour_of_week s USING (hour_of_week) ORDER BY hour_of_week"""))

# COMMAND ----------
# MAGIC %md ### 2.5 Slowest hours of the week on each approach corridor

# COMMAND ----------

display(spark.sql("""
SELECT corridor, (dayofweek(hour_ts)-1)*24 + hour(hour_ts) hour_of_week, round(avg(avg_mph),1) avg_mph
FROM approach_speed_corridor_hour GROUP BY 1,2 ORDER BY avg_mph LIMIT 30"""))

# COMMAND ----------
# MAGIC %md ### 2.6 How reliable is the road-speed data? Share of readings with no speed, by hour of week

# COMMAND ----------

display(spark.sql("""
SELECT (dayofweek(ts)-1)*24 + hour(ts) AS hour_of_week,
       round(avg(CASE WHEN speed_mph IS NULL THEN 1 ELSE 0 END)*100,1) AS pct_no_speed, count(*) AS readings
FROM traffic_approach GROUP BY 1 ORDER BY 1"""))

# COMMAND ----------
# MAGIC %md ### 2.7 Surge vs road speed, only on hours where under half the readings are missing

# COMMAND ----------

RELIABLE = """
WITH cov AS (SELECT (dayofweek(ts)-1)*24 + hour(ts) AS hour_of_week,
                    avg(CASE WHEN speed_mph IS NULL THEN 1 ELSE 0 END) AS pct_missing
             FROM traffic_approach GROUP BY 1),
by_how AS (SELECT hour_of_week, sum(violent_incidents) violent, sum(injury_crashes) crashes
           FROM fact_area_hour WHERE has_traffic GROUP BY 1)
"""
display(spark.sql(RELIABLE + """
SELECT b.hour_of_week, b.violent, b.crashes, round(s.avg_mph,1) avg_mph,
       round(c.pct_missing*100,1) pct_no_speed, (c.pct_missing < 0.5) AS reliable_hour
FROM by_how b JOIN approach_speed_by_hour_of_week s USING (hour_of_week)
JOIN cov c USING (hour_of_week) ORDER BY hour_of_week"""))
display(spark.sql(RELIABLE + """
SELECT count(*) AS reliable_hours, round(corr(b.violent, s.avg_mph),3) AS corr_violent_speed,
       round(corr(b.crashes, s.avg_mph),3) AS corr_crashes_speed,
       round(min(s.avg_mph),1) AS slowest_mph, round(max(s.avg_mph),1) AS fastest_mph
FROM by_how b JOIN approach_speed_by_hour_of_week s USING (hour_of_week)
JOIN cov c USING (hour_of_week) WHERE c.pct_missing < 0.5"""))

# COMMAND ----------
# MAGIC %md ### 2.8 Crimes with no community area, by year (explains the 7% null rate)

# COMMAND ----------

display(spark.sql("SELECT year(incident_ts) yr, count(*) crimes_no_area FROM crimes WHERE community_area IS NULL GROUP BY 1 ORDER BY 1"))

# COMMAND ----------
# MAGIC %md ## Part 3 · Prove the numbers (reconciliation)
# MAGIC 1. Raw rows we read = Part A's verified counts. 2. Raw = silver + every row we dropped. 3. Gold totals = silver totals.

# COMMAND ----------

stages = spark.read.parquet(f"{SILVER}/_stage_counts")
mine = stages.filter("stage = 'raw'").select("source", F.col("rows").alias("our_raw_rows"))

theirs = (read_csv(f"{META}/source_counts/{INGEST}/source_counts.csv", multiline=False)
          .withColumn("source", F.regexp_extract("source", r"^([a-z_0-9]+)", 1))
          .groupBy("source").agg(F.sum(F.col("rows_in_file").cast("long")).alias("part_a_rows")))

check1 = (mine.join(theirs.withColumn("source", F.when(F.col("source") == "traffic_2024_2026", "traffic").otherwise(F.col("source"))),
                    "source", "left")
          .withColumn("matches_part_a", F.col("our_raw_rows") == F.col("part_a_rows")))
display(check1)

# COMMAND ----------

st = {(r.source, r.stage): r.rows for r in stages.collect()}
rows = []
for src, kept in [("crimes", "silver"), ("crashes", "silver"), ("crash_people", "silver"),
                  ("weather", "silver"), ("traffic", "silver_approach")]:
    dropped = sum(v for (s, g), v in st.items() if s == src and g.startswith("dropped_"))
    rows.append((src, st[(src, "raw")], dropped, st[(src, kept)], st[(src, "raw")] - dropped - st[(src, kept)] == 0))
check2 = spark.createDataFrame(rows, "source string, raw_rows long, dropped_rows long, silver_rows long, raw_eq_silver_plus_dropped boolean")
display(check2)

# COMMAND ----------

end_ts = spark.sql("SELECT max(hour_ts) m FROM fact_area_hour").first()["m"]
win = f"hour_ts >= timestamp'{SPINE_START}' AND hour_ts <= timestamp'{end_ts}'"
exp = spark.sql(f"""
 SELECT (SELECT count(*) FROM crimes WHERE is_violent AND {win}) violent_total,
        (SELECT count(*) FROM crimes WHERE is_violent AND community_area BETWEEN 1 AND 77 AND {win}) violent_valid,
        (SELECT count(*) FROM crimes WHERE is_violent AND (community_area IS NULL OR community_area NOT BETWEEN 1 AND 77) AND {win}) violent_excluded,
        (SELECT count(*) FROM crashes WHERE is_injury_crash AND community_area IS NOT NULL AND {win}) crashes""").first()
got = spark.sql("SELECT sum(violent_incidents) violent, sum(injury_crashes) crashes, count(*) fact_rows, "
                "count(DISTINCT hour_ts) hours, count(DISTINCT community_area) areas FROM fact_area_hour").first()
check3 = spark.createDataFrame([
    ("violent in a valid area (1-77): silver vs fact", int(exp.violent_valid), int(got.violent), exp.violent_valid == got.violent),
    ("violent total = fact + excluded (area missing/invalid)", int(exp.violent_total), int(got.violent + exp.violent_excluded),
     exp.violent_total == got.violent + exp.violent_excluded),
    ("injury crashes: silver vs fact", int(exp.crashes), int(got.crashes), exp.crashes == got.crashes),
    ("fact rows = 77 areas x hours", int(got.hours) * 77, int(got.fact_rows), got.areas == 77 and got.hours * 77 == got.fact_rows),
], "check string, expected long, actual long, passes boolean")
display(check3)
print("violent incidents excluded from the fact table (no valid community area):", int(exp.violent_excluded))
write_parquet(check3, f"{GOLD}/_recon")


# COMMAND ----------
# MAGIC %md
# MAGIC ## Part 4 · Data-quality follow-ups behind the findings
# MAGIC ### 4.1 Crimes with no community area, by year

# COMMAND ----------

display(spark.sql("""SELECT year(incident_ts) yr, count(*) crimes_no_area FROM crimes
  WHERE community_area IS NULL GROUP BY 1 ORDER BY 1"""))

# COMMAND ----------
# MAGIC %md ### 4.2 Share of approach-segment readings with no speed, by hour of week (0 = Sunday midnight)

# COMMAND ----------

display(spark.sql("""
SELECT (dayofweek(ts)-1)*24 + hour(ts) AS hour_of_week,
       round(avg(CASE WHEN speed_mph IS NULL THEN 1 ELSE 0 END)*100,1) AS pct_no_speed, count(*) AS readings
FROM traffic_approach GROUP BY 1 ORDER BY 1"""))

# COMMAND ----------
# MAGIC %md ### 4.3 Share of readings with no speed, by approach corridor

# COMMAND ----------

display(spark.sql("""
SELECT corridor, round(avg(CASE WHEN speed_mph IS NULL THEN 1 ELSE 0 END)*100,1) AS pct_no_speed,
       count(distinct segment_id) segments, count(*) readings
FROM traffic_approach GROUP BY 1 ORDER BY pct_no_speed DESC"""))

# COMMAND ----------
# MAGIC %md ### 4.4 Incidents vs road speed using only reliable hours (fewer than 50% of speeds missing)

# COMMAND ----------

display(spark.sql("""
WITH cov AS (SELECT (dayofweek(ts)-1)*24 + hour(ts) AS hour_of_week,
                    avg(CASE WHEN speed_mph IS NULL THEN 1 ELSE 0 END) AS pct_missing
             FROM traffic_approach GROUP BY 1),
by_how AS (SELECT hour_of_week, sum(violent_incidents) violent, sum(injury_crashes) crashes
           FROM fact_area_hour WHERE has_traffic GROUP BY 1)
SELECT b.hour_of_week, b.violent, b.crashes, round(s.avg_mph,1) avg_mph,
       round(c.pct_missing*100,1) pct_no_speed, (c.pct_missing < 0.5) AS reliable_hour
FROM by_how b JOIN approach_speed_by_hour_of_week s USING (hour_of_week)
JOIN cov c USING (hour_of_week) ORDER BY hour_of_week"""))

# COMMAND ----------

display(spark.sql("""
WITH cov AS (SELECT (dayofweek(ts)-1)*24 + hour(ts) AS hour_of_week,
                    avg(CASE WHEN speed_mph IS NULL THEN 1 ELSE 0 END) AS pct_missing
             FROM traffic_approach GROUP BY 1),
by_how AS (SELECT hour_of_week, sum(violent_incidents) violent, sum(injury_crashes) crashes
           FROM fact_area_hour WHERE has_traffic GROUP BY 1)
SELECT count(*) AS reliable_hours, round(corr(b.violent, s.avg_mph),3) AS corr_violent_speed,
       round(corr(b.crashes, s.avg_mph),3) AS corr_crashes_speed,
       round(min(s.avg_mph),1) AS slowest_mph, round(max(s.avg_mph),1) AS fastest_mph
FROM by_how b JOIN approach_speed_by_hour_of_week s USING (hour_of_week)
JOIN cov c USING (hour_of_week) WHERE c.pct_missing < 0.5"""))

# COMMAND ----------
# MAGIC %md
# MAGIC **Reading the result:** moderately negative correlations (about -0.5) with a small speed range (28.4-30.7 mph).
# MAGIC Incidents and traffic both follow the daily cycle, so this is an association, not proof that slow roads cause delays.
