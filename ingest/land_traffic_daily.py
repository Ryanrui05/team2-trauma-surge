"""Land Chicago traffic history into GCS one day at a time (fast, resumable).

Paging a 100M+ row dataset with $offset + $order is very slow on the portal, so we ask
for one calendar day per request instead (~150k rows), using the time column filter.

  gs://team2-trauma-raw/raw/<name>/ingest_date=<D>/day=YYYY-MM-DD.csv

Usage:  python3 land_traffic_daily.py 2026-01-01 2026-04-30            (2024-2026 file)
        DATASET=sxs8-h27x NAME=traffic_2018_2023 python3 land_traffic_daily.py 2018-03-01 2023-12-31
"""
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

import requests

DATASET = os.environ.get("DATASET", "4g9f-3jbs")
NAME = os.environ.get("NAME", "traffic_2024_2026")
BUCKET = os.environ.get("GCS_BUCKET", "team2-trauma-raw")
D = os.environ.get("INGEST_DATE", date.today().isoformat())
URL = f"https://data.cityofchicago.org/resource/{DATASET}.csv"
LIMIT = 1_000_000  # far above one day of readings; a full page would mean data was cut


def fetch_day(day, path, tries=8):
    nxt = day + timedelta(days=1)
    params = {"$where": f"time >= '{day}T00:00:00' AND time < '{nxt}T00:00:00'",
              "$limit": LIMIT}
    for i in range(tries):
        try:
            r = requests.get(URL, params=params, timeout=900, stream=True)
            if r.status_code == 200:
                with open(path, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
                csv.field_size_limit(sys.maxsize)
                with open(path, newline="", encoding="utf-8") as f:
                    n = sum(1 for _ in csv.reader(f)) - 1
                if n >= LIMIT:
                    raise SystemExit(f"{day}: hit the {LIMIT} row limit, raise LIMIT")
                return n
            print(f"   {day}: HTTP {r.status_code}, retry {i + 1}/{tries}", flush=True)
        except (requests.RequestException, csv.Error, UnicodeDecodeError) as e:
            print(f"   {day}: {type(e).__name__}, retry {i + 1}/{tries}", flush=True)
        time.sleep(min(15 * 2 ** i, 300))
    raise SystemExit(f"{day}: giving up")


def main(start, end):
    prefix = f"gs://{BUCKET}/raw/{NAME}/ingest_date={D}"
    os.makedirs("out/landing", exist_ok=True)
    mpath = f"out/landing/{NAME}_{D}_daily.json"
    m = json.load(open(mpath)) if os.path.exists(mpath) else {}
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    print(f">> {NAME} ({DATASET}) {start} -> {end} into {prefix}/", flush=True)
    while day <= last:
        key = day.isoformat()
        if key not in m:
            t0 = time.time()
            with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as tmp:
                path = tmp.name
            n = fetch_day(day, path)
            if n > 0:
                subprocess.run(["gcloud", "storage", "cp", "-q", path,
                                f"{prefix}/day={key}.csv"], check=True)
            os.remove(path)
            m[key] = n
            json.dump(m, open(mpath, "w"))
            print(f"   {key}: {n:,} rows in {time.time() - t0:.0f}s "
                  f"(total {sum(m.values()):,})", flush=True)
        day += timedelta(days=1)
    total = sum(v for k, v in m.items() if start <= k <= end)
    line = (f"{NAME},{DATASET},{start}..{end},file={total},days={len(m)},"
            f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}")
    print(line, flush=True)
    with open(f"portal_counts_{D}.csv", "a") as f:
        f.write(line + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
