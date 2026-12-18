from factory import worker_identity


def test_worker_id_prefers_the_configured_id(monkeypatch):
    monkeypatch.setenv("FACTORY_WORKER_ID", "factory-worker-1")
    assert worker_identity.worker_id() == "factory-worker-1"


def test_worker_id_defaults_to_host_and_pid(monkeypatch):
    monkeypatch.delenv("FACTORY_WORKER_ID", raising=False)
    monkeypatch.setattr(worker_identity.socket, "gethostname", lambda: "box")
    monkeypatch.setattr(worker_identity.os, "getpid", lambda: 7)
    assert worker_identity.worker_id() == "box-7"
