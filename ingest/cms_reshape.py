"""Reshape CMS Hospitals archive snapshots (one per quarter) for GCS, Cloud SQL and SCD2.

Usage (one QUARTER=PATH per snapshot; PATH = the unzipped folder or the .zip itself):
  python3 ingest/cms_reshape.py 2025-Q1=hospitals_01_2025 2025-Q2=hospitals_04_2025 \
                                2025-Q3=hospitals_07_2025.zip 2025-Q4=hospitals_10_2025

Outputs under out/cms/:
  raw/release=<Q>/hospital_general_information.csv          (as published + release_quarter)
  raw/release=<Q>/timely_and_effective_care_hospital.csv    (as published + release_quarter)
  oltp_hospitals_noheader.csv        facility_id, facility_name, address, city, state,
                                     zip_code, emergency_services
  oltp_cms_ed_metrics_noheader.csv   facility_id, measure_id, release_quarter, score,
                                     sample_size, start_date, end_date
  cms_hospital_quarter.csv/.parquet  ONE ROW PER HOSPITAL PER QUARTER (feeds SCD2):
                                     facility_id, facility_name, release_quarter,
                                     release_start, star_rating, ed_median_mins
"""
import argparse
import os
import re
import sys
import tempfile
import zipfile

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ingest.common import UCM_FACILITY_ID, quarter_start, snake, to_number  # noqa: E402

GENERAL = "hospital_general_information"
TIMELY = "timely_and_effective_care_hospital"
ED_MEASURE = re.compile(r"^(OP_18|OP_22|OP_23|EDV|ED_)", re.I)
ALIASES = {"provider_id": "facility_id", "ccn": "facility_id", "hospital_name": "facility_name",
           "city_town": "city", "sample": "sample_size"}


def find_file(root: str, stem: str) -> str:
    for d, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".csv") and snake(f[:-4]) == stem:
                return os.path.join(d, f)
    raise FileNotFoundError(f"{stem}.csv not found under {root}")


def unpack(path: str) -> str:
    """Return a folder; unzip .zip files (and zips nested inside) into a temp dir."""
    if os.path.isdir(path) and not any(f.endswith(".zip") for f in os.listdir(path)):
        return path
    tmp = tempfile.mkdtemp(prefix="cms_")
    zips = [path] if path.endswith(".zip") else [os.path.join(path, f)
                                                 for f in os.listdir(path) if f.endswith(".zip")]
    for z in zips:
        zipfile.ZipFile(z).extractall(tmp)
    for d, _, files in os.walk(tmp):
        for f in files:
            if f.endswith(".zip"):
                zipfile.ZipFile(os.path.join(d, f)).extractall(d)
    return tmp


