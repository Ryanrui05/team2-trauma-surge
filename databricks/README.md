# databricks/ · Transform (Part B)

Cleans and joins the raw sources with Spark, then builds the community-area x hour fact table and the serving tables.

## Run order (Databricks, Serverless)
| Notebook | What it does |
|---|---|
| `00_config` | Shared settings. Not run on its own. `TS_FMT` is the ISO timestamp format Part A writes. |
| `00a_download_from_gcs` | Free Edition cannot read `gs://`, so this copies the bucket into a Volume using a short-lived token. Traffic is filtered to the hospital approach segments while copying (101,139,655 -> 8,887,149 rows) and the original row counts are logged. |
| `01_silver_clean` | Cleans crimes, crashes, crash people, weather, traffic. Crashes get a community area by point-in-polygon (the source has none). Logs row counts per step. |
| `02_gold_join` | Builds `fact_area_hour` (grain: 1 row per community area per hour, 2015-01-01 to the last hour both incident sources cover; 7,988,981 rows) plus `surge_calendar`, `weather_effect`, `approach_speed_by_hour_of_week`, `approach_speed_corridor_hour`. |
| `03_eda_queries_recon` | EDA, complex queries (windows, ranks, 3-source joins), and the reconciliation checks. |
| `04_export_and_push_gold` | CSV exports for email, and copy of all gold tables to `gs://team2-trauma-raw/gold/`. |

## Reconciliation (all pass)
* Raw rows read = Part A's verified counts for all six sources.
* Raw = silver + dropped rows for every source (only intentional drop: 92,252,506 non-approach traffic rows).
* Gold = silver: 970,056 violent incidents in valid areas + 388 excluded (no valid community area) = 970,444; 160,303 injury crashes; 77 areas x hours = 7,988,981 fact rows.

## Definitions and limits
* Violent incident = HOMICIDE, BATTERY, ASSAULT, ROBBERY, WEAPONS VIOLATION. Firearm flag is from the description text.
* Weather and road speed are joined by hour, not by community area (the approach corridors are citywide).
* 37% of approach speed readings are missing (60-90% overnight), so speed findings use only the 128 hours of the week with under 50% missing.
* Traffic covers 2024-03-05 to 2026-04-30 (688 days); weather has 75,936 hourly rows. The three-source analysis spans about two years.

No credentials belong in this folder. Tokens are pasted into a cell only while running and removed afterwards.
