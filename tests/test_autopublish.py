from types import SimpleNamespace

import pytest

from ainews.database import Database
from ainews.adapters.telegram_publisher import TelegramPublisher


@pytest.mark.asyncio
async def test_publication_queue_saves_new_and_update(tmp_path):
    db = Database(tmp_path / "test.db")
    await db.connect()
    await db.initialize()

    try:
        post_id = await db.add_post(
            source="test",
            source_name="Тестовый источник",
            message_id=1,
            message_date="2026-12-06",
            text="Новость",
            url="https://example.com/1",
            content_hash="hash-1",
        )
        event_id = await db.create_event(
            title="Событие",
            summary="Описание",
            category="world",
            importance=0.9,
            confidence=0.95,
        )

        await db.enqueue_publication(
            post_id=post_id,
            event_id=event_id,
            publication_type="new",
            text="Ребят, тут важное произошло.",
        )

        pending = await db.get_pending_publications()
        assert len(pending) == 1
        assert pending[0]["publication_type"] == "new"

        await db.mark_publication_sent(
            queue_id=pending[0]["id"],
            event_id=event_id,
            chat_id=-100123,
            message_id=501,
            publication_type="new",
        )

        original = await db.get_original_publication(event_id)
        assert original["message_id"] == 501

        post2_id = await db.add_post(
            source="test",
            source_name="Тестовый источник",
            message_id=2,
            message_date="2026-12-06",
            text="Обновление",
            url="https://example.com/2",
            content_hash="hash-2",
        )

        await db.enqueue_publication(
            post_id=post2_id,
            event_id=event_id,
            publication_type="update",
            text="Ребят, появилось важное обновление.",
            reply_to_message_id=original["message_id"],
        )

        pending = await db.get_pending_publications()
        assert len(pending) == 1
        assert pending[0]["reply_to_message_id"] == 501

        await db.mark_publication_sent(
            queue_id=pending[0]["id"],
            event_id=event_id,
            chat_id=-100123,
            message_id=502,
            publication_type="update",
        )

        original = await db.get_original_publication(event_id)
        assert original["message_id"] == 501

        stats = await db.get_stats()
        assert stats["publications"] == 2

    finally:
        await db.close()


@pytest.mark.asyncio
async def test_publisher_sends_update_as_reply(monkeypatch):
    from ainews.settings import settings

    monkeypatch.setattr(settings, "auto_publish", True)
    monkeypatch.setattr(settings, "dry_run", False)
    monkeypatch.setattr(settings, "bot_token", "test-token")
    monkeypatch.setattr(settings, "target_chat_id", "-100123")

    class FakeBot:
        def __init__(self):
            self.call = None

        async def send_message(self, **kwargs):
            self.call = kwargs
            return SimpleNamespace(message_id=777)

    bot = FakeBot()
    publisher = TelegramPublisher(bot=bot)

    message_id = await publisher.publish({
        "text": "Важное обновление",
        "publication_type": "update",
        "reply_to_message_id": 501,
    })

    assert message_id == 777
    assert bot.call["chat_id"] == -100123
    assert bot.call["reply_to_message_id"] == 501
    assert bot.call["text"] == "Важное обновление"


@pytest.mark.asyncio
async def test_publisher_respects_dry_run(monkeypatch):
    from ainews.settings import settings

    monkeypatch.setattr(settings, "auto_publish", True)
    monkeypatch.setattr(settings, "dry_run", True)
    monkeypatch.setattr(settings, "bot_token", "test-token")
    monkeypatch.setattr(settings, "target_chat_id", "-100123")

    publisher = TelegramPublisher()

    assert publisher.enabled is False

    with pytest.raises(RuntimeError):
        await publisher.publish({
            "text": "Не должно отправиться",
            "publication_type": "new",
        })