def read(path: str) -> pd.DataFrame:
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return pd.read_csv(path, dtype=str, keep_default_na=False, encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError(path)


def norm(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=lambda c: ALIASES.get(snake(c), snake(c)))
    df["facility_id"] = df["facility_id"].str.strip().map(
        lambda x: x.zfill(6) if x.isdigit() and len(x) < 6 else x)
    return df


def to_date(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, errors="coerce", format="mixed").dt.strftime("%Y-%m-%d")


def one_quarter(q: str, path: str, out: str):
    root = unpack(path)
    gpath, tpath = find_file(root, GENERAL), find_file(root, TIMELY)
    graw, traw = read(gpath), read(tpath)

    # 1) raw landing copy: exactly as published + release_quarter
    rdir = f"{out}/raw/release={q}"
    os.makedirs(rdir, exist_ok=True)
    graw.assign(release_quarter=q).to_csv(f"{rdir}/{GENERAL}.csv", index=False)
    traw.assign(release_quarter=q).to_csv(f"{rdir}/{TIMELY}.csv", index=False)

    g, t = norm(graw).drop_duplicates("facility_id"), norm(traw)
    hosp = pd.DataFrame({
        "facility_id": g.facility_id, "facility_name": g.facility_name.str.strip(),
        "address": g.get("address"), "city": g.get("city"), "state": g.get("state"),
        "zip_code": g.get("zip_code"),
        "emergency_services": g.get("emergency_services", pd.Series(dtype=str))
                               .str.strip().str.lower().map({"yes": True, "no": False}),
        "release_quarter": q,
    })

    cond = t.get("condition", pd.Series("", index=t.index))
    ed = t[cond.str.contains("emergency", case=False) | t.measure_id.str.match(ED_MEASURE)]
    metrics = pd.DataFrame({
        "facility_id": ed.facility_id, "measure_id": ed.measure_id.str.strip(),
        "release_quarter": q, "score": ed.score.map(to_number),
        "sample_size": ed.get("sample_size", pd.Series(index=ed.index, dtype=str))
                         .map(to_number).astype("Int64"),
        "start_date": to_date(ed.start_date), "end_date": to_date(ed.end_date),
    }).drop_duplicates(["facility_id", "measure_id", "release_quarter"])

    op18b = (metrics[metrics.measure_id.str.upper() == "OP_18B"]
             .set_index("facility_id")["score"].rename("ed_median_mins"))
    rating = (g.set_index("facility_id")
              .get("hospital_overall_rating", pd.Series(dtype=str)).map(to_number))
    hq = pd.DataFrame({
        "facility_id": g.facility_id.values, "facility_name": g.facility_name.str.strip().values,
        "release_quarter": q, "release_start": quarter_start(q),
    }).drop_duplicates("facility_id")
    hq["star_rating"] = hq.facility_id.map(rating).astype("Int64")
    hq["ed_median_mins"] = hq.facility_id.map(op18b)
    print(f"{q}: {len(g):,} hospitals, {len(t):,} timely rows, {len(metrics):,} ED metric rows, "
          f"{hq.ed_median_mins.notna().sum():,} with OP_18b")
    return hosp, metrics, hq


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshots", nargs="+", help="QUARTER=PATH, e.g. 2025-Q3=hospitals_07_2025")
    ap.add_argument("--out", default="out/cms")
    a = ap.parse_args(argv)
    parts = sorted(s.split("=", 1) for s in a.snapshots)
    if len(parts) < 4:
        print("WARNING: fewer than 4 quarters — SCD2 needs history to track.")

    H, M, Q = zip(*(one_quarter(q, p, a.out) for q, p in parts), strict=True)
    # Hospitals: latest quarter wins (keeps every facility that appears in any quarter -> FK ok)
    hosp = (pd.concat(H).sort_values("release_quarter")
            .drop_duplicates("facility_id", keep="last").drop(columns="release_quarter"))
    metrics, hq = pd.concat(M), pd.concat(Q)
    metrics = metrics[metrics.facility_id.isin(hosp.facility_id)]

    os.makedirs(a.out, exist_ok=True)
    hosp.to_csv(f"{a.out}/oltp_hospitals_noheader.csv", index=False, header=False)
    metrics.to_csv(f"{a.out}/oltp_cms_ed_metrics_noheader.csv", index=False, header=False)
    hq.to_csv(f"{a.out}/cms_hospital_quarter.csv", index=False)
    hq.to_parquet(f"{a.out}/cms_hospital_quarter.parquet", index=False)

    ucm = hq[hq.facility_id == UCM_FACILITY_ID]
    print(f"\n{len(hosp):,} hospitals, {len(metrics):,} ED metric rows, "
          f"{len(hq):,} hospital-quarters")
    print("UChicago Medicine (140088) by quarter — SCD2 opens a new version when these change:")
    print(ucm.to_string(index=False))
    changes = (ucm[["star_rating", "ed_median_mins"]].astype(str).drop_duplicates().shape[0])
    if changes < 2:
        print("WARNING: UCM never changes across these quarters -> only 1 SCD2 version. "
              "Pick quarters further apart.")


if __name__ == "__main__":
    main()
