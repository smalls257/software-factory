# Plan: keep the Codespace on failure (Phase A)

Save as `docs/plans/keep-codespace-on-failure.md` (`docs/plans/` does not exist yet). All paths are relative to the repository root, branch `feat/todo-showcase`.

Nothing here has been run; the plan is grounded in reading the code. Three things in it are unverified and the live check must confirm them: the release token type, the `watch_health@1` failure recipe, and display-name uniqueness on GitHub.

## Findings that shape the design

- **Completion is sent before teardown.** `_finish_cycle` in `factory/cycle_runner.py` calls `api.complete(...)`; the sandbox is destroyed later in the `finally` of `run_claimed_cycle`. Keep must therefore be decided and marked before `complete`.
- **A failed cycle is not always a failed run.** The orchestrator decides (`CycleCompletionPlanner`), and `complete` answers `{"decision","next_cycle","final_status","reason"}`. The worker keeps only when the answer is `stop` + `failed`.
- **"Ends asking for help" is already a failed outcome.** `catalog_nodes/ask_for_help.py` sets `state.error`, so `outcome == "failed"` covers both cases.
- **The param already reaches the worker.** `pin_resolver.resolve_closure` passes `bound_params` through whole, and `claim_to_cycle_input` exposes them as `inp.BoundParams`.
- **Several files are at the size cap.** `codespaces.py` 197, `dispatcher.py` 197, `pipeline_setup.py` 196, `cycle_checkpoint.py` 203, `cycle_runner.py` 216. New logic goes in new modules.
- **The sweeper only sees `factory-run-*` display names.** A renamed Codespace is skipped automatically; deleting it after expiry is the new code.
- **`GET /api/runs/{id}` serialises `Core.Models.Run` in camelCase.** Its columns come from `RunRepository.RunColumns`.
- **`DELETE /user/codespaces/{name}` is a user endpoint.** I believe an App installation token cannot call it, so release uses `IGitHubAppTokenProvider.ResolvePatToken()` and reports a missing personal token as a failure.
- **Next migration is 65**, in `Migrations.cs` `GetMigrations()`.

## Decisions

| Decision | Violation it prevents |
|---|---|
| Rename first, then `complete`, then hand over only on `stop`/`failed`. Any other answer, or an exception, falls through to the existing destroy. | Silent Fallback: the run record can never claim a kept sandbox that was deleted, and nothing is kept without a record that can release it. |
| Local/Docker is a logged no-op, not an error. The worker logs a WARNING with `run_id` and sends `kept_sandbox: null`. | Silent Fallback: nothing claims a kept sandbox. An error would fail runs over a debugging preference and break every trigger that binds the setting when `sandbox.default_mode` changes. |
| A failed keep in Codespaces mode appends `sandbox was not kept: <reason>` to the run error (same shape as `cycle_crash.py`). An unusable param value takes the same path. | Black Box. |
| Marker carries expiry and a run-id prefix in the display name. | Distributed Monolith: the sweeper needs no orchestrator lookup. |
| The keep rule is a pure function in Core (`KeptSandbox.ForRunEnd`). | Infected Core. |
| Release returns a typed outcome. GitHub answers 404 for a deleted Codespace and for one owned by another account, so a 404 is `already_gone` (record cleared) only after the recorded expiry; before it, release is refused with 502 and the record stays. | Silent Fallback: a wrong-account token must not erase the only handle on a live, billing Codespace. |
| Release deletes only a Codespace whose display name is this run's kept marker (`kept-until-<expiry>-<run8>`), checked by a GET first; ingest accepts only a safe-path-segment name and an expiry within 48h; `keep_sandbox_on_failure` binds only to a literal JSON boolean. | Infected Core at the trust boundary: the worker-reported name must not steer a PAT delete at an unrelated Codespace. |
| The stop response carries `kept_sandbox_recorded` (true stored, false not stored, absent when nothing was reported); on false the worker destroys the Codespace itself. | Silent Fallback: a run that already ended drops the record, so nothing else would ever release it. |
| Keep logic lives in new modules (`cycle_sandbox_keep.py`, `_codespaces_keep.py`, `kept_sandbox.py`). | God Method / God Class at module scale. |
| The env file `/tmp/.factory_env` is removed before a Codespace is handed over. This is my addition; veto before fan-out if unwanted. | Leaky Narrative: factory credentials would otherwise leave with the sandbox. |

