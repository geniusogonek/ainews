from types import SimpleNamespace

import pytest

from ainews.ai_engine import Opinion
from ainews.pipeline import NewsPipeline


class FakeDatabase:
    def __init__(self):
        self.saved_opinions = []
        self.saved_facts = []

    async def add_fact(self, **kwargs):
        self.saved_facts.append(kwargs)

    async def add_opinion(self, **kwargs):
        self.saved_opinions.append(kwargs)


@pytest.mark.asyncio
async def test_pipeline_saves_opinion_text():
    db = FakeDatabase()
    pipeline = NewsPipeline(db, ai_engine=None)

    result = SimpleNamespace(
        facts=[],
        opinions=[
            Opinion(
                author="Автор",
                text="Это мнение автора публикации",
            )
        ],
    )

    await pipeline._save_facts_and_opinions(
        event_id=7,
        post={
            "id": 15,
            "source_name": "Тестовый канал",
        },
        result=result,
    )

    assert len(db.saved_opinions) == 1
    assert db.saved_opinions[0]["opinion"] == (
        "Это мнение автора публикации"
    )
    assert db.saved_opinions[0]["author"] == "Автор"
    assert db.saved_opinions[0]["event_id"] == 7
