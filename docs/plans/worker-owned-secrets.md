# Plan: the worker owns secrets; the control plane holds only names

Save as `docs/plans/worker-owned-secrets.md`. All paths are relative to the repository root, branch `main` at `59e6fdfc`.

Nothing here has been run. The plan comes from reading the code and `reports/security-sweep-2026-12-17.md`. Four things are unverified, and the live check must confirm them:
- the permission set a repo-scoped sandbox token needs (`SANDBOX_TOKEN_PERMISSIONS`);
- that no orchestrator GET route returns `run_cycles.state_json` (the API sweep answers this);
- the compose `secrets:` mount on Docker Desktop;
- that a pin whose stored closure was rewritten (hash unchanged) still resumes a gate-suspended run.

## Owner rulings (2026-12-17) — these override anything below

- **One release, not three.** Releases A/B/C collapse into a single release. No legacy-literal transition mode: the worker accepts only `secret://` references once this ships. Migration rewrites stored values to references in the same release; the operator export runs once during a short maintenance window at live-test time. Drop all "Release A/B/C" staging, dual-path code and its tests; keep the refuse-to-start check (old Release C) in this release.
- **Q1 yes:** remove the Studio PAT override and runtime GitHub mode swap.
- **Q2:** helper (Terminal/Copilot) sessions refuse keyed providers (H1) until helpers move to the worker.
- **Q3 yes:** a separate worker GitHub App is the documented multi-host setup; a fine-grained PAT is fine single-host.
- **Q4 later:** no claim routing by readiness in v1 (W3); pre-flight fails loud.
- **Q5:** rename to clean names during the export (e.g. `model_api_key`), mapping recorded in the export output.
- **Q6 no:** no worker-side key probe in v1; Studio shows set/missing per worker.
- **No live testing during development.** Nothing touches the live box until the owner explicitly approves the live verification at the end.

## The owner's decision, restated as a contract

The control plane (orchestrator, scheduler, context-service, Studio and both databases) stores and returns secret **names** only. The worker holds the **values** and injects them into sandboxes, as environment variables, when a run starts. Loops, agents, providers and MCP servers *declare* names. Pins record names. No API returns a value. This follows Codespaces secrets: configuration declares names, values become env vars at start, and the API never echoes a value. The difference is that the store lives on each worker.

What this prevents:
- **Infected Core.** Credentials are entangled with published, versioned, shared artifacts: pins, loops and provider rows.
- **Leaky Narrative.** Every read path has to remember to mask, and F-08 shows that one forgot.

## How secrets flow today (traced)

### 1. Model provider keys
- **Storage.** `providers.env_vars` JSONB, plaintext, seeded by `context-service/migrations/005_providers.sql:36-42`. The keyless `local-llama` stores `"OPENAI_API_KEY": "local"`. Engine blocks carry their own `env_vars` (`058_provider_engines.sql`, read by `factory/provider_env_records.py:95`).
- **API.** `context-service/src/routers/providers.py`:
  - `GET /providers` (:32) and `GET /providers/{id}` (:40) return `row_to_provider(row)` (`implementations/mappers.py:11-26`) unmasked.
  - `PUT /{id}` (:66) is a full replace.
  - `_fetch_live_models` (:90-112) sends `Bearer env_vars["OPENAI_API_KEY"]` to the stored `base_url` (F-07).
  - `refresh_provider_models` (:139-162) writes the values back.
- **Pins embed the values.** `implementations/pin_provider_snapshot.py:16-23,95-104` copies `env_vars` and `engines` into `config.resolved_provider` on every agent node. `GET /pins/{id}` (`routers/pins.py:53`) returns it raw.
  - The orchestrator caches the pin closure (`Infrastructure/Composition/HttpPinSource.cs:17-24`, in memory) and sends it in every claim (`Api/Controllers/WorkerCycleMapper.cs:17`, `ClaimedCycleResponse.pin`).
- **Worker reads.**
  - Pinned path: `factory/provider_env_records.py:48-99` (`pinned_provider_env`, `engine_env`, `_layered_engine_env`), consumed by:
    - `cycle_provider_env.py:83-106` (`discover_provider_env`, run-wide);
    - `generic_agent_setup.py:137-147` (`resolve_generic_env`, per node).
  - Registry path: `provider_binding.py:55-120` (`resolve_model_binding_env` via `GET /providers/{id}` at :62; `role_engine_env` via `/agents/{role}/model-binding`; `agent_env_overrides` via `/agents/{role}`), consumed by:
    - `nodes/_shared.py:83` (`_profile_overrides_or_raise`);
    - `nodes/score_pull_request_risk.py:174`.
  - Ambient fallback: `cycle_provider_env.py:106` reads `OPENAI_API_KEY` and others from the worker's own env (`factory/.env.example` carries `OPENAI_API_KEY`).
- **Into the sandbox.**
  - `pipeline_setup.py:96`: `sandbox_env = {**env_vars, **provider_env}` goes to `create_sandbox` (`agent_workspace/dispatcher.py:112-130`).
  - Codespaces writes it to `/tmp/.factory_env` (`agent_workspace/_codespaces_ssh.py:20`) and per-launch `env K=V` (:114).
  - Per node, `node_env` reaches `interactive_argv`/`open_interactive_process` (`dispatcher.py:152-175`); `_pi_workspace.py:130-132` writes `OPENAI_API_KEY` into the PI models config.
- **Persisted with the run (F-08 "suspected", now confirmed).**
  - `pipeline_setup.py:74` puts `provider_env` (resolved values) into state.
  - `cycle_checkpoint.py:70-75` (`serializable_state`) drops only `container_id`, `workspace` and `engine_toolchains`.
  - So the values are written to `run_cycles.state_json` (orchestrator `PostgresCycleLeaseRepository.Complete.cs:108`, `PostgresRunControl.cs:65`) and re-read by `discover_provider_env` (:100).
- **Codespaces scrub.** `agent_workspace/_codespaces_scrub.py:34-41` kills processes carrying an engine stamp, deletes transcripts newer than the env file, deletes staged MCP/PI config, and removes `/tmp/.factory_env`.
- **SDK.** `factory setup-provider` (`sdk/src/factory_sdk/provider_setup.py:21-61`, CLI `cli.py:223`) does `GET /providers/{id}` (:39), copies `env_vars` including the key (:51) and `PUT`s it all back (:58).
- **Studio.** Reads `env_vars` only for `FACTORY_AUTH_MODE` (`frontend/src/calm-studio/settings/ProvidersCard.tsx:14`) and never edits them.
- **Orchestrator as a consumer.**
  - Helper sessions (Terminal/Copilot) get the provider row through `ContextServiceAgentConfigClient.cs:137,173`.
  - `TerminalSessionFactory.cs:191-194` puts every `env_vars` entry on the `docker run -e` line.
  - `PiModelsJsonBuilder.cs:42` writes `apiKey`; `ModelsJsonStagingWriter.cs:11-15` admits it.
  - The claim's `agent_config` (`AgentRoleResponse`, `WorkerCycleContracts.cs:34-40`) carries no env.

### 2. GitHub credentials
- **The orchestrator holds an App key and/or a PAT.**
  - App: `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID`, `GITHUB_APP_PRIVATE_KEY_PATH` (`docker-compose.yml:117-122`), loaded by `GitHubTokenHelpers.cs:53-123` and `GitHubAppCredentialSource.cs:14-60`.
  - PAT: env `GITHUB_TOKEN`/`GH_TOKEN`, or the Studio override stored **plaintext** in `factory_settings['github.pat_token']` (`SettingsController.cs:28,105-113`), restored at boot (`SettingsContracts.cs:151-162`, `Program.cs:447-449`).
  - The mode switch is `GitHubAppTokenProvider.cs:74-141`, and `ConfigureRuntimeOverride` lets Studio swap modes at runtime.
  - `GET /api/settings/github-auth` returns booleans only. Good; keep that.
- **The orchestrator hands tokens out.** `POST /api/github/registry-token` (`GitHubController.cs:77-79`, then `GitHubService.cs:85`, then `GitHubRegistryCredentialService.cs:24-42`) returns `{username, token, authMode}`; in PAT mode that is **the raw PAT**. Its callers:
  - `factory/github_app.py:73-101` (`_fetch_orchestrator_credential`, the first choice in every `get_installation_token` call, :154-163);
  - `factory/catalog_nodes/_github_client.py:63-78` (`fetch_registry_token`: GHCR login `runtime_artifacts.py:150-168`, `build_docker_image.py:120`);
  - `context-service/src/git_sync.py:36-46` (`_mint_orchestrator_github_token`, wrapped in `contextlib.suppress`, which is a **Silent Fallback** to `GITHUB_TOKEN`);
  - e2e specs `frontend/e2e/04-…:692`, `05-…:704`.
- **The orchestrator's own GitHub calls** all go through `GitHubApiClient.GetTokenAsync` (`Services/GitHubApiClient.cs:20,32`):
  - PR comments and review reads (`GitHubPullRequestService.cs`, `WebhooksController.cs:159`);
  - issue open and writeback (`GitHubService.OpenIssueAsync`, `RunTrackerWritebackService.cs:87-89`);
  - repo contents and scaffolding (`GitHubRepoContentsService.cs`);
  - the merge probe (`GitHubPrMergeProbe.cs:8-17`);
  - kept-Codespace release, which needs a **PAT** (`GitHubCodespaceHost.cs:16-41`, `ResolvePatToken`).
  - Webhooks and triggers make no GitHub calls (`WebhookAuthAndAudit.cs`).
