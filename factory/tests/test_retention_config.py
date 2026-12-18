"""Retention config resolves per-store windows from env with global fallback."""
from factory.retention.config import RetentionConfig


def test_defaults_use_global_window(monkeypatch):
    monkeypatch.setenv("FACTORY_RETENTION_DAYS", "30")
    monkeypatch.delenv("FACTORY_RETENTION_POSTGRES_DAYS", raising=False)
    cfg = RetentionConfig.from_env()
    assert cfg.postgres_days == 30
    assert cfg.redis_days == 30
    assert cfg.langfuse_days == 30


def test_per_store_override_wins(monkeypatch):
    monkeypatch.setenv("FACTORY_RETENTION_DAYS", "30")
    monkeypatch.setenv("FACTORY_RETENTION_POSTGRES_DAYS", "7")
    cfg = RetentionConfig.from_env()
    assert cfg.postgres_days == 7
    assert cfg.redis_days == 30  # still global


def test_docker_default_is_seven_days(monkeypatch):
    monkeypatch.delenv("FACTORY_RETENTION_DOCKER_DAYS", raising=False)
    monkeypatch.setenv("FACTORY_RETENTION_DAYS", "30")
    cfg = RetentionConfig.from_env()
    assert cfg.docker_days == 7  # docker prunes sooner by design


def test_tmpdir_default_is_24_hours(monkeypatch):
    monkeypatch.delenv("FACTORY_RETENTION_TMPDIR_HOURS", raising=False)
    cfg = RetentionConfig.from_env()
    assert cfg.tmpdir_hours == 24


def test_empty_override_falls_back_to_global(monkeypatch):
    monkeypatch.setenv("FACTORY_RETENTION_DAYS", "14")
    monkeypatch.setenv("FACTORY_RETENTION_POSTGRES_DAYS", "")  # empty = fallback
    cfg = RetentionConfig.from_env()
    assert cfg.postgres_days == 14
