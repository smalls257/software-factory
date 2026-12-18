# Getting Started — Software Factory

From clone to a first pull request.

## Prerequisites

- Docker (Desktop or Engine) running. On Windows, use WSL2 (see [Windows (WSL2)](#windows-wsl2)).
- Python 3.11+ on PATH.
- Node 20+ only if you run the frontend tests or the Vite dev server; the
  compose stack serves the UI itself.
- GitHub access, by one of two paths (see [GitHub access](#github-access)):
  your own personal access token, or GitHub Apps.
- An OpenAI-compatible model server (for example llama.cpp) for the default
  `local-llama` provider. `factory doctor` probes the default provider's
  reachability once the stack is up.
- Optional: a Claude Code subscription token (`claude setup-token`) in
  `CLAUDE_CODE_OAUTH_TOKEN`, only for Claude Code agents (see
  [Sandbox modes](#sandbox-modes)).

## Windows (WSL2)

Windows is supported through WSL2 only. There is no native PowerShell port, and `factory init`,
`factory doctor` and `factory dev` stop on native Windows with a pointer back to this section.
The compose bring-up under WSL2 is supported but not CI-verified: CI only proves that a Windows
checkout keeps LF line endings and that `factory init` refuses native Windows.

1. Install WSL2 with a Linux distribution (Ubuntu works), and Docker Desktop with its WSL2 backend
   enabled for that distribution (Settings, Resources, WSL integration).
2. Clone inside the Linux filesystem, for example `~/software-factory`, and never under `/mnt/c`.
   Bind mounts from `/mnt/c` are slow, lose file watching and permissions, and Postgres can fail to
   start on them. `factory init`, `doctor` and `dev` refuse to run from a directory under `/mnt/<drive>`.
3. Run every command from the WSL shell, including `python -m venv`, `factory init` and `docker compose`.
4. If you must clone with Windows Git, set `git config --global core.autocrlf input` first (or
   `false`). `.gitattributes` forces LF for shell scripts, Dockerfiles and migrations, but a
   CRLF checkout of anything else you add yourself still breaks `bash`.
5. `~/.software-factory` (including the worker secrets file) lives in the WSL home directory, not in
   `C:\Users\...`. The file's `0600` mode is enforced there because it is a Linux filesystem.
6. `factory dev` writes Linux host paths into `.env`, which is what compose and the sibling sandbox
   containers need, so do not copy a `.env` made on Windows into WSL.

## GitHub access

Choose one path. Both are set in `.env`, and `factory doctor` checks the one you chose.

The worker holds its own GitHub identity. It mints or reads its own tokens from its own environment
(`factory/.env`), and the orchestrator never hands it a token. For each run it narrows the sandbox
token to that run's repository, so an agent cannot reach other repositories. The orchestrator keeps
its own PAT or App key, in its own environment, for its own GitHub calls.

### Personal access token (simplest; reviews post as comments, humans approve)

Create a token at <https://github.com/settings/tokens>, then set `GITHUB_TOKEN` and `GITHUB_AUTH_MODE=pat`. A classic token needs
the `repo` and `workflow` scopes. A fine-grained token needs read and write on Contents, Pull
requests, Issues and Workflows, and read on Metadata, for each repository the factory works in.
Leave the `GITHUB_APP_*` and `REVIEWER_GITHUB_APP_*` settings unset (they are commented out in
`.env.example`); Docker Compose starts without them.

The factory pushes and opens pull requests as you, and GitHub does not let a pull request's author
approve it. So the reviewer posts its verdict as a plain comment, and your repository's own rules
decide the rest:

- If the repository requires approving reviews, the run ends with the pull request left open and the
  outcome `awaiting required human review`. A teammate (or you, if the rules allow) approves it on GitHub.
- If it requires none, a low-risk pull request is merged by the factory as before.

A fine-grained token is the right choice on a single host, and the worker warns loudly when it
finds a classic `ghp_` token because its reach is every repository you can access. Set the token in
both `.env` (for the orchestrator) and `factory/.env` (for the worker).

### GitHub Apps (separate factory and reviewer identities; the reviewer can approve)

Install two Apps on the target org: one for the factory and one for the reviewer. Set
`GITHUB_AUTH_MODE=app` and `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` and `GITHUB_APP_PRIVATE_KEY_PATH`, plus
`REVIEWER_GITHUB_APP_ID`, `REVIEWER_GITHUB_APP_INSTALLATION_ID` and
`REVIEWER_GITHUB_APP_PRIVATE_KEY_PATH`. The reviewer App is a different account from the author, so
its approvals count toward required reviews. `factory doctor` checks that the factory App has write
access to contents, pull requests, workflows, actions, secrets and administration. Workflows lets
scaffold push `.github/workflows/` files, secrets lets it set `FACTORY_TOKEN` on new repos, and
administration covers runner group assignment.

On one box the worker and the orchestrator may share the factory App. When the worker runs on a
different host, register a separate worker App with the same permissions and give that host only
its key, so the orchestrator's key never leaves the control plane. Either way the worker mints
one-hour tokens narrowed to the run's repository.

No App yet? `docs/examples/software-factory.pem.example` is a placeholder file (no key
material) that makes the `github_app_private_key` probe pass so you can check the rest of your setup. Replace it with your
real key before `factory dev`.

## 1. Clone and install

```bash
git clone https://github.com/your-org/software-factory.git
cd software-factory
python -m venv .venv && source .venv/bin/activate
pip install -e ./sdk
./scripts/install-hooks.sh     # Semgrep pre-commit gate; the same check runs in CI
```

## 2. Configure `.env`

```bash
factory init --owner <your-github-user-or-org>
```

This writes `.env` at the repo root and `factory/.env` (the worker container's
env file) from their `.env.example` templates, keeping the comments and order:

- Detected: `HOST_FACTORY_DIR`, `HOST_HOME`, `HOST_FACTORY_TMP` (created under
  `~/.software-factory/tmp`) and `HOST_PYTHON_EXECUTABLE`.
- Generated: `ORCHESTRATOR_API_KEY`, `CONTEXT_SERVICE_API_KEY`,
  `GITHUB_WEBHOOK_SECRET`, `JIRA_WEBHOOK_SECRET` and `FACTORY_WEBHOOK_SECRET`,
  plus a distinct password for each data store: `POSTGRES_PASSWORD`, `REDIS_PASSWORD` and the four
  Langfuse ones (`LANGFUSE_DB_PASSWORD`, `LANGFUSE_REDIS_PASSWORD`, `LANGFUSE_CLICKHOUSE_PASSWORD`,
  `LANGFUSE_MINIO_PASSWORD`). `factory/.env` gets the same `ORCHESTRATOR_API_KEY`.
- GitHub: `GITHUB_TOKEN` is taken from your shell, else from `gh auth token`,
  and `GITHUB_AUTH_MODE=pat` is set. With neither, the token is left blank and
  the command says so: run `gh auth login` and `factory init --force`, or paste a
  token into `.env` and `factory/.env`. GitHub Apps are not set up by `init`; see
  [GitHub access](#github-access).
- `GITHUB_OWNER` comes from `--owner`; without it the placeholder stays and the
  command says so.
- `LLAMA_HOST_ALIAS` keeps its default (`host.docker.internal:host-gateway`). If
  your model server is on another machine, pass `--model-host <ip>` (or
  `name:ip`) to write `model-host:<ip>`.
- `FACTORY_SECRETS_FILE` is set to `~/.software-factory/worker-secrets.env`, which `init`
  creates empty with mode 0600 and never overwrites, even with `--force`. Model and tool keys go
  there, not in `.env` or `factory/.env`; see [Secrets](#secrets).
- Jira stays off and Langfuse stays unset.

Both files are written with mode 0600 and the command prints key names only,
never values. It refuses to run when `.env` exists; `--force` overwrites it and
regenerates every secret.

### Setting `.env` by hand

Skip `factory init` with `cp .env.example .env` and set at least:

- The GitHub settings for the path you chose in [GitHub access](#github-access).
- `HOST_FACTORY_DIR`: absolute path to the `factory/` directory of this checkout.
- `HOST_PYTHON_EXECUTABLE`: absolute path to `.venv/bin/python` from step 1.
- `HOST_HOME` and `HOST_FACTORY_TMP`: your home directory and a host
  directory for run scratch space.
- `GITHUB_OWNER`: the user or organization that owns your repositories.
- `ORCHESTRATOR_API_KEY` and `CONTEXT_SERVICE_API_KEY`: strong random strings.
  The orchestrator will not start without its key, and every context-service
  route except health requires `X-Api-Key`.
- `GITHUB_WEBHOOK_SECRET`, `JIRA_WEBHOOK_SECRET`, `FACTORY_WEBHOOK_SECRET`: strong random strings.
  The generated workflows sign their callback to `/webhooks/github` with the `FACTORY_WEBHOOK_SECRET`
  repo secret, and that endpoint verifies against `GITHUB_WEBHOOK_SECRET`, so set the repo secret
  to the value of `GITHUB_WEBHOOK_SECRET`.
  Compose will not start with one blank, and the orchestrator will not start with a placeholder
  such as `set-me`. The webhook endpoints answer HTTP 503 while a secret is unusable rather than
  accepting unsigned requests, and a delivery id that was already handled is acknowledged without
  running its handler again.
- `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `LANGFUSE_DB_PASSWORD`, `LANGFUSE_REDIS_PASSWORD`,
  `LANGFUSE_CLICKHOUSE_PASSWORD`, `LANGFUSE_MINIO_PASSWORD`: strong random strings made of
  letters, digits, `-` and `_` (they are embedded in connection strings). Compose refuses to start
  while any is blank. The orchestrator (5085) and Langfuse (3002) publish on `127.0.0.1` only.
- `LLAMA_HOST_ALIAS`: a `name:target` pair; compose rejects an empty value.
- Also `cp factory/.env.example factory/.env`: the worker's compose `env_file`
  must exist, and its `ORCHESTRATOR_API_KEY`, `GITHUB_TOKEN` and
  `GITHUB_AUTH_MODE` must match the root file.

`factory doctor` fails with the remediation when a value it checks is missing.

The LLM provider is not set in `.env`. It lives in the context-service
`providers` table (default `local-llama`, an OpenAI-compatible endpoint); step 5
points it at your server. Do not add `PI_PROVIDER` or `OPENAI_BASE_URL` to
`.env`; they come from the provider row.

## 3. Pre-flight

```bash
factory doctor
```

Each probe prints PASS or FAIL with the remediation, or DEFER when its
dependency is not up yet (for example the provider registry before first
boot). Fix any FAIL before continuing. Two probes are not fixable yet at this
point: `sandbox_images` (fails until the images are built; `factory dev`
builds them for you) and `agent_models` (deferred until the registry is up;
step 5 fixes it).

## 4. Boot the stack

```bash
factory dev
```

This runs doctor, builds any missing sandbox images, then runs
`docker compose up -d`, then waits for the Postgres,
Redis, frontend, orchestrator, context-service and factory-worker services to
become healthy. On success it prints:

```
✓ Stack up.
  Orchestrator API: http://localhost:5085
  Frontend:         http://localhost:3000
  Open:             http://localhost:3000/studio
```

The frontend is a compose service; there is no separate `npm run dev` step.
The context service mounts `./starter-kit` read-only and syncs its agents and
Loops at boot. Set `FACTORY_STARTER_KIT=disabled` to run without them.

The sandbox images and the egress proxy image (`factory-egress-proxy:dev`)
are the services under the compose `build` profile, which `docker compose up`
ignores, so `factory dev` builds the ones that are missing before it boots the
stack. It reads the list from `docker-compose.yml` (run it from the repo root,
or set `FACTORY_COMPOSE_FILE`), and the first run takes several minutes and
prints what it is building. To build them yourself:
`docker compose --profile build build`.

## 5. Choose a provider and model

The seeded `local-llama` provider points at `http://localhost:8089`, which
inside a container is the container itself. Point it at your model server with a
URL the containers can reach (a LAN IP or `host.docker.internal`, never
`localhost`):

```bash
factory setup-provider http://<model-host-ip>:8089
```

It sets the provider's `base_url`, `OPENAI_HOST` and `OPENAI_BASE_URL` (the URL
plus `/v1`), leaves its other settings alone, then asks the registry for the
models the server serves and prints them. That request comes from the registry
container, so a list here proves the containers can reach the server. On any
error it stops with the registry's detail. Pass `--provider <id>` to edit a
provider other than the registry's default.

The starter-kit agents declare no model, because the model is whatever your
own server serves and no model name belongs in the kit. Until you choose one,
every run is refused at pin with "agent 'coder' declares no model". Bind one:

```bash
factory setup-model                 # lists the models the provider serves
factory setup-model <model>         # binds it to every agent that has none
```

Pass `--provider <id>` to use a provider other than the registry's default.
The command stops with the reason if the provider is unreachable, serves no
models, or does not serve the model you named. It only fills in agents that
declare no model, so it is safe to re-run, and the starter-kit sync at boot
leaves the binding alone. `factory doctor` now checks that every agent the
default Loop uses has a model (`agent_models`) and prints this command when one
does not.

### A hosted provider that needs an API key

The control plane never stores a key. A provider points at a secret by name, and the worker holds
the value. A fresh install seeds `claude-api` ("Claude API (hosted key)"), whose
`ANTHROPIC_API_KEY` already points at the secret name `model_api_key`. It starts inactive, so an
install that never sets a key is not asked for one. To use it:

1. Put the key in the worker's secrets file:
   ```bash
   echo 'MODEL_API_KEY=<your key>' >> ~/.software-factory/worker-secrets.env
   ```
2. Restart the worker so it reads the file:
   ```bash
   docker compose restart factory-worker
   ```
3. Bind a model to your agents (this also activates the provider):
   ```bash
   factory setup-model --provider claude-api claude-sonnet-5-5
   ```
   The registry cannot call a keyed provider, so this reads the provider's listed models and says
   so ("keyed provider: using its listed models; the registry cannot call it").
4. Submit runs on Codespaces with the CLI engine: `"sandbox_mode":"codespaces","engine":"cli"`.
   Set `FACTORY_CODESPACES_ALLOW_UNRESTRICTED_EGRESS=1` in `.env`, so the sandbox can reach the API.

The key's value is never sent to the registry, never appears in a pin, and is never returned by any
API. The registry refuses a literal key and refuses to list models for a keyed provider, because it
holds no value to send; Settings, Worker secrets shows whether the worker has it. Plain flags such as
`CLAUDE_CODE_USE_API_KEY=1` are not secrets and are stored as they are. The seeded `local-llama`
provider is keyless and keeps working as it is.

For any other OpenAI-compatible hosted provider, create it first (the id is yours to choose), then
point its key at a secret name:

```bash
curl -X PUT "$FACTORY_CONTEXT_SERVICE_URL/providers/my-hosted" -H 'Content-Type: application/json' \
  -d '{"display_name":"My hosted","agent_provider":"openai","base_url":"https://models.example.com",
       "available_models":[{"id":"my-model","context_window":128000}]}'
factory provider set-secret my-hosted OPENAI_API_KEY model_api_key
```

## 6. Run your first task

You need a project first. In the web UI open **Project & Intake**
(`/intake`), choose **+ New Project (Inherit Org Defaults)** and enter a name
and the GitHub repository (`owner/repo`; the token or App must have access).
The project defaults to the `deliver_feature` starter Loop. Work arrives as
already-written GitHub or Jira issues (or a direct Submit Run); there is no chat
step that designs the work for you.

Then submit a run:

1. Click **+ New Session** in the top bar. The **Submit Run** dialog opens.
2. Pick the **Project**, confirm the **Repository**, and keep the **Loop**
   (`name@version`; the version is required).
3. Describe the change in **Goal / Task Description**, for example "Add a
   /healthz endpoint that returns 200 OK".
4. Leave **Sandbox Mode** on Docker unless you use Claude Code agents.
5. Click **Submit Run**.

Follow the run in **Sessions** (`/sessions`): node transitions and logs update live. Review the PR on GitHub and merge it if it looks right.

The same submission over HTTP, with the key from `.env`:

```bash
curl -X POST http://localhost:5085/api/runs \
  -H "X-Api-Key: $ORCHESTRATOR_API_KEY" -H "Content-Type: application/json" \
  -d '{"project": "orders-service", "task": "Add a /healthz endpoint", "loop": "deliver_feature@8", "repo": "your-org/orders-service"}'
```

`project` is the project name, and `loop` must be `name@version` (a bare name is
refused). `loop` falls back to the project's default
Loop when omitted. A 202 response returns `run_id`, `task_id` and
`dashboard_url`.

## Security model

The stack is built for one operator on a local machine. Port 3000 gives full control of the
factory, so keep it on loopback or a network you control. Three services mount the Docker socket
(host root), and agents act on issue text you did not write while holding a GitHub token: use
private repositories, fine-grained tokens, and branch protection that requires review. Set
`LLAMA_CPP_URL` in `.env` to your own model server; it has no default. The full trust model and how
to report a vulnerability are in [SECURITY.md](../SECURITY.md).

## Secrets

Secrets work like GitHub Codespaces secrets. Providers, agents, Loops and MCP servers declare a
secret by name (`secret://model_api_key`). The value lives with the worker and becomes an
environment variable inside the run's sandbox when the run starts. The control plane (orchestrator,
registry, Studio and both databases) stores names only, and no API returns a value.
The difference from Codespaces is that the store lives on each worker, not on GitHub.

The worker reads values from up to three sources, in the order set by `FACTORY_SECRET_SOURCES`
(default `file,dir,env`):

| Source | Where | Name `model_api_key` is |
|---|---|---|
| file | `FACTORY_SECRETS_FILE` (default `/run/secrets/factory_worker_secrets`, mounted by compose) | the line `MODEL_API_KEY=...` |
| directory | `FACTORY_SECRETS_DIR` (default `/run/secrets/factory`) | a file named `model_api_key` |
| environment | the worker's own environment | the variable `FACTORY_SECRET_MODEL_API_KEY` |

Names are case-insensitive. The worker removes every `FACTORY_SECRET_*` variable from its own
environment at startup, so a value cannot leak into a node through a copied environment. Keep the
file outside the repository; compose mounts it as a file so no image build can copy it.

Settings, Worker secrets is the readiness card. Every worker reports the names it holds (never
values) at startup and every minute, and the card shows, per name, which worker has it and which
declared it. A report older than three minutes shows as stale.

A run checks its secrets before it creates a sandbox. When the worker lacks one, the run fails
within seconds with a single line naming each missing secret:

```
run needs secret(s) model_api_key, ssh_deploy_key, which worker factory-worker-1 does not have; add MODEL_API_KEY=… to the worker secrets file (FACTORY_SECRETS_FILE) or FACTORY_SECRET_MODEL_API_KEY to its env, then restart the worker
```

Add the line it names and restart the worker; requeue the task. Runs are not routed by readiness,
so with several workers a run can land on one that lacks a name and fail the same way.

## Sandbox modes

Each run executes in a sandbox, chosen by `sandbox_mode` on the submission
(or `FACTORY_SANDBOX_MODE` on the worker; the compose file sets `docker`).

- **docker** (default): a per-run container with an egress allowlist. It runs
  pi agents only. The Claude Code subscription token is never sent into a
  Docker sandbox.
- **local**: runs on the worker host, with no egress allowlist and with the worker's
  environment (including the service keys). Because a run request can be influenced by
  untrusted input, the worker refuses a per-run `local` unless its operator sets
  `FACTORY_ALLOW_LOCAL_SANDBOX=1` in the worker's environment. Leave it unset unless every
  run you submit is your own.
- **codespaces**: runs in a GitHub Codespace. A Codespace has open internet egress; the
  allowlist cannot be enforced there, which is why the worker requires
  `FACTORY_CODESPACES_ALLOW_UNRESTRICTED_EGRESS` before it will use the mode. Anything the
  agent can read can be sent out, so use a fine-grained token limited to the one repo. For
  a model server on your own network, the worker opens a reverse tunnel for that endpoint's
  host and port only (never the rest of the LAN); the run's secrets are scrubbed when a
  kept Codespace is handed over, but a copy the agent made elsewhere cannot be found, and a
  personal access token stays valid after hand-over.

Claude Code agents need local or Codespaces mode. A run whose Loop contains a
Claude Code agent is refused at setup in Docker mode, before any sandbox is
created. The Submit Run dialog offers Docker and Codespaces; to use local mode
set `"sandbox_mode": "local"` in the API request.

### Deploy nodes on the worker's Docker

`build_docker_image` and `deploy_to_local_docker` build and run images the agent wrote on the
worker's own Docker daemon, outside the sandbox. They refuse every run unless the worker's
operator lists the project in `FACTORY_HOST_DOCKER_PROJECTS` (comma-separated project ids; there
is no wildcard). The deployed compose file must set a non-root `user` and a memory limit and may
not mount host paths or the Docker socket, use `privileged`, `cap_add`, `devices`, or share a host
namespace; the default template already meets this.

### Keeping a failed run's Codespace

Set `"keep_sandbox_on_failure": true` in a run's `params` to keep its Codespace when the run
fails, so you can inspect the workspace the agent left behind. It applies only in Codespaces
mode: local and docker sandboxes live on the worker host, where nobody can connect, so the
worker logs a warning and keeps nothing. Successful, cancelled and gate-suspended runs are
never kept.

A kept Codespace is renamed `kept-until-<timestamp>-<run id prefix>` and expires 24 hours
after the run ends; GitHub deletes it at expiry. Connect with the command the run page shows,
`gh codespace ssh -c <name>`. Only the GitHub account that created the Codespace can connect.
Release it early from the run page, or with `POST /api/runs/{id}/release-kept-sandbox`.
Loops cannot declare this parameter, so a published version never fixes it; set it per run or
bind it on a trigger.

## Authoring agents and Loops

These rules are enforced by the registry, so a failure names the cause:

- An agent must declare `model_binding.model` and a provider. Cutting a pin
  (which happens at the start of each run) refuses an agent with no model, a
  missing or inactive provider, or an attachment that does not resolve.
- Publishing an agent creates a new version. A published version never
  changes; republishing identical content returns the stored row, and
  different content under an explicit existing version is a 409.
- Studio's **Validate Pin** checks the draft you are looking at through
  `POST /context-api/loops/validate`, using the same gates as publish, without
  writing anything. Publish enforces graph structure: every node has an
  outbound edge, a node that routes on success has an error route, and no node
  is unreachable from the entry.
- Skills and plugins attached to an agent are written to the sandbox as files
  and passed to the engine (`--skill` for pi, `--plugin-dir` for the Claude
  Code CLI).

## Iterating on code

The Python services run the source baked into their images, so an edit
normally needs a rebuild. The dev overlay bind-mounts the working tree over it
and turns a 3 to 5 minute rebuild into a restart of about 20 seconds:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d factory-worker
docker compose -f docker-compose.yml -f docker-compose.dev.yml restart factory-worker
```

It covers `factory/` for the worker and `context-service/src` and its
migrations for the context service. The `sdk/` package, the orchestrator and
the scheduler are not covered (the C# services are compiled), so those still
need a rebuild. The overlay is deliberately not named
`docker-compose.override.yml`, which compose would load silently.

To rerun a task without driving the UI, requeue it:

```bash
curl -X POST http://localhost:5085/api/tasks/<task-id>/requeue \
  -H "X-Api-Key: $ORCHESTRATOR_API_KEY" -H "Content-Type: application/json" \
  -d '{"startFrom": "SavedWork"}'
```

`startFrom` is `Main` (a fresh branch from main, the default when the body is
empty) or `SavedWork` (continue the work an earlier run pushed to the task's
branch). A task that is not re-runnable, or that belongs to a Trigger firing,
returns 409. Each run cuts an immutable Loop pin at start, so requeueing after
publishing a new Loop, Agent or Catalog version picks up the new definitions.

## Upgrading: rebuild the worker and the sandbox images together

The quality node runs part of itself inside each run's sandbox container: it
reads the interpreter the sandbox image declares (`FACTORY_ANALYSIS_PYTHON`).
A new worker against sandbox images built before that variable existed fails
every quality gate with "sandbox image declares no FACTORY_ANALYSIS_PYTHON".
After pulling changes, rebuild them as a set:

```bash
docker compose --profile build build factory-worker sandbox-dotnet sandbox-nextjs sandbox-python
docker compose up -d factory-worker
```

The sandbox images are behind the `build` profile and each run starts its own
container, so building them is enough. The dev overlay does not reach the
in-sandbox analysis: edits to `factory/nodes/quality_analysis.py`,
`quality_results.py` or `quality_tools.py` need the sandbox images rebuilt.

## Upgrading: move credentials to the worker secrets file

This release moves every stored credential out of the databases. Do it in one short maintenance
window, in this order, because the migration rewrites only values the export tool has already
recorded, and context-service refuses to boot if any literal credential remains.

1. Put the orchestrator's GitHub token in its environment: `GITHUB_TOKEN`, and
   `FACTORY_GITHUB_ACTIONS_TOKEN` for Actions secret writes. The stored copies are deleted on boot.
   Context-service takes `REGISTRY_GITHUB_TOKEN` for cloning the registry.
2. Stop the stack and build the new images (context-service, orchestrator, worker).
3. Create the secrets file: `factory init --secrets-file-only`. It writes the file (0600) and sets
   `FACTORY_SECRETS_FILE` in `.env`.
4. With the database up and the services down, export the stored values:

   ```bash
   docker compose run --rm --no-deps -T context-service \
     python -m src.tools.export_stored_secrets >> ~/.software-factory/worker-secrets.env
   ```

   The tool refuses to run when its output is a terminal, so values never reach your scrollback. It
   writes `NAME=value` lines, rewrites each stored value to a `secret://` reference, and prints the
   old-to-new name mapping (names only) to stderr. Generated names look like
   `openrouter_openai_api_key`; to use a clean name such as `model_api_key`, rename the line in the
   file and the reference together.
5. `docker compose up -d`. If context-service stops and lists `owner/env_key` pairs, a value changed
   after the export; run step 4 again.
6. Open Settings, Worker secrets and confirm every name is present on `factory-worker-1`.

The Studio GitHub token override and the runtime mode switch are gone: the orchestrator reads its
GitHub credentials from its environment only.

## Upgrading: data stores now require generated passwords

Postgres, Redis and the Langfuse stores no longer start on the passwords that used to be published in
`docker-compose.yml`. Set the six passwords from [step 2](#2-configure-env) (`factory init --force`
regenerates every secret, including the API keys, so for an existing install copy only the new
lines it writes). A Postgres or ClickHouse data directory keeps the password it was created with, so
change it in place before the next `up`, with the stack running on the old password:

```bash
docker compose exec postgres psql -U postgres -c "ALTER USER postgres PASSWORD '<POSTGRES_PASSWORD>'"
docker compose exec langfuse-db psql -U postgres -c "ALTER USER postgres PASSWORD '<LANGFUSE_DB_PASSWORD>'"
```

Redis and MinIO read their password at start, so they need nothing. For ClickHouse, change the
user's password inside the running container with
`docker compose exec langfuse-clickhouse clickhouse-client --query "ALTER USER clickhouse IDENTIFIED BY '<LANGFUSE_CLICKHOUSE_PASSWORD>'"`.

## Troubleshooting

- **Studio is unreachable from another device**: by design. Every published port binds `127.0.0.1`,
  and Studio has no login. `FACTORY_UNSAFE_BIND_ADDRESS=0.0.0.0` in `.env` publishes the UI and API
  to your whole network, which gives everyone on it the admin API; use it only on a network you
  fully control. Add other hostnames you serve Studio under with
  `FACTORY_EXTRA_ALLOWED_HOSTS=name1;name2`; any other `Host` header is refused.

- **`failed to create network ..._studio: invalid pool request: Pool overlaps with other one on this
  address space`**: another Docker network (often a second checkout) already uses the pinned
  `172.29.77.0/24`. Set `FACTORY_STUDIO_SUBNET` (for example `172.29.78.0/24`) and
  `FACTORY_STUDIO_NGINX_IP` (an address inside it, for example `172.29.78.10`) in `.env`; the
  trusted operator address follows `FACTORY_STUDIO_NGINX_IP`.
- **Port 3000 is already in use**: set `FACTORY_UI_PORT` in `.env` (for example `3100`) and
  run `factory dev` again; the web UI then lives on that port.
- **`factory doctor` fails on `docker`**: start Docker Desktop or
  `systemctl start docker`.
- **`factory dev` times out waiting for a service**: the command prints the
  last 50 log lines of each lagging service. A common cause is a stale data
  directory; try `docker compose down -v && factory dev` (this deletes
  stored data).
- **Live updates stop after a network blip**: the SignalR client reconnects
  within a bounded window; refresh if it does not.
