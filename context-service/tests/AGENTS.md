# Context Service Tests — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the
context-service test suite.

## Purpose

Tests prove the architectural contracts hold. The split isn't bureaucratic — each suite
asks a different question:

- **Unit** — "Does this core service compose ports correctly?" Pure, fast, no containers.
- **Integration** — "Does the real adapter satisfy the port contract?" Real Postgres, real
  Qdrant, real Graphiti — exercised via Testcontainers or compose.
- **Routes** — "Does the HTTP surface map `Result` to the right status code?" FastAPI
  `TestClient` end-to-end with fake adapters wired at dependency injection.

## Principles at this Scale

- **Anchor** — Test names describe the business outcome (`test_compile_context_returns_err_when_budget_exceeded`),
  not the call site (`test_compiler_called`).
- **Shield** — Unit tests never reach `src/implementations/`. Integration tests never stub
  the technology they're validating. Swapping Qdrant should ripple into exactly one suite.
- **Filter** — Fakes return real-shaped Pydantic instances. `MagicMock()` as a service
  dependency hides what the real contract looks like and tests coupling, not behaviour.
- **Buffer** — Core services (`src/core/`) are exercised without containers. Adapters that
  open sockets or hit Postgres live at the periphery; only integration tests may invoke them.
- **Sensor** — A failing architectural rule must fail a test. Log assertions target
  structured fields, not raw message strings.
- **Engine** — The unit suite runs in seconds. Integration tests run in minutes and carry
  explicit timeouts. Routes tests run in milliseconds with fake adapters.

## Suite Layout

| Suite        | Path                        | Purpose                                                                    |
|--------------|-----------------------------|----------------------------------------------------------------------------|
| Unit         | `tests/core/`               | Core service tests against fake ports. No containers, no network.          |
| Integration  | `tests/implementations/`    | Real Postgres / Qdrant / Graphiti via Testcontainers or docker-compose.    |
| Routes       | `tests/routers/`            | FastAPI `TestClient` end-to-end with fake adapters wired at DI.            |

Exactly one directory per purpose. No additional top-level directories named
`tests/e2e/` or `tests/services/` should be created.

## What Belongs in Each

### Unit (`tests/core/`)

- One `test_{service}.py` per service in `src/core/`, mirroring the core layout.
  `src/core/compiler.py` → `tests/core/test_compiler.py`.
- Fakes implement Core Protocols and return real-shaped Pydantic instances. Never
  `MagicMock()` as a service dependency in this suite.
- `conftest.py` holds all shared fixtures. Tests do not construct fixtures inline unless
  the fixture is unique to one file.
- Every core service gets: one `test_{service}_happy_path` and one `test_{service}_err_{mode}`
  per named failure mode defined in the service's `Result` surface.

### Integration (`tests/implementations/`)

- One `test_{adapter}.py` per concrete adapter in `src/implementations/`.
  `src/implementations/qdrant.py` → `tests/implementations/test_qdrant.py`.
- Real technology — Postgres, Qdrant, Graphiti, etc. — via Testcontainers or
  `docker-compose`. No in-process fakes for the adapter under test.
- Assertions target the port contract: "did the adapter store and retrieve what we asked?"
  not "did it call the right internal method?"
- Every adapter has at least one test exercising the full port contract: write, read, and
  failure-mode path against the real technology.

### Routes (`tests/routers/`)

- One `test_{resource}.py` per router in `src/routers/`.
  `src/routers/agents.py` → `tests/routers/test_agents.py`.
- Uses FastAPI `TestClient` with fake adapters injected via `app.dependency_overrides`.
  No live database, no live vector store.
- Every router has at least one happy-path test and one mapped-failure test asserting the
  correct HTTP status code (`404 / 400 / 409 / 422`) for each named `Err` variant.

## What Does Not Belong in Any Suite

- No `MagicMock()` as the first line of defence in unit tests. If a service dependency
  requires mocking to test, the seam is wrong — use a real-shaped `Fake{Port}` instead.
- No live network calls in unit tests. If the test needs Postgres or Qdrant, it belongs
  in `tests/implementations/`.
- No smoke tests that only assert "no exception raised." A test that passes regardless of
  behaviour is a Paper Tiger.
- No `mock.patch` on a logger to verify log output. Use `caplog` and assert on structured
  record fields.
- No `try/except` inside a test body to suppress failures. If the code raises, the test
  must fail with the real stack trace.

## Result & Error Contract

Core services that return `Result[T]` are tested with structural pattern matching:

```python
match result:
    case Ok(value):
        assert value.field == expected
    case Err(error):
        pytest.fail(f"unexpected Err: {error}")
```

Router tests assert HTTP status codes that correspond to `Ok` / `Err` / `None`:

