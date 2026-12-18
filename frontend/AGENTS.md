# Frontend Operating Rules (`frontend/AGENTS.md`)

Inherits repo-root [CLAUDE.md](../CLAUDE.md). Every rule below enforces a named Principle and prevents a specific Violation.

## 1. Layer Direction (Shield — prevent Distributed Monolith & God Class)

Strict unidirectional dependency graph:

```
core  ──▶  api  ──▶  state  ──▶  components/shared  ──▶  calm-studio
```

- `src/core/`: Pure TypeScript types, Python `@loop` DSL synthesis, JQL preview builders, trigger firing metadata, and URL routing helpers. **ZERO** network calls (`fetch`, `WebSocket`), **ZERO** DOM globals (`window`, `document`), **ZERO** React imports (must pass the Airplane Test — Buffer).
- `src/api/`: Typed HTTP and SignalR clients (`httpClient`, `orchestratorApi`, `orchestratorOpsApi`, `contextApi`, `contextPlatformApi`, `githubApi`, `registryApi`, `harnessApi`, `realtimeClient`). May import only `src/core/` and transport packages.
- `src/state/`: Single shared `FactoryProvider` / `useFactory()` store (`storeTypes`, `storeReducer`, `storeActions`, `storeTriggerActions`, `storePlatformActions`, `storeRegistryActions`, `storeStudioActions`, `storeHarnessActions`, `storeContextWorkbenchActions`, `useFactoryStore`). May import `src/core/` and `src/api/`.
- `src/components/shared/`: Reusable cross-workspace primitives (`CommandPalette`, `TerminalPane`, `GoalSubmitModal`, `GateActionBar`, `PinClosureView`, `GitHubCicdTab`, `RegistrySourcesTab`, `RegistryArtifactsTab`, `StatusBadge`, `ErrorBanner`, `ToastHost`). May import `src/core/` and `src/state/` — **NEVER** call `fetch` directly.
- `src/calm-studio/`: Unified Calm Studio UI (`CalmAppShell`, `CalmLeftRail`, `CalmTopbar`, `AssistantTerminalDrawer`, plus `sessions/`, `studio/`, `intake/`, `registry/`, and `settings/`).
  - **NEVER** call `fetch` or import `src/api/` directly — read state and dispatch actions via `useFactory()`.

## 2. File Size & Complexity Caps (Shield)

- Every non-test `.ts` / `.tsx` file under `frontend/src/` MUST be **`<= 200` lines** (`scripts/gates/check_module_size.py` fails builds/commits over 200 lines).
- Keep cyclomatic complexity shallow (`<= 15`), nesting `<= 3` levels, and functions focused on one level of abstraction.

## 3. Sensor Discipline (prevent Silent Fallback & Black Box)

- **Zero hardcoded fallback arrays** when an API request fails. Surface structured `ApiError(status, endpoint, detail)` in `store.errors` per resource.
- **Zero browser-side API keys.** `ORCHESTRATOR_API_KEY` and `CONTEXT_SERVICE_API_KEY` must never appear in `frontend/src/`. They are injected server-side by `vite.config.ts` (dev) and `nginx.conf.template` (prod).
- **Zero LLM vendor literals** anywhere in `frontend/src/` (no vendor or model-family brand names in identifiers, strings, comments, or fixtures). Provider metadata comes from `/context-api/providers`.

## 4. Theme & Styling

- Light-first `#fafaf9` default with soft-dark `#111317` `[data-theme="dark"]` persisted in `localStorage` (`calm-studio/calmStudio.css`).
- Shared primitives use `.fc-*` classes defined in `src/styles/base.css` harmonized with Calm Studio CSS tokens.

## 5. Verification

Before committing any frontend change:
1. `cd frontend && npm run typecheck && npm test && npm run build`
2. Check every non-test `.ts`/`.tsx` file under `frontend/src/` is `<= 200` lines.
