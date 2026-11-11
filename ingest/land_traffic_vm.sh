#!/usr/bin/env bash
# Traffic 2024-2026 (4g9f-3jbs). Too big for Cloud Shell, so run ON THE VM inside tmux.
#   gcloud compute instances create ingest-vm --zone=us-central1-a \
#       --machine-type=e2-small --scopes=storage-rw
#   gcloud compute ssh ingest-vm --zone=us-central1-a
#   tmux new -s land        (detach: Ctrl-b d ; re-attach: tmux attach -t land)
#   bash land_traffic_vm.sh
# When it finishes:  gcloud compute instances delete ingest-vm --zone=us-central1-a
set -euo pipefail
BUCKET=${GCS_BUCKET:-team2-trauma-raw}
D=${INGEST_DATE:-$(date +%F)}
ID=${TRAFFIC_ID:-4g9f-3jbs}
NAME=${TRAFFIC_NAME:-traffic_2024_2026}
dest="gs://$BUCKET/raw/$NAME/ingest_date=$D/$NAME.csv"

echo "Portal row count before landing:"
curl -sf "https://data.cityofchicago.org/resource/$ID.json?\$select=count(*)"; echo

# tee a copy through a line counter so we get the file's row count without a second pass
curl -sfL --retry 3 "https://data.cityofchicago.org/api/views/$ID/rows.csv?accessType=DOWNLOAD" \
  | tee >(wc -l > "/tmp/${NAME}_lines.txt") \
  | gcloud storage cp - "$dest"
sleep 5
echo "Lines in file (incl. header): $(cat /tmp/${NAME}_lines.txt)"
gcloud storage ls -l "$dest"
