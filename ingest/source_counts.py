"""Source row-count table: every raw file in GCS with its size and record count.

Starting point for reconciliation (source = Bronze = Gold). Run in Cloud Shell after landing.
  python3 ingest/source_counts.py                     # counts every CSV under raw/
  python3 ingest/source_counts.py --skip traffic_     # skip huge files (count those on the VM)
Output: out/source_counts.csv  (+ noheader copy for Cloud SQL table oltp_source_counts)
"""
import argparse
import csv
import datetime as dt
import os
import re
import subprocess
import sys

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
    rel = path.split("/raw/", 1)[1]
    parts = rel.split("/")
    return parts[0] if parts[0] != "cms" else f"cms/{parts[1]}/{parts[-1][:-4]}"


def count_gcs(path: str) -> int:
    p = subprocess.Popen(["gcloud", "storage", "cat", path], stdout=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace")
    n = count_records(p.stdout)
    p.wait()
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bucket", default=os.environ.get("GCS_BUCKET", "team2-trauma-raw"))
    ap.add_argument("--skip", nargs="*", default=[], help="source prefixes to skip counting")
    a = ap.parse_args()
    rows = []
    for path, size in list_objects(a.bucket):
        src = source_of(path)
        skip = any(src.startswith(s) for s in a.skip)
        n = None if skip else count_gcs(path)
        now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        rows.append([src, path, size, round(size / 1e6, 1), n, now])
        print(f"{src:45s} {size / 1e6:>10,.1f} MB  {n if n is not None else '(skipped)':>12}")
    os.makedirs("out", exist_ok=True)
    with open("out/source_counts.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    with open("out/source_counts_noheader.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)
