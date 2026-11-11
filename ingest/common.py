"""Shared helpers for the ingest scripts (pure Python, no third-party imports)."""
import math
import re

# UChicago Medicine, 5841 S Maryland Ave (Bernard Mitchell Hospital)
UCM_LAT, UCM_LON = 41.789, -87.604
UCM_FACILITY_ID = "140088"
CATCHMENT_KM = 8.0

# The 9 standard "sides" of Chicago -> community area numbers (77 total)
SIDES = {
    "Far North": [1, 2, 3, 4, 9, 10, 11, 12, 13, 14, 76, 77],
    "Northwest": [15, 16, 17, 18, 19, 20],
    "North": [5, 6, 7, 21, 22],
    "West": [23, 24, 25, 26, 27, 28, 29, 30, 31],
    "Central": [8, 32, 33],
    "South": [34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 60, 69],
    "Southwest": [56, 57, 58, 59, 61, 62, 63, 64, 65, 66, 67, 68],
    "Far Southwest": [70, 71, 72, 73, 74, 75],
    "Far Southeast": [44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55],
}
AREA_TO_SIDE = {n: side for side, nums in SIDES.items() for n in nums}
SOUTH_SIDES = {"South", "Southwest", "Far Southwest", "Far Southeast"}

# Approach corridors tracked by the City near the hospital (playbook Part 1)
CORRIDOR_PATTERNS = {
    "Lake Shore Dr": r"LAKE\s*SHORE",
    "Garfield": r"GARFIELD",
    "55th": r"\b55TH\b",
    "Stony Island": r"STONY\s*ISLAND",
    "Dr Martin L King Jr": r"(MARTIN|M\.?\s*L\.?\s*K|KING\s+JR|\bKING\s+DR)",
}


def snake(name: str) -> str:
    """'Primary Type' -> 'primary_type', 'City/Town' -> 'city_town'."""
    return re.sub(r"[^a-z0-9]+", "_", str(name).strip().lower()).strip("_")


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def km_to_ucm(lat, lon) -> float:
    return haversine_km(lat, lon, UCM_LAT, UCM_LON)


def in_catchment(area_number: int, km: float) -> bool:
    """South Side area whose centroid is within 8 km of UChicago Medicine."""
    return AREA_TO_SIDE.get(int(area_number)) in SOUTH_SIDES and km <= CATCHMENT_KM


def corridor_of(street) -> str | None:
    """Return the corridor name a street belongs to, or None."""
    if street is None:
        return None
    s = str(street).upper()
    for name, pat in CORRIDOR_PATTERNS.items():
        if re.search(pat, s):
            return name
    return None


def quarter_start(release_quarter: str) -> str:
    """'2025-Q3' -> '2025-07-01'."""
    m = re.fullmatch(r"(\d{4})-Q([1-4])", release_quarter.strip())
    if not m:
        raise ValueError(f"release_quarter must look like 2025-Q3, got {release_quarter!r}")
    year, q = int(m.group(1)), int(m.group(2))
    return f"{year}-{3 * (q - 1) + 1:02d}-01"


def to_number(x):
    """CMS scores: '123', '1,234', 'Not Available', '' -> float or None."""
    if x is None:
        return None
    s = str(x).strip().replace(",", "")
    try:
        v = float(s)
    except ValueError:
        return None
    return None if math.isnan(v) else v
