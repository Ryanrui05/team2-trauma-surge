#!/usr/bin/env bash
# Stream the four small/medium City of Chicago files straight into GCS (run in Cloud Shell).
# Usage: bash ingest/land_city.sh            (all four)
#        bash ingest/land_city.sh crimes     (just one)
set -euo pipefail
BUCKET=${GCS_BUCKET:-team2-trauma-raw}
D=${INGEST_DATE:-$(date +%F)}
B=gs://$BUCKET/raw
declare -A IDS=( [community_areas]=igwz-8jzy [crimes]=ijzp-q8t2 [crashes]=85ca-t3if [crash_people]=u6pd-qa9d )
NAMES=${*:-community_areas crashes crash_people crimes}

for name in $NAMES; do
  id=${IDS[$name]}
  dest="$B/$name/ingest_date=$D/$name.csv"
  echo ">> $name ($id) -> $dest"
  # -f: fail on HTTP errors instead of uploading an error page
  curl -sfL --retry 3 \
    "https://data.cityofchicago.org/api/views/$id/rows.csv?accessType=DOWNLOAD" \
    | gcloud storage cp - "$dest"
  # Portal row count at landing time (for the source row-count table)
  n=$(curl -sf "https://data.cityofchicago.org/resource/$id.json?\$select=count(*)" \
      | python3 -c 'import json,sys; r=json.load(sys.stdin)[0]; print(list(r.values())[0])')
  echo "$name,$id,$n,$(date -u +%FT%TZ)" | tee -a "portal_counts_$D.csv"
done

gcloud storage ls -l -r "$B"   # <- screenshot for E1
