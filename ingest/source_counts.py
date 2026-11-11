"""Source row-count table: every raw file in GCS with its size and record count.

Starting point for reconciliation (source = Bronze = Gold).
Row counts come from the landing manifests in out/landing/ (each page/day was already
counted by parsing it as CSV when it landed); files without a manifest entry
(community areas, weather, CMS) are streamed from GCS and counted here.

  python3 ingest/source_counts.py
Output: out/source_counts.csv           one row per GCS file
        out/source_counts_noheader.csv  same, for Cloud SQL table oltp_source_counts
        out/source_counts_summary.csv   one row per source (the slide / playbook table)
"""
import csv
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ingest.count_rows import count_records  # noqa: E402

COLS = ["source", "gcs_path", "size_bytes", "size_mb", "rows_in_file", "counted_at_utc"]


def list_objects(bucket: str) -> list[tuple[str, int]]:
    out = subprocess.run(["gcloud", "storage", "ls", "-l", f"gs://{bucket}/raw/**"],
                         check=True, capture_output=True, text=True).stdout
    objs = []
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+\S+\s+(gs://\S+\.csv)$", line)
        if m:
            objs.append((m.group(2), int(m.group(1))))
    return objs


def source_of(path: str) -> str:
    parts = path.split("/raw/", 1)[1].split("/")
    return parts[0] if parts[0] != "cms" else f"cms/{parts[1]}/{parts[-1][:-4]}"


def manifest_counts(bucket: str) -> dict[str, int]:
    """Map gs:// path -> row count from out/landing/*.json manifests."""
    counts = {}
    for p in glob.glob("out/landing/*.json"):
        base = os.path.basename(p)[:-5]
        m = json.load(open(p))
        if base.endswith("_daily"):            # land_traffic_daily.py: {"YYYY-MM-DD": n}
            name, d = base[:-6].rsplit("_", 1)
            for day, n in m.items():
                counts[f"gs://{bucket}/raw/{name}/ingest_date={d}/day={day}.csv"] = n
        else:                                   # land_city_paged.py: {"parts": {"00000": n}}
            name, d = base.rsplit("_", 1)
            for key, n in m["parts"].items():
                counts[f"gs://{bucket}/raw/{name}/ingest_date={d}/part-{key}.csv"] = n
    return counts


def count_gcs(path: str) -> int:
    p = subprocess.Popen(["gcloud", "storage", "cat", path], stdout=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace")
    n = count_records(p.stdout)
    p.wait()
    return n


if __name__ == "__main__":
    bucket = os.environ.get("GCS_BUCKET", "team2-trauma-raw")
    known = manifest_counts(bucket)
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    rows, summary = [], defaultdict(lambda: [0, 0, 0])
    for path, size in list_objects(bucket):
        src = source_of(path)
        n = known[path] if path in known else count_gcs(path)
        rows.append([src, path, size, round(size / 1e6, 1), n, now])
        s = summary[src]
        s[0] += 1
        s[1] += n
        s[2] += size
    os.makedirs("out", exist_ok=True)
    with open("out/source_counts.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    with open("out/source_counts_noheader.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)
    with open("out/source_counts_summary.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["source", "files", "rows", "size_mb"])
        for src, (files, n, size) in sorted(summary.items()):
            w.writerow([src, files, n, round(size / 1e6, 1)])
    print(f"{'source':45s} {'files':>6s} {'rows':>14s} {'size MB':>10s}")
    for src, (files, n, size) in sorted(summary.items()):
        print(f"{src:45s} {files:>6d} {n:>14,d} {size / 1e6:>10,.1f}")
    print(f"{'TOTAL':45s} {len(rows):>6d} {sum(r[4] for r in rows):>14,d} "
          f"{sum(r[2] for r in rows) / 1e6:>10,.1f}")
