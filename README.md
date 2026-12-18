# Software Factory

An autonomous delivery platform: give it a task and a repository, and a Loop
(a versioned pipeline of agent, gate and catalog nodes) writes the change,
tests it, opens a pull request and reviews it. Design happens outside the
factory, as GitHub or Jira issues; the factory picks up the defined issues and
builds, reviews, merges and deploys them. Deterministic gates decide what
happens next, and a human can sign off where a Loop asks for one. Agents run on
the pi agent runtime with pluggable LLM providers from a registry in the context
service; Claude Code agents are also supported (see
[Sandbox modes](docs/getting-started.md#sandbox-modes)).

## Architecture

- **Orchestrator and Scheduler** (C# .NET 9): task lifecycle, projects and
  triggers, cycle-lease dispatch, webhooks, the GitHub API and SignalR streams.
- **`factory-worker`** (Python): claims cycle leases over outbound HTTPS and
  executes pinned Loop closures and catalog nodes in per-run sandboxes.
- **Context service** (Python, FastAPI): context compilation, memory
  (Postgres, Qdrant, FalkorDB), provider and agent registries, and the
  Loop, Pin and catalog APIs.
- **Web UI** (React 19, TypeScript, Vite 6): Sessions, Studio, Project & Intake, Org Registry and Settings on `http://localhost:3000`.
  It reverse-proxies `/api`, `/hubs` and `/context-api` and holds no API keys: the services decide who the caller is (machine key, or the operator on loopback from a Studio origin). Ports bind `127.0.0.1` by default.

The starter kit in [starter-kit/](starter-kit/README.md) ships the agents and
Loops the platform syncs at boot.

New to the vocabulary? See the [glossary](docs/glossary.md).

## Security

Run this locally, for one operator, on private repositories. Do not expose port 3000, and know
that three services hold the Docker socket. Read [SECURITY.md](SECURITY.md) before you start.

## Quickstart

On Windows, run all of this inside WSL2 with the repository on the Linux filesystem; see
[Windows (WSL2)](docs/getting-started.md#windows-wsl2).

```bash
git clone https://github.com/your-org/software-factory.git
cd software-factory
python -m venv .venv && source .venv/bin/activate && pip install -e ./sdk
factory init --owner <your-github-user-or-org>   # writes .env and factory/.env: paths, secrets, GitHub token from `gh`
factory dev                                      # doctor, docker compose up -d, wait for health
factory setup-provider http://<lan-ip>:8089      # point the model provider at your server (not localhost)
factory setup-model <model>                      # bind a model it serves to the starter-kit agents
# open http://localhost:3000/studio
```

`factory init` never prints a secret and refuses to overwrite an existing `.env`
without `--force`. Without `gh` logged in, it leaves `GITHUB_TOKEN` blank and
tells you what to do. Prefer to edit by hand? Copy `.env.example` to `.env` and
follow [docs/getting-started.md](docs/getting-started.md#2-configure-env).

`factory dev` also starts the frontend (a compose service). Then submit a run
from the UI; the full path from clone to first pull request is in
[docs/getting-started.md](docs/getting-started.md).

A visual walkthrough of Studio, with screenshots, is the
[user guide](docs/user-guide/user-guide.html). The public repository also publishes it as
its GitHub Pages site (linked under the repository's About section).

## Ports

| Service | Address |
|---|---|
| Web UI | `http://localhost:3000` |
| Orchestrator API | `http://localhost:5085` (needs the `X-Api-Key` header) |
| Postgres, Redis, context service, Qdrant, FalkorDB | bound to `127.0.0.1` only |

Every context-service route except health requires `X-Api-Key`. Use the
`/context-api` proxy on port 3000 from the browser instead of calling it directly.

## Webhooks

The orchestrator refuses a webhook (HTTP 503) when its secret is unset, so
set these in `.env` (see `.env.example`) before pointing GitHub, Jira or an
alerting system at it:

| Endpoint | Secret | How the caller proves it |
|---|---|---|
| `POST /webhooks/github` | `GITHUB_WEBHOOK_SECRET` | `X-Hub-Signature-256` HMAC |
| `POST /webhooks/jira` | `JIRA_WEBHOOK_SECRET` | `X-Hub-Signature-256` HMAC |
| `POST /api/webhooks/alerts` | `FACTORY_WEBHOOK_SECRET` | `X-Factory-Webhook-Token` header |

## Retention

The `factory-retention` service prunes old data nightly at 02:00 UTC. It
covers Postgres, Redis streams, Langfuse traces (only when the `observability`
profile is up), unused Docker images and stale `factory-*` temporary
directories. It starts with `docker compose up`.

- **On demand:** `./scripts/prune.sh` runs one sweep now.
- **Retention windows:** `FACTORY_RETENTION_DAYS` (global, default 30), with optional
  per-store overrides `FACTORY_RETENTION_POSTGRES_DAYS`,
  `FACTORY_RETENTION_REDIS_DAYS` and `FACTORY_RETENTION_LANGFUSE_DAYS`.
  `FACTORY_RETENTION_DOCKER_DAYS` defaults to 7 and
  `FACTORY_RETENTION_TMPDIR_HOURS` to 24. Set them on the `factory-retention`
  service in `docker-compose.yml`.
