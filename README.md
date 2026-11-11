# When Does the South Side's Trauma Surge Hit?

**Trauma demand and ambulance access around UChicago Medicine**
ADSP 31011 Cloud-Native Data Engineering · Team 2 · Final Project (Autumn 2026)

[![ci](https://github.com/Ryanrui05/team2-trauma-surge/actions/workflows/ci.yml/badge.svg)](https://github.com/Ryanrui05/team2-trauma-surge/actions/workflows/ci.yml)

---

## The question

UChicago Medicine in Hyde Park runs a Level I trauma center for adults and children on Chicago's South Side. Trauma doesn't arrive evenly: shootings, serious crashes and extreme weather cluster in certain hours and neighborhoods, and ambulances reach the hospital on arterial streets whose speed changes through the day.

> **Which community areas and hours of the week produce the most trauma-producing incidents in UChicago Medicine's catchment, how does weather shift them, and how slow are the arterial approaches to the hospital in those same hours?**

**Who it's for:** UChicago Medicine emergency and trauma leadership (trauma bay and on-call staffing) and Chicago Fire Department EMS planners (ambulance routing into Hyde Park).

**What we deliver:** a weather-adjusted *surge calendar* (community area × hour of week), plus approach-corridor speeds at those hours.

**Scope:** public data only. There are no patient records and no PHI. Public incident records stand in for trauma demand.

---

## Architecture

```
 Chicago Data Portal ─┐
 Open-Meteo weather ──┼──►  GCS raw/          Cloud SQL (Postgres)
 CMS Provider Data ───┘     (exact copy)      (normalized reference tables)
                                 │
                                 ▼
                     Databricks (Spark, Delta)
                     Bronze → Silver  (clean, dedupe, join to area × hour)
                                 │  Parquet via gs://…/silver/
                                 ▼
                     Snowflake  Gold star schema
                     (facts + dims, SCD Type 2, reconciled)
                                 │
                     ┌───────────┴───────────┐
                     ▼                       ▼
               Streamlit dashboard     Claude via MCP server
                                       (read-only role)

 CI/CD: GitHub Actions (lint + tests on every push)
```

| Layer | Where | One row = | Rule |
|---|---|---|---|
| Raw landing | GCS `raw/` | one line of a source file | Keep exactly what arrived; never edit |
| OLTP reference | Cloud SQL (Postgres 16) | one hospital, CMS metric, area, or weather hour | Normalized, with primary keys |
| Bronze | Databricks Delta | one source line + `_ingest_ts`, `_source_file` | Append only |
| Silver | Databricks Delta | one clean incident, segment-hour, or weather hour | Typed, deduped, joined to areas |
| Gold | Snowflake | one fact row at a stated grain | Star schema, SCD2, reconciled |
| Serve | Streamlit + MCP | one chart point / one answer | Reads Gold only |

---

## Data sources

| Source | ID | Size | Role |
|---|---|---|---|
| Chicago Traffic Tracker, historical congestion by segment | `77hq-huss` (2011–18), `sxs8-h27x` (2018–23), `4g9f-3jbs` (2024–Apr 2026) | 300M+ rows | Hourly speed on hospital approaches |
| Chicago Crimes, 2001–present | `ijzp-q8t2` | ~8.7M | HOMICIDE + BATTERY as violent trauma demand |
| Chicago Traffic Crashes | `85ca-t3if` (+ people `u6pd-qa9d`) | ~1.1M | Injury crashes as trauma demand |
| Hourly weather (Midway) | Open-Meteo archive API | ~76K hours | Heat, cold and precipitation effects |
| CMS Hospitals (quarterly archives) | CMS Provider Data Catalog | ~4,700 hospitals / quarter | ED timeliness over time (SCD2) |
| Chicago community areas | `igwz-8jzy` | 77 polygons | Geography for every join |

**Analysis window:** Sep 1, 2017 – Apr 30, 2026. Crash data is citywide from about Sep 2017, and the traffic data ends Apr 30, 2026.

**Changes from the proposal**
- **Streaming dropped.** The live traffic feed `n4j6-wkkf` stopped on Apr 30, 2026.
- **Approach corridors** are the five tracked near the hospital: Lake Shore Dr, Garfield, 55th, Stony Island, and Dr Martin L King Jr. I-90/94 and Cottage Grove are not tracked.
- **Gold lives in Snowflake.** Bronze and Silver live in Databricks.

---

## Data model (Gold star schema)

| Table | One row = | Keys |
|---|---|---|
| `fact_trauma_surge_hourly` | community area × hour, **including zero-incident hours** | `date_hour_key`, `community_area_key`, `weather_hour_key`, `hospital_scd2_key` |
| `fact_corridor_speed_hourly` | road segment × hour | `date_hour_key`, `segment_key` |
| `dim_date_hour` | one hour (UTC key, local attributes) | `date_hour_key` (YYYYMMDDHH) |
| `dim_community_area` | one of 77 areas | `community_area_key`; NK `area_number` |
| `dim_arterial_segment` | one segment | `segment_key`; NK `segment_id` |
| `dim_weather_hour` | one hour at Midway | `weather_hour_key` |
| `dim_hospital_facility_scd2` | one *version* of a hospital | `hospital_scd2_key`; NK `facility_id` (UCM = `140088`) |

**Design choices**
- **Two facts, not one.** Road speed belongs to a segment, not a neighborhood, so putting it in the area fact would break the grain.
- **Zero rows are kept.** The area fact is a full 77 × every-hour grid. Without the quiet hours, every average would come out too high.
- **SCD2 is joined as of each hour.** Each fact row points to the hospital version whose effective dates contain that hour.
- **The surge index is a view** (`v_surge_calendar`), so its formula can change without a reload.
- **All hour keys are UTC.** Local hour and day of week live in `dim_date_hour`, which avoids the duplicated hour when daylight saving time ends.

---

## Repository layout

```
ingest/            Part 2 – land raw data in GCS + Cloud SQL          (A)
  land_city.sh       stream City files → GCS
  land_traffic_vm.sh stream traffic history → GCS (run on a VM)
  weather.py         Open-Meteo hourly weather (UTC)
  community_areas.py 77 areas + side, km_to_ucm, in_ucm_catchment
  cms_reshape.py     CMS quarters → one row per hospital per quarter
  segments.py        tracked segments + is_ucm_approach
  source_counts.py   row count + size of every raw file
  upload_derived.sh  out/ → GCS
  import_cloudsql.sh GCS → Cloud SQL
  sql/               Cloud SQL DDL + E2 count queries
databricks/        Part 3 – Bronze, Silver, EDA notebooks             (B)
warehouse/         Part 4 – Snowflake DDL, SCD2 MERGE, reconciliation (C)
app/               Part 6 – Streamlit app + MCP server                (D)
tests/             pytest unit tests (run in CI)
.github/workflows/ CI: ruff lint, shell syntax check, pytest
```

---

## Cloud resources

| Resource | Name |
|---|---|
| GCP project | `team2-trauma-surge-rl` (us-central1) |
| GCS bucket | `gs://team2-trauma-raw` |
| Cloud SQL | instance `team2-oltp`, database `trauma` (Postgres 16) |
| Databricks | Free Edition team workspace, Git folder → this repo |
| Snowflake | database `TRAUMA`, warehouse `TEAM2_WH`, schemas `STAGING`, `GOLD` |

### GCS layout

```
gs://team2-trauma-raw/
├── raw/<source>/ingest_date=YYYY-MM-DD/<source>.csv   exact copies (Bronze reads these)
├── raw/cms/release=YYYY-Qn/*.csv                      CMS snapshots + release_quarter
├── cloudsql_import/*.csv                              header-less copies for Cloud SQL only
├── silver/<table>/                                    Parquet hand-off to Snowflake
├── reference/*.csv                                    human-readable reference tables
└── meta/source_counts/                                source row-count table
```

Every landing gets its own `ingest_date=` folder, so a re-run never overwrites an earlier landing.

---

## Getting started

```bash
git clone https://github.com/Ryanrui05/team2-trauma-surge.git
cd team2-trauma-surge
cp .env.example .env          # fill in your own credentials; never commit .env
pip install -r ingest/requirements.txt
```

**Secrets:** keep credentials in your local `.env` only. CI secrets go in *GitHub → Settings → Secrets*. `.gitignore` already blocks `.env`, `*.json` key files, and data files.

### Run the ingest (Person A, in Cloud Shell)

```bash
gcloud config set project team2-trauma-surge-rl
export INGEST_DATE=$(date +%F)

bash ingest/land_city.sh                         # areas, crimes, crashes, crash_people → GCS
python3 ingest/weather.py                        # weather → out/weather/
python3 ingest/community_areas.py community_areas.csv
python3 ingest/cms_reshape.py 2025-Q1=<zip> 2025-Q2=<zip> 2025-Q3=<zip> 2025-Q4=<zip>
python3 ingest/segments.py                       # is_ucm_approach list
bash ingest/upload_derived.sh                    # out/ → GCS

gcloud sql connect team2-oltp --user=team2 --database=trauma   # then: \i ingest/sql/cloudsql_ddl.sql
python3 ingest/source_counts.py --skip traffic_
bash ingest/import_cloudsql.sh                   # GCS → Cloud SQL
```

Traffic history is too large for Cloud Shell. Run `ingest/land_traffic_vm.sh` inside `tmux` on a small VM, and delete the VM when it finishes.

### Run the tests

```bash
pip install ruff pytest
ruff check . && pytest -q
```

### Cost hygiene

```bash
gcloud sql instances patch team2-oltp --activation-policy=NEVER    # stop Cloud SQL
gcloud sql instances patch team2-oltp --activation-policy=ALWAYS   # start it again
gcloud compute instances delete ingest-vm --zone=us-central1-a     # delete the ingest VM
```

A $50 budget alert is set on the project.

---

## Team

| Role | Member | Owns | Evidence | Slides |
|---|---|---|---|---|
| A · Cloud + Ingest | Ryan Li | GCP, GCS, Cloud SQL, GitHub, CI; all raw landing; CMS reshape; catchment + approach corridors | E1, E2 | 4 |
| B · Databricks | Ritika Chakrabarti | Bronze, Silver, area × hour grid, quarantine, `recon_counts` | E3 | 6 |
| C · Snowflake | Zarrar Malik | Gold star schema, SCD2, surge view, reconciliation, ERD | E4, E5 | 2, 3, 5 |
| D · Results + Presentation | Jimmy Zhu | Streamlit, MCP server, EDA, result charts, deck; presents Monday | E6–E8 | 1, 6, 7, 8 |

## Milestones

| Date | Milestone |
|---|---|
| Sun Nov 15, 11:59 PM CT | Check-in slides uploaded (10 pts) |
| Mon Nov 16 | Check-in presentation |
| Nov 16 – Dec 6 | Full traffic history, weather effect, more CMS quarters, full dashboard, CI/CD deploy |
| **Fri Dec 11, 11:59 PM CT** | **Final submission (200 pts)** |

## Data licenses

All sources are public. City of Chicago data is published under the City's open data terms of use, CMS Provider Data is a U.S. government public dataset, and Open-Meteo data is licensed under CC BY 4.0.
