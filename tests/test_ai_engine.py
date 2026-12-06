import pytest

from ainews.ai_engine import AIEngine, AnalysisResult


def test_parse_valid_json():
    raw = """
    {
        "action": "new_event",
        "event_id": null,
        "title": "Тестовое событие",
        "summary": "Краткое описание",
        "category": "world",
        "importance": 0.8,
        "confidence": 0.9,
        "update_score": 0.0,
        "facts": ["Источник сообщает о событии"],
        "opinions": [],
        "quotes": [],
        "reason": "Есть значимая информация"
    }
    """

    parsed = AIEngine._extract_json(raw)
    result = AnalysisResult.model_validate(parsed)
    result.validate_action()

    assert result.action == "new_event"
    assert result.title == "Тестовое событие"


def test_parse_json_inside_markdown():
    raw = '```json\n{"action": "ignore"}\n```'

    parsed = AIEngine._extract_json(raw)

    assert parsed["action"] == "ignore"


def test_reject_invalid_action():
    result = AnalysisResult(action="something_else")

    with pytest.raises(ValueError):
        result.validate_action()


def test_update_requires_event_id():
    result = AnalysisResult(action="update_event")

    with pytest.raises(ValueError):
        result.validate_action()


def test_new_event_requires_title():
    result = AnalysisResult(action="new_event", title="")

    with pytest.raises(ValueError):
        result.validate_action()


def test_reject_invalid_json():
    with pytest.raises(ValueError):
        AIEngine._extract_json("это не JSON")
