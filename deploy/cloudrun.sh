#!/usr/bin/env sh
# Google Cloud Run: autoscaling containers, HTTPS and a URL out of the box. Needs gcloud and a project with billing enabled.
# Usage: PROJECT=my-project REGION=us-east1 sh deploy/cloudrun.sh
set -eu
: "${PROJECT:?set PROJECT}"; : "${REGION:=us-east1}"
SHA=$(git rev-parse --short HEAD)
gcloud builds submit --project "$PROJECT" --tag "gcr.io/$PROJECT/cargoclaim:$SHA" .
# UI: Streamlit keeps a websocket per session, so allow many concurrent sessions per instance and pin session affinity.
gcloud run deploy cargoclaim-ui --project "$PROJECT" --region "$REGION" --image "gcr.io/$PROJECT/cargoclaim:$SHA" \
  --allow-unauthenticated --port 8501 --session-affinity --concurrency 40 --min-instances 0 --max-instances 5 \
  --set-env-vars "CARGOCLAIM_ENV=prod,BUILD_SHA=$SHA"
# API: stateless, so scale out freely. Keys come from Secret Manager, never from the image.
gcloud run deploy cargoclaim-api --project "$PROJECT" --region "$REGION" --image "gcr.io/$PROJECT/cargoclaim:$SHA" \
  --allow-unauthenticated --command gunicorn --args=-c,deploy/gunicorn.conf.py,api:app --port 8000 --concurrency 16 --min-instances 0 --max-instances 20 \
  --set-env-vars "CARGOCLAIM_ENV=prod,BUILD_SHA=$SHA" --set-secrets "CARGOCLAIM_API_KEYS=cargoclaim-api-keys:latest"