Never kept: successful runs, gate suspensions, cancels, lost leases, setup failures (no sandbox survives setup).

## Contracts (lead, minute 0–5, one commit before fan-out)

**Run param**
```
name:     keep_sandbox_on_failure
accepted: JSON true/false, or the strings "true"/"false" (trimmed, case-insensitive)
absent/null/false -> not requested; anything else -> reported in the run error, sandbox not kept
set via:  POST /api/runs  {"params": {"keep_sandbox_on_failure": true}}  or a trigger binding literal
```

**Display-name marker**
```
kept-until-<YYYYMMDDTHHMMSSZ>-<first 8 hex of run id>     (36 chars, limit 48)
regex: ^kept-until-(\d{8}T\d{6}Z)-([0-9a-f]{8})$
KEEP_HOURS = 24        RETENTION_PERIOD = "24h"
expiry = now(UTC, microsecond=0) + 24h; the marker timestamp equals expires_at
```
A name that starts with `kept-until-` but does not match the regex is not ours and is never touched.

**Cycle result** (`POST /api/worker/cycles/{run}/{cycle}/complete`, new key, always sent)
```json
"kept_sandbox": {"name": "octo-factory-abc123", "expires_at": "2026-12-18T14:30:00Z"}
"kept_sandbox": null
```
`expires_at` is `%Y-%m-%dT%H:%M:%SZ`. The orchestrator stores it only when the run ends `failed`.

**DB (migration 65, lead writes it)**
```csharp
(65, """
    -- The sandbox a failed run left for a person to take over, and when it is deleted.
    -- Both NULL means nothing is kept; release clears both.
    ALTER TABLE runs ADD COLUMN IF NOT EXISTS kept_sandbox_name TEXT NULL;
    ALTER TABLE runs ADD COLUMN IF NOT EXISTS kept_sandbox_expires_at TIMESTAMPTZ NULL;
    """),
```

**C# shared type (lead writes `orchestrator/src/FactoryOrchestrator.Core/Execution/KeptSandbox.cs`)**
```csharp
public sealed record KeptSandbox(string Name, DateTimeOffset ExpiresAt)
{
    /// The worker reports what it marked; only a run that ended failed keeps it.
    public static KeptSandbox? ForRunEnd(RunStatus finalStatus, KeptSandbox? reported) =>
        finalStatus == RunStatus.Failed ? reported : null;
}
```

**Run API** (`GET /api/runs/{id}` and the list)
```json
"keptSandboxName": "octo-factory-abc123",
"keptSandboxExpiresAt": "2026-12-18T14:30:00+00:00"
```
Both are null when nothing is kept. The frontend parses with `Date.parse` only.

**Release endpoint** `POST /api/runs/{id}/release-kept-sandbox`, no body
```
200 {"outcome":"released","name":"<codespace>"}       deleted on GitHub, fields cleared
200 {"outcome":"already_gone","name":"<codespace>"}   GitHub answered 404 after the recorded expiry, fields cleared
502 {"detail":"..."}                                   GitHub answered 404 before the expiry (gone, or the token is another account's); record kept
404                                                    run not found
409 {"detail":"run <id> has no kept sandbox"}
502 {"detail":"..."}                                   GitHub refused, unreachable, or no personal token; fields unchanged
```

**Python port (lead writes `factory/agent_workspace/kept_sandbox.py` in full)**
```python
KEEP_PARAM = "keep_sandbox_on_failure"

@dataclass(frozen=True)
class KeptSandbox:
    name: str
    expires_at: datetime  # timezone-aware UTC, whole seconds

def can_keep_sandbox() -> bool:
    return hasattr(dispatcher._backend(), "keep_sandbox")

def keep_sandbox(sandbox_id: str, run_id: str) -> Result[KeptSandbox]:
    keep = getattr(dispatcher._backend(), "keep_sandbox", None)
    if keep is None:
        return Err(f"sandbox mode {dispatcher._sandbox_mode()!r} cannot keep a sandbox")
    return keep(sandbox_id, run_id)
```
The module docstring says why only Codespaces defines the hook: Local and Docker sandboxes live on the worker host, so there is nothing a developer can connect to. It follows the optional-hook pattern of `dispatcher.resolve_toolchains` and sits outside `dispatcher.py` because that file is at the cap.

