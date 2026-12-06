import logging
from typing import Any

from ainews.ai_engine import AIEngine
from ainews.database import Database

logger = logging.getLogger(__name__)


class NewsPipeline:
    """Сбор, AI-анализ, группировка событий и публикация новостей."""

    def __init__(
        self,
        db: Database,
        ai_engine: AIEngine,
        publisher=None,
    ):
        self.db = db
        self.ai_engine = ai_engine
        self.publisher = publisher

    def _format_publication(
        self,
        title: str,
        summary: str,
        post: dict[str, Any],
        update: bool = False,
    ) -> str:
        if update:
            lead = "Появилось обновление:"
        else:
            lead = ""

        parts = [
            lead,
            "",
            title.strip(),
            "",
            summary.strip(),
        ]

        source = post.get("source_name") or post.get("source")
        url = post.get("url")

        if source:
            parts.extend(["", f"Источник: {source}"])
        if url:
            parts.append(str(url))

        return "\n".join(parts)[:4096]

    async def _queue_publication(
        self,
        post: dict[str, Any],
        event_id: int,
        publication_type: str,
        title: str,
        summary: str,
        reply_to_message_id: int | None = None,
    ):
        if self.publisher is None or not self.publisher.enabled:
            return

        text = self._format_publication(
            title=title,
            summary=summary,
            post=post,
            update=(publication_type == "update"),
        )

        await self.db.enqueue_publication(
            post_id=post["id"],
            event_id=event_id,
            publication_type=publication_type,
            text=text,
            reply_to_message_id=reply_to_message_id,
        )

    async def process_post(
        self,
        post: dict[str, Any],
        recent_events: list[dict[str, Any]] | None = None,
    ) -> str:
        post = dict(post)
        post_id = post["id"]

        if recent_events is None:
            rows = await self.db.get_recent_events()
            recent_events = [dict(row) for row in rows]

        result = await self.ai_engine.analyze_post(post, recent_events)

        if result.action == "ignore":
            await self.db.mark_processed(post_id)
            logger.info("Публикация %s пропущена: %s", post_id, result.reason)
            return "ignored"

        if result.action == "new_event":
            event_id = await self.db.create_event(
                title=result.title,
                summary=result.summary,
                category=result.category,
                importance=result.importance,
                confidence=result.confidence,
            )

            await self.db.attach_post_to_event(
                event_id, post_id, relation="initial"
            )
            await self._save_facts_and_opinions(event_id, post, result)

            await self._queue_publication(
                post=post,
                event_id=event_id,
                publication_type="new",
                title=result.title,
                summary=result.summary,
            )

            await self.db.mark_processed(post_id)

            logger.info(
                "Создано событие #%s из публикации #%s: %s",
                event_id, post_id, result.title,
            )
            return "new_event"

        if result.action == "update_event":
            event_id = result.event_id

            if event_id is None:
                raise ValueError("AI вернул update_event без event_id")

            known_event_ids = {
                int(event["id"])
                for event in recent_events
                if event.get("id") is not None
            }

            if event_id not in known_event_ids:
                raise ValueError(
                    f"AI попытался обновить неизвестное событие #{event_id}"
                )

            await self.db.update_event(
                event_id=event_id,
                title=result.title,
                summary=result.summary,
                category=result.category,
                importance=result.importance,
                confidence=result.confidence,
            )

            await self.db.attach_post_to_event(
                event_id, post_id, relation="update"
            )
            await self._save_facts_and_opinions(event_id, post, result)

            if self.publisher is not None and self.publisher.enabled:
                original = await self.db.get_original_publication(event_id)

                if original is not None:
                    await self._queue_publication(
                        post=post,
                        event_id=event_id,
                        publication_type="update",
                        title=result.title,
                        summary=result.summary,
                        reply_to_message_id=original["message_id"],
                    )
                else:
                    logger.info(
                        "Событие #%s ещё не публиковалось. "
                        "Обновление не отправляется отдельным сообщением.",
                        event_id,
                    )

            await self.db.mark_processed(post_id)

            logger.info(
                "Обновлено событие #%s публикацией #%s",
                event_id, post_id,
            )
            return "updated"

        raise ValueError(f"Неизвестное действие AI: {result.action}")

    async def _save_facts_and_opinions(
        self,
        event_id: int,
        post: dict[str, Any],
        result: Any,
    ) -> None:
        source = post.get("source_name") or post.get("source") or "unknown"
        post_id = post["id"]

        for fact in result.facts:
            if not fact.strip():
                continue
            await self.db.add_fact(
                event_id=event_id,
                fact=fact,
                source=source,
                post_id=post_id,
            )

        for opinion in result.opinions:
            if not opinion.text.strip():
                continue
            await self.db.add_opinion(
                event_id=event_id,
                author=opinion.author or source,
                opinion=opinion.text,
                source=source,
                post_id=post_id,
            )

    async def _publish_pending(self, limit: int = 20) -> dict[str, int]:
        stats = {"published": 0, "errors": 0}

        if self.publisher is None or not self.publisher.enabled:
            return stats

        rows = await self.db.get_pending_publications(limit=limit)

        for row in rows:
            publication = dict(row)

            try:
                message_id = await self.publisher.publish(publication)

                await self.db.mark_publication_sent(
                    queue_id=publication["id"],
                    event_id=publication["event_id"],
                    chat_id=int(self.publisher.chat_id),
                    message_id=message_id,
                    publication_type=publication["publication_type"],
                )
                stats["published"] += 1

            except Exception as exc:
                stats["errors"] += 1
                logger.exception(
                    "Не удалось отправить публикацию из очереди #%s",
                    publication["id"],
                )
                await self.db.mark_publication_failed(
                    publication["id"], str(exc)
                )

        return stats

    async def process_pending(self, limit: int = 20) -> dict[str, int]:
        posts = await self.db.get_pending_posts(limit=limit)

        stats = {
            "total": len(posts),
            "new_events": 0,
            "updated_events": 0,
            "ignored": 0,
            "errors": 0,
            "published": 0,
            "publication_errors": 0,
        }

        for row in posts:
            post = dict(row)
            post_id = post["id"]

            try:
                event_rows = await self.db.get_recent_events()
                recent_events = [dict(event) for event in event_rows]

                action = await self.process_post(post, recent_events)

                if action == "new_event":
                    stats["new_events"] += 1
                elif action == "updated":
                    stats["updated_events"] += 1
                elif action == "ignored":
                    stats["ignored"] += 1

            except Exception as exc:
                stats["errors"] += 1
                logger.exception(
                    "Ошибка обработки публикации #%s", post_id
                )
                try:
                    await self.db.mark_failed(post_id, str(exc))
                except Exception:
                    logger.exception(
                        "Не удалось отметить публикацию #%s как ошибочную",
                        post_id,
                    )

        publication_stats = await self._publish_pending(limit=limit)
        stats["published"] = publication_stats["published"]
        stats["publication_errors"] = publication_stats["errors"]

        logger.info("Цикл обработки завершён: %s", stats)
        return stats
