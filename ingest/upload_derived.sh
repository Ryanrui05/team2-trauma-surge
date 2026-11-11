#!/usr/bin/env bash
# Upload what the Python scripts wrote in out/ to the right GCS prefixes.
#   raw/...            -> lands as source data (Bronze reads these; headers on)
#   cloudsql_import/   -> header-less copies for gcloud sql import (Bronze must NOT read these)
#   silver/<table>/    -> Parquet reference tables for B and C (Snowflake stage reads silver/)
#   meta/              -> source row-count table
set -euo pipefail
BUCKET=${GCS_BUCKET:-team2-trauma-raw}
D=${INGEST_DATE:-$(date +%F)}
G=gs://$BUCKET
cp_if() { [ -e "$1" ] && gcloud storage cp "$1" "$2" || echo "skip (missing): $1"; }

# weather
cp_if out/weather/weather_hourly.csv           "$G/raw/weather/ingest_date=$D/weather_hourly.csv"
cp_if out/weather/weather_hourly_noheader.csv  "$G/cloudsql_import/oltp_weather_hourly.csv"
# community areas
cp_if out/community_areas/oltp_community_areas_noheader.csv "$G/cloudsql_import/oltp_community_areas.csv"
cp_if out/community_areas/area_catchment.parquet  "$G/silver/area_catchment/area_catchment.parquet"
cp_if out/community_areas/area_catchment.csv      "$G/reference/area_catchment.csv"
# CMS
if [ -d out/cms/raw ]; then gcloud storage cp -r "out/cms/raw/*" "$G/raw/cms/"; fi
cp_if out/cms/oltp_hospitals_noheader.csv      "$G/cloudsql_import/oltp_hospitals.csv"
cp_if out/cms/oltp_cms_ed_metrics_noheader.csv "$G/cloudsql_import/oltp_cms_ed_metrics.csv"
cp_if out/cms/cms_hospital_quarter.parquet "$G/silver/cms_hospital_quarter/cms_hospital_quarter.parquet"
cp_if out/cms/cms_hospital_quarter.csv     "$G/reference/cms_hospital_quarter.csv"
# approach corridors
cp_if out/segments/segments_approach.parquet "$G/silver/segments_approach/segments_approach.parquet"
cp_if out/segments/segments_approach.csv     "$G/reference/segments_approach.csv"
# source counts
cp_if out/source_counts.csv          "$G/meta/source_counts/ingest_date=$D/source_counts.csv"
cp_if out/source_counts_noheader.csv "$G/cloudsql_import/oltp_source_counts.csv"

gcloud storage ls -l -r "$G"
