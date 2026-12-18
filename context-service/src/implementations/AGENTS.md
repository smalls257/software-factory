# Context Service Implementations — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the
context-service implementations layer.

## Purpose

This layer is the **Buffer**. Every external technology — Postgres, Qdrant, FalkorDB,
Graphiti, llama.cpp, HTTP clients — is an adapter here. Core defines the port Protocol;
this layer translates it to a real tool. Nothing upstream (core, routers) may know which
technology fulfils which port.

## Principles at this Scale

- **Anchor** — Adapters translate to and from domain models without changing meaning. A
  Postgres row becomes a `Memory`; a Qdrant point becomes a `VectorResult`. The domain
  meaning is preserved exactly at the boundary.
- **Shield** — Any adapter is swappable with no change upstream. `QdrantVectorStore` can be
  replaced by `WeaviateVectorStore` if `IVectorStore` is honoured; routers never notice.
- **Filter** — Technology noise (asyncpg `Record`, Qdrant `PointStruct`, FalkorDB quirks)
  stops here. Upstream sees only domain types and port return values.
- **Buffer** — This layer exists so the core passes the Airplane Test. Move Postgres and
  Qdrant off the network and the core still reasons correctly; only these adapters fail.
- **Sensor** — Adapters are the I/O boundary. Every call is logged at entry and every
  failure is logged at error with full context. Invisible failures are Black Boxes.
- **Engine** — Pooling, connection reuse, and batching are the adapter's responsibility.
  Upstream layers must never compensate for an adapter that leaks its cost.

## What Belongs Here

- One adapter class per Core port Protocol, implementing that Protocol exactly.
- Optional capability subfolders (`storage/`, `vector/`, `graph/`, `llm/`) when the flat
  list grows beyond five adapters.
- Options dataclasses or `pydantic.BaseSettings` subclasses for adapter configuration.
- Private module-level helpers (row mappers, filter builders, regex constants).

## What Does Not Belong Here

- No business decisions that branch on domain state to produce different domain outcomes —
  that logic belongs in core services or the compilation pipeline.
- No new public `Protocol` definitions — Core (`interfaces.py`) owns all port contracts.
- No imports from `routers/` and no FastAPI types (`APIRouter`, `Request`, `Response`).
- No calls between adapters at construction time — dependency wiring is `main.py`'s job.

## Result & Error Contract

Adapters honour the port's declared return type exactly:

- If the port returns `T | None`, return `None` on not-found — never raise, never return a
  default value that obscures the absence.
- If the port returns `Result[T]`, technology errors with named domain meaning (record
  not found vs. query failure) become `Err(error)`; unexpected exceptions propagate.
- Adapters may use `Result` internally for composition, but the external contract is always
  what the port declares.
- Never catch an exception and silently return a default — that is a Black Box.

## Observability Contract

- Every adapter takes a `logging.Logger` via constructor (or module-level `getLogger`
  for stateless helpers). No adapter uses `print`.
- Every I/O call logs at `DEBUG` on entry: operation name plus all correlation IDs
  (`memory_id`, `project_id`, `role`, collection name, etc.).
- Every I/O failure logs at `ERROR` with operation name, correlation IDs, and
  `exc_info=True`. No string-interpolated exception messages.
- Retries log at `WARNING` with attempt number and reason. Fallback paths log at `INFO`.
- No adapter silently converts a failure into a default value (e.g. returning `[]` when
  Qdrant is unreachable without logging the error).

## Naming Rules

Adapter class names follow `{Technology}{Capability}` where the capability matches the port:

| Port Protocol       | Adapter Class              | Technology prefix |
|---------------------|----------------------------|-------------------|
| `IMemoryRepository` | `PostgresMemoryRepository` | `Postgres`        |
| `IVectorStore`      | `QdrantVectorStore`        | `Qdrant`          |
| `IEmbedder`         | `LlamaCppEmbedder`         | `LlamaCpp`        |
| `ILlmClient`        | `LlamaCppLLMClient`        | `LlamaCpp`        |
| `IGraphStore`       | `GraphitiGraphStore`       | `Graphiti`        |

