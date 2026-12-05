# Databricks notebook source
# MAGIC %md
# MAGIC # 04 · Hand off the gold tables
# MAGIC **Part 1 (no token needed):** make small CSV files of the serving tables you can download and email.
# MAGIC **Part 2 (token needed):** copy ALL gold tables, including the 8M-row `fact_area_hour` that is too big to email,
# MAGIC into `gs://team2-trauma-raw/gold/` so Snowflake (Part C) and the dashboard (Part D) can load them.

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------
# MAGIC %md ## Part 1 · Small CSV exports (download from the Volume, then email)

# COMMAND ----------

import os
EXPORT = f"{BASE}/exports"
os.makedirs(EXPORT, exist_ok=True)
for t in ["surge_calendar", "weather_effect", "approach_speed_by_hour_of_week", "approach_speed_corridor_hour", "_recon"]:
    pdf = spark.read.parquet(f"{GOLD}/{t}").toPandas()
    out = f"{EXPORT}/{t.strip('_')}.csv"
    pdf.to_csv(out, index=False)
    print(f"{out}  rows={len(pdf):,}  size={os.path.getsize(out)/1e6:.1f} MB")
print("\nDownload them: left sidebar > Catalog > workspace > default > team2 > exports")

# COMMAND ----------
# MAGIC %md ## Part 2 · Push all gold tables to the team bucket (needs a fresh token with write access)
# MAGIC In Cloud Shell run `gcloud auth print-access-token`, paste it below between the triple quotes, run the cells,
# MAGIC then **delete the token from the cell**. Never commit or email this notebook with a token in it.

# COMMAND ----------

TOKEN = "".join("""PASTE_TOKEN_HERE""".split())
assert TOKEN and TOKEN != "PASTE_TOKEN_HERE", "Paste your token between the triple quotes first."

import requests
BKT = "team2-trauma-raw"
HDR = {"Authorization": f"Bearer {TOKEN}"}


def upload(local, name):
    with open(local, "rb") as f:
        r = requests.post(f"https://storage.googleapis.com/upload/storage/v1/b/{BKT}/o",
                          params={"uploadType": "media", "name": name},
                          headers={**HDR, "Content-Type": "application/octet-stream"}, data=f, timeout=900)
    r.raise_for_status()
    return int(r.json()["size"])


sent = []
for root, _, files in os.walk(GOLD):
    for fn in files:
        if fn.startswith("_") or fn.startswith("."):      # Spark bookkeeping files (_SUCCESS, _committed_...)
            continue
        local = os.path.join(root, fn)
        name = "gold/" + os.path.relpath(local, GOLD).replace(os.sep, "/")
        sent.append((name, upload(local, name)))
print(len(sent), "files uploaded,", round(sum(s for _, s in sent) / 1e6, 1), "MB")

# COMMAND ----------
# MAGIC %md ### Verify: list what is now in the bucket under gold/

# COMMAND ----------

r = requests.get(f"https://storage.googleapis.com/storage/v1/b/{BKT}/o", headers=HDR,
                 params={"prefix": "gold/", "maxResults": 1000, "fields": "items(name,size)"}, timeout=60)
r.raise_for_status()
items = r.json().get("items", [])
print(len(items), "objects under gs://team2-trauma-raw/gold/")
tables = sorted({i["name"].split("/")[1] for i in items})
print("tables:", tables)
print("sizes match what we sent:", sorted((i["name"], int(i["size"])) for i in items) == sorted(sent))
