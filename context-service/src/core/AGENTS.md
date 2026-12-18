# Context Service Core — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the context-service core layer.

## Purpose

Core is the **Anchor + Shield**: business concepts (context packs, scoring rules, token budgets,
memory extraction) in their purest Python form. Every technology (Postgres, Qdrant, Graphiti,
llama) is hidden behind a port declared here; Core never knows which adapter fulfils which port.
This layer passes the Airplane Test — it runs and reasons correctly with no network.

## Principles at this Scale

- **Anchor** — `ContextCompiler`, `ScoringEngine`, and `TokenBudgetAllocator` *are* the vocabulary of context assembly. The domain concept lives here; wiring lives elsewhere.
- **Shield** — Each service is independently replaceable. Swapping the scoring algorithm never touches the compiler; swapping the budget strategy never touches scoring.
- **Filter** — Port names describe what the system needs (`IVectorStore`, `IEmbedder`), never what satisfies it (`IQdrantStore`, `IOpenAIEmbedder`). Call sites read as domain narration.
- **Buffer** — No `import` in this package touches a network client, ORM, or framework. The seam is enforced by convention and linted by rule.
- **Sensor** — Every service method that branches on a scored threshold logs the decided value at `INFO`. Failures surface as `Err` and emit a `WARNING`. No silent exits.
- **Engine** — Scoring is pure arithmetic; budget allocation is a single greedy pass. No redundant I/O, no N+1 port calls inside a loop.

## What Belongs Here

- **Domain models** — Pydantic `BaseModel(frozen=True)` or `dataclass(frozen=True)` records describing packs, scored items, budgets, memories. Data and intent only; no I/O methods on models.
- **Port Protocols** — `typing.Protocol` (or ABC) declarations that adapters implement. Capability-named (`IContextStore`, `IEmbedder`, `IVectorStore`, `IMemoryRepository`), never technology-named.
- **Pure services** — Classes that compose ports via constructor DI: `ContextCompiler`, `ScoringEngine`, `TokenBudgetAllocator`, `ExtractionOrchestrator`. One public method per named capability.
- **Result / error types** — `Ok[T]` / `Err` per CLAUDE.md, plus domain-specific error enumerations (e.g. `CompileError`).

## What Does Not Belong Here

- No SQL, `asyncpg`, `psycopg`, `sqlalchemy`, or query strings.
- No `httpx`, `openai`, `anthropic`, `qdrant_client`, or `graphiti` client imports.
- No `fastapi`, `pydantic` `Field(...)` validators that call the network, or `APIRouter`.
- No decisions that branch on HTTP status codes or transport-layer errors.
- No logging infrastructure setup — adapters own their handler configuration.
- No `async def` that performs I/O directly — `async` appears only on methods whose body `await`s a port method.

## Result & Error Contract

Use `Result[T] = Ok(value) | Err(error)` (per CLAUDE.md) for operations with named failure modes:

```python
async def compile_pack(self, request: CompileRequest) -> Result[CompiledContext]:
    match await self._embedder.embed(request.query):
        case Ok(embedding):
            ...
        case Err(error):
            logger.warning("embed failed", extra={"error": error, "task_id": request.task_id})
            return Err(f"embed_unavailable: {error}")
```

Use `Optional[T]` only for plain absence (record not found). Callers **must** handle the `None`
branch explicitly — no `.value` without a guard. Programmer errors (invalid arguments, impossible
state) still raise; do not convert them to `Err`.

## Observability Contract

- Log at `INFO` on service entry with structured `extra={}` carrying `task_id`, `run_id`,
  `project_id` where available.
- Log at `INFO` when branching on a config value or score threshold, including the decided value.
- Log at `WARNING` when returning `Err`, including the error string.
- No f-strings, no `%`-interpolation, no `+` concatenation in log calls.
  Use positional placeholders only: `logger.info("compiled pack", extra={"task_id": ..., "score": ...})`.

## Naming Rules

