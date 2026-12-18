import pytest

from src.implementations.repository import PostgresMemoryRepository


@pytest.mark.asyncio
async def test_update_rejects_unknown_column():
    # No pool needed — validation must happen before any DB call.
    repo = PostgresMemoryRepository(pool=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown column"):
        await repo.update(
            "11111111-1111-1111-1111-111111111111",
            {"; DROP TABLE memories; --": "v"},
        )


@pytest.mark.asyncio
async def test_update_rejects_non_whitelisted_column():
    repo = PostgresMemoryRepository(pool=None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="unknown column"):
        await repo.update(
            "11111111-1111-1111-1111-111111111111",
            {"id": "x"},
        )
