import io
import zipfile

import pandas as pd
import pytest

from ingest import cms_reshape, common, community_areas, segments
from ingest.count_rows import count_records


def test_sides_cover_77_areas_once():
    nums = [n for v in common.SIDES.values() for n in v]
    assert sorted(nums) == list(range(1, 78))


def test_snake():
    assert common.snake("Primary Type") == "primary_type"
    assert common.snake("City/Town") == "city_town"


def test_distance_and_catchment():
    assert common.km_to_ucm(common.UCM_LAT, common.UCM_LON) == pytest.approx(0)
    # The Loop (~41.88, -87.63) is ~10 km north
    assert 9 < common.km_to_ucm(41.88, -87.63) < 11
    assert common.in_catchment(41, 1.0)          # Hyde Park
    assert not common.in_catchment(33, 6.0)      # Near South Side is "Central"
    assert not common.in_catchment(43, 9.0)      # too far


def test_corridor_matching():
    assert common.corridor_of("Stony Island") == "Stony Island"
    assert common.corridor_of("55th") == "55th"
    assert common.corridor_of("Dr Martin Luther King Jr") == "Dr Martin L King Jr"
    assert common.corridor_of("Lake Shore Dr") == "Lake Shore Dr"
    assert common.corridor_of("155th") is None
    assert common.corridor_of("Cottage Grove") is None


def test_quarter_and_number():
    assert common.quarter_start("2025-Q3") == "2025-07-01"
    with pytest.raises(ValueError):
        common.quarter_start("2025Q3")
    assert common.to_number("1,234") == 1234
    assert common.to_number("Not Available") is None


def test_count_records_handles_quoted_newlines():
    s = 'a,b\n1,"x\ny"\n2,z\n'
    assert count_records(io.StringIO(s)) == 2


def _square(x, y, d=0.01):
    return f"MULTIPOLYGON ((({x} {y}, {x+d} {y}, {x+d} {y+d}, {x} {y+d}, {x} {y})))"


def test_community_areas_build():
    rows = [{"the_geom": _square(-87.61 + (i - 41) * 0.02, 41.78), "AREA_NUMBE": str(i),
             "COMMUNITY": f"AREA {i}"} for i in range(1, 78)]
    oltp, cat = community_areas.build(pd.DataFrame(rows))
    assert len(oltp) == 77 and list(oltp.columns)[0] == "community_area_id"
    assert cat.loc[cat.area_number == 41, "in_ucm_catchment"].item()
    assert not cat.loc[cat.area_number == 1, "in_ucm_catchment"].item()  # Far North


def test_segments_build():
    df = pd.DataFrame({
        "SEGMENT_ID": ["1", "2", "3"], "STREET": ["Stony Island", "Stony Island", "Western"],
        "DIRECTION": ["NB"] * 3, "FROM_STREET": ["a"] * 3, "TO_STREET": ["b"] * 3,
        "START_LATITUDE": ["41.78", "41.98", "41.78"], "START_LONGITUDE": ["-87.59"] * 3,
        "END_LATITUDE": ["41.79", "41.99", "41.79"], "END_LONGITUDE": ["-87.59"] * 3})
    s = segments.build(df).set_index("segment_id")
    assert s.loc[1, "is_ucm_approach"]
    assert not s.loc[2, "is_ucm_approach"]   # right street, too far north
    assert not s.loc[3, "is_ucm_approach"]   # not a corridor


def _cms_zip(path, rating, op18b):
    gen = pd.DataFrame({"Facility ID": ["140088", "10001"],
                        "Facility Name": ["UNIVERSITY OF CHICAGO MEDICAL CENTER", "X"],
                        "Address": ["5841 S MARYLAND AVE", "a"], "City/Town": ["CHICAGO", "b"],
                        "State": ["IL", "AL"], "ZIP Code": ["60637", "1"],
                        "Emergency Services": ["Yes", "No"],
                        "Hospital overall rating": [rating, "Not Available"]})
    tim = pd.DataFrame({"Facility ID": ["140088", "140088", "10001"],
                        "Condition": ["Emergency Department", "Sepsis Care",
                                      "Emergency Department"],
                        "Measure ID": ["OP_18b", "SEP_1", "OP_18b"],
                        "Score": [op18b, "60", "Not Available"], "Sample": ["100", "5", ""],
                        "Start Date": ["01/01/2024"] * 3, "End Date": ["12/31/2024"] * 3})
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Hospital_General_Information.csv", gen.to_csv(index=False))
        z.writestr("Timely_and_Effective_Care-Hospital.csv", tim.to_csv(index=False))


def test_cms_reshape_end_to_end(tmp_path):
    for q, r, s in [("2025-Q1", "3", "250"), ("2025-Q2", "3", "250"),
                    ("2025-Q3", "4", "231"), ("2025-Q4", "4", "240")]:
        _cms_zip(tmp_path / f"{q}.zip", r, s)
    out = tmp_path / "out"
    cms_reshape.main([f"{q}={tmp_path / (q + '.zip')}" for q in
                      ["2025-Q1", "2025-Q2", "2025-Q3", "2025-Q4"]] + ["--out", str(out)])
    hq = pd.read_csv(out / "cms_hospital_quarter.csv", dtype={"facility_id": str})
    assert len(hq) == 8                           # 2 hospitals x 4 quarters
    ucm = hq[hq.facility_id == "140088"].sort_values("release_quarter")
    assert ucm.star_rating.tolist() == [3, 3, 4, 4]
    assert ucm.ed_median_mins.tolist() == [250, 250, 231, 240]
    assert ucm.release_start.iloc[2] == "2025-07-01"
    hosp = pd.read_csv(out / "oltp_hospitals_noheader.csv", header=None, dtype=str)
    assert set(hosp[0]) == {"140088", "010001"}   # zero-padded CCN
    met = pd.read_csv(out / "oltp_cms_ed_metrics_noheader.csv", header=None, dtype=str)
    assert len(met) == 8 and "SEP_1" not in set(met[1])   # ED measures only
    assert (out / "raw" / "release=2025-Q3" / "hospital_general_information.csv").exists()
