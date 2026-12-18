# Top-Level Scripts

Operator-facing scripts that act on the deployed stack as a whole. These
are invoked from the host shell against a running compose / cluster.

| Script | Purpose |
|--------|---------|
| `prune.sh` | One-shot retention sweep across all backing stores |
| `teardown.sh` | Stop and remove the local compose stack |
| `studio-up.sh` | Bring up the local Calm Studio compose stack |

Factory-internal Python utilities — anything that runs *inside* the
factory image or that imports `factory.*` modules — lives under
`factory/scripts/` instead. The split is intentional: top-level scripts
treat the factory as a black box; `factory/scripts/` reaches into the
package internals.
