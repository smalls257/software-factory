# Context Service Routers — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the context-service routers layer.

## Purpose

Routers are the **inbound edge**. HTTP traffic enters the service here and is translated into
calls against core services. The layer holds zero domain logic; its job is translation and
transport. A router handler reads: parse request → dispatch to service → map Result to HTTP.
Nothing more belongs in a handler body.

## Principles at this Scale

- **Anchor** — Route names describe user-facing capabilities (`POST /context/compile`,
  `GET /providers/{id}/models`), not internal operations or implementation details.
- **Shield** — Router files are thin shells. The transport protocol can change without
  touching `core/` services or `implementations/`.
- **Filter** — Handlers translate HTTP → service call → HTTP. Serialization helpers
  (`_row_to_provider`, `_row_to_profile`) that belong to the service or repository layer
  should not live in router files.
- **Buffer** — Routers are the inbound Buffer. They depend on core service ports only;
  infrastructure adapters (asyncpg, Qdrant, httpx) live behind those ports.
- **Sensor** — Request entry, correlation IDs, and mapped failures are logged at every
  handler. No failure is silent at this boundary.
- **Engine** — No handler loops over domain collections or performs I/O directly.
  Bulk work belongs in the service, not in the translation layer.

## What Belongs Here

- **`APIRouter` instances** — one file per resource (`providers.py`, `agents.py`,
  `context.py`). Each router owns its prefix and tags.
- **Route handlers** — parse request path/body → `await service_method(...)` → translate
  `Result[T]` or `Optional[T]` to an HTTP response. Body length target: 10–15 lines.
- **Dependency-injection wiring** via FastAPI `Depends` — resolves a core service from
  `app.state` or a settings object. No raw connection handles.

## What Does Not Belong Here

- No direct `asyncpg`, `psycopg`, `qdrant_client`, `httpx`, `openai`, or `anthropic`
  imports. All infrastructure calls go through a core service or port.
- No business decisions that branch on domain state to produce a domain outcome — that
  logic belongs in `core/` services.
- No inline `os.environ.get` or ad-hoc `.env` parsing. Use pydantic-settings `BaseSettings`
  loaded at startup.
- No `except Exception:` catch-all inside a handler that returns `500` with `str(exc)`.
  A global exception handler middleware owns that response shape.
- No row-mapping or deserialization helpers (functions that convert raw DB rows to domain
  models). These belong in the repository or a mapper in `core/`.

## Result & Error Contract

Routers translate core service `Result[T]` into HTTP codes using a `match` statement:

```python
match result:
    case Ok(value):
        return value          # 200; use status_code=201 on creation
    case Err(reason):
        raise result_to_http(reason)   # 400 / 404 / 409 / 422 as appropriate
```

- `Ok(value)` → `200` or `201 Created`
- `Err(reason)` → `400 Bad Request`, `404 Not Found`, `409 Conflict`, or `422 Unprocessable`
  via a shared `result_to_http(reason: str) -> HTTPException` helper
- `Optional[T]` returning `None` → `404 Not Found`
- Never `raise HTTPException` inline for domain failures; route through the translator helper
  so the mapping is testable in isolation.

## Observability Contract

- Every handler logs at `INFO` on entry with route name and safe params (IDs yes, secrets no):
  `logger.info("list_providers: entry")` or with structured extras.
- Correlation IDs (`task_id`, `run_id`, `project_id`) present in the request are included in
  log records when available.
- Failed service dispatches log at `WARNING` with the service name and failure reason.
- Unhandled exceptions are shaped by a single global exception handler middleware registered
  in `main.py` — not caught inline.
- All log calls use structured placeholders (`%s`, `%d`). No f-strings in logger calls.

## Naming Rules

- Router files: `{resource}.py` or `{resource}_router.py` — match the existing repo convention
  (`providers.py`, `agents.py`, `context.py`).
- Resource nouns are plural where they represent collections (`providers`, `agents`, `contexts`).
- Handler functions are domain verbs: `list_providers`, `compile_context`, `refresh_provider_models`.
  Never `handle_request`, `process_context`, `do_thing`.

