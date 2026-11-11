
"""Land City of Chicago datasets into GCS in pages (robust, resumable).
 
The bulk export (rows.csv) drops large downloads midway ("curl: (18)", HTTP 503).
Instead we page through the SODA API, 200,000 rows at a time, ordered by :id, and
land each page as its own CSV part (each part has a header, so Spark reads the folder):
 
  gs://team2-trauma-raw/raw/<name>/ingest_date=<D>/part-00000.csv, part-00001.csv, ...
 
Resumable: finished parts are recorded in out/landing/<name>_<D>.json; re-running the
same command skips them. At the end the total is checked against the portal count.
 
Usage:  python3 ingest/land_city_paged.py crashes crash_people crimes
        WHERE="time >= '2026-01-01T00:00:00' AND time < '2026-05-01T00:00:00'" \
          PAGE_ROWS=500000 python3 ingest/land_city_paged.py traffic_2024_2026
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timezone
 
import requests
 
IDS = {"community_areas": "igwz-8jzy", "crimes": "ijzp-q8t2",
       "crashes": "85ca-t3if", "crash_people": "u6pd-qa9d",
       "traffic_2024_2026": "4g9f-3jbs", "traffic_2018_2023": "sxs8-h27x",
       "traffic_2011_2018": "77hq-huss"}
BASE = "https://data.cityofchicago.org/resource/{id}.{fmt}"
PAGE = int(os.environ.get("PAGE_ROWS", 200_000))
BUCKET = os.environ.get("GCS_BUCKET", "team2-trauma-raw")
D = os.environ.get("INGEST_DATE", date.today().isoformat())
WHERE = os.environ.get("WHERE")  # optional SoQL filter, e.g. a time window
 
 
def get(url, params, stream=False, tries=8):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, timeout=600, stream=stream)
            if r.status_code == 200:
                return r
            print(f"   HTTP {r.status_code}, retry {i + 1}/{tries}")
        except requests.RequestException as e:
            print(f"   {type(e).__name__}, retry {i + 1}/{tries}")
        time.sleep(min(15 * 2 ** i, 300))
    raise SystemExit(f"giving up on {url} {params}")
 
 
def portal_count(ds_id) -> int:
    params = {"$select": "count(*)"}
    if WHERE:
        params["$where"] = WHERE
    r = get(BASE.format(id=ds_id, fmt="json"), params)
    return int(next(iter(r.json()[0].values())))
 
 
def fetch_page(ds_id, offset, path) -> int:
    """Download one page to path; return its record count (verified by parsing)."""
    params = {"$limit": PAGE, "$offset": offset, "$order": ":id"}
    if WHERE:
        params["$where"] = WHERE
    for _ in range(5):
        r = get(BASE.format(id=ds_id, fmt="csv"), params, stream=True)
        try:
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
            csv.field_size_limit(sys.maxsize)
            with open(path, newline="", encoding="utf-8") as f:
                return sum(1 for _ in csv.reader(f)) - 1  # minus header
        except (requests.RequestException, csv.Error, UnicodeDecodeError) as e:
            print(f"   page broke mid-download ({type(e).__name__}), re-fetching")
            time.sleep(30)
    raise SystemExit(f"page at offset {offset} kept failing")
 
 
def land(name):
    ds_id = IDS[name]
    prefix = f"gs://{BUCKET}/raw/{name}/ingest_date={D}"
    os.makedirs("out/landing", exist_ok=True)
    manifest_path = f"out/landing/{name}_{D}.json"
    m = json.load(open(manifest_path)) if os.path.exists(manifest_path) else {"parts": {}}
    expected = portal_count(ds_id)
    print(f">> {name} ({ds_id}): portal has {expected:,} rows -> {prefix}/")
    if WHERE:
        print(f"   filter: {WHERE}")
 
    part = 0
    while True:
        key = f"{part:05d}"
        if key in m["parts"]:
            n = m["parts"][key]
            print(f"   part-{key}: already landed ({n:,} rows), skip")
        else:
            with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
                path = tmp.name
            n = fetch_page(ds_id, part * PAGE, path)
            if n > 0:
                subprocess.run(["gcloud", "storage", "cp", "-q", path,
                                f"{prefix}/part-{key}.csv"], check=True)
                m["parts"][key] = n
                json.dump(m, open(manifest_path, "w"))
                total = sum(m["parts"].values())
                print(f"   part-{key}: {n:,} rows  (total {total:,} / {expected:,})")
            os.remove(path)
        if n < PAGE:
            break
        part += 1
 
    total = sum(m["parts"].values())
    ok = abs(total - expected) <= max(50, expected // 100_000)
    status = "OK" if ok else "MISMATCH"
    line = (f"{name},{ds_id},portal={expected},file={total},parts={len(m['parts'])},{status},"
            f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")
    print(line)
    with open(f"portal_counts_{D}.csv", "a") as f:
        f.write(line + "\n")
 
 
if __name__ == "__main__":
    for n in sys.argv[1:] or ["crashes", "crash_people", "crimes"]:
        land(n)