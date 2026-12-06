import json
import logging
from typing import Any, Mapping, Sequence

from openai import AsyncOpenAI
from pydantic import BaseModel, Field, ValidationError

from ainews.settings import settings


logger = logging.getLogger(__name__)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class Opinion(BaseModel):
    author: str = "Неизвестен"
    text: str


class Quote(BaseModel):
    author: str = "Неизвестен"
    text: str


class AnalysisResult(BaseModel):
    action: str
    event_id: int | None = None

    title: str = ""
    summary: str = ""
    category: str = "other"

    importance: float = Field(default=0.0, ge=0.0, le=1.0)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    update_score: float = Field(default=0.0, ge=0.0, le=1.0)

    facts: list[str] = Field(default_factory=list)
    opinions: list[Opinion] = Field(default_factory=list)
    quotes: list[Quote] = Field(default_factory=list)

    reason: str = ""

    def validate_action(self) -> "AnalysisResult":
        if self.action not in {"ignore", "new_event", "update_event"}:
            raise ValueError(f"Unknown AI action: {self.action}")

        if self.action == "new_event" and not self.title.strip():
            raise ValueError("new_event requires a title")

        if self.action == "update_event" and self.event_id is None:
            raise ValueError("update_event requires event_id")

        return self


class AIEngine:
    def __init__(self):
        self.client: AsyncOpenAI | None = None

    def _get_client(self) -> AsyncOpenAI:
        if not settings.openrouter_api_key:
            raise RuntimeError(
                "OPENROUTER_API_KEY is empty. Add your key to .env"
            )

        if self.client is None:
            self.client = AsyncOpenAI(
                api_key=settings.openrouter_api_key,
                base_url=OPENROUTER_BASE_URL,
                default_headers={
                    "X-Title": "AINews",
                },
            )

        return self.client

    async def close(self):
        if self.client is not None:
            await self.client.close()
            self.client = None

    @staticmethod
    def _prepare_post(post: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "id": post.get("id"),
            "source": post.get("source", "unknown"),
            "source_name": post.get("source_name", "Неизвестный источник"),
            "message_date": post.get("message_date"),
            "url": post.get("url"),
            "text": str(post.get("text", ""))[:12000],
        }

    @staticmethod
    def _prepare_events(
        events: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        prepared = []

        for event in events:
            prepared.append({
                "id": event.get("id"),
                "title": event.get("title", ""),
                "summary": event.get("summary", ""),
                "category": event.get("category", ""),
                "last_updated": event.get("last_updated", ""),
            })

        return prepared

    @staticmethod
    def _extract_json(content: str) -> dict[str, Any]:
        content = content.strip()

        if content.startswith("```"):
            lines = content.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            content = "\n".join(lines).strip()

        try:
            result = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ValueError("AI returned invalid JSON") from exc

        if not isinstance(result, dict):
            raise ValueError("AI response must be a JSON object")

        return result

    async def analyze_post(
        self,
        post: Mapping[str, Any],
        recent_events: Sequence[Mapping[str, Any]],
    ) -> AnalysisResult:
        client = self._get_client()

        post_data = self._prepare_post(post)
        event_data = self._prepare_events(recent_events)

        system_prompt = """
Ты — аналитический движок AINews, который обрабатывает публикации
Telegram-каналов.

Твоя задача — определить, содержит ли публикация значимую новость,
создаёт ли она новую историю или обновляет уже известное событие.

ВЕРНИ ТОЛЬКО ОДИН JSON-ОБЪЕКТ. Не используй Markdown и пояснения
за пределами JSON.

Допустимые action:
1. ignore — реклама, шум, личная бытовая запись, недостаточно данных
   или публикация без самостоятельной новостной ценности.
2. new_event — значимое событие, которого нет среди переданных событий.
3. update_event — новая существенная информация о конкретном событии
   из переданного списка. Укажи его точный event_id.

ПРАВИЛА:
- Главный фокус AINews — важные события в России и мире,
  имеющие широкое общественное, политическое, экономическое
  или международное значение.
- В первую очередь рассматривай: международные отношения,
  войны и конфликты, дипломатические решения, действия
  государств и правительств, выборы, безопасность,
  крупные экономические изменения, санкции, кризисы,
  масштабные катастрофы, значимые технологические и научные
  прорывы с заметным влиянием на общество.
- События в России имеют высокий приоритет, если они
  затрагивают общество, государство, экономику или безопасность.
- Учитывай события в других странах, если они имеют
  международные последствия или широкий общественный резонанс.
- НЕ создавай события о выходе книг, фильмов, альбомов,
  обычных культурных мероприятиях и развлекательных новостях.
- НЕ создавай события о частных инвестициях, коллекционных
  предметах, отдельных покупках, нишевых рынках и необычных
  увлечениях, если они не имеют широкого экономического
  или общественного значения.
- НЕ создавай события о частной жизни отдельных людей,
  кадровых изменениях низкого уровня, бытовых происшествиях
  и локальных новостях без широких последствий.
- Известность человека или необычность истории сами по себе
  не делают публикацию важной.
- Если публикация не соответствует указанному масштабу,
  выбирай action=ignore.
- При сомнении между new_event и ignore выбирай ignore.
- Не выдумывай факты, имена, даты, числа и обстоятельства.
- Не считай утверждение доказанным только потому, что его опубликовал
  известный или приоритетный источник.
- Разделяй проверяемые утверждения и оценки автора.
- Мнения помещай только в opinions и указывай автора, если он известен.
- Цитаты помещай в quotes только если они дословно присутствуют
  в исходной публикации. Не сочиняй цитаты.
- Если автора мнения или цитаты установить нельзя, используй
  "Неизвестен".
- Не превращай предположение, прогноз или обвинение в установленный факт.
- Если публикация лишь повторяет известное без новой информации,
  выбирай ignore.
- update_event допустим только при совпадении конкретной истории.
- Не связывай события только по общей теме, стране или участникам.
- Сравнивай конкретное происшествие, место, участников и обстоятельства.
- Если совпадает только тема, но событие другое, выбирай new_event.
- Не объединяй несколько самостоятельных событий в одну историю.
- Не добавляй в summary факты из других событий.
- Обновление должно содержать новый проверяемый факт, которого ещё нет
  в существующей истории.
- Повтор, перефразирование или уточнение без новых фактов — ignore.
- Не выбирай update_event, если не можешь уверенно определить,
  какой новый факт относится к выбранному event_id.
  Не связывай события только по общей теме.
- Если уверенность низкая, выбирай ignore.
- summary должно быть кратким и нейтральным.
- importance: новостная значимость от 0 до 1.
- confidence: уверенность в правильности классификации от 0 до 1.
- update_score: значимость именно нового обновления от 0 до 1.
- facts — короткие утверждения, прямо поддержанные текстом публикации.
  При необходимости формулируй их как "Источник сообщает, что...".
- reason — короткое объяснение решения.

ФОРМАТ:
{
  "action": "ignore | new_event | update_event",
  "event_id": null,
  "title": "",
  "summary": "",
  "category": "politics | economy | technology | society | world | science | other",
  "importance": 0.0,
  "confidence": 0.0,
  "update_score": 0.0,
  "facts": [],
  "opinions": [
    {"author": "Имя или Неизвестен", "text": "Суть мнения"}
  ],
  "quotes": [
    {"author": "Имя или Неизвестен", "text": "Дословная цитата"}
  ],
  "reason": ""
}

Для action=ignore остальные поля заполняй пустыми значениями
или нулевыми оценками. Не создавай факты и цитаты ради заполнения.
"""

        user_prompt = {
            "publication": post_data,
            "existing_events": event_data,
            "thresholds": {
                "min_news_score": settings.min_news_score,
                "min_confidence": settings.min_confidence,
                "min_update_score": settings.min_update_score,
            },
        }

        response = await client.chat.completions.create(
            model=settings.ai_model,
            temperature=0.2,
            max_tokens=1800,
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": json.dumps(
                        user_prompt,
                        ensure_ascii=False,
                        default=str,
                    ),
                },
            ],
        )

        content = response.choices[0].message.content

        if not content:
            raise ValueError("AI returned an empty response")

        try:
            raw_result = self._extract_json(content)
            result = AnalysisResult.model_validate(raw_result)
            result.validate_action()
        except (ValidationError, ValueError) as exc:
            logger.warning("AI response validation failed: %s", exc)
            raise

        if result.action == "new_event":
            if result.importance < settings.min_news_score:
                result.action = "ignore"
                result.reason = "Importance is below configured threshold"

        if result.confidence < settings.min_confidence:
            result.action = "ignore"
            result.reason = "Confidence is below configured threshold"

        if (
            result.action == "update_event"
            and result.update_score < settings.min_update_score
        ):
            result.action = "ignore"
            result.reason = "Update score is below configured threshold"

        if result.action == "update_event":
            valid_event_ids = {
                event.get("id") for event in event_data
            }
            if result.event_id not in valid_event_ids:
                result.action = "ignore"
                result.reason = "AI selected an event outside the supplied context"

        return result
