import asyncio
import logging

from ainews.ai_engine import AIEngine
from ainews.database import Database
from ainews.pipeline import NewsPipeline
from ainews.adapters.telegram_reader import TelegramReader
from ainews.adapters.telegram_publisher import TelegramPublisher
from ainews.settings import settings

logger = logging.getLogger(__name__)


async def run_cycle(reader, pipeline) -> dict:
    """Один цикл: сбор публикаций, AI-анализ и отправка новостей."""
    reader_stats = await reader.collect_once()
    pipeline_stats = await pipeline.process_pending(
        limit=settings.max_ai_posts_per_cycle
    )

    result = {"reader": reader_stats, "pipeline": pipeline_stats}
    logger.info("Результат рабочего цикла: %s", result)
    return result


async def run():
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    db = Database()
    ai_engine = AIEngine()
    publisher = TelegramPublisher()
    reader = None
    db_connected = False
    reader_start_attempted = False

    try:
        logger.info("Запуск AINews")

        await db.connect()
        db_connected = True
        await db.initialize()

        reader = TelegramReader(db)
        pipeline = NewsPipeline(db, ai_engine, publisher)

        reader_start_attempted = True
        await reader.start()

        logger.info(
            "AINews запущен. Интервал опроса: %s сек. Автопубликация: %s",
            settings.poll_interval,
            publisher.enabled,
        )

        while True:
            await run_cycle(reader, pipeline)
            await asyncio.sleep(max(1, settings.poll_interval))

    finally:
        logger.info("Завершение AINews")

        try:
            if reader is not None and reader_start_attempted:
                await reader.stop()
        except Exception:
            logger.exception("Ошибка отключения Telegram Reader")
        finally:
            try:
                await publisher.close()
            finally:
                try:
                    await ai_engine.close()
                finally:
                    if db_connected:
                        await db.close()

        logger.info("AINews остановлен")


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        print("\nAINews остановлен пользователем")
