from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT_DIR / "config" / "sources.json"
DEFAULT_DB_PATH = ROOT_DIR / "data" / "news_agent.sqlite3"


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    enabled: bool = True


@dataclass(frozen=True)
class Settings:
    max_items_per_source: int = 25
    request_timeout_seconds: int = 12
    user_agent: str = "AI-News-Market-Agent/0.1"
    allow_insecure_ssl_fallback: bool = True


@dataclass(frozen=True)
class AgentConfig:
    sources: list[Source]
    stocks: list[str]
    crypto: list[str]
    settings: Settings


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> AgentConfig:
    raw = json.loads(path.read_text(encoding="utf-8"))
    sources = [
        Source(
            name=str(item["name"]).strip(),
            url=str(item["url"]).strip(),
            enabled=bool(item.get("enabled", True)),
        )
        for item in raw.get("sources", [])
        if item.get("name") and item.get("url")
    ]
    markets: dict[str, Any] = raw.get("markets", {})
    settings_raw: dict[str, Any] = raw.get("settings", {})
    settings = Settings(
        max_items_per_source=int(settings_raw.get("max_items_per_source", 25)),
        request_timeout_seconds=int(settings_raw.get("request_timeout_seconds", 12)),
        user_agent=str(settings_raw.get("user_agent", "AI-News-Market-Agent/0.1")),
        allow_insecure_ssl_fallback=bool(settings_raw.get("allow_insecure_ssl_fallback", True)),
    )
    return AgentConfig(
        sources=sources,
        stocks=[str(symbol).upper() for symbol in markets.get("stocks", [])],
        crypto=[str(asset).lower() for asset in markets.get("crypto", [])],
        settings=settings,
    )


def save_config(config_data: dict[str, Any], path: Path = DEFAULT_CONFIG_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(config_data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
