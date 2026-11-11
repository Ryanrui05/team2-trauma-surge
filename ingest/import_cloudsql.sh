#!/usr/bin/env bash
# Import the header-less CSVs from gs://<bucket>/cloudsql_import/ into Cloud SQL.
# Order matters: hospitals before ED metrics (foreign key).
set -euo pipefail
BUCKET=${GCS_BUCKET:-team2-trauma-raw}
INST=${CLOUDSQL_INSTANCE:-team2-oltp}
DB=${CLOUDSQL_DB:-trauma}

# one-time: let the Cloud SQL service account read the bucket
SA=$(gcloud sql instances describe "$INST" --format='value(serviceAccountEmailAddress)')
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
  --member="serviceAccount:$SA" --role=roles/storage.objectViewer >/dev/null

for t in oltp_community_areas oltp_hospitals oltp_cms_ed_metrics oltp_weather_hourly oltp_source_counts; do
  if gcloud storage ls "gs://$BUCKET/cloudsql_import/$t.csv" >/dev/null 2>&1; then
    echo ">> importing $t"
    gcloud sql import csv "$INST" "gs://$BUCKET/cloudsql_import/$t.csv" \
      --database="$DB" --table="$t" --quiet
  else
    echo "skip $t (no file yet)"
  fi
done
