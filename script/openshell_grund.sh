#!/bin/sh
# Start Grund in an OpenShell sandbox that is held to openshell/grund.yaml.
# Needs openshell 0.1.10 or newer, a running gateway, and the image built by
# "docker compose build". IMAGE is the name the gateway knows it by.
# Usage: sh script/openshell_grund.sh [IMAGE]
set -eu
cd "$(dirname "$0")/.."

policy=openshell/grund.yaml
image="${1:-grund:freeze}"
if ! command -v openshell >/dev/null 2>&1; then
  echo "openshell is not on PATH. See https://github.com/ai-openshell/openshell." >&2
  echo "Grund runs without a sandbox too: docker compose up --build" >&2
  exit 127
fi
openshell policy lint "$policy"
exec openshell sandbox create --name grund --from "$image" --policy "$policy" --forward 8741 \
  -- sh /app/script/freeze_run.sh
