"""Engine vocabulary: which provider `engines` maps can be stored."""
import pytest

from src.core.engines import provider_engines_problem, unknown_engine_ids

BOTH = {"pi": {"env_vars": {"A": "1"}, "provider_family": "fam"}, "cli": {"env_vars": {}, "bin": "tool"}}


def test_a_map_with_both_known_engines_is_storable():
    assert provider_engines_problem(BOTH) is None


def test_an_empty_map_is_storable_because_it_means_serves_none():
    assert provider_engines_problem({}) is None


@pytest.mark.parametrize("bin_value", [None, "", "   "])
def test_a_cli_block_without_a_binary_name_is_refused(bin_value):
    problem = provider_engines_problem({"cli": {"env_vars": {}, "bin": bin_value}})
    assert problem is not None and "engines.cli.bin" in problem


def test_a_cli_block_with_no_bin_key_at_all_is_refused():
    assert "engines.cli.bin" in provider_engines_problem({"cli": {}})


def test_a_pi_block_needs_no_binary_name():
    assert provider_engines_problem({"pi": {}}) is None


def test_an_unknown_engine_id_is_refused_by_name():
    assert "'gpt'" in provider_engines_problem({"gpt": {}})


@pytest.mark.parametrize("bad", [[], "pi", None, 3])
def test_a_map_that_is_not_an_object_is_refused(bad):
    assert provider_engines_problem(bad) is not None


def test_a_block_that_is_not_an_object_is_refused():
    assert "engines.pi must be an object" == provider_engines_problem({"pi": "x"})


def test_block_env_vars_must_be_an_object():
    assert "env_vars" in provider_engines_problem({"pi": {"env_vars": ["A"]}})


def test_unknown_engine_ids_keeps_input_order():
    assert unknown_engine_ids(["cli", "x", "pi", "y"]) == ["x", "y"]
