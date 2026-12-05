# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Gold: join incidents + weather + road speed at community area x hour
# MAGIC **Grain of `fact_area_hour`: one row per community area (77) per hour**, from SPINE_START to the last hour both
# MAGIC incident sources cover. Hours with no incidents are kept as zeros so rates are real rates.
# MAGIC Traffic speed and weather are joined by hour (the approach corridors are citywide, not per community area).

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

crimes = spark.read.parquet(f"{SILVER}/crimes")
crashes = spark.read.parquet(f"{SILVER}/crashes")
weather = spark.read.parquet(f"{SILVER}/weather")
traffic = spark.read.parquet(f"{SILVER}/traffic_approach")

areas = (spark.read.parquet(f"{SILVER}/area_catchment/area_catchment.parquet")
         .select(F.col("area_number").cast("int").alias("community_area"),
                 F.col("name").alias("community_name"), "side",
                 F.col("km_to_ucm").cast("double").alias("km_to_ucm"),
                 F.col("in_ucm_catchment").cast("boolean").alias("in_ucm_catchment")))
print("areas:", areas.count())

start = F.lit(SPINE_START).cast("timestamp")
end_ts = min(crimes.agg(F.max("hour_ts")).first()[0], crashes.agg(F.max("hour_ts")).first()[0])
print("spine:", SPINE_START, "->", end_ts)

# COMMAND ----------
# MAGIC %md ## Hourly building blocks

# COMMAND ----------

crime_h = (crimes.filter(F.col("is_violent") & F.col("community_area").isNotNull())
           .filter((F.col("hour_ts") >= start) & (F.col("hour_ts") <= F.lit(end_ts)))
           .groupBy("community_area", "hour_ts")
           .agg(F.count("*").alias("violent_incidents"),
                F.sum(F.col("is_firearm").cast("int")).alias("firearm_incidents")))

crash_h = (crashes.filter(F.col("is_injury_crash") & F.col("community_area").isNotNull())
           .filter((F.col("hour_ts") >= start) & (F.col("hour_ts") <= F.lit(end_ts)))
           .groupBy("community_area", "hour_ts")
           .agg(F.count("*").alias("injury_crashes"),
                F.sum("injuries_total").alias("crash_injuries"),
                F.sum("injuries_fatal").alias("crash_fatalities"),
                F.sum("injuries_incapacitating").alias("crash_incapacitating")))

weather_h = (weather.groupBy("hour_ts")
             .agg(F.avg("temp_c").alias("temp_c"), F.avg("precip_mm").alias("precip_mm"),
                  F.avg("snow_cm").alias("snow_cm"), F.avg("wind_kmh").alias("wind_kmh"),
                  F.countDistinct("station_id").alias("weather_stations")))

traffic_h = (traffic.filter("speed_mph IS NOT NULL").groupBy("hour_ts")
             .agg(F.avg("speed_mph").alias("approach_avg_mph"),
                  F.countDistinct("segment_id").alias("approach_segments_reporting")))

traffic_corridor_h = (traffic.filter("speed_mph IS NOT NULL").groupBy("corridor", "hour_ts")
                      .agg(F.avg("speed_mph").alias("avg_mph"), F.countDistinct("segment_id").alias("segments_reporting")))

# COMMAND ----------
# MAGIC %md ## fact_area_hour

# COMMAND ----------

hours = spark.sql(f"SELECT explode(sequence(timestamp'{SPINE_START} 00:00:00', "
                  f"timestamp'{end_ts:%Y-%m-%d %H:00:00}', interval 1 hour)) AS hour_ts")
spine = hours.crossJoin(areas)

count_cols = ["violent_incidents", "firearm_incidents", "injury_crashes", "crash_injuries",
              "crash_fatalities", "crash_incapacitating"]

fact = (spine.join(crime_h, ["community_area", "hour_ts"], "left")
        .join(crash_h, ["community_area", "hour_ts"], "left")
        .join(weather_h, "hour_ts", "left")
        .join(traffic_h, "hour_ts", "left")
        .fillna(0, subset=count_cols)
        .withColumn("year", F.year("hour_ts"))
        .withColumn("month", F.month("hour_ts"))
        .withColumn("day_of_week", F.dayofweek("hour_ts"))                 # 1 = Sunday
        .withColumn("hour_of_day", F.hour("hour_ts"))
        .withColumn("hour_of_week", (F.col("day_of_week") - 1) * 24 + F.col("hour_of_day"))
        .withColumn("has_weather", F.col("temp_c").isNotNull())
        .withColumn("has_traffic", F.col("approach_avg_mph").isNotNull())
        .withColumn("temp_bin", F.when(F.col("temp_c").isNull(), None)
                    .when(F.col("temp_c") < 0, "1: below 0C").when(F.col("temp_c") < 10, "2: 0-10C")
                    .when(F.col("temp_c") < 20, "3: 10-20C").when(F.col("temp_c") < 28, "4: 20-28C")
                    .otherwise("5: 28C+"))
        .withColumn("is_precip", F.col("precip_mm") > 0))

write_parquet(fact, f"{GOLD}/fact_area_hour", partition_by="year")
fact = spark.read.parquet(f"{GOLD}/fact_area_hour")
print("fact_area_hour rows:", f"{fact.count():,}", "(expected: 77 areas x hours)")

# COMMAND ----------
# MAGIC %md ## Serving tables (small; these are what Snowflake and Streamlit read)

# COMMAND ----------

# Surge calendar: average incidents per hour for every area x hour-of-week, and an index vs that area's own average
w = Window.partitionBy("community_area")
avg_v, avg_c = F.avg("violent_per_hour").over(w), F.avg("crashes_per_hour").over(w)
calendar = (fact.groupBy("community_area", "community_name", "side", "in_ucm_catchment", "km_to_ucm", "hour_of_week")
            .agg(F.count("*").alias("n_hours"),
                 F.sum("violent_incidents").alias("violent_total"),
                 F.sum("injury_crashes").alias("injury_crashes_total"),
                 F.avg("violent_incidents").alias("violent_per_hour"),
                 F.avg("injury_crashes").alias("crashes_per_hour"))
            .withColumn("violent_surge_index", F.when(avg_v > 0, F.col("violent_per_hour") / avg_v))
            .withColumn("crash_surge_index", F.when(avg_c > 0, F.col("crashes_per_hour") / avg_c)))
write_parquet(calendar, f"{GOLD}/surge_calendar")

# Weather effect: average incidents per area-hour by temperature band and precipitation (hours with weather only)
weather_effect = (fact.filter("has_weather").groupBy("temp_bin", "is_precip")
                  .agg(F.count("*").alias("area_hours"),
                       F.avg("violent_incidents").alias("violent_per_area_hour"),
                       F.avg("injury_crashes").alias("crashes_per_area_hour")))
write_parquet(weather_effect, f"{GOLD}/weather_effect")

# Road speed on the approaches by hour of week
speed_how = (traffic_h.withColumn("hour_of_week", (F.dayofweek("hour_ts") - 1) * 24 + F.hour("hour_ts"))
             .groupBy("hour_of_week")
             .agg(F.avg("approach_avg_mph").alias("avg_mph"),
                  F.expr("percentile_approx(approach_avg_mph, 0.1)").alias("p10_mph"),
                  F.count("*").alias("hours_observed")))
write_parquet(speed_how, f"{GOLD}/approach_speed_by_hour_of_week")
write_parquet(traffic_corridor_h, f"{GOLD}/approach_speed_corridor_hour")
print("gold written to", GOLD)