The technology prefix appears **only** in this layer. It must never appear in Core or routers.

## Testing Rules

- Integration tests are the primary check. Each adapter has at least one test that
  exercises the full port contract against the real technology (Postgres container,
  Qdrant container, llama.cpp stub server).
- Unit tests exist only for pure translation helpers that have no I/O (row mappers,
  filter builders, regex helpers). Do not mock the technology client to test adapter logic.
- One test file per adapter: `tests/implementations/test_postgres_memory_repository.py`, etc.
- Use real-shaped data in test doubles (stubs, not mocks). Tests that assert on call
  counts are testing the wrong thing.

## Architectural Rules

| ID              | Rule |
|-----------------|------|
| `CTX-IMPL-R001` | Every public class in `implementations/` implements at least one port Protocol from `interfaces.py`. No public class without a corresponding upstream port. |
| `CTX-IMPL-R002` | Adapter class names start with a technology prefix (`Postgres`, `Qdrant`, `Graphiti`, `LlamaCpp`, `Http`, `Falkor`). Technology names must not appear in `core/` or `routers/`. |
| `CTX-IMPL-R003` | No adapter imports from `routers/` or imports any FastAPI type (`APIRouter`, `Request`, `Response`, `Depends`). |
| `CTX-IMPL-R004` | All SQL is parameterised via positional placeholders (`$1`, `$2`). No f-string, `%`-interpolation, or `str.format` into SQL bodies. |
| `CTX-IMPL-R005` | SQL query construction via string concatenation (e.g. `WHERE {clause}`) must use only schema-controlled column names drawn from a closed set — never from user input. Dynamic `WHERE` clauses that append user-supplied values must use parameterised placeholders only. |
| `CTX-IMPL-R006` | Adapters receive typed connection objects via constructor (`asyncpg.Pool`, `AsyncQdrantClient`) — not a raw connection string. Connection strings live in `config.py`; `main.py` builds the pool and injects it. |
| `CTX-IMPL-R007` | No `except Exception` or bare `except` block that returns normally without logging at `ERROR` with `exc_info=True`. Narrow the catch to the expected exception type or re-raise. |
| `CTX-IMPL-R008` | One public class per file. Private helpers (functions, dataclasses, regex constants) in the same file are fine. |
| `CTX-IMPL-R009` | Multiple implementations of the same port are siblings in the same folder. Selection between them is a DI decision in `main.py`, never a conditional inside an adapter. |
| `CTX-IMPL-R010` | No adapter branches on domain state to produce a different domain outcome. An adapter translates; it does not decide. |
| `CTX-IMPL-R011` | `logger` calls use structured `extra={}` or `%s` placeholders only. No f-strings and no `str.format` in log calls. |
| `CTX-IMPL-R012` | No `httpx.AsyncClient()` constructed inside a method body. The client is created in `__init__` and its lifecycle is owned by DI. Construction inside a method defeats connection pooling and makes lifecycle invisible. |
| `CTX-IMPL-R013` | Every I/O method logs at `DEBUG` on entry with operation name and all relevant correlation IDs before making the call. |
| `CTX-IMPL-R014` | Adapters honour the `Result[T]` and `T | None` contracts of their ports. Technology "not found" signals (`None`, empty row, 404) become `None` or `Err`; they never raise an unhandled exception to the caller. |

## Example — Good

`PostgresMemoryRepository` is close to the target shape for a storage adapter:

- **One class**, one port (`IMemoryRepository`), pool injected via constructor.
- **Parameterised SQL** throughout — `$1`, `$2` positional params via `asyncpg`.
- `_row_to_memory` is a private pure function at module level — no I/O, trivially testable.
- The 298-line file is a warning sign per global rules: the provider and agent-profile
  methods belong in separate adapters (`PostgresProviderRepository`,
  `PostgresAgentProfileRepository`) each implementing their own port. That split is the
  negentropic target.

The target shape for `LlamaCppEmbedder`: constructor builds the `httpx.AsyncClient` once
and stores it on `self`; `embed_batch` logs at `DEBUG` on entry with `len(texts)` and the
model name; I/O errors log at `ERROR` with `exc_info=True` before re-raising.
