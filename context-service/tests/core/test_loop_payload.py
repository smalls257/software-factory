from src.core.loop_payload import normalize_loop_payload


def test_top_level_execution_mode_is_copied_into_graph():
    result = normalize_loop_payload({"execution_mode": "observer", "graph": {}})

    assert result["graph"]["execution_mode"] == "observer"


def test_input_is_not_mutated():
    payload = {"execution_mode": "observer", "graph": {"nodes": []}}

    normalize_loop_payload(payload)

    assert payload == {"execution_mode": "observer", "graph": {"nodes": []}}


def test_graph_declared_mode_wins_over_top_level():
    result = normalize_loop_payload({"execution_mode": "observer", "graph": {"execution_mode": "sandbox"}})

    assert result["graph"]["execution_mode"] == "sandbox"


def test_payload_without_mode_or_dict_graph_passes_through():
    assert normalize_loop_payload({"graph": {}}) == {"graph": {}}
    assert normalize_loop_payload({"execution_mode": "observer", "graph": None})["graph"] is None
