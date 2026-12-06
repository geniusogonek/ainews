import logging
from typing import Any

from aiogram import Bot

from ainews.settings import settings

logger = logging.getLogger(__name__)


class TelegramPublisher:
    """Отправляет новости в целевую Telegram-группу через Bot API."""

    def __init__(self, bot: Bot | None = None):
        self.bot = bot

    @property
    def chat_id(self) -> int:
        if not settings.target_chat_id:
            raise RuntimeError("TARGET_CHAT_ID is not configured")
        return int(settings.target_chat_id)

    @property
    def enabled(self) -> bool:
        return bool(
            settings.auto_publish
            and not settings.dry_run
            and settings.bot_token
            and settings.target_chat_id
        )

    async def publish(self, publication: dict[str, Any]) -> int:
        if not self.enabled:
            raise RuntimeError("Автоматическая публикация отключена")

        if self.bot is None:
            self.bot = Bot(token=settings.bot_token)

        text = str(publication["text"])
        reply_id = publication.get("reply_to_message_id")

        message = await self.bot.send_message(
            chat_id=int(settings.target_chat_id),
            text=text[:4096],
            reply_to_message_id=(
                int(reply_id) if reply_id is not None else None
            ),
            disable_web_page_preview=True,
        )

        logger.info(
            "Опубликовано сообщение Telegram: message_id=%s, type=%s",
            message.message_id,
            publication["publication_type"],
        )
        return message.message_id

    async def close(self):
        if self.bot is not None:
            await self.bot.session.close()
            self.bot = None