## Testing Rules

- Integration tests use `httpx.AsyncClient(app=app, base_url="http://test")` or
  `TestClient`; no real network calls.
- Every handler has a **happy-path test** and **at least one failure-mode test**
  (404, 400, 409, or 422 depending on the resource).
- Services are wired as fakes at the DI boundary — not mocked with `MagicMock`. Fakes return
  real-shaped `Ok`/`Err` values so tests exercise the `match` translation.

## Architectural Rules

| ID                 | Rule |
|--------------------|------|
| `CTX-ROUTERS-R001` | Router modules import from `core/` services only (resolved via `Depends` or `app.state`). No imports from `implementations/`. |
| `CTX-ROUTERS-R002` | No `asyncpg`, `psycopg`, `qdrant_client`, `httpx`, `openai`, or `anthropic` imports inside a router file. Infrastructure calls go through a service port. |
| `CTX-ROUTERS-R003` | Route handler bodies are ≤ 20 lines. Shape: parse request → await service method → match Result → return response. |
| `CTX-ROUTERS-R004` | Handler bodies contain no `for`/`while` loops over domain collections and no branching on domain fields to produce a domain outcome. |
| `CTX-ROUTERS-R005` | Handlers never raise `HTTPException` inline for domain failures. Use a shared `result_to_http` translator so the status-code mapping is testable in isolation. |
| `CTX-ROUTERS-R006` | A global exception handler middleware in `main.py` owns unhandled-exception responses. No inline `except Exception` returning `500` with `str(exc)`. |
| `CTX-ROUTERS-R007` | Request/response bodies are Pydantic models defined in `core/` (domain types) or `schemas/`. Shape is never invented inside a router file. |
| `CTX-ROUTERS-R008` | Every handler logs at `INFO` on entry (route + safe params) and `WARNING` on mapped-failure responses. No f-strings in logger calls; use structured placeholders. |
| `CTX-ROUTERS-R009` | Configuration is loaded via pydantic-settings `BaseSettings`. No inline `os.environ.get` inside a handler or router module body. |
| `CTX-ROUTERS-R010` | Router files stay ≤ 200 lines. Exceeding this limit signals a second resource or responsibility has crept in — split by sub-resource. |
| `CTX-ROUTERS-R011` | Dependency injection uses FastAPI `Depends`. Every `Depends` resolves to a core service or settings object, never a raw DB connection or HTTP client. |
| `CTX-ROUTERS-R012` | One router per file. Routes for the same resource are grouped in that one router; no resource is split across multiple files. |

## Example — Good

`contexts_router.py` at ~100 lines with three routes:

```python
router = APIRouter(prefix="/contexts", tags=["contexts"])

@router.post("/compile", response_model=CompiledContext, status_code=200)
async def compile_context(
    body: CompileRequest,
    compiler: ContextCompiler = Depends(get_context_compiler),
) -> CompiledContext:
    logger.info("compile_context: role=%s, task_id=%s", body.role, body.task_id)
    result = await compiler.compile(body)
    match result:
        case Ok(compiled):
            return compiled
        case Err(reason):
            raise result_to_http(reason)

@router.get("/{context_id}", response_model=CompiledContext)
async def get_context(
    context_id: str,
    repo: ContextRepository = Depends(get_context_repo),
) -> CompiledContext:
    logger.info("get_context: context_id=%s", context_id)
    context = await repo.find(context_id)
    if context is None:
        raise HTTPException(status_code=404, detail=f"Context '{context_id}' not found")
    return context

@router.delete("/{context_id}", status_code=204)
async def delete_context(
    context_id: str,
    repo: ContextRepository = Depends(get_context_repo),
) -> None:
    logger.info("delete_context: context_id=%s", context_id)
    result = await repo.delete(context_id)
    match result:
        case Ok(_):
            return
        case Err(reason):
            raise result_to_http(reason)
```

Each handler: 10–15 lines, `Depends` for the service, `match result` for HTTP translation,
`INFO` log on entry. No infrastructure imports, no domain branching, no row mapping.
