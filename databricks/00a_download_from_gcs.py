# Databricks notebook source
# MAGIC %md
# MAGIC # 00a · Copy the team bucket into a Databricks Volume (Free Edition cannot read gs:// directly)
# MAGIC **Before running:** in Google Cloud Shell run `gcloud auth print-access-token`, copy the long text it prints,
# MAGIC and paste it into the **gcs_token** box at the top of this notebook. The token works for about 1 hour, is your own
# MAGIC login, and must never be pasted into code or committed to GitHub. If it expires mid-run, get a new one and run again:
# MAGIC files already copied are skipped.
# MAGIC Traffic (about 100M rows) is filtered to the UChicago Medicine approach segments while copying, so it fits.

# COMMAND ----------

# MAGIC %run ./00_config

# COMMAND ----------

dbutils.widgets.text("gcs_token", "")
TOKEN = "".join(dbutils.widgets.get("gcs_token").split())   # drops line breaks/spaces picked up when copying
assert TOKEN, "Paste the token into the gcs_token box at the top of the notebook, then run this cell again."

import os, io, json, urllib.parse, requests
import pandas as pd
from concurrent.futures import ThreadPoolExecutor

BKT = "team2-trauma-raw"
HDR = {"Authorization": f"Bearer {TOKEN}"}
API = f"https://storage.googleapis.com/storage/v1/b/{BKT}/o"

spark.sql("CREATE VOLUME IF NOT EXISTS workspace.default.team2")


def list_objects(prefix):
    out, page = [], None
    while True:
        params = {"prefix": prefix, "maxResults": 1000, "fields": "items(name,size),nextPageToken"}
        if page:
            params["pageToken"] = page
        r = requests.get(API, headers=HDR, params=params, timeout=60)
        r.raise_for_status()
        j = r.json()
        out += [(i["name"], int(i["size"])) for i in j.get("items", []) if not i["name"].endswith("/")]
        page = j.get("nextPageToken")
        if not page:
            return out


def media_url(name):
    return f"{API}/{urllib.parse.quote(name, safe='')}"


def copy_file(item):
    name, size = item
    dst = f"{BASE}/{name}"
    if os.path.exists(dst) and os.path.getsize(dst) == size:
        return "skipped"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with requests.get(media_url(name), headers=HDR, params={"alt": "media"}, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(dst, "wb") as f:
            for chunk in r.iter_content(8 << 20):
                f.write(chunk)
    return "copied"

# COMMAND ----------
# MAGIC %md ## Step 1: small reference files first (we need the approach segment list for traffic)

# COMMAND ----------

small = []
for prefix in ["reference/", "silver/", "meta/source_counts/", "raw/community_areas/", "raw/weather/"]:
    small += list_objects(prefix)
print(len(small), "small files")
with ThreadPoolExecutor(4) as ex:
    print(pd.Series(list(ex.map(copy_file, small))).value_counts().to_dict())

# COMMAND ----------
# MAGIC %md ## Step 2: crimes, crashes, crash people (about 4 GB, copied as-is)

# COMMAND ----------

big = []
for prefix in ["raw/crimes/", "raw/crashes/", "raw/crash_people/"]:
    big += list_objects(prefix)
print(len(big), "files,", round(sum(s for _, s in big) / 1e9, 1), "GB")
with ThreadPoolExecutor(6) as ex:
    print(pd.Series(list(ex.map(copy_file, big))).value_counts().to_dict())

# COMMAND ----------
# MAGIC %md ## Step 3: traffic (one file per day), keep only approach segments, log the original row counts

# COMMAND ----------

seg = pd.read_csv(f"{BASE}/reference/segments_approach.csv")
APPROACH = seg.loc[seg["is_ucm_approach"].astype(str).str.lower() == "true", "segment_id"].astype(int).tolist()
print(len(APPROACH), "approach segments")
LOGDIR = f"{BASE}/raw/traffic_download_log"
os.makedirs(LOGDIR, exist_ok=True)


def traffic_file(item):
    name, size = item
    day = os.path.basename(name)
    dst, logp = f"{BASE}/{name}", f"{LOGDIR}/{day}.json"
    if os.path.exists(dst) and os.path.exists(logp):
        return "skipped"
    r = requests.get(media_url(name), headers=HDR, params={"alt": "media"}, timeout=300)
    r.raise_for_status()
    df = pd.read_csv(io.BytesIO(r.content), usecols=["time", "segment_id", "speed", "bus_count"], dtype=str)
    keep = df[pd.to_numeric(df["segment_id"], errors="coerce").isin(APPROACH)]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    keep.to_csv(dst, index=False)
    with open(logp, "w") as f:                       # log written last: its presence means the day is complete
        json.dump({"file": day, "rows_in_file": len(df), "rows_kept": len(keep)}, f)
    return "copied"


days = [o for o in list_objects("raw/traffic_2024_2026/") if o[0].endswith(".csv")]
print(len(days), "traffic day files")
results = []
with ThreadPoolExecutor(8) as ex:
    for k, res in enumerate(ex.map(traffic_file, days), 1):
        results.append(res)
        if k % 50 == 0:
            print(f"{k}/{len(days)} days done")
print(pd.Series(results).value_counts().to_dict())

# COMMAND ----------
# MAGIC %md ## Step 4: check against Part A's verified counts

# COMMAND ----------

log = spark.read.json(f"{BASE}/raw/traffic_download_log")
tot = log.agg(F.sum("rows_in_file").alias("source_rows"), F.sum("rows_kept").alias("kept_rows"), F.count("*").alias("days")).first()
print(f"traffic days={tot.days}  source rows={tot.source_rows:,}  kept (approach) rows={tot.kept_rows:,}")
print("Part A reported 101,139,655 traffic rows ->", "MATCH" if tot.source_rows == 101139655 else "DOES NOT MATCH, rerun this cell/notebook")
