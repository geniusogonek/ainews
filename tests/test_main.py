import pytest

from main import run_cycle


@pytest.mark.asyncio
async def test_run_cycle_collects_before_processing():
    calls = []

    class FakeReader:
        async def collect_once(self):
            calls.append("reader")
            return {"saved": 3, "errors": 0}

    class FakePipeline:
        async def process_pending(self, limit=20):
            calls.append(("pipeline", limit))
            return {"total": 3, "new_events": 1, "errors": 0}

    result = await run_cycle(FakeReader(), FakePipeline())

    assert calls == ["reader", ("pipeline", 5)]
    assert result["reader"]["saved"] == 3
    assert result["pipeline"]["new_events"] == 1
