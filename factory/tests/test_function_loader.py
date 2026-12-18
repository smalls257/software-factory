import pytest
from factory.function_loader import load_node_function


def test_load_returns_callable_by_dotted_path():
    fn = load_node_function("json.loads")
    assert callable(fn)
    assert fn.__name__ == "loads"


def test_load_nonexistent_module_raises_import_error():
    with pytest.raises(ImportError):
        load_node_function("nonexistent.module.func")


def test_load_nonexistent_function_raises_attribute_error():
    with pytest.raises(AttributeError):
        load_node_function("json.nonexistent_func")


def test_load_ref_without_dots_raises_value_error():
    with pytest.raises(ValueError):
        load_node_function("no_dots_here")


def test_load_resolves_catalog_node_impl_bound_async_method():
    fn = load_node_function("factory.catalog_nodes.check_health_url.NODE_IMPL.run")
    assert callable(fn)
