"""main.run_once invokes every pruner once with the correct window and
returns a summary dict. Failures in one pruner must not block others."""
from factory.retention.main import run_once


def _install_pruner_stubs(monkeypatch, returns: dict, raises: set[str] | None = None):
    """Record every pruner invocation as (label, args) in the returned list."""
    calls: list[tuple[str, tuple]] = []
    raises = raises or set()

    def make(label: str):
        def fake(*args, **kwargs):
            calls.append((label, args))
            if label in raises:
                raise RuntimeError(f"{label} failed")
            return returns.get(label)
        return fake

    # attribute name on the module -> short label used in summary/calls
    pruners = {
        "_prune_postgres": "postgres",
        "_prune_redis": "redis",
        "_prune_langfuse": "langfuse",
        "_prune_docker": "docker",
        "_prune_tmpdirs": "tmpdir",
    }
    for attr, short in pruners.items():
        monkeypatch.setattr(f"factory.retention.main.{attr}", make(short))
    return calls


def test_run_once_invokes_all_pruners(monkeypatch):
    monkeypatch.setenv("FACTORY_RETENTION_DAYS", "14")
    monkeypatch.setenv("FACTORY_RETENTION_DOCKER_DAYS", "3")
    monkeypatch.delenv("FACTORY_RETENTION_POSTGRES_DAYS", raising=False)
    monkeypatch.delenv("FACTORY_RETENTION_LANGFUSE_DAYS", raising=False)

    calls = _install_pruner_stubs(monkeypatch, returns={
        "postgres": 5, "redis": 12, "langfuse": 7, "tmpdir": 2,
    })

    summary = run_once()

    labels = [c[0] for c in calls]
    assert labels == ["postgres", "redis", "langfuse", "docker", "tmpdir"]
    assert ("postgres", (14,)) in calls
    assert ("langfuse", (14,)) in calls
    assert ("docker", (3,)) in calls
    assert summary == {"postgres": 5, "redis": 12, "langfuse": 7, "docker": "ok", "tmpdir": 2}


def test_run_once_continues_when_one_pruner_fails(monkeypatch):
    calls = _install_pruner_stubs(
        monkeypatch,
        returns={"redis": 1, "langfuse": 2, "tmpdir": 3},
        raises={"postgres"},
    )

    summary = run_once()

    assert [c[0] for c in calls] == ["postgres", "redis", "langfuse", "docker", "tmpdir"]
    assert summary["postgres"] == "error"
    assert summary["redis"] == 1


def test_each_pruner_skips_when_env_var_absent(monkeypatch):
    """DSN/URL-less environments must not crash — each pruner returns 0 cleanly."""
    for var in ("FACTORY_RETENTION_POSTGRES_DSN",
                "FACTORY_RETENTION_LANGFUSE_DSN",
                "FACTORY_REDIS_URL"):
        monkeypatch.delenv(var, raising=False)

    from factory.retention.main import _prune_postgres, _prune_redis, _prune_langfuse

    assert _prune_postgres(days=30) == 0
    assert _prune_redis(max_len=1000) == 0
    assert _prune_langfuse(days=30) == 0


def _install_fake_psycopg(monkeypatch, error_message: str):
    import sys
    import types

    class FakeOperationalError(Exception):
        pass

    fake_psycopg = types.ModuleType("psycopg")
    fake_psycopg.OperationalError = FakeOperationalError  # type: ignore[attr-defined]

    def fake_connect(_dsn):
        raise FakeOperationalError(error_message)

    fake_psycopg.connect = fake_connect  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psycopg", fake_psycopg)
    return FakeOperationalError


def test_langfuse_pruner_skips_cleanly_when_langfuse_db_host_unreachable(monkeypatch, caplog):
    import logging
    from factory.retention.main import _prune_langfuse

    monkeypatch.setenv(
        "FACTORY_RETENTION_LANGFUSE_DSN",
        "postgresql://postgres:postgres@langfuse-db:5432/langfuse",
    )
    _install_fake_psycopg(
        monkeypatch,
        'could not translate host name "langfuse-db" to address: Name or service not known',
    )

    with caplog.at_level(logging.INFO, logger="factory.retention.main"):
        deleted = _prune_langfuse(days=30)

    assert deleted == 0
    matching = [
        r for r in caplog.records
        if r.message == "Skipping Langfuse DB retention: host unreachable (observability profile inactive)"
    ]
    assert len(matching) == 1
    assert matching[0].__dict__["host"] == "langfuse-db"


def test_langfuse_pruner_reraises_auth_failure_or_external_host_outage(monkeypatch):
    import pytest
    from factory.retention.main import _prune_langfuse

    monkeypatch.setenv(
        "FACTORY_RETENTION_LANGFUSE_DSN",
        "postgresql://postgres:wrong@langfuse-db:5432/langfuse",
    )
    op_err = _install_fake_psycopg(
        monkeypatch,
        'FATAL: password authentication failed for user "postgres"',
    )
    with pytest.raises(op_err):
        _prune_langfuse(days=30)

    monkeypatch.setenv(
        "FACTORY_RETENTION_LANGFUSE_DSN",
        "postgresql://postgres:postgres@external-langfuse.db.internal:5432/langfuse",
    )
    op_err = _install_fake_psycopg(monkeypatch, "connection refused")
    with pytest.raises(op_err):
        _prune_langfuse(days=30)
