import hashlib
import logging
from datetime import datetime, timedelta, timezone

from telethon import TelegramClient

from ainews.config import get_enabled_sources
from ainews.database import Database
from ainews.settings import settings


logger = logging.getLogger(__name__)


class TelegramReader:
    """Читает публикации Telegram-каналов через аккаунт пользователя."""

    def __init__(self, db: Database):
        if not settings.telegram_api_id or not settings.telegram_api_hash:
            raise ValueError(
                "Укажи TELEGRAM_API_ID и TELEGRAM_API_HASH в .env"
            )

        self.db = db
        self.client = TelegramClient(
            settings.telegram_session_name,
            settings.telegram_api_id,
            settings.telegram_api_hash,
        )

    async def start(self):
        await self.db.ensure_source_state()
        await self.client.start()
        logger.info("Telegram Reader подключён")

    async def stop(self):
        if self.client.is_connected():
            await self.client.disconnect()
        logger.info("Telegram Reader отключён")

    @staticmethod
    def _message_datetime(message) -> datetime:
        date = message.date
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        return date.astimezone(timezone.utc)

    @staticmethod
    def _message_date(message) -> str:
        return TelegramReader._message_datetime(message).isoformat()

    @staticmethod
    def _content_hash(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    async def collect_once(self) -> dict[str, int]:
        stats = {
            "sources": 0,
            "received": 0,
            "saved": 0,
            "duplicates": 0,
            "errors": 0,
        }

        for source_config in get_enabled_sources():
            username = source_config["username"].strip().lstrip("@")
            source_name = source_config.get("name", username)
            stats["sources"] += 1

            try:
                last_id = await self.db.get_source_last_message_id(
                    username
                )
                entity = await self.client.get_entity(username)

                if last_id == 0:
                    # Первый запуск: читаем историю только за последний час.
                    cutoff = datetime.now(timezone.utc) - timedelta(
                        hours=settings.initial_lookback_hours
                    )

                    recent_messages = []
                    iterator = self.client.iter_messages(entity)

                    async for message in iterator:
                        if not message or not message.id:
                            continue

                        message_date = self._message_datetime(message)

                        if message_date < cutoff:
                            # Запоминаем границу, чтобы старую историю
                            # больше не перечитывать.
                            await self.db.set_source_last_message_id(
                                username,
                                message.id,
                            )
                            break

                        recent_messages.append(message)

                    # Обрабатываем от старых сообщений к новым.
                    recent_messages.reverse()
                    messages = recent_messages

                else:
                    # Повторные запуски: только сообщения новее курсора.
                    iterator = self.client.iter_messages(
                        entity,
                        limit=settings.max_messages_per_cycle,
                        min_id=last_id,
                        reverse=True,
                    )
                    messages = [
                        message async for message in iterator
                    ]

                source_received = 0
                source_saved = 0

                for message in messages:
                    if not message or not message.id:
                        continue

                    source_received += 1
                    text = (message.message or "").strip()

                    if text:
                        post_id = await self.db.add_post(
                            source=username,
                            source_name=source_name,
                            message_id=message.id,
                            message_date=self._message_date(message),
                            text=text,
                            url=f"https://t.me/{username}/{message.id}",
                            content_hash=self._content_hash(text),
                        )

                        if post_id is None:
                            stats["duplicates"] += 1
                        else:
                            stats["saved"] += 1
                            source_saved += 1

                    await self.db.set_source_last_message_id(
                        username,
                        message.id,
                    )

                stats["received"] += source_received

                logger.info(
                    "Источник @%s: получено %s, сохранено %s",
                    username,
                    source_received,
                    source_saved,
                )

            except Exception:
                stats["errors"] += 1
                logger.exception("Ошибка чтения источника @%s", username)

        logger.info("Сбор публикаций завершён: %s", stats)
        return stats
