"""Hourly weather at Midway from the Open-Meteo archive API, in UTC (GMT).

Writes two files:
  out/weather/weather_hourly.csv           (with header -> lands in GCS raw/)
  out/weather/weather_hourly_noheader.csv  (no header, column order of oltp_weather_hourly
                                            -> gcloud sql import)
"""
import csv
import os
import sys

import requests

URL = "https://archive-api.open-meteo.com/v1/archive"
PARAMS = {
    "latitude": 41.786, "longitude": -87.752,  # Midway Airport
    "start_date": "2017-09-01", "end_date": "2026-04-30",
    "hourly": "temperature_2m,precipitation,snowfall,wind_speed_10m",
    "timezone": "GMT",
}
COLS = ["weather_ts_utc", "station_id", "temp_c", "precip_mm", "snow_cm", "wind_kmh"]


def fetch(params=PARAMS) -> list[list]:
    r = requests.get(URL, params=params, timeout=300)
    r.raise_for_status()
    h = r.json()["hourly"]
    rows = []
    for t, temp, pr, sn, wd in zip(h["time"], h["temperature_2m"], h["precipitation"],
                                   h["snowfall"], h["wind_speed_10m"], strict=True):
        rows.append([t.replace("T", " ") + ":00", "MIDWAY", temp, pr, sn, wd])
    return rows


def write(rows, out_dir="out/weather"):
    os.makedirs(out_dir, exist_ok=True)
    with open(f"{out_dir}/weather_hourly.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(COLS)
        w.writerows(rows)
    with open(f"{out_dir}/weather_hourly_noheader.csv", "w", newline="") as f:
        csv.writer(f).writerows(rows)  # None -> empty -> NULL in Postgres


if __name__ == "__main__":
    rows = fetch()
    write(rows)
    ts = [r[0] for r in rows]
    nulls = sum(1 for r in rows if r[2] is None)
    print(f"{len(rows)} hours, {ts[0]} -> {ts[-1]} UTC, {nulls} hours with no temperature")
    if len(set(ts)) != len(ts):
        sys.exit("duplicate hours found — check the API response")
