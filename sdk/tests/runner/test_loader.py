import pytest

from factory_sdk.runner.loader import load_node_function


def test_resolves_dotted_path():
    fn = load_node_function("json.loads")
    assert callable(fn)
    assert fn.__name__ == "loads"


def test_missing_module_raises_import_error():
    with pytest.raises(ImportError):
        load_node_function("definitely.not.a.real.module.func")


def test_missing_attr_raises_attribute_error():
    with pytest.raises(AttributeError):
        load_node_function("json.absolutely_not_a_func")


def test_no_dot_raises_value_error():
    with pytest.raises(ValueError):
        load_node_function("nodots")


def test_resolves_nested_object_attribute_and_preserves_missing_submodule_error():
    fn = load_node_function("json.JSONDecoder.decode")
    assert callable(fn)
    with pytest.raises(ImportError):
        load_node_function("json.nonexistent_submod.func")