- **The orchestrator sends the App private key into helper containers.**
  - `TerminalSessionFactory.cs:196-214` and `ProcessPiLauncher.cs:170-197` inline the PEM as `-e GITHUB_APP_PRIVATE_KEY=…`.
  - `ProcessEnvironmentForwarder.cs:18-25` forwards it to local subprocesses.
  - `McpConfigGenerator.cs:73` already says the tools need no GitHub credentials (F-09).
- **The worker already mints its own.** `github_app.py:140-151` (`_mint_app_token`, primary and reviewer identities) and `_require_pat` (:166). The sandbox gets `GITHUB_TOKEN` from `workspace_prep.py:86-106`, installation-wide (F-04).

### 3. Other secrets, classified

| Secret | Where today | Class | Action in this plan |
|---|---|---|---|
| MCP `env_vars` / `headers` | `mcp_servers` (020); masked on the MCP API (`routers/mcp_servers.py:46-75`) but **raw in pins** (`pin_registry_hydrator.py:32-34,140-142`), then `FACTORY_MCP_SERVERS_JSON` (`runtime_artifacts.py:113-133`, `pipeline_setup.py:93`); the `***` echo restores the stored value (F-07) | **worker-owned** | Values become `secret://` refs; the worker resolves them in `inject_mcp_env`; the `***` restore is removed |
| Source sync `auth_mode=github_token` | context-service mints through registry-token (`git_sync.py:36-56`) | **control-plane-own-use** | context-service keeps its own read-only token in its env (`REGISTRY_GITHUB_TOKEN`), sent only to `github.com` hosts |
| Source sync `auth_mode=secret_ref` | any env var name the caller chooses (`git_sync.py:58-64`) | **removed** | Replaced by a closed set (`none`, `github_read`); the free env lookup goes |
| Langfuse keys | `factory/.env` only; also copied into the sandbox (`workspace_prep.py:94-96`, `_cli_env.py:24-25`) | **worker-owned** (already) | No change here; the sandbox copy stays a residual F-04 item |
| Jira API token, `JIRA_EMAIL` | orchestrator env (`Program.cs:105-108,132-136`) | **control-plane-own-use** | Never returned (verified by the sweep) |
| Webhook secrets (GitHub, Jira, Factory) | orchestrator env (`WebhooksController.cs:28,89`, `AlertWebhooksController.cs:41`) | **control-plane-own-use** | Never returned |
| `github.factory_token` | `factory_settings`, returned masked (`SettingsController.cs:148-171`); no Studio caller | **control-plane-own-use**, but **moves out of the DB** | Read from env `FACTORY_GITHUB_ACTIONS_TOKEN`; the row is deleted by migration 68 |
| Studio PAT override `github.pat_token` | `factory_settings`, plaintext | **removed** (see Decision G3) | The orchestrator PAT lives in its env only |
| Orchestrator App key / PAT | orchestrator env + mounted PEM | **control-plane-own-use** | Kept; never returned; the PEM stops going into helper containers |
| Worker App keys / PAT / `GH_TOKEN` | `factory/.env`, PEM mounts (`docker-compose.yml:291,307-308`) | **worker-owned** | Becomes the *only* source of the worker's GitHub identity |
| Declared action secrets (`catalog_nodes.required_secrets`, e.g. `SSH_DEPLOY_KEY`) | names only (`models/__init__.py:14-18`); the worker supplies only `GITHUB_TOKEN` (`factory/action_secrets.py:15`) and silently omits the rest | **worker-owned** | Served from the worker secret source; a missing one fails pre-flight, not inside the action |
| Local bridge token | orchestrator, context-service and worker env, default `local-dev-bridge` | split: control-plane-own-use (orchestrator, context-service) + worker-owned (worker) | No change here (F-10 is its own fix) |
| `CLAUDE_CODE_OAUTH_TOKEN`-style CLI engine tokens | ambient worker env forwarded by `_cli_env.py:20-21` | **worker-owned** | Declared as a `secret://` ref in the CLI provider's engine block; the ambient forward is removed |
| Service API keys (orchestrator, context-service) | env, all services | **control-plane-own-use** (service auth) | No change (F-02 territory) |
| Infra passwords (Postgres, MinIO, ClickHouse, Langfuse salts) | compose | infra-own-use | No change (F-16) |
| `cloud.oidc_role_arn` | `factory_settings` | not a secret | No change |
| Leftover `secrets`, `secret_audit_log` tables | `context-service/migrations/024_secrets.sql` | **removed** | Dropped in migration 061 |

## Worker protocol facts that shape readiness
- **No worker registry.** The worker is a free-text `worker_id` on `POST /api/worker/cycles/claim` (`WorkerCyclesController.cs:25-30`), defaulting to `hostname-pid` (`factory/worker_loop.py:41-42`), so it changes on every restart. There is no `workers` table and no worker heartbeat (heartbeat is per cycle lease, `cycle_api_client.py:75-80`). Studio has no Workers view.
- **The lease is not signed.** `lease_token = gen_random_uuid()` (`PostgresCycleLeaseRepository.Claim.cs:37-53`) plus the shared `X-Api-Key`. Pushing a token "inside the signed lease" would require building signing first.
- **A setup failure already fails the cycle loudly.** `initialize_cycle_state` raising `NonRetryableCycleError` goes to `_fail_setup` (`cycle_runner.py:170-174,188-189`), before any node runs.
- **Several files are at the size cap.**
  - At about 200 lines: `pipeline_setup.py` 196, `generic_agent_setup.py` 197, `runtime_artifacts.py` 197, `agent_workspace/dispatcher.py` 197, `cycle_checkpoint.py` 203.
  - Further from the cap: `pin_registry_hydrator.py` 216, `TerminalSessionFactory.cs` 339, `ProcessPiLauncher.cs` 318, `Program.cs` 470.
  - New logic goes in new modules.
- **Migrations.** Orchestrator latest is **65** (`Migrations.cs:1222`), so these are **66, 67, 68**. Context-service latest is **058** (`058_provider_engines.sql`), so these are **059, 060, 061**. Context-service migrations are SQL only (`src/main.py:196`).
- **The shared-file guard.** `scripts/gates/mirrored_sources.txt` plus `scripts/tests/test_mirrored_sources_identical.py` already enforce identical copies between `factory/` and `context-service/`. The reference grammar uses it.
- **F-01 guard.** The new worker secrets file must never sit where a build context reaches it:
  - `factory/secrets.env` would **not** match the `.dockerignore` patterns `**/.env`, `**/.env.*`;
  - so the default path is outside the repo (Decision S4).

## GitHub credential for the worker — recommendation

**Recommend:** the worker mints its own tokens locally from **its own App credential**, narrowed per run to the run's repository and an explicit permission set. **PAT mode** remains for single-user setups as the worker's **own fine-grained PAT** from its env, with a loud WARNING on a classic `ghp_` token. The orchestrator keeps its own App key or PAT for its own calls and **stops handing tokens out**: `registry-token` is deleted.

| Option | F-04 (agent holds a broad token) | PAT / App modes | Custody decision | Verdict |
|---|---|---|---|---|
| Worker's own fine-grained PAT | Long-lived (up to 1 year); scope fixed at creation; a leak lasts until revoked | PAT only | Worker-owned ✓ | **Fallback** for PAT mode |
| **Worker's own App key, minting locally** | 1-hour tokens; can be narrowed per run with `repositories` + `permissions` (F-04 fix 1); the code already exists (`github_app._mint_app_token`) | App; PAT via the fallback | Worker-owned ✓ | **Recommended** |
| Short-lived token pushed in the cycle lease | Narrow and short | In PAT mode the orchestrator can only push the PAT itself, so this reintroduces F-08 | The control plane hands out credentials, contradicting the decision. The lease is unsigned and the claim response becomes secret-bearing | Rejected |

Decision G1: in App mode, the orchestrator and the worker may use the **same** GitHub App with the key present on both hosts. On the default one-box deployment that is one key on one machine. Rejected: requiring a second "worker" App now, which is an extra setup step for every fresh user. Owner question Q3 asks whether a separate App becomes the documented multi-host setup.

Decision G2: only the **sandbox** token is repo-scoped (`collect_sandbox_env(repo)`). Worker-side nodes (`commit_and_push`, `open_pull_request`, `merge_pull_request*`) keep installation-wide tokens, because they run in the worker process, which the agent cannot read. Rejected: scoping every call, which touches seven nodes for no change in agent reach.

Decision G3: the Studio PAT override and runtime mode swap are **removed**. The orchestrator's PAT lives only in its env. Rejected: keeping the row but encrypting it (`LANGFUSE_ENCRYPTION_KEY`-style), which is still DB custody plus a new key to manage. Decided: Q1 yes.

## Decisions

