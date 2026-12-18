#!/usr/bin/env bash
# Run the retention module once, right now.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -p software-factory run --rm \
  -e FACTORY_RETENTION_MODE=once factory-retention
