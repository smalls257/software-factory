"""Tiny app with one obvious bug — used as a fixture for agent role tests."""


def calculate_discount(price: float, percent: float) -> float:
    """Return price after applying a percentage discount.

    Bug: percent is treated as a raw multiplier instead of being divided by 100.
    E.g. calculate_discount(100.0, 10) returns -900.0 instead of 90.0.
    """
    return price - (price * percent)


def add(a: int, b: int) -> int:
    return a + b