| Decision | Violation it prevents | Rejected alternative |
|---|---|---|
| **R1** References are inline values `secret://<name>` inside `env_vars` (provider, engine block, MCP `env_vars` and `headers`). A derived `required_secrets` list is computed at pin cut | Leaky Narrative: the env key (`OPENAI_API_KEY`) and the secret name are different facts, and the mapping lives where the key is | A separate `required_secrets` list on providers with a parallel env mapping (two lists that drift: Forensic Coding) |
| **R2** Names match `^[A-Za-z][A-Za-z0-9_]{0,63}$`, compare case-insensitively, and are canonically lowercase. The env source reads `FACTORY_SECRET_<UPPER>`, the file source `<UPPER>=` lines, the directory source `<dir>/<lower>` | Silent Fallback: `SSH_DEPLOY_KEY` and `ssh_deploy_key` must not be two secrets | Case-sensitive names (existing catalog rows use uppercase and new ones would use lowercase) |
| **R3** The literal check refuses a value on a secret-shaped key (`…_KEY`, `…_TOKEN`, `…_SECRET`, `…_PASSWORD`, `…_CREDENTIAL(S)`, `Authorization`) unless it is a ref or the one keyless placeholder `"local"`. It also refuses any value of known token shape on any key (`ghp_`, `github_pat_`, `gho_`, `sk-`, `xox[abp]-`, `AKIA`, `-----BEGIN`, `Bearer <20+ chars>`, a JWT `eyJ…\.…\.…`, 64+ hex characters, or an opaque key: 40+ chars of `[A-Za-z0-9_-]` with upper, lower and digit, at most one `-`/`_` per ten characters, and at least 4.0 bits of Shannon entropy per character; a `/` or `.` rules a value out of that last shape, which is what keeps model ids such as `Qwen2.5-Coder-32B-Instruct-GGUF-q4_k_m` and `some-org/model-name-v2-2024-11-20` legal. Migration 061 computes the same rule in SQL, and a parity test lifts its functions from the file) | Paper Tiger: a key-name-only check passes `{"X": "sk-…"}` | Allowing any literal "for now". Writes refuse literals from day one; there is no tolerance mode anywhere |
| **R4** The keyless `local-llama` keeps `OPENAI_API_KEY: "local"` as an allowed placeholder | Silent Fallback: `_pi_workspace.py:130-132` requires the key, and a worker-invented default would hide a misconfigured hosted provider | The worker injecting `"local"` when the key is absent |
| **R5** Values stay unresolved in `state.provider_env`, pins and checkpoints. They are resolved only at the env-assembly chokepoints (sandbox env, node env, MCP JSON, action secrets) | Infected Core: run state stays storable anywhere | Resolving in `provider_env_records` (the values would flow back into `state_json`) |
| **R6** A backstop in `agent_workspace/dispatcher.py` refuses any env value still starting with `secret://` | Silent Fallback: a literal `secret://x` sent as an API key gives a confusing 401 from the provider instead of naming the missing secret | Trusting every assembly path |
| **S1** The worker source is a `SecretSource` protocol with three first implementations: dotenv file, directory (one file per name), and `FACTORY_SECRET_*` env. Order is set by `FACTORY_SECRET_SOURCES=file,dir,env` | Infected Core / Buffer: a secret manager is a new class, not a rewrite | Reading `os.environ` directly at each call site |
| **S2** `FACTORY_SECRET_*` vars are **popped from `os.environ`** when the source is built at startup | Leaky Narrative: `node_base_env(os.environ)` (`provider_binding.py:31-34`) and local mode (F-15) copy the whole worker env into nodes | Filtering at each copy site |
| **S3** Pre-flight runs at the top of `initialize_cycle_state`, before `_provision_sandbox`. A missing name raises `MissingWorkerSecrets(NonRetryableCycleError)` naming every missing secret, the worker id, and where to put each one | Black Box: today a missing `SSH_DEPLOY_KEY` surfaces as the action's own error, mid-run | Failing at first use (after a sandbox and maybe a PR exist) |
| **S4** The default secrets file is `~/.software-factory/worker-secrets.env` (0600), mounted as a compose `secrets:` entry at `/run/secrets/factory_worker_secrets`. Its path is `FACTORY_SECRETS_FILE` in root `.env` | F-01 regression (Infected Core at build time): nothing under the repo tree, so no build context can copy it | `factory/secrets.env` (not matched by `**/.env*`), or `env_file:` (every value lands in `os.environ`) |
| **W1** Readiness is a new idempotent `PUT /api/worker/readiness`, sent at startup and every 60 s by a worker task. It is stored per `worker_id` in `worker_secret_readiness` | Black Box: today nothing outside the worker knows what it can satisfy | Piggybacking on cycle heartbeats (an idle worker would never report) |
| **W2** Compose sets `FACTORY_WORKER_ID=factory-worker-1`. Rows older than 24 h are pruned on each write, and readiness older than 3 min is shown as stale | Fossil data: `hostname-pid` would add a row per restart | A durable worker registry (scope creep) |
| **W3** v1 does **not** route claims by readiness; every worker still claims any cycle, and pre-flight fails a run the worker cannot serve | Paper Tiger accepted knowingly on multi-worker setups; owner question Q4 | Filtering `ClaimNextAsync` by the pin's names (needs a `required_secrets` column on cycles and a pin fetch in SQL) |
| **M1** Migration is a two-step exchange inside one maintenance window: **export** (operator tool, run first) then **rewrite** (060 SQL, applied by the export tool and again by the boot migration), joined by `secret_exports(owner_kind, owner_id, env_key, secret_name, value_sha256)`. 060 rewrites only values whose hash matches an export; 061 **refuses to boot** if any literal remains | Silent Fallback: a rewrite that runs before the operator exported would destroy the only copy of a key | One migration that nulls the columns (the live box loses the key the moment context-service restarts) |
| **M2** Generated names are `<owner>_<env_key>` lowercased, non-alphanumerics to `_`, owner `<provider_id>` or `mcp_<server>` (`openrouter_openai_api_key`). The operator may rename later (edit the ref and the file line) | Forensic Coding: the name says where the value came from | Asking the operator to name every key during migration (blocks the automated rewrite) |
| **M3** Existing pins are rewritten in place by 060 (same generated names); `content_hash` is left as stored | Silent Fallback: a pin still carrying a key value after "migration complete" | Re-cutting pins (breaks the identity of gate-suspended runs). Nothing re-verifies pin hashes (`cycle_checkpoint.py:46` only forwards `ContentHash`) |
| **A1** Read APIs pass every env map through one function, `secret_view.present_env`, which replaces any secret-shaped literal with a ref placeholder. This is defense in depth against rows written around the API (direct SQL), not a transition mode: 061 guarantees none exist at boot | Leaky Narrative: masking is one function on the way out, not per router | Masking with `***` (the Studio cannot show which secret to provide) |
| **H1** Orchestrator helper sessions (Terminal/Copilot) **refuse** a provider whose env holds a ref, with a message naming the secret. Keyless providers keep working. The PEM stops going into helper containers | Silent Fallback: `-e OPENAI_API_KEY=secret://…` would start and then fail opaquely. Infected Core: the control plane would need values | Letting the orchestrator read `FACTORY_SECRET_*` for helpers (the control plane holds values again). Owner question Q2: move helper sessions to the worker |
| **P1** For a keyed provider, context-service `GET /providers/{id}/models` and `refresh` answer **409** naming the secret and the worker. "Test the key" becomes the worker's readiness report plus an optional worker-side probe (stream C, cut line) | F-07: the control plane must not send a credential it does not hold to a URL a caller chose | context-service asking a worker for the value |
| **P2** A new `PATCH /providers/{id}` merges `env_vars` key by key (null deletes). `PUT` refuses literal secrets. The SDK uses PATCH and never reads `env_vars` | Leaky Narrative: read-modify-write moves every value through the client | Keeping PUT and asking the SDK to strip keys |
| **C1** `state.provider_env` is dropped from checkpoints (`serializable_state`); migration 67 deletes it from existing `run_cycles.state_json` | Infected Core: run history held credentials (F-08) | Keeping it and relying on refs-only |

## Contracts (lead, one commit before fan-out)

### Reference grammar — two identical copies

These are guarded by `scripts/gates/mirrored_sources.txt`, two new lines:

```
factory/secrets/reference.py::parse_secret_ref == context-service/src/core/secret_refs.py::parse_secret_ref
factory/secrets/reference.py::secret_literal_problem == context-service/src/core/secret_refs.py::secret_literal_problem
```

```python
SECRET_REF_PREFIX = "secret://"
SECRET_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
KEYLESS_PLACEHOLDERS = frozenset({"local"})
PLATFORM_SECRETS = frozenset({"github_token"})   # supplied by the worker's GitHub identity, not the store

def parse_secret_ref(value: object) -> str | None:
    """Canonical (lowercase) name for 'secret://<name>', else None. A malformed ref is a ValueError."""

def secret_literal_problem(key: str, value: object) -> str | None:
    """Why `key`'s value may not be stored, naming the key only — never the value. None when allowed."""

def secret_names_in(document: object) -> frozenset[str]:
    """Every ref anywhere in a JSON-like document, plus every `required_secrets[].name`."""
```

`secret_names_in` is a deep scan with no knowledge of closure shape. Both the pin cut and the worker pre-flight use it, so a ref nested in a loop-in-loop closure cannot be missed.

### Pin closure — new top-level key, part of `content_hash`
```json
"required_secrets": [
  {"name": "model_api_key", "declared_by": ["provider:hosted#OPENAI_API_KEY", "agent:coder@4"]},
  {"name": "github_token",  "declared_by": ["action:open_pull_request@1"]}
]
```
For pins cut before this key existed, the worker derives the set with `secret_names_in(closure)`.

### Declarations on agents and loops (Codespaces `secrets` analogue)
```json
"required_secrets": [{"name": "SSH_DEPLOY_KEY", "description": "Deploy key for the staging host"}]
```
- `AgentPublishRequest` and `LoopDefinition` gain this optional list. `SecretReq` gains `description: str = ""`.
- Agent-declared secrets are injected only into that agent's node env, under `UPPER(name)`. Loop-declared secrets are injected into the sandbox env.
- Decision D1: loop scope covers the sandbox, like Codespaces repo secrets. Rejected: a loop-level secret reaching only script nodes, which needs per-node env plumbing that does not exist.

### Worker readiness (orchestrator, `X-Api-Key`)
```
PUT /api/worker/readiness
{"worker_id": "factory-worker-1",
 "secret_names": ["github_token", "model_api_key"],      // names only, ≤ 256, grammar R2, token-shaped names refused
 "github": {"mode": "app", "identities": ["primary", "reviewer"], "codespaces": true},
 "sources": ["file", "env"]}
-> 204 | 400 {"error":"invalid_request","detail":"secret name #3 is not a valid name"}

GET /api/workers/readiness
-> 200 [{"workerId":"factory-worker-1","secretNames":["github_token","model_api_key"],
         "githubMode":"app","reportedAt":"2026-12-18T10:00:00+00:00","stale":false}]
```

