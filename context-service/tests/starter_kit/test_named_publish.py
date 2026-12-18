from src.models.artifact_models import Skill
from src.starter_kit.named_publish import publish_named_item

from .kit_fixtures import FakeNamedRepo


def _skill(version=1, **overrides) -> Skill:
    overrides.setdefault("instructions", "kit text")
    return Skill(name="review", version=version, **overrides)


async def test_absent_row_is_published():
    repo = FakeNamedRepo()
    assert await publish_named_item(repo, _skill()) is True
    assert repo.names() == ["review"]


async def test_higher_kit_version_replaces_an_active_row():
    repo = FakeNamedRepo()
    repo.rows["review"] = _skill(1, instructions="old")
    await publish_named_item(repo, _skill(2))
    assert repo.rows["review"].version == 2


async def test_same_or_lower_kit_version_leaves_the_row_alone():
    repo = FakeNamedRepo()
    repo.rows["review"] = _skill(2, instructions="operator edit")
    for version in (1, 2):
        assert await publish_named_item(repo, _skill(version)) is False
    assert repo.upserts == [] and repo.rows["review"].instructions == "operator edit"


async def test_inactive_row_stays_off_even_for_a_higher_kit_version():
    repo = FakeNamedRepo()
    repo.rows["review"] = _skill(1, is_active=False)
    await publish_named_item(repo, _skill(5))
    assert repo.upserts == [] and repo.rows["review"].is_active is False