**Working trees.** C# streams A, D and E each get their own git worktree off the contract commit, because concurrent `dotnet build` in one tree collides. B, C and F work in the main tree; their files are disjoint and `frontend/node_modules` is there. In a worktree, Python is `.venv/bin/python`.

## Workstreams

### A. Run setting (C# Core + context-service)
**Owns (nobody else touches):**
- `orchestrator/src/FactoryOrchestrator.Core/Execution/PlacementSettings.cs`
- `orchestrator/src/FactoryOrchestrator.Core/Attachments/BindingValidator.cs`
- `context-service/src/core/engines.py`
- `context-service/src/core/pin_resolver.py` (docstring of `ReservedSlotName` only)
- `orchestrator/tests/FactoryOrchestrator.Tests.Unit/Attachments/BindingValidatorTests.cs`
- `context-service/tests/test_loop_reserved_slots.py`
- `docs/getting-started.md` ("Sandbox modes" section)

**Failing tests first:**
- `BindingPlacementTheLoopCannotDeclare_IsAccepted`: add a case binding `keep_sandbox_on_failure` to a JSON `true` literal.
- `test_a_reserved_slot_name_is_refused_naming_the_slot`: add `"keep_sandbox_on_failure"` to the `name` parametrize.

**Steps:**
1. Add `PlacementParams.KeepSandboxOnFailure = "keep_sandbox_on_failure"`.
2. Add it to `PlacementOwnedByRun`.
3. Add it to `RESERVED_RUN_PARAMS`.
4. Add a docs paragraph: what the setting does, Codespaces only and why, 24h expiry, the connect command.

