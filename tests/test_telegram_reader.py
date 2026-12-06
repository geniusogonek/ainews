from datetime import datetime, timezone

import pytest

import ainews.adapters.telegram_reader as reader_module


class FakeMessage:
    def __init__(self, message_id, text="Тестовая публикация"):
        self.id = message_id
        self.message = text
        self.date = datetime.now(timezone.utc)


class FakeDatabase:
    def __init__(self, last_id=0, duplicate=False):
        self.last_id = last_id
        self.duplicate = duplicate
        self.saved_posts = []
        self.cursors = []

    async def get_source_last_message_id(self, source):
        return self.last_id

    async def add_post(self, **kwargs):
        self.saved_posts.append(kwargs)
        return None if self.duplicate else len(self.saved_posts)

    async def set_source_last_message_id(self, source, message_id):
        self.last_id = message_id
        self.cursors.append(message_id)


class FakeClient:
    def __init__(self, messages):
        self.messages = messages
        self.calls = []

    async def get_entity(self, username):
        return username

    def iter_messages(self, entity, **kwargs):
        self.calls.append(kwargs)

        async def iterator():
            for message in self.messages:
                yield message

        return iterator()


def make_reader(monkeypatch, db, client, sources=None):
    monkeypatch.setattr(
        reader_module,
        "get_enabled_sources",
        lambda: sources or [
            {
                "username": "@test_channel",
                "name": "Тестовый канал",
                "enabled": True,
            }
        ],
    )
    monkeypatch.setattr(
        reader_module.settings,
        "telegram_api_id",
        12345,
    )
    monkeypatch.setattr(
        reader_module.settings,
        "telegram_api_hash",
        "test_hash",
    )
    monkeypatch.setattr(
        reader_module.settings,
        "telegram_session_name",
        "test_session",
    )
    monkeypatch.setattr(
        reader_module.settings,
        "max_messages_per_cycle",
        100,
    )
    monkeypatch.setattr(
        reader_module,
        "TelegramClient",
        lambda *args, **kwargs: client,
    )

    return reader_module.TelegramReader(db)


@pytest.mark.asyncio
async def test_first_run_reads_latest_messages_in_chronological_order(
    monkeypatch,
):
    db = FakeDatabase(last_id=0)
    client = FakeClient([
        FakeMessage(30),
        FakeMessage(29),
        FakeMessage(28),
    ])
    reader = make_reader(monkeypatch, db, client)

    stats = await reader.collect_once()

    assert stats["saved"] == 3
    assert stats["errors"] == 0
    assert [
        post["message_id"] for post in db.saved_posts
    ] == [28, 29, 30]
    assert db.last_id == 30
    assert client.calls[0] == {}


@pytest.mark.asyncio
async def test_incremental_run_uses_saved_cursor(monkeypatch):
    db = FakeDatabase(last_id=10)
    client = FakeClient([
        FakeMessage(11),
        FakeMessage(12),
    ])
    reader = make_reader(monkeypatch, db, client)

    stats = await reader.collect_once()

    assert stats["saved"] == 2
    assert db.last_id == 12
    assert client.calls[0]["min_id"] == 10
    assert client.calls[0]["reverse"] is True


@pytest.mark.asyncio
async def test_duplicate_message_is_not_counted_as_saved(monkeypatch):
    db = FakeDatabase(last_id=10, duplicate=True)
    client = FakeClient([FakeMessage(11)])
    reader = make_reader(monkeypatch, db, client)

    stats = await reader.collect_once()

    assert stats["saved"] == 0
    assert stats["duplicates"] == 1
    assert db.last_id == 11


@pytest.mark.asyncio
async def test_empty_message_advances_cursor_without_saving(monkeypatch):
    db = FakeDatabase(last_id=10)
    client = FakeClient([FakeMessage(11, text="   ")])
    reader = make_reader(monkeypatch, db, client)

    stats = await reader.collect_once()

    assert stats["received"] == 1
    assert stats["saved"] == 0
    assert db.saved_posts == []
    assert db.last_id == 11


@pytest.mark.asyncio
async def test_first_run_skips_messages_older_than_lookback(monkeypatch):
    from datetime import timedelta
    from ainews.settings import settings

    monkeypatch.setattr(settings, "initial_lookback_hours", 1)

    db = FakeDatabase(last_id=0)

    recent = FakeMessage(12)
    old = FakeMessage(11)
    old.date = datetime.now(timezone.utc) - timedelta(hours=2)

    client = FakeClient([recent, old])
    reader = make_reader(monkeypatch, db, client)

    stats = await reader.collect_once()

    assert stats["received"] == 1
    assert stats["saved"] == 1
    assert len(db.saved_posts) == 1
    assert db.saved_posts[0]["message_id"] == 12
    assert db.last_id == 12
