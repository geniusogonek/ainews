import pytest

from ainews.database import Database


@pytest.mark.asyncio
async def test_database():
    db = Database()

    await db.connect()
    await db.initialize()

    event_id = await db.create_event(
        title="Тестовое событие",
        summary="Проверка базы данных",
        category="test",
        importance=0.8,
        confidence=0.9,
    )

    event = await db.get_event(event_id)

    assert event is not None
    assert event["title"] == "Тестовое событие"

    await db.close()
