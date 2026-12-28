#!/bin/bash
# enable_apis.sh
# Enables required GCP APIs for testing the GCP Quota Reporter.
#
# Usage: ./enable_apis.sh <PROJECT_ID>
#   Or set GOOGLE_CLOUD_PROJECT in your environment.

set -euo pipefail

PROJECT_ID="${1:-${GOOGLE_CLOUD_PROJECT:-}}"

if [[ -z "$PROJECT_ID" ]]; then
    echo "Usage: $0 <PROJECT_ID>" >&2
    echo "Or set GOOGLE_CLOUD_PROJECT in your environment." >&2
    exit 1
fi

echo "Enabling APIs for project: $PROJECT_ID"
echo "============================================"

APIS=(
    "analyticshub.googleapis.com"
    "artifactregistry.googleapis.com"
    "autoscaling.googleapis.com"
    "bigquery.googleapis.com"
    "bigqueryconnection.googleapis.com"
    "bigquerydatapolicy.googleapis.com"
    "bigquerydatatransfer.googleapis.com"
    "bigquerymigration.googleapis.com"
    "bigqueryreservation.googleapis.com"
    "bigquerystorage.googleapis.com"
    "cloudkms.googleapis.com"
    "cloudprofiler.googleapis.com"
    "cloudquotas.googleapis.com"
    "cloudresourcemanager.googleapis.com"
    "cloudtrace.googleapis.com"
    "compute.googleapis.com"
    "container.googleapis.com"
    "containerfilesystem.googleapis.com"
    "containerthreatdetection.googleapis.com"
    "dataform.googleapis.com"
    "dataplex.googleapis.com"
    "dns.googleapis.com"
    "gkebackup.googleapis.com"
    "iam.googleapis.com"
    "iamcredentials.googleapis.com"
    "logging.googleapis.com"
    "memcache.googleapis.com"
    "memorystore.googleapis.com"
    "monitoring.googleapis.com"
    "networkconnectivity.googleapis.com"
    "oslogin.googleapis.com"
    "privilegedaccessmanager.googleapis.com"
    "pubsub.googleapis.com"
    "recommender.googleapis.com"
    "secretmanager.googleapis.com"
    "servicenetworking.googleapis.com"
    "serviceusage.googleapis.com"
    "storage-api.googleapis.com"
)

TOTAL=${#APIS[@]}
COUNT=0

for API in "${APIS[@]}"; do
    COUNT=$((COUNT + 1))
    echo "[$COUNT/$TOTAL] Enabling $API..."
    gcloud services enable "$API" --project="$PROJECT_ID" --quiet
done

echo ""
echo "All $TOTAL APIs enabled successfully for project: $PROJECT_ID"
