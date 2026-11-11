"""Community areas -> Cloud SQL rows + catchment flag and distance to UChicago Medicine.

Input : the community_areas.csv landed in GCS (columns the_geom, AREA_NUMBE, COMMUNITY, ...)
        gcloud storage cp \
          "gs://team2-trauma-raw/raw/community_areas/ingest_date=*/community_areas.csv" .
Output: out/community_areas/oltp_community_areas_noheader.csv
            (community_area_id, community_name, side_of_city, geojson_boundary)
        out/community_areas/area_catchment.csv  (+ .parquet)
            (area_number, name, side, centroid_lat, centroid_lon, km_to_ucm, in_ucm_catchment)
"""
import argparse
import csv
import json
import os
import sys

import pandas as pd
from shapely import wkt
from shapely.geometry import mapping

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ingest.common import AREA_TO_SIDE, in_catchment, km_to_ucm, snake  # noqa: E402


def build(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = df.rename(columns=snake)
    num_col = next(c for c in ("area_numbe", "area_number", "area_num_1") if c in df.columns)
    name_col = next(c for c in ("community", "community_name", "name") if c in df.columns)
    geom_col = next(c for c in ("the_geom", "geometry", "multipolygon") if c in df.columns)

    oltp, cat = [], []
    for _, r in df.iterrows():
        n = int(float(r[num_col]))
        name = str(r[name_col]).strip().title()
        g = wkt.loads(r[geom_col])
        c = g.centroid  # x = lon, y = lat
        km = round(km_to_ucm(c.y, c.x), 2)
        side = AREA_TO_SIDE[n]
        oltp.append([n, name, side, json.dumps(mapping(g))])
        cat.append([n, name, side, round(c.y, 6), round(c.x, 6), km, in_catchment(n, km)])

    oltp = pd.DataFrame(oltp, columns=["community_area_id", "community_name", "side_of_city",
                                       "geojson_boundary"]).sort_values("community_area_id")
    cat = pd.DataFrame(cat, columns=["area_number", "name", "side", "centroid_lat",
                                     "centroid_lon", "km_to_ucm", "in_ucm_catchment"]
                       ).sort_values("area_number")
    if len(oltp) != 77 or oltp.community_area_id.nunique() != 77:
        raise SystemExit(f"expected 77 unique areas, got {len(oltp)}")
    return oltp, cat


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", help="community_areas.csv from GCS")
    ap.add_argument("--out", default="out/community_areas")
    a = ap.parse_args()
    csv.field_size_limit(sys.maxsize)
    oltp, cat = build(pd.read_csv(a.csv, dtype=str))
    os.makedirs(a.out, exist_ok=True)
    oltp.to_csv(f"{a.out}/oltp_community_areas_noheader.csv", index=False, header=False)
    cat.to_csv(f"{a.out}/area_catchment.csv", index=False)
    cat.to_parquet(f"{a.out}/area_catchment.parquet", index=False)
    inc = cat[cat.in_ucm_catchment]
    print(f"77 areas written. {len(inc)} in the UCM catchment:")
    print(inc[["area_number", "name", "side", "km_to_ucm"]].to_string(index=False))
