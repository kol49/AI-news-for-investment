from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import DEFAULT_DB_PATH


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def connect(path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS articles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_name TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            summary TEXT,
            published_at TEXT,
            fetched_at TEXT NOT NULL,
            category TEXT NOT NULL,
            assets_json TEXT NOT NULL DEFAULT '[]',
            sentiment_score REAL NOT NULL DEFAULT 0,
            impact_score INTEGER NOT NULL DEFAULT 0,
            relevance_score INTEGER NOT NULL DEFAULT 0,
            thesis TEXT NOT NULL DEFAULT '',
            forecast TEXT NOT NULL DEFAULT '',
            analogs_json TEXT NOT NULL DEFAULT '[]',
            market_context_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            article_id INTEGER NOT NULL,
            vote INTEGER NOT NULL CHECK (vote IN (-1, 1)),
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY(article_id) REFERENCES articles(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            price REAL,
            change_24h REAL,
            change_7d REAL,
            captured_at TEXT NOT NULL,
            raw_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE TABLE IF NOT EXISTS runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            status TEXT NOT NULL,
            message TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_articles_category ON articles(category);
        CREATE INDEX IF NOT EXISTS idx_articles_published ON articles(published_at);
        CREATE INDEX IF NOT EXISTS idx_feedback_article ON feedback(article_id);
        """
    )
    conn.commit()


def create_run(conn: sqlite3.Connection) -> int:
    cursor = conn.execute(
        "INSERT INTO runs (started_at, status) VALUES (?, ?)",
        (utc_now(), "running"),
    )
    conn.commit()
    return int(cursor.lastrowid)


def finish_run(conn: sqlite3.Connection, run_id: int, status: str, message: str = "") -> None:
    conn.execute(
        "UPDATE runs SET finished_at = ?, status = ?, message = ? WHERE id = ?",
        (utc_now(), status, message, run_id),
    )
    conn.commit()


def upsert_article(conn: sqlite3.Connection, article: dict[str, Any]) -> int:
    payload = dict(article)
    payload.setdefault("fetched_at", utc_now())
    payload["assets_json"] = json.dumps(payload.get("assets", []), ensure_ascii=False)
    payload["analogs_json"] = json.dumps(payload.get("analogs", []), ensure_ascii=False)
    payload["market_context_json"] = json.dumps(payload.get("market_context", {}), ensure_ascii=False)

    conn.execute(
        """
        INSERT INTO articles (
            source_name, title, url, summary, published_at, fetched_at, category,
            assets_json, sentiment_score, impact_score, relevance_score, thesis,
            forecast, analogs_json, market_context_json
        )
        VALUES (
            :source_name, :title, :url, :summary, :published_at, :fetched_at,
            :category, :assets_json, :sentiment_score, :impact_score,
            :relevance_score, :thesis, :forecast, :analogs_json,
            :market_context_json
        )
        ON CONFLICT(url) DO UPDATE SET
            summary = excluded.summary,
            published_at = excluded.published_at,
            fetched_at = excluded.fetched_at,
            category = excluded.category,
            assets_json = excluded.assets_json,
            sentiment_score = excluded.sentiment_score,
            impact_score = excluded.impact_score,
            relevance_score = excluded.relevance_score,
            thesis = excluded.thesis,
            forecast = excluded.forecast,
            analogs_json = excluded.analogs_json,
            market_context_json = excluded.market_context_json
        """,
        payload,
    )
    row = conn.execute("SELECT id FROM articles WHERE url = ?", (payload["url"],)).fetchone()
    conn.commit()
    return int(row["id"])


def insert_market_snapshot(conn: sqlite3.Connection, snapshot: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO market_snapshots
            (symbol, asset_type, price, change_24h, change_7d, captured_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            snapshot["symbol"],
            snapshot["asset_type"],
            snapshot.get("price"),
            snapshot.get("change_24h"),
            snapshot.get("change_7d"),
            snapshot.get("captured_at", utc_now()),
            json.dumps(snapshot.get("raw", {}), ensure_ascii=False),
        ),
    )
    conn.commit()


def add_feedback(conn: sqlite3.Connection, article_id: int, vote: int, note: str = "") -> None:
    conn.execute(
        """
        INSERT INTO feedback (article_id, vote, note, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (article_id, vote, note.strip(), utc_now()),
    )
    conn.commit()


def list_articles(conn: sqlite3.Connection, category: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    params: list[Any] = []
    where = ""
    if category:
        where = "WHERE category = ?"
        params.append(category)
    params.append(limit)
    rows = conn.execute(
        f"""
        SELECT
            a.*,
            COALESCE(SUM(f.vote), 0) AS feedback_score,
            COUNT(f.id) AS feedback_count
        FROM articles a
        LEFT JOIN feedback f ON f.article_id = a.id
        {where}
        GROUP BY a.id
        ORDER BY a.relevance_score DESC, a.published_at DESC, a.fetched_at DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [decode_article(row) for row in rows]


def decode_article(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["assets"] = json.loads(item.pop("assets_json") or "[]")
    item["analogs"] = json.loads(item.pop("analogs_json") or "[]")
    item["market_context"] = json.loads(item.pop("market_context_json") or "{}")
    return item


def recent_feedback_terms(conn: sqlite3.Connection) -> tuple[set[str], set[str]]:
    rows = conn.execute(
        """
        SELECT a.title, a.summary, f.note, f.vote
        FROM feedback f
        JOIN articles a ON a.id = f.article_id
        ORDER BY f.created_at DESC
        LIMIT 200
        """
    ).fetchall()
    liked: set[str] = set()
    disliked: set[str] = set()
    for row in rows:
        target = liked if int(row["vote"]) > 0 else disliked
        text = " ".join(str(row[key] or "") for key in ("title", "summary", "note"))
        for token in tokenize_for_preferences(text):
            target.add(token)
    return liked, disliked


def tokenize_for_preferences(text: str) -> set[str]:
    stop = {
        "the", "and", "for", "with", "from", "that", "this", "about", "after",
        "into", "over", "under", "will", "are", "was", "were", "has", "have",
        "their", "they", "them", "more", "than", "also", "amid", "next",
        "continue", "reading", "said", "says", "new", "news",
        "как", "что", "это", "или", "для", "про", "при", "над", "под",
    }
    cleaned = "".join(ch.lower() if ch.isalnum() else " " for ch in text)
    return {part for part in cleaned.split() if len(part) > 3 and part not in stop}


def find_similar_articles(
    conn: sqlite3.Connection,
    title: str,
    summary: str,
    category: str,
    limit: int = 3,
) -> list[dict[str, Any]]:
    query_terms = tokenize_for_preferences(f"{title} {summary}")
    if not query_terms:
        return []
    rows = conn.execute(
        """
        SELECT id, title, summary, published_at, category, url
        FROM articles
        WHERE category = ?
        ORDER BY published_at DESC, fetched_at DESC
        LIMIT 500
        """,
        (category,),
    ).fetchall()
    scored: list[tuple[int, sqlite3.Row]] = []
    for row in rows:
        if row["title"] == title:
            continue
        candidate_terms = tokenize_for_preferences(f"{row['title']} {row['summary']}")
        overlap = len(query_terms & candidate_terms)
        if overlap >= 2:
            scored.append((overlap, row))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [
        {
            "title": row["title"],
            "published_at": row["published_at"],
            "url": row["url"],
            "reason": f"{score} shared topic terms",
        }
        for score, row in scored[:limit]
    ]
