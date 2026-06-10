from __future__ import annotations

import csv
import io
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any

from .config import AgentConfig


def capture_market_context(config: AgentConfig) -> dict[str, Any]:
    stocks = [
        fetch_stooq(
            symbol,
            config.settings.request_timeout_seconds,
            config.settings.allow_insecure_ssl_fallback,
        )
        for symbol in config.stocks
    ]
    crypto = fetch_coingecko(
        config.crypto,
        config.settings.request_timeout_seconds,
        config.settings.allow_insecure_ssl_fallback,
    )
    return {
        "captured_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "stocks": [item for item in stocks if item],
        "crypto": crypto,
    }


def fetch_stooq(symbol: str, timeout: int, allow_insecure_ssl_fallback: bool) -> dict[str, Any] | None:
    stooq_symbol = f"{symbol.lower()}.us"
    url = f"https://stooq.com/q/l/?s={urllib.parse.quote(stooq_symbol)}&f=sd2t2ohlcv&h&e=csv"
    try:
        with open_url(url, timeout, allow_insecure_ssl_fallback) as response:
            text = response.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return None
    row = rows[0]
    close = parse_float(row.get("Close"))
    open_price = parse_float(row.get("Open"))
    change = None
    if close is not None and open_price:
        change = ((close - open_price) / open_price) * 100
    return {
        "symbol": symbol.upper(),
        "asset_type": "stock",
        "price": close,
        "change_24h": change,
        "change_7d": None,
        "raw": row,
    }


def fetch_coingecko(
    assets: list[str],
    timeout: int,
    allow_insecure_ssl_fallback: bool,
) -> list[dict[str, Any]]:
    if not assets:
        return []
    ids = ",".join(urllib.parse.quote(asset) for asset in assets)
    url = (
        "https://api.coingecko.com/api/v3/simple/price"
        f"?ids={ids}&vs_currencies=usd&include_24hr_change=true&include_7d_change=true"
    )
    try:
        with open_url(url, timeout, allow_insecure_ssl_fallback) as response:
            raw = json.loads(response.read().decode("utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    result: list[dict[str, Any]] = []
    for asset in assets:
        data = raw.get(asset, {})
        result.append(
            {
                "symbol": asset,
                "asset_type": "crypto",
                "price": data.get("usd"),
                "change_24h": data.get("usd_24h_change"),
                "change_7d": data.get("usd_7d_change"),
                "raw": data,
            }
        )
    return result


def parse_float(value: Any) -> float | None:
    try:
        if value in (None, "N/D"):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def open_url(url: str, timeout: int, allow_insecure_ssl_fallback: bool):
    try:
        return urllib.request.urlopen(url, timeout=timeout)
    except urllib.error.URLError as exc:
        if not allow_insecure_ssl_fallback or "CERTIFICATE_VERIFY_FAILED" not in str(exc):
            raise
        context = ssl._create_unverified_context()
        return urllib.request.urlopen(url, timeout=timeout, context=context)