**Commands:**
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Unit --filter "FullyQualifiedName~BindingValidatorTests"`
- `cd context-service && ../.venv/bin/python -m pytest tests/test_loop_reserved_slots.py -q`

### B. Codespaces adapter (Python)
**Owns:**
- `factory/agent_workspace/codespaces.py`
- `factory/agent_workspace/_codespaces_keep.py` (new)
- `factory/agent_workspace/_codespaces_ready.py` (only if the escape hatch below is needed)
- `factory/tests/agent_workspace/test_codespaces.py`
- `factory/tests/agent_workspace/test_codespaces_keep.py` (new)

Read-only: `kept_sandbox.py`.

**Failing tests first** (argv-boundary style; give `GhStub` an `_edit` verb and `edit_result`):
- `test_create_builds_the_documented_gh_create_argv`: update to expect `"--retention-period", "24h"`.
- `test_keep_renames_the_codespace_to_the_expiry_marker`: `edit` argv is `["gh","codespace","edit","-c",NAME,"--display-name","kept-until-…-0b6f1c1e"]`; returns `Ok(KeptSandbox)` whose `expires_at` matches the marker.
- `test_keep_removes_the_env_file_before_handing_over`: an ssh call removing `/tmp/.factory_env` precedes the edit.
- `test_keep_reports_a_failed_rename`: `edit` rc 1 gives `Err` containing the stderr.
- `test_marker_round_trips` and `test_a_lookalike_name_is_not_a_marker`.
- `test_sweep_leaves_a_kept_codespace_alone_until_it_expires`.
- `test_sweep_deletes_a_kept_codespace_after_expiry`.
- `test_sweep_never_touches_an_unparseable_kept_name`.

**Steps:**
1. `_codespaces_keep.py` holds `KEEP_HOURS`, `RETENTION_PERIOD`, `kept_display_name(run_id, expires_at)`, `kept_until(display_name) -> datetime | None`, `expired_kept(codespaces, now)` and `keep_sandbox(sandbox_id, run_id, now=None) -> Result[KeptSandbox]`.
2. `keep_sandbox` removes the env file through `exec_in_sandbox`, then renames through `_gh`. Either failure returns `Err` and logs at ERROR with `run_id` in `extra={}`.
3. In `codespaces.py`: add `"--retention-period", RETENTION_PERIOD` on the existing create argv line; import and export `keep_sandbox`; make the sweep also destroy `expired_kept(...)`.
4. Keep `_registry` and `sweep_orphaned_sandboxes` in `codespaces.py`; existing tests monkeypatch them there.
5. `codespaces.py` must end at 199 lines or fewer. If it does not fit, move `verify_codespaces_cli_auth` to `_codespaces_ready.py` and re-import it.

**Command:** `cd factory && ../.venv/bin/python -m pytest tests/agent_workspace/test_codespaces.py tests/agent_workspace/test_codespaces_keep.py tests/agent_workspace/test_dispatcher_contract.py -q`

### C. Cycle runner (Python) — the on-switch, merged last
**Owns:**
- `factory/cycle_runner.py` (`_finish_cycle` only)
- `factory/cycle_sandbox_keep.py` (new)
- `factory/tests/test_cycle_sandbox_keep.py` (new)

Does not touch `cycle_checkpoint.py` or `pipeline_setup.py`.

**Failing tests first** (monkeypatch `can_keep_sandbox`/`keep_sandbox`; copy the `_OrchestratorStub` pattern from `tests/test_cycle_runner.py` with a configurable `complete` answer):
- `test_failed_run_with_keep_reports_the_kept_sandbox_and_does_not_destroy_it`: the complete body carries `kept_sandbox`; cleanup is called with `(None, None, run_id)`; destroy is never called.
- `test_successful_run_never_keeps`: the keep port is never called.
- `test_keep_not_requested_destroys_as_before`.
- `test_kept_mark_is_destroyed_when_the_loop_continues`: the answer is `decision: continue`.
- `test_kept_mark_is_destroyed_when_complete_loses_the_lease`.
- `test_local_and_docker_modes_log_and_send_null`: WARNING carries `run_id`.
- `test_failed_keep_is_appended_to_the_run_error`.
- `test_unusable_param_value_is_reported_not_guessed`: value `"yes"`.
- `test_string_true_is_accepted`.

**Steps:**
1. `mark_sandbox_kept(session, outcome) -> Result[KeptSandbox] | None`. It returns `None` unless the outcome is `"failed"`, a `container_id` exists and the param asks for it. It runs the port with `asyncio.to_thread`.
2. `with_kept_sandbox(payload, kept) -> dict`. `Ok` adds the contract object; `Err` appends to `error` and `failure_reason.error`; otherwise `kept_sandbox` is `None`.
3. `hand_over_kept_sandbox(session, kept, answer)`. Only on `Ok` plus `stop`/`failed`: call `cleanup_cycle_sandbox(None, None, run_id)` and set `session.sandbox_cleaned = True`. Passing no ids skips the destroy but still unregisters the run and restores the sandbox mode; say so in a why-comment.
4. `_finish_cycle` becomes: finalize, mark, build payload, `answer = await session.api.complete(...)`, hand over, return.

**Command:** `cd factory && ../.venv/bin/python -m pytest tests/test_cycle_sandbox_keep.py tests/test_cycle_runner.py tests/test_cycle_crash.py -q`

### D. Orchestrator ingest, persist, read (C#)
**Owns:**
- `orchestrator/src/FactoryOrchestrator.Api/Controllers/WorkerCycleContracts.cs`
- `orchestrator/src/FactoryOrchestrator.Api/Controllers/WorkerCycleMapper.cs`
- `orchestrator/src/FactoryOrchestrator.Core/Execution/CycleRequests.cs`
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Persistence/PostgresCycleLeaseRepository.Complete.cs`
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Persistence/RunTerminalTransition.cs`
- `orchestrator/src/FactoryOrchestrator.Core/Models/Run.cs`
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Persistence/RunRepository.cs` (`RunColumns` only)
- Tests: `Unit/Worker/WorkerCycleMapperTests.cs`, `Unit/Worker/KeptSandboxTests.cs` (new), `Unit/Runs/RunRepositoryMappingTests.cs`, `Integration/CycleLeaseRepositoryTests.cs`

**Failing tests first:**
- `CompleteBody_WithKeptSandbox_MapsNameAndUtcExpiry`.
- `CompleteBody_WithoutKeptSandbox_MapsNone`.
- `CompleteBody_WithBlankKeptSandboxName_IsInvalidRequest`.
- `ARunThatEndedFailed_KeepsTheReportedSandbox` and `ACompletedRun_NeverKeepsASandbox`.
- Integration: `FailedCompletion_StoresKeptSandboxOnTheRun`, read back through `RunRepository.GetByIdAsync`.
- Integration: `CompletionThatContinuesTheLoop_StoresNoKeptSandbox`.