```python
response = client.get("/agents/unknown-id")
assert response.status_code == 404  # Err(not_found) maps to 404, not 200 with None body
```

Assertions target domain outcomes. Call-count assertions are not a substitute.

## Observability Contract

Tests use `caplog` with `propagate=True` on the logger under test and assert on structured
fields rather than raw message strings:

```python
def test_compiler_logs_budget_exceeded_with_task_id(caplog, fake_context_store):
    with caplog.at_level(logging.WARNING, logger="context_service.core.compiler"):
        compile_context(state, context_store=fake_context_store)
    record = next(r for r in caplog.records if "budget_exceeded" in r.message)
    assert record.__dict__["task_id"] == state.task_id
```

One assertion per decision-sensitive service. Do not assert on every log line — only the
line that proves the decision was observable.

## Naming Rules

- **Test files:** `test_{capability}.py` — `test_compiler.py`, `test_qdrant.py`,
  `test_agents.py`.
- **Test functions:** `test_{verb}_{condition}_{outcome}` — `test_compile_context_returns_err_when_budget_exceeded`,
  `test_score_items_ranks_by_composite_score`. Never `test_1`, `test_it_works`.
- **Fakes:** `Fake{Port}` — `FakeContextStore`, `FakeVectorStore`, `FakeEmbeddingProvider`.
  Fakes are plain classes implementing the relevant Core Protocol; they live in
  `tests/core/fakes.py` and are imported by any suite that needs them.

## Testing Rules

| ID               | Rule |
|------------------|------|
| `CTX-TEST-R001`  | Unit tests import only from `src/core/` and `tests/core/fakes.py`. No imports from `src/implementations/` or `src/routers/` inside `tests/core/`. |
| `CTX-TEST-R002`  | Unit test fakes implement Core Protocols and return real-shaped Pydantic instances. No `MagicMock()` as a service dependency in unit tests. |
| `CTX-TEST-R003`  | No `asyncio.sleep` > 0 in unit tests. Integration and routes tests may use `asyncio.wait_for` with an explicit timeout and an explanatory comment. |
| `CTX-TEST-R004`  | Integration tests use Testcontainers or `docker-compose` for Postgres, Qdrant, and other real technologies. No in-process fakes for the adapter under test in this suite. |
| `CTX-TEST-R005`  | Every service in `src/core/` has at least one `test_{service}_happy_path` and one `test_{service}_err_{mode}` per named failure mode. |
| `CTX-TEST-R006`  | Every adapter in `src/implementations/` has an integration test exercising the full port contract against the real technology (write, read, failure path). |
| `CTX-TEST-R007`  | Every router in `src/routers/` has at least one happy-path test and one mapped-failure test asserting the correct HTTP status code for each `Err` variant. |
| `CTX-TEST-R008`  | Test function names describe the outcome in domain terms. No `test_1`, `test_it_works`, or `test_handles_edge_case`. |
| `CTX-TEST-R009`  | No `try/except` inside a test body. If the code raises, the test must fail with the real stack trace. |
| `CTX-TEST-R010`  | Fakes never assert call counts. If an invocation is part of the contract, assert via observable state — was it stored? was the event logged? |
| `CTX-TEST-R011`  | Log assertions use `caplog` and structured field inspection (`record.__dict__["task_id"]`). Never `str(record.message).contains(...)` or `mock.patch` on a logger. |
| `CTX-TEST-R012`  | `pytest-timeout` is applied to every integration and routes test with an explicit per-test wall-clock budget and a comment justifying it. |
| `CTX-TEST-R013`  | Architectural tests (when present) live in `tests/architecture/` and each assertion carries a rule-ID comment (e.g. `# CTX-TEST-R001`). |
| `CTX-TEST-R014`  | Router tests use `app.dependency_overrides` to inject fake adapters. No live database or vector store in `tests/routers/`. |

## Example — Good

Target shape: `tests/core/test_compiler.py` — approximately 60 lines.

```
tests/core/
  fakes.py              # FakeContextStore, FakeVectorStore, FakeEmbeddingProvider
  test_compiler.py      # 4 functions, ~60 lines
```

`test_compiler.py` wires `FakeContextStore` and `FakeEmbeddingProvider` (both returning
real `ScoredItem` / `ContextWindow` Pydantic instances) to `ContextCompiler` and asserts
four domain outcomes:

1. `test_compile_context_happy_path` — `Ok` returned, window contains expected items.
2. `test_compile_context_returns_err_when_budget_exceeded` — `Err` with reason `"budget_exceeded"`.
3. `test_compile_context_excludes_low_confidence_items` — domain filter applied before packing.
4. `test_compile_context_logs_decision_with_task_id` — `caplog` asserts structured field.

No containers, no network, no `MagicMock()`. Runs in milliseconds.
