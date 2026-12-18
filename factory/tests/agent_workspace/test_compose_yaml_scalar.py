"""F-25: compose values must survive YAML parsing and compose interpolation byte for byte."""
import pytest
import yaml

from factory.agent_workspace._compose_yaml import yaml_scalar

NASTY_VALUES = [
    'plain',
    'ends with backslash\\',
    'back\\"slash then quote',
    'dollar $HOME and ${TOKEN}',
    'line one\nline two',
    'tab\there',
    'unicode é中',
    '"',
    'k\U0001F600',
    'astral \U0001D11E clef',
    'line sep \u2028 and \u2029 and \u0085',
    'nul-ish \x01 and del \x7f',
    'literal \\ud83d text',
]


@pytest.mark.parametrize("value", NASTY_VALUES)
def test_scalar_round_trips_through_yaml_with_dollars_doubled(value):
    parsed = yaml.safe_load(f"key: {yaml_scalar(value)}")["key"]
    # Compose turns `$$` back into a literal `$`, so undoing that must give the original.
    assert parsed.replace("$$", "$") == value


def test_a_dollar_is_never_left_for_compose_to_interpolate():
    parsed = yaml.safe_load(f"key: {yaml_scalar('a$b')}")["key"]
    assert "$$" in parsed


def test_the_scalar_stays_on_one_line_so_log_redaction_covers_it():
    assert "\n" not in yaml_scalar("a\nb")