**Steps:**
1. Add `KeptSandboxBody(name, expires_at)` and an optional `kept_sandbox` on `CompleteBody`.
2. Add `KeptSandbox? KeptSandbox = null` as the last parameter of `CycleCompleteRequest`.
3. Map and validate in `WorkerCycleMapper`; extract a helper to stay within 15 lines.
4. Add `KeptSandbox? KeptSandbox = null` to `RunEnd`; `CloseRunAsync` writes both columns, with the expiry passed through `.ToUniversalTime()`.
5. `StopLoopAsync` passes `KeptSandbox.ForRunEnd(stop.FinalStatus, r.KeptSandbox)`. `ContinueLoopAsync` ignores it.
6. Add `KeptSandboxName` (`string?`) and `KeptSandboxExpiresAt` (`DateTimeOffset?`) to `Run`; `DapperSetup` already has the handler.
7. Add both columns to `RunColumns`.

**Commands:**
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Unit --filter "FullyQualifiedName~WorkerCycleMapperTests|FullyQualifiedName~KeptSandboxTests|FullyQualifiedName~RunRepositoryMappingTests"`
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Integration --filter "FullyQualifiedName~CycleLeaseRepositoryTests"` (needs Docker)

### E. Orchestrator release (C#)
**Owns:**
- `orchestrator/src/FactoryOrchestrator.Core/Interfaces/IKeptSandboxStore.cs` (new)
- `orchestrator/src/FactoryOrchestrator.Core/Interfaces/IKeptSandboxHost.cs` (new)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/Persistence/KeptSandboxStore.cs` (new)
- `orchestrator/src/FactoryOrchestrator.Infrastructure/GitHub/GitHubCodespaceHost.cs` (new)
- `orchestrator/src/FactoryOrchestrator.Application/Runs/ReleaseKeptSandbox.cs` (new)
- `orchestrator/src/FactoryOrchestrator.Api/Controllers/RunsController.cs` (one action plus failure mapping)
- `orchestrator/src/FactoryOrchestrator.Api/Program.cs` (DI)
- Tests: `Unit/Runs/ReleaseKeptSandboxHandlerTests.cs`, `Unit/GitHub/GitHubCodespaceHostTests.cs`, `Unit/Runs/ReleaseKeptSandboxHttpTests.cs`, `Integration/KeptSandboxStoreTests.cs` (all new)

E reads the columns through its own store, so it needs nothing from D beyond the contract commit.

**Ports:**
```csharp
public interface IKeptSandboxStore {
    Task<Maybe<KeptSandbox>> FindAsync(Guid runId, CancellationToken ct = default);
    Task ClearAsync(Guid runId, string name, CancellationToken ct = default);
}
public enum SandboxRelease { Deleted, AlreadyGone }
public interface IKeptSandboxHost {
    Task<Result<SandboxRelease, string>> ReleaseAsync(string name, CancellationToken ct = default);
}
```
`ClearAsync` runs `UPDATE runs SET kept_sandbox_name = NULL, kept_sandbox_expires_at = NULL WHERE id = @runId AND kept_sandbox_name = @name`, which is idempotent under a double click.

**Failing tests first:**
- `ReleasingAKeptSandbox_DeletesItAndClearsTheRun`.
- `ReleasingAnAlreadyDeletedSandbox_ReportsAlreadyGoneAndClearsTheRun`.
- `WhenTheHostRefuses_TheRunStillShowsTheSandbox`: `ClearAsync` is not reached; the failure is `HostRefused` with the detail.
- `ARunWithNothingKept_IsRefused` and `AnUnknownRun_IsNotFound`.
- Host with a stub `HttpMessageHandler`: `Delete_SendsDeleteUserCodespacesWithBearer`, `Http202_IsDeleted`, `Http404_IsNotVisible` (the handler decides AlreadyGone by expiry), `Http403_FailsNamingTheStatus`, `NoPersonalToken_FailsWithoutCallingGitHub`.
- HTTP mapping: 200 both outcomes, 404, 409, 502.

**Steps:**
1. `ReleaseKeptSandboxCommand(Guid RunId) : ICommand<Result<ReleasedSandbox, ReleaseFailure>>`, with kinds `RunNotFound`, `NothingKept`, `HostRefused`.
2. The handler checks the run exists (`IRunRepository.GetByIdAsync`), finds the kept sandbox, releases it, clears it only on success, and logs the outcome with the run id.
3. `GitHubCodespaceHost` uses `ResolvePatToken()` and a typed `HttpClient` registered like `GitHubTokenValidator`. It catches only `HttpRequestException` and a timeout `TaskCanceledException`.
4. The controller action logs on entry (ORCH-API-R012), dispatches through `IMediator`, and maps the result. No branching on domain state.

**Commands:**
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Unit --filter "FullyQualifiedName~ReleaseKeptSandbox|FullyQualifiedName~GitHubCodespaceHostTests"`
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Integration --filter "FullyQualifiedName~KeptSandboxStoreTests"`

### F. Studio (frontend)
**Owns:**
- `frontend/src/core/executionTypes.ts` (two fields on `Run`)
- `frontend/src/core/keptSandbox.ts` (new, pure)
- `frontend/src/api/orchestratorApi.ts`
- `frontend/src/state/storeTypes.ts`
- `frontend/src/state/storeActions.ts`
- `frontend/src/calm-studio/sessions/KeptSandboxCard.tsx` (new)
- `frontend/src/calm-studio/sessions/SessionDetailDrawer.tsx` (import plus one JSX line; file is 178 lines)
- Tests: `src/core/__tests__/keptSandbox.test.ts`, `src/calm-studio/sessions/__tests__/KeptSandboxCard.test.tsx` (both new), `src/__tests__/orchestratorApi.test.ts`

**Failing tests first:**
- `sshCommandFor('octo-abc')` equals `gh codespace ssh -c octo-abc`.
- `describeTimeLeft` returns `23h 12m`, `8m`, and an expired sentence for a past time.
- The card renders nothing without `keptSandboxName`.
- The card shows the name, the time left and the command, and the copy button writes the command to the clipboard.
- Release calls `onRelease(run.id)` after the in-page confirm.
- An expired card says GitHub may already have deleted it and still offers Release.
- `orchestratorApi.releaseKeptSandbox` POSTs to `/api/runs/{id}/release-kept-sandbox`.

**Steps:**
1. Add `keptSandboxName?: string | null` and `keptSandboxExpiresAt?: string | null` to `Run`.
2. Add `releaseKeptSandbox(id): Promise<{ outcome: 'released' | 'already_gone'; name: string }>` to the API client.
3. Add the store action with `tracked(dispatch, 'runDetail', ...)`, then `refreshRunDetail(runId)`. Toast `success` for `released`; toast `info` for `already_gone` saying GitHub no longer had it and the record was cleared.
4. Build the card: reuse `CopyableId` for the command, a `btn btn-danger btn-sm` Release with a two-state in-page confirm, and a `now` prop for tests.
5. Render the card after `SessionActionControls`, so it sits beside "Continue Saved Work".

Rules: no `fetch` and no `src/api` import in `calm-studio`; no native `<select>` or `window.confirm`; every file 200 lines or fewer.

**Command:** `cd frontend && npx vitest run src/core/__tests__/keptSandbox.test.ts src/calm-studio/sessions/__tests__/KeptSandboxCard.test.tsx src/__tests__/orchestratorApi.test.ts && npm run typecheck`

## Integration (lead, last ~15 min)

**Merge order:** contract commit, A, D, E, B, F, then C. C is merged only after D and E are green, because without C nothing is ever kept and the rest is inert.

**Full suites, once each:**
- `./scripts/suites/factory.sh` (~90s)
- `./scripts/suites/context-service.sh`
- `dotnet build orchestrator/FactoryOrchestrator.sln` (runs the Semgrep pre-build gate), then `./scripts/suites/orchestrator-unit.sh`
- `dotnet test orchestrator/tests/FactoryOrchestrator.Tests.Integration` (needs Docker). If time is short, filter to `CycleLeaseRepositoryTests|RunRepositoryTests|KeptSandboxStoreTests|MigrationTests`.
- `cd frontend && npm run typecheck && npm test && npm run build`
- `./scripts/suites/guardrails.sh`

**Gates:**
- Commit through `scripts/hooks/pre-commit`; never set `SKIP_SEMGREP`.
- New files over 200 lines block the commit; modified legacy files only warn.
- Check `wc -l factory/agent_workspace/codespaces.py` is 199 or fewer.
- No LLM vendor names anywhere (`FACTORY-ENGINE-R003`, frontend rule 3).

**Live verification:**
1. Rebuild the orchestrator image. Restart the worker with `docker compose -f docker-compose.yml -f docker-compose.dev.yml restart factory-worker`.
2. Submit a run that fails without calling a model. Candidate: starter-kit `watch_health@1` (`check_health_url` then `ask_for_help`) with its health URL bound to `http://127.0.0.1:9/`. Check `starter-kit/loops-src/watch_health.py` for how `prod_health_url` is bound, and try it in `sandbox_mode: local` first, which costs seconds.
   `POST http://localhost:5085/api/runs` with `{"project":…, "repo":"<repo whose devcontainer has the sshd feature>", "loop":"watch_health@1", "sandbox_mode":"codespaces", "params":{"keep_sandbox_on_failure":true, …}}`
