# Factory Tests — AGENTS.md

See root `CLAUDE.md` for global principles. This file covers rules specific to the
factory test suite.

## Purpose

Tests prove the architectural contracts hold. The split isn't bureaucratic — each suite
asks a different question:

- **Unit** — "Does this node transform `FactoryState` correctly?" Pure, fast, no containers.
- **Integration** — "Does the real adapter satisfy the port contract?" Real Redis, real
  subprocess, real disk layout.
- **E2E** — "Does the full pipeline run from cold start to PR against a toy repo?" Bounded
  wall-clock.
- **Characterization** — "Does pre-refactor behaviour still hold?" Temporary cassette
  snapshots deleted once the refactor lands.

## Principles at this Scale

- **Anchor** — Test names describe the business outcome (`test_coder_sets_error_when_repo_missing`),
  not the call site (`test_coder_node_called`).
- **Shield** — Unit tests never touch Redis, disk, or subprocesses. Integration tests never
  stub the technology they're validating. A change to the Redis adapter ripples into exactly
  one suite.
- **Filter** — Fakes return real-shaped domain objects. Stubs that return `MagicMock()` hide
  what the real contract looks like; they test implementation coupling, not behaviour.
- **Buffer** — Core node logic (`factory/nodes/`) is exercised without containers. Adapters
  that shell out or open sockets live at the periphery; only integration tests may invoke them.
- **Sensor** — A failing architectural rule must fail a test. Rule IDs in `AGENTS.md` files
  are the machine-checkable contract. Log assertions target structured fields, not raw strings.
- **Engine** — The unit suite runs in seconds. Integration tests in minutes. E2E is bounded
  by `pytest-timeout`. Characterization runs only while a refactor is in flight.

## Suite Layout

| Suite              | Path                        | Purpose                                                          |
|--------------------|-----------------------------|------------------------------------------------------------------|
| Unit               | `factory/tests/`            | Node and helper tests against faked I/O. No containers.          |
| Integration        | `factory/tests/` (`*_integration.py`) | Real adapters exercised against their port contract. |
| E2E                | `factory/e2e/`              | Full pipeline run against a seeded toy git repo.                 |
| Characterization   | `factory/characterization/` | Cassette snapshots captured before a refactor; deleted after.    |

Exactly one test project per purpose. No additional top-level suite named
`factory/tests/e2e/` or `factory/tests/characterization/` should be created — use the
peer paths above.

## What Belongs in Each

### Unit (`factory/tests/`)

- One `test_{capability}.py` per node or helper, mirroring `factory/nodes/` and
  `factory/` layout. Node tests live in `factory/tests/nodes/` once that directory exists.
- Fakes for I/O (GitHub clients, Redis, subprocess) are plain classes returning real-shaped
  domain data. Never `MagicMock()` as a return value.
- `conftest.py` holds all shared fixtures. Tests do not construct fixtures inline unless
  the fixture is unique to one file.
- Every node gets: one happy-path test confirming the expected `FactoryState` mutation, and
  one `state["error"]` path confirming the error surface contract.

### Integration (`factory/tests/` — files named `*_integration.py`)

- Real Redis via `docker-compose` or a local dev server; real subprocess adapters exercised
  against known-good commands.
- No `MagicMock` for the adapter under test. The point is the real technology.
- `Fakes/` or inline stubs for external systems we do not containerise (GitHub API,
  context-service HTTP). Every fake implements the same duck-typed interface as the real class.

### E2E (`factory/e2e/`)

- One scenario per file. Each test seeds a toy git repo (via the `tiny_repo` fixture or
  equivalent), runs the pipeline end-to-end, and asserts on an observable external outcome
  (a PR URL, a file written to disk, a Redis stream entry).
- No assumption about external service state — the test owns all preconditions.
- Every test is decorated with `@pytest.mark.timeout(N)` and carries a comment justifying N.

### Characterization (`factory/characterization/`)

- VCR/replay cassettes captured against real or scripted backends before a refactor begins.
- Files live next to their cassettes so the test and its golden record sit together.
- A characterization test is temporary. Once the refactor is merged and the new behaviour
  is covered by Unit/Integration, delete the test and its cassettes in the same PR.

## What Does Not Belong in Any Suite

- No live network calls in unit tests. If you need Redis or GitHub, you are writing an
  integration test.
- No `time.sleep` in unit tests. Use `asyncio.wait_for` on a real signal in integration
  tests only, with an explicit timeout and a comment explaining the wait.
- No smoke tests that only assert "no exception raised." A test that passes regardless of
  behaviour is a Paper Tiger.
