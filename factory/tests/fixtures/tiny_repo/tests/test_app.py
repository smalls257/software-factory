from src.app import add, calculate_discount


def test_add():
    assert add(2, 3) == 5


def test_ten_percent_discount():
    # Expects 90.0; the current implementation returns -900.0
    assert calculate_discount(100.0, 10) == 90.0