### Requirements (context-service)
```
GET /secret-requirements
-> 200 [{"name":"model_api_key","declared_by":[{"kind":"provider","id":"hosted","env_key":"OPENAI_API_KEY"}]}]
```
This covers active providers, MCP servers, the latest active version of each agent and loop, and active catalog nodes.

### Provider responses
- `env_vars` shows refs and non-secret literals only.
- New derived field `secret_refs: [{"env_key":"OPENAI_API_KEY","name":"model_api_key"}]`.
- `PATCH /providers/{id}` body: `{"base_url"?: str, "env_vars"?: {key: str|null}, "display_name"?, "available_models"?, "is_active"?, "is_default"?}`.

### Pre-flight error text (worker, one line)
```
run needs secret(s) model_api_key, ssh_deploy_key, which worker factory-worker-1 does not have; add MODEL_API_KEY=… to the worker secrets file (FACTORY_SECRETS_FILE) or FACTORY_SECRET_MODEL_API_KEY to its env, then restart the worker
```

### DB
Landed in the contract commit (renumbered against the latest in each service: orchestrator 65, context-service 058).

Orchestrator, `Migrations.cs`:
- **66** creates `worker_secret_readiness(worker_id PK, secret_names TEXT[], github_mode, sources TEXT[], reported_at)`.
- **67** deletes `provider_env` from `run_cycles.state_json` (C1).
- **68** deletes `github.pat_token` and `github.factory_token` from `factory_settings` (G3). The operator moves both into env first (`GITHUB_TOKEN`/`GH_TOKEN`, `FACTORY_GITHUB_ACTIONS_TOKEN`). A row whose env variable is unset is not deleted: the orchestrator refuses to boot, naming the setting key, until the value is in env.

Context-service (SQL only):
- **`059_secret_exports.sql`** is landed: `secret_exports(owner_kind, owner_id, env_key, secret_name, value_sha256, exported_at, PK(owner_kind, owner_id, env_key))`, hashes only.
- **`060_secret_refs_rewrite.sql`** is a stub (`SELECT 1`); stream A writes the body with its tests. It defines `pg_temp.secret_name(owner, key)` and `pg_temp.scrub(jsonb, owner)` (recursive) and replaces a literal with `secret://<name>` only when `encode(sha256(convert_to(value,'UTF8')),'hex')` equals the exported hash, in `providers.env_vars`, each `engines.*.env_vars`, `mcp_servers.env_vars`/`headers`, and `pins.closure` (owner from the enclosing `resolved_provider.id` or MCP `name`). Placeholders (`local`) are untouched. It must be idempotent: the export tool runs it too.
- **`061_secret_literals_gone.sql`** is a stub (`SELECT 1`); stream A writes the body. It raises, listing `owner/env_key` pairs and no values, if any secret-shaped literal remains, then drops `secrets`, `secret_audit_log` (024) and `secret_exports`.

**Landed with the contracts:** `factory/secrets/reference.py` and its byte-identical mirror `context-service/src/core/secret_refs.py` (guarded by `scripts/gates/mirrored_sources.txt` and `test_mirrored_sources_identical.py`); `factory/secrets/source.py` (`SecretSource` Protocol); `collect_sandbox_env(repo=None)`; `SecretReq.description`, `SecretRefBinding`, `PatchProviderRequest`, `Provider.secret_refs` in `context-service/src/models/__init__.py`; C# `WorkerSecretReadiness` record and `IWorkerReadinessStore`. Not landed, left to the streams: `required_secrets` on `AgentPublishRequest`/`LoopDefinition` (agent `content_hash` impact must be checked first), validators, `Validate`, stores, routes.

**Working trees.** C# streams D and E each get their own worktree off the contract commit. Python and TS streams work in the main tree on disjoint files. In a worktree, Python is `.venv/bin/python`.

## Release order: one release

There is no staging. Everything below ships in one release and stays dark on the live box until the owner approves live verification.

| Part | What ships |
|---|---|
| Control plane | Contracts; refs-only provider/MCP/pin storage with publish-time literal refusal; `PATCH /providers`; `GET /secret-requirements`; pins carry `required_secrets`; checkpoints drop `provider_env`; helper sessions refuse keyed providers (H1) and no longer receive the PEM; `registry-token` is deleted; Studio PAT form and runtime mode swap are deleted; migrations 059-061 (context-service) and 66-68 (orchestrator) |
| Worker | Secret source, resolution, pre-flight, readiness; accepts only `secret://` references (no legacy-literal mode); mints its own GitHub tokens; the ambient `OPENAI_API_KEY` fallback and `_cli_env` credential forwards are gone |
| Refuse-to-start | Migration 061 stops context-service at boot, listing `owner/env_key` pairs only, if any secret-shaped literal remains |

## Operator procedure (one maintenance window, at live-test time)

Order matters because migration 060 rewrites only values already exported, and 061 refuses to boot over leftovers. The export tool is a standalone module (own DB connection, no service boot), so it runs against the new image before the new service starts.

1. Move the orchestrator's GitHub PAT and the actions token into its env (`GITHUB_TOKEN`, `FACTORY_GITHUB_ACTIONS_TOKEN`). Migration 68 deletes the stored rows.
2. Stop the stack. Build the new images (context-service, orchestrator, worker).
3. `factory init --secrets-file-only` creates `~/.software-factory/worker-secrets.env` (0600, empty) and writes `FACTORY_SECRETS_FILE=<abs path>` to root `.env`.
4. Export the stored values with the database up and the services down:
   `docker compose run --rm --no-deps -T context-service python -m src.tools.export_stored_secrets >> ~/.software-factory/worker-secrets.env`
   - The tool refuses to run when stdout is a TTY, so values never land in scrollback.
   - It creates `secret_exports` if missing (same DDL as 059), writes `UPPER(name)=value` lines, records name and sha256, and applies the 060 rewrite SQL, which is idempotent.
   - Names follow M2 unless the operator renames them in the file and the refs afterward (Q5: clean names such as `model_api_key`; the mapping is printed to stderr as names only).
   - A pin can hold a key that no stored row has (a provider was edited or deleted after the pin was cut). The tool reports it on stderr as `NOT exported: pin <id> ...` with the path only, and writes nothing to the pin. To clear it, re-run step 4 with `--pin-literals adopt`: the value goes to the secrets file under a name (the generated name, or that name plus `_<first 8 hex of the value's sha256>` when the registry already uses it for a different key), the pin is rewritten to `secret://<name>` in the same transaction, and stderr lists `adopted pin literal <path> -> <name>`. Nothing is deleted, so no key is lost; delete a line from the secrets file afterward if you know the key is dead. A failed write rolls the pin rewrite back. The pin's `content_hash` is left as stored (M3).
5. Start the stack. Migrations 059-061 find nothing left to rewrite. If a literal remains (a value changed after export), 061 stops context-service and names `owner/env_key`; re-run step 4.
6. In Studio, Settings, Worker secrets, every name is present on `factory-worker-1`.

## Workstreams

### A. Context-service (Python)
**Owns:**
- `context-service/src/core/secret_refs.py` (new; the lead seeds it in the contract commit, and A owns it after)
- `context-service/src/core/secret_requirements.py` (new: `closure_secret_requirements`, `registry_secret_requirements`)
- `context-service/src/core/secret_view.py` (new: `present_env(owner_kind, owner_id, env) -> dict`, `secret_refs_of(env) -> list`)
- `context-service/src/implementations/mappers.py` (`row_to_provider` only)
- `context-service/src/implementations/provider_repository.py` (`patch_provider`)
- `context-service/src/implementations/pin_provider_snapshot.py`
- `context-service/src/implementations/pin_registry_hydrator.py` (call site only; it is at 216 lines, so add nothing else)
- `context-service/src/implementations/pin_repository.py` (attach `required_secrets` at cut)
- `context-service/src/routers/providers.py`
- `context-service/src/routers/mcp_servers.py`
- `context-service/src/routers/pins.py`
- `context-service/src/routers/agents.py`
- `context-service/src/routers/secret_requirements.py` (new)
- `context-service/src/main.py` (router include)
- `context-service/src/models/__init__.py` (`SecretReq.description`, `required_secrets` on `AgentPublishRequest`/`LoopDefinition`, `PatchProviderRequest`, `Provider.secret_refs`, validators)
- `context-service/src/git_sync.py`
- `context-service/src/models/artifact_models.py`
- `context-service/src/tools/export_stored_secrets.py` (new)
- `context-service/migrations/059_secret_exports.sql`, `060_secret_refs_rewrite.sql`, `061_secret_literals_gone.sql`
- Tests (all new unless noted):
  - `tests/test_secret_refs.py`
  - `tests/test_provider_secret_refs.py`
  - `tests/test_mcp_secret_refs.py`
  - `tests/test_pin_required_secrets.py`
  - `tests/test_secret_requirements_router.py`
  - `tests/test_export_stored_secrets.py`
  - `tests/test_secret_migrations.py`
  - `tests/test_no_secret_value_in_responses.py`
  - `tests/test_git_registry.py` (modified)