- No `assert_called_with` or `assert_called_once_with` as the primary assertion. Call-count
  assertions test how a node talks to itself, not what it produced.
- No `try/except` inside a test body to suppress failures. If the code raises, the test
  should fail with the real stack trace.

## Result & Error Contract

Factory helpers that return `Result[T]` are tested with structural pattern matching:

```python
match result:
    case Ok(value):
        assert value.field == expected
    case Err(error):
        pytest.fail(f"unexpected Err: {error}")
```

Node functions that surface failures via `state["error"]` are tested by asserting the
`error` field directly — do not wrap the state in a Result assertion.

## Observability Contract

Tests may capture structured logs via `caplog` and assert that a specific decision was
recorded with the expected correlation ID:

```python
def test_gate_logs_failure_with_task_id(caplog, base_state):
    with caplog.at_level(logging.WARNING, logger="factory.nodes.check_dotnet"):
        gate(base_state)
    record = next(r for r in caplog.records if "gate_failed" in r.message)
    assert record.__dict__["task_id"] == base_state["task_id"]
```

One assertion per decision-sensitive handler. Do not assert on every log line — only the
line that proves the decision was observable.

## Naming Rules

- **Test files:** `test_{capability}.py` — `test_publisher.py`, `test_routing_unit.py`.
- **Test functions:** `test_{verb}_{outcome}` — `test_coder_sets_error_when_repo_missing`,
  `test_gate_routes_to_pr_when_passed`. Never `test_1`, `test_coder_works`.
- **Fixtures:** capability names in `conftest.py` — `def fake_github_client() -> ...`,
  `def base_state() -> FactoryState`. Fixtures do not bootstrap containers; they provide
  the minimal state needed for the assertion.
- **Fake classes:** `Fake{Port}` — `FakeGitHubClient`, `FakeRedisClient`.

## Testing Rules

| ID                  | Rule |
|---------------------|------|
| `FACTORY-TEST-R001` | Unit tests depend only on `factory/*.py` + stubs. No `docker-compose`, no live Redis, no subprocess shelling out to external binaries. |
| `FACTORY-TEST-R002` | (prose) Fakes implement the same duck-typed interface as the real class and return real-shaped domain objects — never `MagicMock()` as a return value. |
| `FACTORY-TEST-R003` | No `mock.patch` on `logger.info` or `logger.warning`. Assert on `caplog.records` if log output is the contract under test. |
| `FACTORY-TEST-R004` | Every node in `factory/nodes/` has at least one corresponding `test_{node}.py` with a happy-path test and a `state["error"]` path test. |
| `FACTORY-TEST-R005` | Every adapter that shells out, calls an API, or touches a DB has an integration test exercising its port contract against the real technology. |
| `FACTORY-TEST-R006` | Characterization cassettes are deleted within one PR of the refactor landing. No cassette for a completed refactor lives in the repo. |
| `FACTORY-TEST-R007` | Architectural tests live in `factory/tests/architecture/` and each assertion carries a rule-ID comment (e.g. `# FACTORY-NODES-R005`). |
| `FACTORY-TEST-R008` | Test function names describe the outcome in domain terms. No `test_1`, `test_it_works`, or `test_handles_edge_case`. |
| `FACTORY-TEST-R009` | No `asyncio.sleep` > 0 in any unit test. Integration tests may use `asyncio.wait_for` with an explicit timeout and an explanatory comment. |
| `FACTORY-TEST-R010` | E2E tests run against a seeded toy repo via the `tiny_repo` fixture or equivalent. No assumption about pre-existing external state. |
| `FACTORY-TEST-R011` | Every E2E test is decorated with `@pytest.mark.timeout(N)` carrying an explicit wall-clock budget. |
| `FACTORY-TEST-R012` | No `try/except` inside a test body to suppress failures. If the code raises, the test must fail with the real stack trace. |
| `FACTORY-TEST-R013` | (prose) `assert_called_with` / `assert_called_once_with` must not be the primary assertion. Verify the business outcome (state field, Result variant, stream entry) first. |

## Example — Good

`factory/tests/test_routing_unit.py` is the target shape for a unit test file: no fixtures
from `conftest.py` needed (state is constructed inline via a local `_state(**kwargs)` helper),
one function per routing branch, function names describe the routing outcome, no mocks, no
containers, runs in milliseconds.

`factory/tests/test_publisher.py` shows the pattern for an adapter-adjacent unit test: a
`make_publisher()` helper wires the unit under test to a `MagicMock` Redis client (the mock
is acceptable here because `RunPublisher` is the adapter being tested, not a node), grouped
`TestXxx` classes per event category, and assertions target the stream name and payload
fields — not call counts.
