#!/usr/bin/env bash
# Stream City of Chicago files straight into GCS, then verify row counts vs the portal.
# Usage: bash ingest/land_city.sh                 (all four)
#        bash ingest/land_city.sh crashes crimes  (only these)
set -uo pipefail
BUCKET=${GCS_BUCKET:-team2-trauma-raw}
D=${INGEST_DATE:-$(date +%F)}
B=gs://$BUCKET/raw
declare -A IDS=( [community_areas]=igwz-8jzy [crimes]=ijzp-q8t2 [crashes]=85ca-t3if [crash_people]=u6pd-qa9d )
NAMES=${*:-community_areas crashes crash_people crimes}
cd "$(dirname "$0")/.."

for name in $NAMES; do
  id=${IDS[$name]}
  dest="$B/$name/ingest_date=$D/$name.csv"
  for attempt in 1 2 3; do
    echo ">> $name ($id) attempt $attempt -> $dest"
    if curl -sSfL --retry 3 --retry-all-errors \
         "https://data.cityofchicago.org/api/views/$id/rows.csv?accessType=DOWNLOAD" \
         | gcloud storage cp - "$dest"; then
      break
    fi
    echo "!! $name download failed (attempt $attempt), retrying in 30s"; sleep 30
  done
  portal=$(curl -sS "https://data.cityofchicago.org/resource/$id.json?\$select=count(*)" \
           | python3 -c 'import json,sys; print(list(json.load(sys.stdin)[0].values())[0])')
  file=$(gcloud storage cat "$dest" | python3 ingest/count_rows.py)
  status=$([ "$portal" -le $((file + 50)) ] && [ "$file" -le $((portal + 50)) ] && echo OK || echo MISMATCH)
  echo "$name,$id,portal=$portal,file=$file,$status,$(date -u +%FT%TZ)" | tee -a "portal_counts_$D.csv"
done

gcloud storage ls -l -r "$B"   # <- screenshot for E1