**Failing tests first:**
- `test_ref_round_trips_and_canonicalizes_case`; `test_malformed_ref_is_refused` (`secret://`, `secret://1abc`, `secret://a-b`).
- `test_literal_on_secret_shaped_key_is_refused_naming_the_key_not_the_value`, parametrized over `OPENAI_API_KEY`, `X_TOKEN`, `Authorization`. The assertion checks that the value is **absent** from the error.
- `test_token_shaped_literal_is_refused_on_any_key` (`{"NOTE": "ghp_…36"}`); `test_local_placeholder_is_allowed`; `test_auth_mode_flag_is_not_a_secret` (`FACTORY_AUTH_MODE: ambient_sso`).
- `PUT /providers/{id}` with a literal key returns 422 naming `OPENAI_API_KEY`. A ref is stored and returned as-is, with `secret_refs`.
- `PATCH /providers/{id}` merges: an existing ref survives a PATCH of `OPENAI_HOST`; `null` deletes a key.
- `GET /providers` on a row seeded with a legacy literal (direct SQL) returns a ref placeholder, never the literal (A1, defense in depth).
- `GET /providers/{id}/models` for a keyed provider returns 409 naming the secret; a keyless provider still returns models (stub `httpx`).
- MCP: create with a literal header returns 422; with a ref it is stored; the `***` echo is no longer accepted (422 "send a secret:// reference").
- Pin cut: a closure with a provider ref, a nested loop whose MCP server has a header ref, and an action declaring `GITHUB_TOKEN` produces sorted `required_secrets` with `declared_by`. `GET /pins/{id}` on a pin with a literal planted by direct SQL shows no literal.
- `GET /secret-requirements` aggregates and dedupes by canonical name.
- Export tool:
  - refuses a TTY;
  - writes `UPPER(name)=value` to stdout;
  - stderr carries names only (the test asserts the value is absent from stderr and from caplog);
  - records sha256;
  - is idempotent.
- Migrations (against the test Postgres):
  - 060 rewrites exported values only and leaves a changed value;
  - 060 rewrites nested pin closures;
  - 061 raises listing `provider/hosted OPENAI_API_KEY` while a literal remains, and drops the tables once clean.
- git_sync:
  - `github_read` uses `REGISTRY_GITHUB_TOKEN` and is refused for a non-`github.com` host;
  - `secret_ref` is refused with 422;
  - a failed token read is an error, not a suppressed fallback.
- `test_no_secret_value_in_responses.py`:
  - Seed `SENTINEL = "sentinel-" + uuid4().hex` as a provider literal, an engine-block literal, an MCP header and env literal, and inside a pin closure (direct SQL, simulating rows written around the API).
  - Walk **every** `GET` route in `app.routes`, filling path params from the seeded ids.
  - Assert the sentinel is absent from every body.
  - Assert every GET route is visited or listed in `SKIPPED_ROUTES` with a reason. A new route fails the test until considered (non-vacuity).

**Steps:**
1. Write `secret_refs.py` as contracted, with functions of 15 lines or fewer (`_shaped_like_token` and `_is_secret_key` extracted).
2. Validators:
   - `UpsertProviderRequest` and `PatchProviderRequest` check `env_vars` and every `engines.*.env_vars`;
   - `McpServer` create/update check `env_vars` and `headers`;
   - `AgentPublishRequest`/`LoopDefinition` check the `required_secrets` name grammar and every string in `execution_environment` with `secret_literal_problem`.
   - Each raises `ValueError(problem)`, which FastAPI turns into a 422.
3. `secret_view.present_env` is applied in `row_to_provider`, the MCP response mapper (replacing `_masked`), the pins router response and the agents router (`/agents/{role}`, `/model-binding`). `pin_provider_snapshot` keeps reading raw SQL; this is the one internal reader, and a why-comment says so.
4. `secret_requirements.py` + router; `pin_repository` sets `closure["required_secrets"]` after `snapshot_closure_providers`.
5. `PATCH /providers/{id}` (`provider_repository.patch_provider` uses `env_vars || $patch` then `jsonb_strip_nulls`). Live models and refresh return 409 for keyed providers (P1).
6. Export tool and migration 059.
7. Migration 060. git_sync gets the closed `auth_mode` set and `REGISTRY_GITHUB_TOKEN` (control-plane-own-use, read-only fine-grained PAT, `github.com` only), and the `contextlib.suppress` is removed.
8. Migration 061.

**Commands:**
- `cd context-service && ../.venv/bin/python -m pytest tests/test_secret_refs.py tests/test_provider_secret_refs.py tests/test_mcp_secret_refs.py tests/test_pin_required_secrets.py tests/test_secret_requirements_router.py tests/test_export_stored_secrets.py tests/test_secret_migrations.py tests/test_no_secret_value_in_responses.py tests/test_git_registry.py -q`

