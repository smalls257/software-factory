"""The suite once ran against the live database because that was its default."""
import pytest

from .conftest import TEST_DB_URL, choose_test_database

LIVE = "postgresql://postgres:postgres@localhost:5432/factory_orchestrator"


@pytest.mark.parametrize("env", [
    {"POSTGRES_URL": LIVE}, {"TEST_POSTGRES_URL": LIVE}, {"POSTGRES_URL": "postgresql://postgres@localhost/factory_orchestrator"},
])
def test_the_live_database_is_refused(env):
    with pytest.raises(pytest.exit.Exception, match="live database"):
        choose_test_database(env)


def test_with_no_setting_the_test_server_is_used():
    assert choose_test_database({}) == TEST_DB_URL


def test_ci_may_use_its_own_throwaway_database():
    assert choose_test_database({"CI": "true", "POSTGRES_URL": LIVE}) == LIVE
