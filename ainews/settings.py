from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openrouter_api_key: str = ""
    ai_model: str = "openai/gpt-4o-mini"

    telegram_api_id: str | None = None
    telegram_api_hash: str = ""
    telegram_session_name: str = "data/ainews_user"

    bot_token: str = ""
    target_chat_id: str | None = None
    admin_user_ids: str = ""

    dry_run: bool = True
    auto_publish: bool = False

    poll_interval: int = 15
    max_messages_per_cycle: int = 100
    initial_lookback_hours: int = 24
    max_ai_posts_per_cycle: int = 5

    min_news_score: float = 0.78
    min_confidence: float = 0.70
    min_update_score: float = 0.60

    context_window_hours: int = 72
    log_level: str = "INFO"
    timezone: str = "Europe/Moscow"

    @property
    def admins(self) -> set[int]:
        return {
            int(item.strip())
            for item in self.admin_user_ids.split(",")
            if item.strip().isdigit()
        }


settings = Settings()