### B. Worker secret source, resolution and pre-flight (Python)
**Owns:**
- `factory/secrets/__init__.py`, `factory/secrets/reference.py` (the mirror; the lead seeds it)
- `factory/secrets/source.py` (`SecretSource` Protocol: `names() -> frozenset[str]`, `read(name) -> Result[str]`, `describe() -> str`)
- `factory/secrets/file_sources.py` (`DotenvFileSecretSource`, `DirectorySecretSource`)
- `factory/secrets/env_source.py` (`EnvSecretSource`, pops `FACTORY_SECRET_*`)
- `factory/secrets/chain.py` (`ChainedSecretSource`, `build_worker_secret_source(environ) -> Result[SecretSource]`, and `worker_secret_source()`, a module-level singleton set once at startup)
- `factory/secrets/resolution.py` (`resolve_env(env, source, owner) -> Result[dict[str,str]]`)
- `factory/secrets/preflight.py` (`MissingWorkerSecrets(NonRetryableCycleError)`, `require_run_secrets(closure, source, worker_id) -> None`)
- `factory/pipeline_setup.py` (pre-flight call and sandbox-env resolution; +4 lines, so move `_build_state_from_input` to `factory/state_factory.py` if it passes 199)
- `factory/generic_agent_setup.py` (`resolve_generic_env`: resolve after layering; it is at 197 lines, so extract `_layered_node_env` into `factory/secrets/node_env.py`)
- `factory/nodes/_shared.py` (resolve in `build_role_env`)
- `factory/nodes/score_pull_request_risk.py` (resolve the `role_engine_env` result)
- `factory/runtime_artifacts.py` (`inject_mcp_env` resolves refs inside each server's `env`/`headers` before `json.dumps`)
- `factory/action_secrets.py` (`_SOURCES` replaced by the worker source + `github_token` platform secret; a missing name is now unreachable because pre-flight has run, but stays an Err)
- `factory/agent_workspace/_secret_guard.py` (new, `refuse_unresolved(env)`), `factory/agent_workspace/dispatcher.py` (3 one-line calls)
- `factory/cycle_checkpoint.py` (`serializable_state` drops `provider_env`; 203 lines, a one-word edit to the tuple)
- `factory/cycle_provider_env.py` (delete the ambient fallback at :106)
- `factory/agents/backends/_cli_env.py` (drop ambient credential forwards)
- Tests (all new): `factory/tests/secrets/test_reference.py`, `test_sources.py`, `test_resolution.py`, `test_preflight.py`, `test_secret_guard.py`, `factory/tests/test_pipeline_setup_secrets.py`, `factory/tests/test_mcp_secret_resolution.py`, `factory/tests/test_checkpoint_drops_provider_env.py`, `factory/tests/agent_workspace/test_scrub_covers_resolved_secrets.py`

**Failing tests first:**
- Sources:
  - dotenv file `MODEL_API_KEY=x` satisfies `model_api_key`;
  - directory `/tmp/d/model_api_key` satisfies it, with the trailing newline stripped;
  - `FACTORY_SECRET_MODEL_API_KEY` satisfies it **and is gone from `os.environ` afterwards**;
  - order: file wins over env;
  - an unreadable file is an `Err` naming the path, never an empty source;
  - an unknown `FACTORY_SECRET_SOURCES` entry is an `Err`.
- `resolve_env`:
  - a ref becomes its value;
  - a missing ref is an `Err` naming the secret and the owner;
  - a literal on a secret-shaped key is an `Err` naming the owner and key, never the value (caplog asserts the value is absent).
- `require_run_secrets`:
  - a closure needing `model_api_key` + `github_token` on a worker holding neither raises `MissingWorkerSecrets`, whose message equals the contract line with both names and the worker id;
  - `github_token` counts as present when the worker's GitHub identity is configured (stub `github_app.active_auth_mode`).
- `test_missing_secret_fails_before_any_sandbox`: stub `create_sandbox` to record calls; `initialize_cycle_state` raises `MissingWorkerSecrets`; `create_sandbox` was never called.
- `test_run_cycle_reports_missing_secret_as_setup_failure`: through `run_claimed_cycle` with the `_OrchestratorStub` from `tests/test_cycle_runner.py`, the complete body's error carries the contract line.
- `test_sandbox_env_carries_resolved_value_and_state_carries_ref`: `create_sandbox` receives the value; `state.provider_env["OPENAI_API_KEY"] == "secret://model_api_key"`.
- `test_node_env_resolves_pinned_provider_ref` (generic agent) and `test_role_env_resolves_registry_ref` (role node).
- `test_mcp_header_ref_resolved_in_json` (resolved inside the JSON; the key name is unchanged).
- `test_dispatcher_refuses_unresolved_ref`: `open_interactive_process` with `{"X": "secret://a"}` raises, naming `X`.
- `test_checkpoint_drops_provider_env`.
- `test_scrub_covers_resolved_secrets`: assert `scrub_steps()` still removes `REMOTE_ENV_FILE` and kills engine-stamped processes, and that `pipeline_setup` resolves before `create_sandbox` (so the env file is the only on-disk copy). This pins that the injection path is unchanged.

**Steps:**
1. Write the sources and the chain. `build_worker_secret_source` reads:
   - `FACTORY_SECRETS_FILE` (default `/run/secrets/factory_worker_secrets` when present);
   - `FACTORY_SECRETS_DIR` (default `/run/secrets/factory`, optional);
   - the env prefix.
   It logs at INFO `worker secrets: N names from file,env` and never the names' values.
2. Write `resolve_env` and the guard. Wire the resolution chokepoints: `_provision_sandbox` (`sandbox_env`), `resolve_generic_env`, `build_role_env`, the scorer, and `inject_mcp_env`. Resolution failures raise `NonRetryableCycleError` with the resolution message.
3. Pre-flight goes as the first line of `initialize_cycle_state`: `require_run_secrets(inp.Closure, worker_secret_source(), worker_id())`. The worker id is read via `factory.worker_loop._worker_id`; move it to `factory/worker_identity.py` so `pipeline_setup` does not import the loop.
4. Add agent-declared names to node env and loop-declared names to the sandbox env (Contracts, Declarations).
5. `action_secrets` reads from the source; `github_token` uses `get_installation_token()`.
6. Checkpoint drop (C1).
7. Legacy literal becomes an `Err`; delete the ambient fallback; trim `_SANDBOX_FORWARDED_KEYS` to non-credentials plus `GITHUB_TOKEN`/`GH_TOKEN`.

**Command:** `cd factory && ../.venv/bin/python -m pytest tests/secrets tests/test_pipeline_setup_secrets.py tests/test_mcp_secret_resolution.py tests/test_checkpoint_drops_provider_env.py tests/agent_workspace/test_scrub_covers_resolved_secrets.py tests/test_cycle_runner.py tests/test_action_secrets.py tests/agent_workspace/test_dispatcher_contract.py -q`

### C. Worker readiness and GitHub identity (Python)
**Owns:**
- `factory/secret_readiness.py` (new: `readiness_report(source, worker_id) -> dict`, `report_readiness_loop(api, interval_s)`)
- `factory/cycle_api_client.py` (`report_readiness(body)`)
- `factory/worker_loop.py` (`main` starts the readiness task beside `_orphan_sweep_loop`; `_worker_id` moves to `factory/worker_identity.py`)
- `factory/worker_identity.py` (new)
- `factory/github_app.py` (delete `_fetch_orchestrator_credential` and `_credential_from_orchestrator`; `get_installation_token(identity, repositories=None, permissions=None)`; `warn_if_classic_pat()`)
- `factory/workspace_prep.py` (`collect_sandbox_env(repo)` mints the scoped token with `SANDBOX_TOKEN_PERMISSIONS = {"contents": "write", "metadata": "read", "pull_requests": "write"}`; unverified, see the live check)
- `factory/catalog_nodes/_github_client.py` (`fetch_registry_token` becomes `registry_credential()` from `get_installation_token()`)
- `factory/runtime_artifacts.py` is **not** owned (B owns it); `_fetch_token` keeps calling `_github_client.fetch_registry_token`, so the rename stays inside `_github_client.py` under the old name.
- Tests: `factory/tests/test_secret_readiness.py` (new), `factory/tests/test_github_app.py` (modified), `factory/tests/test_collect_sandbox_env_secrets.py` (modified), `factory/tests/catalog_nodes/test_github_client_registry_token.py` (modified)

**Failing tests first:**
- `test_report_lists_names_never_values`: with a source holding `model_api_key=VALUE`, the body has `secret_names == ["github_token","model_api_key"]` and `"VALUE"` is not in `json.dumps(body)`.
- `test_readiness_loop_reports_at_startup_and_interval` (fake clock; stub client).
- `test_readiness_failure_logs_and_continues`: a 500 from the orchestrator logs a WARNING with the status. The worker keeps running, because readiness is observability, not a run dependency; the why-comment says so.
- `test_app_mode_mints_locally_without_calling_orchestrator` (transport stub: no request to `/api/github/registry-token`).
- `test_sandbox_token_is_scoped_to_the_run_repo`: the mint request body has `{"repositories":["todo-app"],"permissions":{…}}`.
- `test_classic_pat_warns_loudly` (`ghp_` prefix gives a WARNING that names the remedy).
- `test_registry_credential_uses_worker_identity`.

**Steps:**
1. Readiness module + client method + startup task. The `github` block comes from `active_auth_mode()` (env only) and the presence of `GH_TOKEN`.
2. Remove delegation. `get_installation_token` uses PAT or App from the worker env only. Add `repositories`/`permissions` to `_mint_app_token`'s POST body.
3. `collect_sandbox_env(repo)` gets the repo from `inp.Repo` via its caller in `pipeline_setup` (B owns that call site: add the argument when wiring step 2 of stream B; coordinate the signature through the contract commit, where the lead adds `repo: str | None = None`).
4. GHCR and docker-build credential from the worker identity.
5. An optional worker-side provider probe. The readiness body gains `provider_checks: [{"provider_id","status":"ok|unauthorized|unreachable"}]` from `GET {base_url}/v1/models` with the resolved key, for providers whose refs the worker holds. This is the replacement for "test the key".

**Command:** `cd factory && ../.venv/bin/python -m pytest tests/test_secret_readiness.py tests/test_github_app.py tests/test_collect_sandbox_env_secrets.py tests/catalog_nodes/test_github_client_registry_token.py tests/test_worker_loop.py -q`

### D. Orchestrator readiness (C#)
**Owns:**
- `orchestrator/src/FactoryOrchestrator.Core/Execution/WorkerSecretReadiness.cs` (new: `record WorkerSecretReadiness(string WorkerId, IReadOnlyList<string> SecretNames, string? GitHubMode, IReadOnlyList<string> Sources, DateTimeOffset ReportedAt)`, and `static Result<WorkerSecretReadiness> Validate(...)` with name grammar R2 and token-shape refusal, pure)
- `orchestrator/src/FactoryOrchestrator.Core/Interfaces/IWorkerReadinessStore.cs` (new: `Task UpsertAsync(WorkerSecretReadiness r, CancellationToken ct)`, `Task<IReadOnlyList<WorkerSecretReadiness>> ListAsync(CancellationToken ct)`)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Persistence/WorkerReadinessStore.cs` (new; the upsert also prunes rows older than 24 h)
- `orchestrator/src/FactoryOrchestrator.Application/Worker/ReportWorkerReadiness.cs` (new)
- `orchestrator/src/FactoryOrchestrator.Application/Workers/ListWorkerReadiness.cs` (new; computes `Stale` from `TimeProvider`, threshold 3 min)
- `orchestrator/src/FactoryOrchestrator.Api/Controllers/WorkerReadinessController.cs` (new; both routes, ApiKey auth, entry log per ORCH-API-R012)
- `orchestrator/src/FactoryOrchestrator.Api/Program.cs` (DI for D, and on E's behalf the removal of `Program.cs:346`)
- Tests (all new): `Unit/Worker/WorkerSecretReadinessTests.cs`, `Unit/Worker/ReportWorkerReadinessHandlerTests.cs`, `Unit/Workers/ListWorkerReadinessTests.cs`, `Integration/WorkerReadinessStoreTests.cs`, `Integration/WorkerReadinessEndpointTests.cs`, `Integration/NoSecretValueInResponsesTests.cs`

**Failing tests first:**
- `Validate_RefusesInvalidName`, `Validate_RefusesTokenShapedName` (a 40-char `ghp_…` as a "name"), `Validate_RefusesMoreThan256Names`.
- `Report_UpsertsByWorkerId` (a second report replaces the first).
- `List_MarksReportsOlderThanThreeMinutesStale` (fake `TimeProvider`).
- Endpoint: PUT returns 204; a bad body returns 400 `invalid_request`; no API key returns 401; GET returns camelCase.
- `NoSecretValueInResponsesTests`:
  - Set the env `GITHUB_TOKEN` and `JIRA_API_TOKEN` to sentinels on the fixture.
  - Seed `factory_settings['github.factory_token']` and `run_cycles.state_json.provider_env.OPENAI_API_KEY` with sentinels.
  - Enumerate every GET endpoint from `EndpointDataSource`, filling route values from seeded ids.
  - Assert no sentinel appears in any body.
  - Assert `POST /api/github/registry-token` returns 404 (the route is deleted, there is no 410 phase).
  - Use `SKIPPED_ROUTES` with reasons for websockets and hubs.

**Steps:**
1. Write the Core record, port, store, handlers, controller and DI.
2. Assert the registry-token route is 404.

**Commands:**
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Unit --filter "FullyQualifiedName~WorkerSecretReadiness|FullyQualifiedName~ReportWorkerReadiness|FullyQualifiedName~ListWorkerReadiness"`
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Integration --filter "FullyQualifiedName~WorkerReadiness|FullyQualifiedName~NoSecretValueInResponses"` (needs Docker)

### E. Orchestrator GitHub surface and helper sessions (C#)
**Owns:**
- `orchestrator/src/FactoryOrchestrator.Api/Controllers/GitHubController.cs` (`MintRegistryToken` route deleted)
- `orchestrator/src/FactoryOrchestrator.Api/Services/GitHubService.cs`, `Services/GitHubRegistryCredentialService.cs` (delete), `Core/.../GitHubApiModels.cs` (`RegistryCredential`)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Process/HelperProviderEnv.cs` (new: `static Result<IReadOnlyDictionary<string,string>> ForHelper(IReadOnlyDictionary<string,string> envVars, string providerId)`, which fails naming the secret when any value starts with `secret://`)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Process/TerminalSessionFactory.cs` (use `HelperProviderEnv`; delete the PEM block at :196-214)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Pi/ProcessPiLauncher.cs` (delete `AppendDockerGitHubPem`; stop forwarding the key)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Process/ProcessEnvironmentForwarder.cs` (forward the owner and App id only; no key or key path)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Process/PiModelsJsonBuilder.cs` (take env from `HelperProviderEnv`)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/ConversationProcessManager.cs` (surface the refusal as the session error)
- `Api/Controllers/SettingsController.cs`, `Api/Controllers/SettingsContracts.cs`, `Api/Services/GitHubAuthChangeGate.cs`, `Infrastructure/GitHub/GitHubAppTokenProvider.cs` (remove `ConfigureRuntimeOverride`/custom PAT; `HasCustomPat` goes from `IGitHubAppTokenProvider`), `Core/Interfaces/IGitHubAppTokenProvider.cs`; `github-actions` settings read `FACTORY_GITHUB_ACTIONS_TOKEN` from config
- Tests:
  - `Unit/Process/HelperProviderEnvTests.cs` (new)
  - `Unit/Process/TerminalSessionEnvTests.cs` (new or extended)
  - `Unit/Pi/ProcessPiLauncherEnvTests.cs`
  - `Unit/GitHub/RegistryTokenTests.cs`, `PatModeRegistryTokenTests.cs` (deleted with the route)
  - `Unit/Api/GitHubAuthSettingsTests.cs`

**Failing tests first:**
- `ForHelper_PassesKeylessProvider` (`OPENAI_API_KEY=local`).
- `ForHelper_RefusesRefNamingSecret` (the message contains `model_api_key` and "held by workers").
- `TerminalDockerArgs_NeverContainPrivateKey`: build the args with `GITHUB_APP_PRIVATE_KEY_PATH` pointing at a temp PEM; no argument contains `BEGIN` or `GITHUB_APP_PRIVATE_KEY`.
- `PiLauncherDockerArgs_NeverContainPrivateKey` (same).
- `RegistryToken_Route_Is_404`.
- `PutGitHubAuth_WithPat_Is404` or the route removed; `GetGitHubAuth_ReportsEnvModeOnly`.

**Steps:**
1. `HelperProviderEnv` + call sites; PEM removal (the F-09 partial fix).
2. Delete registry-token. Update both e2e specs (`frontend/e2e/04…:692`, `05…:704`) to assert 404; F owns the frontend tree, so E sends F a one-line patch, and the lead merges it.
3. Delete the route and service; remove the runtime PAT/mode override; settings read env only; migration 68 (lead).

**Commands:**
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Unit --filter "FullyQualifiedName~HelperProviderEnv|FullyQualifiedName~TerminalSession|FullyQualifiedName~ProcessPiLauncher|FullyQualifiedName~RegistryToken|FullyQualifiedName~GitHubAuthSettings"`

### F. Studio (frontend)
**Owns:**
- `frontend/src/core/platformTypes.ts` (`Provider.secret_refs`)
- `frontend/src/core/secretReadiness.ts` (new, pure: `readinessMatrix(requirements, workers, now) -> Row[]`, `Row = {name, declaredBy, cells: {workerId, state: 'present'|'missing'|'stale'}[]}`)
- `frontend/src/api/orchestratorApi.ts` (`listWorkerReadiness`)
- `frontend/src/api/contextPlatformApi.ts` (`listSecretRequirements`; delete the `***` comment and behavior at :30)
- `frontend/src/state/storeTypes.ts`, `frontend/src/state/storeHarnessActions.ts`
- `frontend/src/calm-studio/settings/WorkerSecretsCard.tsx` (new)
- `frontend/src/calm-studio/settings/SettingsWorkspace.tsx` (mount)
- `frontend/src/calm-studio/settings/ProvidersCard.tsx` (show `secret_refs` as `OPENAI_API_KEY ← model_api_key`)
- `frontend/src/calm-studio/registry/mcpFormModel.ts` (header and env values must be `secret://name`; inline validation)
- `frontend/src/calm-studio/settings/GitHubSettingsCard.tsx` (read-only status), `PatOverrideForm.tsx` (delete), `frontend/src/api/harnessApi.ts`, `frontend/src/core/harnessTypes.ts`
- `frontend/e2e/04-…spec.ts`, `05-…spec.ts` (the registry-token lines only)
- Tests: `src/core/__tests__/secretReadiness.test.ts`, `src/calm-studio/settings/__tests__/WorkerSecretsCard.test.tsx` (new), `src/calm-studio/registry/__tests__/mcpFormModel.test.ts`, `src/__tests__/orchestratorApi.test.ts`

**Failing tests first:**
- The matrix marks `model_api_key` present on `factory-worker-1` and missing on `factory-worker-2`, and a report 4 minutes old is stale.
- The card renders `model_api_key ✓ factory-worker-1` / `✗ missing`, lists `declared by provider hosted (OPENAI_API_KEY)`, and shows the fix line (`add MODEL_API_KEY=… to the worker secrets file`).
- No workers reporting gives the empty state "No worker has reported yet. Start the worker; it reports at startup."
- The MCP form refuses `Authorization: Bearer abc` with "use secret://<name>".
- The Providers card shows the ref and never an input for a key value.

**Rules:** no `fetch` and no `src/api` import in `calm-studio`; no native `<select>` (ChoiceSelect); every file 200 lines or fewer.

**Command:** `cd frontend && npx vitest run src/core/__tests__/secretReadiness.test.ts src/calm-studio/settings/__tests__/WorkerSecretsCard.test.tsx src/calm-studio/registry/__tests__/mcpFormModel.test.ts src/__tests__/orchestratorApi.test.ts && npm run typecheck`

### G. SDK (`factory` CLI)
**Owns:**
- `sdk/src/factory_sdk/provider_setup.py` (PATCH with `{"base_url", "env_vars": {"OPENAI_HOST", "OPENAI_BASE_URL"}}`; delete `_get_provider` and `_UPSERT_FIELDS`)
- `sdk/src/factory_sdk/init_env.py` (create `~/.software-factory/worker-secrets.env` 0600 if absent and never overwrite it, even with `--force`; write `FACTORY_SECRETS_FILE`; add the `--secrets-file-only` path; stop writing `OPENAI_API_KEY` anywhere)
- `sdk/src/factory_sdk/cli.py` (`init --secrets-file-only`; a new `secret-ref` command group: `factory provider set-secret <provider> <ENV_KEY> <name>`, which PATCHes `{"env_vars":{ENV_KEY:"secret://name"}}`)
- `sdk/src/factory_sdk/doctor_worker_secrets.py` (new doctor check `worker_secrets`: requirements versus readiness, names only; `secret_literals`: any provider `secret_refs` mismatch, from the context-service 409/422 surface)
- `sdk/src/factory_sdk/doctor.py` (register the check)
- Tests: `sdk/tests/test_cli_setup_provider.py` (modified), `sdk/tests/test_cli_init.py` (modified), `sdk/tests/test_doctor_worker_secrets.py` (new)

**Failing tests first:**
- `test_setup_provider_never_reads_env_vars`: the stub client records requests; there is no `GET /providers/{id}`; there is one `PATCH` whose body has only the URL keys.
- `test_init_creates_secrets_file_0600_and_never_overwrites` (run twice with `--force`; the content survives).
- `test_init_writes_secrets_file_path_to_root_env`.
- `test_doctor_names_missing_secret_and_worker`.

**Command:** `cd sdk && ../.venv/bin/python -m pytest tests/test_cli_setup_provider.py tests/test_cli_init.py tests/test_doctor_worker_secrets.py -q`

### H. Compose, docs and guardrails
**Owns:**
- `docker-compose.yml`:
  - worker: `FACTORY_WORKER_ID`, a `secrets:` entry, and in dropping `OPENAI_API_KEY` from any worker env;
  - context-service: `REGISTRY_GITHUB_TOKEN`;
  - top-level `secrets: factory_worker_secrets: file: ${FACTORY_SECRETS_FILE}`.
- `docker-compose.e2e.yml` (a throwaway secrets file for e2e)
- `.env.example` (`FACTORY_SECRETS_FILE`, `REGISTRY_GITHUB_TOKEN`, `FACTORY_GITHUB_ACTIONS_TOKEN`), `factory/.env.example` (delete `OPENAI_API_KEY`; add a comment pointing at the secrets file)
- `docs/getting-started.md`: "GitHub access" (worker identity, fine-grained PAT, App token scoping), "2. Configure `.env`", "5. Choose a provider and model" (hosted provider: `factory provider set-secret hosted OPENAI_API_KEY model_api_key` and the file line), a new "Secrets" section (the Codespaces analogy, the three sources, the readiness card, the pre-flight error), "Upgrading" (the operator procedure)
- `.semgrep/factory/secret-custody.yaml` (new):
  - `FACTORY-SECRETS-R001`: `os.environ` access with a `FACTORY_SECRET_` literal outside `factory/secrets/`;
  - `FACTORY-SECRETS-R002`: the string `registry-token` anywhere in `factory/` or `context-service/src/`.
- `.semgrep/migrations/no-literal-secrets.yaml` (new):
  - `MIG-SECRETS-R001`: in `context-service/migrations/**/*.sql`, `context-service/src/seed_data/**/*.json` and `starter-kit/**/*.json`, a `"…_(KEY|TOKEN|SECRET|PASSWORD)": "<value>"` pair whose value is neither `secret://…` nor `local`. Exclude migrations ≤ 058 by path (historic, rewritten by 060).
- `.semgrep/orchestrator/security.yaml` (add `ORCH-SEC-R020`: `GITHUB_APP_PRIVATE_KEY` in `Infrastructure/Process/**` and `Infrastructure/Pi/**`)
- `.semgrep/context-service/no-direct-secret-db-access.yaml` (narrow the regex so `required_secrets` and `secret_exports` in `src/tools/export_stored_secrets.py` are not false positives; explain in the rule message)
- `scripts/tests/test_guardrail_rules_fire.py` (planted violations for each new rule)
- `scripts/tests/test_docker_contexts_exclude_secrets.py` (add a planted `factory/worker-secrets.env` and assert it is excluded, or assert the compose default path is outside every context)
- `scripts/sweep_secret_values.py` (new, for the live check; it reads the values from the secrets file locally and prints names only)
- `scripts/gates/mirrored_sources.txt` (lead, contract commit)

**Failing tests first:** a planted violation per new rule; non-vacuity in `test_no_vacuous_semgrep_packs.py` picks up the new packs automatically; `test_compose_renders_with_env_example.py` still passes with the new `secrets:` block.

**Commands:** `./scripts/suites/guardrails.sh`; `.venv/bin/python -m pytest scripts/tests/test_guardrail_rules_fire.py scripts/tests/test_compose_renders_with_env_example.py scripts/tests/test_docker_contexts_exclude_secrets.py -q`

## Integration (lead)

**Merge order (single release):** contract commit, then B, A, D, H, C, G, E, F; then the lead's final check. B precedes C because readiness reads B's source. A precedes E and F because Studio and the helper refusal read A's refs and requirements. D precedes F because Studio reads D's readiness route.

**Full suites, once each, by the integrator:**
- `./scripts/suites/factory.sh`, `./scripts/suites/context-service.sh`, `./scripts/suites/sdk.sh`
- `dotnet build orchestrator/FactoryOrchestrator.sln` (Semgrep pre-build gate), then `./scripts/suites/orchestrator-unit.sh`
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Integration --filter "FullyQualifiedName~WorkerReadiness|FullyQualifiedName~NoSecretValueInResponses|FullyQualifiedName~MigrationTests|FullyQualifiedName~CycleLeaseRepositoryTests"`
- `cd frontend && npm run typecheck && npm test && npm run build`
- `./scripts/suites/guardrails.sh`

**Gates:**
- Commit through `scripts/hooks/pre-commit`; never `SKIP_SEMGREP`.
- New files are 200 lines or fewer; functions 15 lines or fewer.
- No vendor names in code: test fixtures use `hosted`, `model_api_key`, `OPENAI_API_KEY` (already a generic wire key in this codebase). No vendor name appears in a new identifier.

## Live verification (the box)

Precondition: the owner supplies a hosted, OpenAI-compatible endpoint and key and approves the spend. Per the standing rule, roles are never swapped to the CLI provider; this check binds one agent of a one-agent loop to a provider named `hosted` and restores the binding after.

1. **Deploy (owner-approved maintenance window only):**
   - run the operator procedure above (steps 1-6);
   - recreate the worker: `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d factory-worker` (picks up the `secrets:` mount).
2. **Custody checks:**
   - `docker compose exec factory-worker sh -c 'env | grep -c FACTORY_SECRET_ || true'` prints `0`, which proves S2;
   - `GET http://localhost:5085/api/workers/readiness` lists names only; Studio shows every name present on `factory-worker-1`;
   - a one-off count of providers whose `env_vars::text` holds a non-ref secret-shaped value prints `0` (061 already refused boot otherwise).
5. **Hosted run:**
   - `factory provider set-secret hosted OPENAI_API_KEY model_api_key`;
   - put `MODEL_API_KEY=<key>` in the secrets file **only** (not `factory/.env`, not root `.env`) and restart the worker;
   - requeue a small task: `POST http://localhost:5085/api/tasks/{id}/requeue`;
   - the run completes. Worker logs show `worker secrets: N names from file` and no startup refusal.
6. **Negative:**
   - remove the line, restart the worker, requeue;
   - the run fails within seconds with the contract line naming `model_api_key` and `factory-worker-1`;
   - `docker ps --filter label=factory.run` shows no sandbox was created; Studio shows ✗.
   - Restore the line.
7. **Llama control:** a run on `local-llama` (`OPENAI_API_KEY: local`) completes unchanged.
8. **Sandbox token scope:**
   - during a run, `docker exec <sandbox> sh -c 'curl -s -H "Authorization: Bearer $GITHUB_TOKEN" https://api.github.com/installation/repositories | jq .total_count'` prints `1`;
   - a push from the run succeeds. If the push fails with 403, widen `SANDBOX_TOKEN_PERMISSIONS` and record which one was needed.
9. **API sweep:** `.venv/bin/python scripts/sweep_secret_values.py --secrets-file ~/.software-factory/worker-secrets.env --orchestrator http://localhost:5085 --context http://localhost:8090 --ui http://localhost:3000`.
   - It walks the OpenAPI of context-service and the orchestrator's GET routes (via `/swagger/v1/swagger.json` if exposed, else a route list checked into the script), plus the UI proxy paths.
   - It also POSTs `/api/github/registry-token` (expects 404) and `/api/worker/cycles/claim` with a probe worker id when the queue is empty (204).
   - Expected: `OK: <n> responses, 0 contained any of <k> secret values`. A hit prints `LEAK <route> contains <SECRET NAME>`, never the value.
10. **Codespaces (optional):** a Codespaces run with `keep_sandbox_on_failure` ends failed. `gh codespace ssh -c <name> -- 'test -e /tmp/.factory_env; echo $?; env | grep -c MODEL_API_KEY'` prints `1` and `0`.

## Security findings: closed, shrunk, remaining

| Finding | Effect | What remains |
|---|---|---|
| **F-08** Credentials stored and returned in plaintext | **Closed for custody**: provider and MCP values leave context-service and pins; registry-token stops returning the PAT; `provider_env` leaves run history; the PAT and factory-token rows leave the DB | Raw webhook payloads in `webhook_events` (not credentials). The orchestrator's own env-held secrets are at rest in `.env` files (host custody) |
| **F-07** Stored credentials sent to caller-chosen URLs | **Closed** for providers (no key to send; 409) and MCP (no `***` restore; no stored value); **closed** for `secret_ref` (removed); **shrunk** for `github_token` sync (its own read-only token, `github.com` only) | External-plugin fetches still go to caller-chosen URLs without credentials (F-23-class blind SSRF) |
| **F-02** Studio port is an unauthenticated admin API | **Shrunk**: the one-request credential thefts (registry-token, `GET /providers`, `GET /pins`) are gone | Still needs the `127.0.0.1` bind, the login and the end of nginx key injection; run start, MCP stdio and terminal remain open |
| **F-04** Broad credentials in the sandbox | **Shrunk**: the sandbox GitHub token is repo-scoped and short-lived in App mode; a classic PAT warns | The provider key and Langfuse secret are still in the sandbox env; no author allowlist on triggers; PAT mode is still a long-lived token |
| **F-01** Secrets baked into images | **Guarded**: the new secrets file defaults outside every build context (test added); published artifacts cannot carry literals (publish refusal + Semgrep) | Rotation of everything that was in `factory/.env` (owner action) |
| **F-09** Terminal agent container | **Shrunk**: the App PEM no longer goes into helper containers | The read-write `factory/` mount and `--network=host` remain |
| **F-06** MCP stdio RCE in context-service | **Shrunk** slightly: the context-service env no longer holds provider or MCP values | Stdio discovery itself remains |
| F-10, F-11, F-03 | Untouched | Separate fixes |

## Effort estimate

| Stream | Agent-days |
|---|---|
| Contracts + migrations (lead) | 1 |
| A Context-service | 3 |
| B Worker source / resolution / pre-flight | 3 |
| C Worker readiness + GitHub identity | 1.5 |
| D Orchestrator readiness + sweep test | 2 |
| E Orchestrator GitHub surface + helpers | 2 |
| F Studio | 1.5 |
| G SDK | 1 |
| H Compose / docs / guardrails | 1.5 |
| Integration + live checks (one release) | 1.5 |
| **Total** | **~18.5 agent-days; ~5–6 working days elapsed with the streams in parallel, plus the operator export between A and B** |

## Risks and cut lines

**Risks:**
- **A multi-worker setup without claim routing (W3)** fails runs on a worker that lacks a secret, even if another worker has it. The error names the worker, so the fix is obvious, but the run is lost.
- **The 060 pin rewrite leaves `content_hash` stale.** Verified today that nothing re-checks it. A future integrity check would flag every pre-060 pin, so record the migration number in the pin's audit trail.
- **The Codespaces env file holds resolved values for the run's life.** This is unchanged from today, and the scrub covers it. Values reach a GitHub-hosted VM by design (F-21).
- **The scoped sandbox token's permissions are unverified.** Live check 8 settles them.
- **Studio loses the runtime PAT/mode swap here.** Decided: Q1 yes.
- **Helper sessions on a hosted provider stop working (H1)** until helpers move to the worker (Q2).

**Cut order if time runs short:**
1. The worker-side provider probe (C step 5).
2. The `factory provider set-secret` sugar (G); the docs show the `curl -X PATCH` instead.
3. The MCP form validation in Studio (F); the API still refuses literals.
4. The Studio PAT/mode-swap removal (E, F) is not cuttable: Q1 is decided yes.

**Never cut:**
- pre-flight before sandbox;
- the 060 hash-matched rewrite and 061's refusal to boot;
- publish-time literal refusal;
- both no-secret-in-responses tests;
- the export tool's TTY refusal.

## Open questions for the owner
- **Q1.** Remove the Studio PAT override and runtime GitHub mode swap (G3)? Recommended: yes.
- **Q2.** Helper (Terminal/Copilot) sessions on keyed providers: refuse until they move to the worker (H1, recommended), or allow an orchestrator-env exception?
- **Q3.** Is a separate "worker" GitHub App the documented multi-host setup (G1)?
- **Q4.** Add claim routing by readiness now or later (W3)?
- **Q5.** Generated names (`hosted_openai_api_key`) versus renaming to `model_api_key` during the operator step (M2)?
- **Q6.** Ship the worker-side provider probe in v1 as the "test the key" replacement, or start with names only?

### Critical files for implementation
- factory/pipeline_setup.py
- factory/provider_env_records.py
- context-service/src/implementations/pin_provider_snapshot.py
- context-service/src/routers/providers.py
- orchestrator/src/FactoryOrchestrator.Api/Controllers/GitHubController.cs
- factory/github_app.py
