from __future__ import annotations
import pytest
from factory.result import Ok, Err


class TestResult:
    def test_ok_holds_value(self):
        result = Ok(42)
        match result:
            case Ok(value):
                assert value == 42
            case Err():
                pytest.fail("Expected Ok")

    def test_err_holds_message(self):
        result = Err("not found")
        match result:
            case Ok():
                pytest.fail("Expected Err")
            case Err(error):
                assert error == "not found"

    def test_ok_is_truthy(self):
        assert Ok(1)

    def test_err_matches_in_pattern(self):
        result = Err("fail")
        matched = False
        match result:
            case Ok():
                pytest.fail("Expected Err")
            case Err():
                matched = True
        assert matched

    def test_ok_is_frozen(self):
        r = Ok(1)
        with pytest.raises(Exception):
            r.value = 2  # type: ignore

    def test_err_is_frozen(self):
        r = Err("msg")
        with pytest.raises(Exception):
            r.error = "other"  # type: ignore
