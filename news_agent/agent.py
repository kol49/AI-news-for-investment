from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from .analysis import analyze_article
from .config import DEFAULT_CONFIG_PATH, DEFAULT_DB_PATH, AgentConfig, load_config
from .db import (
    connect,
    create_run,
    finish_run,
    init_db,
    insert_market_snapshot,
    upsert_article,
)
from .feeds import FeedItem, fetch_source
from .market import capture_market_context


def run_agent(
    config_path: Path = DEFAULT_CONFIG_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    config = load_config(config_path)
    conn = connect(db_path)
    init_db(conn)
    run_id = create_run(conn)
    errors: list[str] = []
    inserted = 0
    try:
        market_context = capture_market_context(config)
        store_market_context(conn, market_context)
        for source in config.sources:
            if not source.enabled:
                continue
            try:
                items = fetch_source(source, config.settings)
            except Exception as exc:  # noqa: BLE001 - keep one bad source from killing the run.
                errors.append(f"{source.name}: {exc}")
                continue
            for item in items:
                article = analyze_feed_item(conn, item, market_context)
                upsert_article(conn, article)
                inserted += 1
        status = "ok" if not errors else "partial"
        message = f"processed={inserted}; errors={len(errors)}"
        finish_run(conn, run_id, status, message)
        return {
            "status": status,
            "processed": inserted,
            "errors": errors,
            "market_context": market_context,
        }
    except Exception as exc:
        finish_run(conn, run_id, "error", str(exc))
        raise
    finally:
        conn.close()


def analyze_feed_item(conn: Any, item: FeedItem, market_context: dict[str, Any]) -> dict[str, Any]:
    analysis = analyze_article(conn, item.title, item.summary, market_context)
    return {
        "source_name": item.source_name,
        "title": item.title,
        "url": item.url,
        "summary": item.summary,
        "published_at": item.published_at,
        "category": analysis.category,
        "assets": analysis.assets,
        "sentiment_score": analysis.sentiment_score,
        "impact_score": analysis.impact_score,
        "relevance_score": analysis.relevance_score,
        "thesis": analysis.thesis,
        "forecast": analysis.forecast,
        "analogs": analysis.analogs,
        "market_context": market_context,
    }


def store_market_context(conn: Any, market_context: dict[str, Any]) -> None:
    captured_at = market_context.get("captured_at")
    for group in ("stocks", "crypto"):
        for item in market_context.get(group, []):
            payload = dict(item)
            payload["captured_at"] = captured_at
            insert_market_snapshot(conn, payload)


def doctor(
    config_path: Path = DEFAULT_CONFIG_PATH,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    config: AgentConfig = load_config(config_path)
    conn = connect(db_path)
    init_db(conn)
    article_count = conn.execute("SELECT COUNT(*) AS count FROM articles").fetchone()["count"]
    feedback_count = conn.execute("SELECT COUNT(*) AS count FROM feedback").fetchone()["count"]
    conn.close()
    return {
        "config_path": str(config_path),
        "db_path": str(db_path),
        "sources": [asdict(source) for source in config.sources],
        "enabled_sources": sum(1 for source in config.sources if source.enabled),
        "stocks": config.stocks,
        "crypto": config.crypto,
        "settings": asdict(config.settings),
        "article_count": article_count,
        "feedback_count": feedback_count,
    }
