from factory.state_restore import restorable_state_fields


def test_a_resumed_run_never_takes_back_the_old_sandbox_identity():
    saved = {"container_id": "gone", "workspace": "/old", "status": "running", "not_a_field": 1}
    assert restorable_state_fields(saved) == {"status": "running"}
