import pytest

from factory_sdk.loader import load_loop
from factory_sdk.result import Err, Ok
from loop_sources import NO_LOOP, VALID_LOOP


def test_a_file_with_a_loop_loads_its_definition_dict(tmp_path):
    source = tmp_path / "demo.py"
    source.write_text(VALID_LOOP)

    result = load_loop(str(source))

    assert isinstance(result, Ok)
    assert result.value["name"] == "demo"


def test_a_file_without_a_loop_is_an_err_naming_the_file(tmp_path):
    source = tmp_path / "plain.py"
    source.write_text(NO_LOOP)

    result = load_loop(str(source))

    assert isinstance(result, Err)
    assert str(source) in result.error


def test_a_missing_file_still_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_loop(str(tmp_path / "absent.py"))