- **Services:** `{Capability}Compiler`, `{Capability}Engine`, `{Capability}Allocator`, or
  `{Capability}Orchestrator`. Never `Manager`, `Helper`, `Handler`, or `Processor`.
- **Port Protocols:** `I{Capability}` — `IVectorStore`, `IEmbedder`, `IMemoryRepository`,
  `IExtractor`. Never `IQdrant`, `IPostgres`, `ILlama`.
- **Methods:** domain-verb snake_case — `compile_pack`, `score_chunk`, `trim_to_budget`,
  `extract_memories`. Never `handle_request`, `process_context`, `do_thing`.
- **Variables:** describe content and state — `scored_memories`, `included_items`,
  `token_budget`. Never `result`, `data`, `lst`.

## Testing Rules

- Unit tests live in `context-service/tests/core/` (one file per service).
- Test doubles implement port Protocols as **stubs returning real-shaped data**. No mock call-count assertions.
- Each meaningful operation requires at minimum: one happy-path test and one `Err`-path test.
- Tests import only from `core/` and stub data — never from `implementations/` or `routers/`.

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `CTX-CORE-R001` | Files under `core/` may only import from `core/` itself, the standard library, and `pydantic`/`dataclasses`. No `from implementations import ...`, no `from routers import ...`. |
| `CTX-CORE-R002` | No `import` in `core/` references `fastapi`, `asyncpg`, `psycopg`, `sqlalchemy`, `qdrant_client`, `httpx`, `openai`, `anthropic`, or `graphiti`. |
| `CTX-CORE-R003` | Every port is a `typing.Protocol` (or ABC) with ≤ 7 abstract methods. Ports exceeding 7 methods must be split by capability. |
| `CTX-CORE-R004` | Port names start with `I` and name the capability, never the technology (`IVectorStore`, not `IQdrant`; `IEmbedder`, not `IOpenAIEmbedder`). |
| `CTX-CORE-R005` | Domain models are Pydantic `BaseModel` with `model_config = ConfigDict(frozen=True)` or `dataclass(frozen=True)`. No mutable in-model state. |
| `CTX-CORE-R006` | No `raise` or `throw` inside domain model bodies. Validation occurs at the boundary (router input); models hold already-valid data. |
| `CTX-CORE-R007` | Every service is a class with explicit constructor DI. No module-level singletons, no `global` state, no `functools.lru_cache` on instance methods. |
| `CTX-CORE-R008` | Constructor parameters are typed as port Protocols, never as concrete implementation types. `graphiti_store` parameters must declare a Protocol type, not `None`-typed untyped optionals. |
| `CTX-CORE-R009` | Service methods with named failure modes return `Result[T]`; absence-only reads return `Optional[T]`. No domain failures as bare exceptions; no `None` to signal a named error. |
| `CTX-CORE-R010` | All `logger` calls use structured `extra={}` placeholders. No f-strings, no `%`-interpolation, no `+` concatenation in log message strings. |
| `CTX-CORE-R011` | `async def` appears on a core method only when its body directly `await`s a port method. Sync helpers that transform data must be `def`. |
| `CTX-CORE-R012` | Cyclomatic complexity < 15 per method (per global CLAUDE.md); method bodies ≤ 15 lines — extract named helpers when exceeded. |
| `CTX-CORE-R013` | No reflection: no `getattr`/`setattr` on domain objects, no `__dict__` traversal, no dynamic attribute assignment at runtime. |
| `CTX-CORE-R014` | `from ..config import settings` is forbidden inside service methods. Config values required by core services must be injected at construction time. |

## Example — Good

`scoring.py` is close to the target shape: a pure-Python `ScoringEngine` with injected
`ScoringWeights`, two capability-scoped public methods (`score_memories`, `score_graph_facts`),
and private helper functions (`_recency_score`, `_frequency_score`, `_scope_match_score`) that
each do one arithmetic thing. No imports outside the standard library. The docstring explains
*why* signals are normalized to `[0, 1]` and what the half-life means — not what the math does.
The target evolution: weight overrides move to constructor injection so tests control them without
mutating the module-level `DEFAULT_WEIGHTS` singleton.
