#!/bin/sh
# Grafana start-up for the `logging` profile: refuses to start without an admin
# password, then assembles the provisioning directory. The Pushover contact point
# is only provisioned when both keys are set; without them alerts show in the UI only.
set -eu

if [ -z "${GF_SECURITY_ADMIN_PASSWORD:-}" ]; then
  echo "grafana: GF_SECURITY_ADMIN_PASSWORD is not set; add it to .env (see docs/environments.md, Logs)." >&2
  exit 1
fi

src=/etc/cadence-grafana/provisioning
dst=/tmp/provisioning
rm -rf "$dst"
mkdir -p "$dst/datasources" "$dst/dashboards" "$dst/alerting" "$dst/plugins"
cp "$src/datasources/"*.yaml "$dst/datasources/"
cp "$src/dashboards/"*.yaml "$dst/dashboards/"
cp "$src/alerting/rules.yaml" "$dst/alerting/"

if [ -n "${PUSHOVER_USER_KEY:-}" ] && [ -n "${PUSHOVER_API_TOKEN:-}" ]; then
  cp "$src/alerting/pushover.yaml" "$dst/alerting/"
  echo "grafana: Pushover contact point enabled"
else
  echo "grafana: no Pushover keys; alerts show in the Grafana UI only"
fi

export GF_PATHS_PROVISIONING="$dst"
exec /run.sh "$@"
