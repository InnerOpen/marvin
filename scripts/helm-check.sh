#!/usr/bin/env bash
# Lint the chart and render it with every values file, then check the database engine each one renders.
# Run by .github/workflows/helm.yml (lint job) and `task helm:lint`. Rendered output lands in ${HELM_OUT:-/tmp}/marvin-templates*.
#
# The chart's default is SQLite (a plain install needs no operator); every environment's values file pins Postgres and
# a CloudNativePG Cluster. A values file that loses its pin would deploy that environment onto an empty SQLite file, so
# each one is rendered and checked: engine in the ConfigMap, and the Cluster.
# `--api-versions route.openshift.io/v1` makes the OpenShift Route render: it is capability-gated, so it silently
# vanishes from a plain `helm template`, leaving it untested.
set -euo pipefail
cd "$(dirname "$0")/.."
out="${HELM_OUT:-/tmp}"
chart=marvin-chart/

helm lint "$chart" --strict

helm template marvin "$chart" --output-dir "$out/marvin-templates" >/dev/null
helm template marvin "$chart" --values marvin-chart/values-production.yaml --set image.tag=latest \
  --api-versions route.openshift.io/v1 --output-dir "$out/marvin-templates-prod" >/dev/null
helm template marvin "$chart" --namespace marvin-dev --values marvin-chart/values-dev.yaml \
  --api-versions route.openshift.io/v1 --output-dir "$out/marvin-templates-dev" >/dev/null
helm template marvin "$chart" --values marvin-chart/values-iwobble.yaml \
  --api-versions route.openshift.io/v1 --output-dir "$out/marvin-templates-iwobble" >/dev/null

render() { helm template marvin "$chart" --api-versions route.openshift.io/v1 "$@"; }

render > "$out/engine-default.yaml"
grep -q 'dbEngine: "sqlite"' "$out/engine-default.yaml"
if grep -q 'apiVersion: postgresql.cnpg.io' "$out/engine-default.yaml"; then
  echo "default values must not render a CloudNativePG Cluster"; exit 1
fi
echo "default: sqlite, no Cluster"

for env in iwobble dev production k8s; do
  render --values "marvin-chart/values-$env.yaml" --set image.tag=latest > "$out/engine-$env.yaml"
  grep -q 'dbEngine: "postgres"' "$out/engine-$env.yaml" \
    || { echo "values-$env.yaml does not render dbEngine: \"postgres\""; exit 1; }
  grep -q 'apiVersion: postgresql.cnpg.io' "$out/engine-$env.yaml" \
    || { echo "values-$env.yaml does not render a CloudNativePG Cluster"; exit 1; }
  echo "$env: postgres + CloudNativePG Cluster"
done

# Combined and split run the same API, so both must hand it the same settings: the public UI address (emailed links) and
# the backup runner were once set in split mode only. The frontend's own variables are the one difference.
api_env() { # <mode> <deployment name> <rendered file>: the API container's env names, frontend variables left out
  render --set "mode=$1" --set config.publicUiUrl=https://ui.example.com --set backup.scheduledTasks.enabled=true \
    --set 'backup.targets[0].name=r2' --set 'backup.targets[0].type=s3' --set 'backup.targets[0].schedule=0 3 * * *' > "$3"
  awk -v name="$2" '
    /^kind: / { kind = $2 }
    /^  name: / { wanted = (kind == "Deployment" && $2 == name) }
    wanted && /^        - name: [A-Z_]+$/ { print $3 }
  ' "$3" | grep -vxE 'FRONTEND_PORT|PUBLIC_MARVIN_API_URL' | sort
}
combined="$(api_env combined marvin "$out/env-combined.yaml")"
split="$(api_env split marvin-backend "$out/env-split.yaml")"
for name in BASE_URL FRONTEND_URL BACKUP_RUNNER BACKUP_CRONJOB_PREFIX BACKUP_TARGETS; do
  grep -qx "$name" <<< "$combined" || { echo "combined mode does not set $name"; exit 1; }
  grep -qx "$name" <<< "$split" || { echo "split mode does not set $name"; exit 1; }
done
diff <(echo "$combined") <(echo "$split") || { echo "combined and split give the API different settings (above)"; exit 1; }
echo "combined and split: the same API settings"
