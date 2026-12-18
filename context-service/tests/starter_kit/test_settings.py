from pathlib import Path

import pytest

from src.starter_kit import load_kit_settings


def test_unset_mode_means_required_with_default_directory():
    settings = load_kit_settings({})
    assert (settings.mode, settings.directory) == ("required", Path("/opt/starter-kit"))


def test_disabled_mode_and_custom_directory_are_honored():
    settings = load_kit_settings({"FACTORY_STARTER_KIT": "disabled", "FACTORY_STARTER_KIT_DIR": "/kit"})
    assert (settings.mode, settings.directory) == ("disabled", Path("/kit"))


def test_unknown_mode_raises_naming_the_value():
    with pytest.raises(ValueError, match="optional"):
        load_kit_settings({"FACTORY_STARTER_KIT": "optional"})
