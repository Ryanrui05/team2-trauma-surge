# team2-trauma-surge

When does the South Side's trauma surge hit? (ADSP 31011, Team 2)

| Folder | What | Owner |
|---|---|---|
| `ingest/` | Land raw data in GCS + Cloud SQL (Part 2) | A |
| `databricks/` | Bronze / Silver / EDA notebooks (Part 3) | B |
| `warehouse/` | Snowflake DDL, SCD2 MERGE, reconciliation (Part 4) | C |
| `app/` | Streamlit + MCP server (Part 6) | D |

## Ingest (Person A) — run order, in Cloud Shell
```bash
pip install --user -r ingest/requirements.txt
bash ingest/land_city.sh                  # areas, crimes, crashes, crash_people -> GCS
python3 ingest/weather.py                 # weather -> out/weather/
python3 ingest/community_areas.py ...     # catchment flag + distance to UCM
python3 ingest/cms_reshape.py ...         # per CMS quarter
python3 ingest/segments.py                # is_ucm_approach list
bash ingest/upload_derived.sh             # out/ -> GCS raw/ and reference/
psql ... -f ingest/sql/cloudsql_ddl.sql   # Cloud SQL tables
bash ingest/import_cloudsql.sh            # GCS -> Cloud SQL
python3 ingest/source_counts.py           # source row-count table
```
Traffic 2024–2026 is landed from a VM: `ingest/land_traffic_vm.sh`.