3. The run ends Failed. `GET /api/runs/{id}` shows both fields, and the drawer shows the card.
4. `gh codespace view -c <name> --json displayName,retentionPeriodDays,state` shows `kept-until-…-<run8>` and `retentionPeriodDays: 1`.
5. Run the shown `gh codespace ssh -c <name>`; confirm `/tmp/.factory_env` is gone and the workspace is present.
6. Run the sweep: `cd factory && FACTORY_SANDBOX_MODE=codespaces ../.venv/bin/python -c "from factory.agent_workspace import sweep_orphaned_sandboxes as s; s()"` with `FACTORY_REDIS_URL` set (an unhealthy registry skips the sweep). The Codespace must still be listed afterwards.
7. Click Release: toast "released", fields null, `gh codespace list` no longer shows it. Click again through the API: 409.
8. Control: the same run without the param leaves no Codespace behind.

## Risks and cut lines

**Risks:**
- **Release token.** If the orchestrator runs in App mode with no personal token, release returns 502. The token must belong to the account the worker's `gh` uses and carry the `codespace` scope.
- **404 is ambiguous.** A token that cannot see the Codespace also gets 404 and reports `already_gone` while the Codespace lives. Retention bounds the cost; the toast wording says "GitHub no longer has it (or this token cannot see it)".
- **Only the owning account can connect.** `gh codespace ssh` works only for the GitHub account that created the Codespace. Document it in A.
- **Worker dies between rename and `complete`.** The Codespace is marked but unrecorded. It is bounded by 24h: the sweeper deletes it after expiry and GitHub retention backs that up.
- **The sweeper only runs the worker's default backend.** A docker-default worker never deletes expired kept Codespaces; GitHub retention is then the only cleaner. This predates the feature.
- **Retention counts from stop.** GitHub may delete up to about 24.5h after expiry when the sweeper is not running.
- **Org policy may cap retention below 24h**, which makes `create` fail loudly for every Codespaces run. Step 4 of the live check catches it.
- **Display-name uniqueness.** I did not verify whether GitHub enforces it; the run-id suffix makes the marker unique either way.

**Cut order if the hour runs out:**
1. The docs paragraph (A) and the in-page confirm (F).
2. Sweeper deletion of expired kept Codespaces (B). Skipping is automatic and retention still deletes.
3. F entirely, but only if the release `curl` is written into the docs.
4. If D or E is not green, do not merge C. Nothing is kept and the rest is dead code until the next session.

Never cut: release while C is merged; the `stop`/`failed` hand-over check; the `--retention-period` flag.

### Critical Files for Implementation
- factory/cycle_runner.py
- factory/agent_workspace/codespaces.py
- orchestrator/src/FactoryOrchestrator.Infrastructure/Persistence/RunTerminalTransition.cs
- orchestrator/src/FactoryOrchestrator.Api/Controllers/RunsController.cs
- frontend/src/calm-studio/sessions/SessionDetailDrawer.tsx
