"""Approach-corridor list: every tracked road segment with is_ucm_approach.

is_ucm_approach = street is one of the 5 corridors AND the segment midpoint is within 8 km of
UChicago Medicine. B joins this onto Silver segments; C uses it in dim_arterial_segment.

Usage:  python3 ingest/segments.py                 (asks the City portal, recent month only)
        python3 ingest/segments.py --csv seg.csv   (or any CSV with the same columns)
Output: out/segments/segments_approach.csv/.parquet
"""
import argparse
import os
import sys

import pandas as pd
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ingest.common import CATCHMENT_KM, corridor_of, km_to_ucm, snake  # noqa: E402

COLS = ["segment_id", "street", "direction", "from_street", "to_street",
        "start_latitude", "start_longitude", "end_latitude", "end_longitude"]
URL = "https://data.cityofchicago.org/resource/{id}.json"


def from_portal(dataset="4g9f-3jbs", since="2026-03-01T00:00:00") -> pd.DataFrame:
    cols = ",".join(COLS)
    params = {"$select": cols, "$group": cols, "$where": f"time >= '{since}'", "$limit": 50000}
    r = requests.get(URL.format(id=dataset), params=params, timeout=300)
    r.raise_for_status()
    return pd.DataFrame(r.json())


def build(df: pd.DataFrame) -> pd.DataFrame:
    df = df.rename(columns=snake)[COLS].copy()
    for c in COLS[5:]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["segment_id"] = pd.to_numeric(df["segment_id"]).astype(int)
    df = df.drop_duplicates("segment_id")
    mid_lat = (df.start_latitude + df.end_latitude) / 2
    mid_lon = (df.start_longitude + df.end_longitude) / 2
    df["km_to_ucm"] = [round(km_to_ucm(a, b), 2) if pd.notna(a) and pd.notna(b) else None
                       for a, b in zip(mid_lat, mid_lon, strict=True)]
    df["corridor"] = df.street.map(corridor_of)
    df["is_ucm_approach"] = df.corridor.notna() & (df.km_to_ucm.fillna(1e9) <= CATCHMENT_KM)
    return df.sort_values("segment_id")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--out", default="out/segments")
    a = ap.parse_args()
    seg = build(pd.read_csv(a.csv, dtype=str) if a.csv else from_portal())
    os.makedirs(a.out, exist_ok=True)
    seg.to_csv(f"{a.out}/segments_approach.csv", index=False)
    seg.to_parquet(f"{a.out}/segments_approach.parquet", index=False)
    ap_ = seg[seg.is_ucm_approach]
    print(f"{len(seg):,} segments, {len(ap_)} UCM approach segments by corridor:")
    print(ap_.groupby("corridor").size().to_string())
    near = seg[(seg.km_to_ucm <= CATCHMENT_KM) & seg.corridor.isna()].street.value_counts()
    print("\nOther streets within 8 km (check none of these should be a corridor):")
    print(near.to_string())
