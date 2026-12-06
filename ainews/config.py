import json
from pathlib import Path
from typing import Any

from ainews.settings import ROOT_DIR


CONFIG_PATH = ROOT_DIR / "config.json"


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(
            f"Configuration file not found: {CONFIG_PATH}"
        )

    with CONFIG_PATH.open("r", encoding="utf-8") as file:
        config = json.load(file)

    if not isinstance(config.get("sources"), list):
        raise ValueError("'sources' must be a list")

    for source in config["sources"]:
        if "username" not in source:
            raise ValueError("Every source must have a username")

        source.setdefault("enabled", True)
        source.setdefault("priority", 1.0)
        source.setdefault("category", "news")

    return config


def get_enabled_sources() -> list[dict[str, Any]]:
    config = load_config()
    return [
        source
        for source in config["sources"]
        if source.get("enabled", True)
    ]
