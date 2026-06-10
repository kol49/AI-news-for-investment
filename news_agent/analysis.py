from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass
from typing import Any

from .db import find_similar_articles, recent_feedback_terms, tokenize_for_preferences


FINANCE_TERMS = {
    "fed", "federal reserve", "rate", "rates", "inflation", "cpi", "ppi",
    "yield", "treasury", "bond", "stocks", "market", "earnings", "guidance",
    "revenue", "profit", "oil", "gold", "dollar", "bank", "liquidity",
    "etf", "bitcoin", "crypto", "ethereum", "sec", "nasdaq", "s&p",
}

POLITICS_TERMS = {
    "election", "president", "congress", "senate", "tariff", "sanction",
    "war", "ceasefire", "geopolitical", "china", "russia", "ukraine",
    "israel", "iran", "policy", "regulation", "minister", "government",
    "budget", "debt ceiling", "trade", "nato", "eu", "white house",
}

NEGATIVE_TERMS = {
    "crisis", "war", "default", "recession", "crash", "fraud", "hack",
    "lawsuit", "sanction", "ban", "misses", "cuts", "layoffs", "slump",
    "risk", "warning", "selloff", "inflation", "hawkish",
}

POSITIVE_TERMS = {
    "growth", "deal", "approval", "beats", "rally", "surge", "easing",
    "stimulus", "cut", "cuts", "record", "profit", "soft landing",
    "adoption", "inflows", "dovish",
}

MARKET_MOVERS = {
    "rate": 16,
    "inflation": 16,
    "fed": 18,
    "war": 18,
    "sanction": 14,
    "tariff": 14,
    "oil": 12,
    "bitcoin": 12,
    "crypto": 12,
    "sec": 10,
    "bank": 12,
    "earnings": 10,
    "guidance": 10,
    "recession": 18,
    "liquidity": 12,
    "etf": 10,
    "geopolitical": 10,
    "energy": 8,
}

ASSET_TERMS = {
    "stocks": {"stock", "stocks", "s&p", "nasdaq", "dow", "earnings", "equity", "shares"},
    "crypto": {"bitcoin", "btc", "ethereum", "eth", "crypto", "token", "stablecoin", "solana", "etf"},
    "rates": {"fed", "rate", "rates", "yield", "treasury", "bond", "cpi", "inflation"},
    "commodities": {"oil", "gas", "gold", "copper", "opec"},
}

HISTORICAL_TEMPLATES = [
    {
        "name": "Inflation shock and hawkish central bank",
        "keywords": {"inflation", "cpi", "fed", "rate", "yield"},
        "examples": "2018 Fed tightening, 2022 inflation shock",
        "market_pattern": "Higher yields usually pressure growth stocks and crypto first; defensive equity sectors may hold better.",
        "watch": "CPI trend, real yields, Fed language, dollar strength",
    },
    {
        "name": "Banking or liquidity stress",
        "keywords": {"bank", "liquidity", "deposit", "credit", "default"},
        "examples": "2008 credit crisis, March 2023 regional bank stress",
        "market_pattern": "Risk assets can sell off quickly, then rebound if liquidity support appears.",
        "watch": "Funding spreads, emergency facilities, bank equity performance, stablecoin flows",
    },
    {
        "name": "Crypto regulation shock",
        "keywords": {"crypto", "bitcoin", "ethereum", "sec", "regulation", "ban", "etf"},
        "examples": "2017 China exchange restrictions, 2023 SEC exchange actions, 2024 spot ETF flows",
        "market_pattern": "Negative enforcement news often hits altcoins more than BTC; ETF or clarity news can lift majors.",
        "watch": "Exchange flows, BTC dominance, ETF inflows, court or agency language",
    },
    {
        "name": "Geopolitical escalation",
        "keywords": {"war", "sanction", "iran", "russia", "ukraine", "israel", "china", "nato"},
        "examples": "2014 Crimea sanctions, 2022 Russia invasion, Middle East oil-risk spikes",
        "market_pattern": "Initial risk-off move often favors dollar, gold and energy; duration depends on supply disruption.",
        "watch": "Oil prices, defense stocks, dollar, volatility indexes, sanctions scope",
    },
    {
        "name": "Trade and tariff repricing",
        "keywords": {"tariff", "trade", "china", "export", "import", "supply chain"},
        "examples": "2018-2019 US-China tariff cycle",
        "market_pattern": "Global cyclicals and semiconductors can weaken; domestic beneficiaries may diverge.",
        "watch": "Retaliation risk, affected sectors, currency moves, policy exemptions",
    },
]


@dataclass(frozen=True)
class AnalysisResult:
    category: str
    assets: list[str]
    sentiment_score: float
    impact_score: int
    relevance_score: int
    thesis: str
    forecast: str
    analogs: list[dict[str, Any]]


def analyze_article(
    conn: Any,
    title: str,
    summary: str,
    market_context: dict[str, Any],
) -> AnalysisResult:
    text = f"{title}. {summary}"
    lower = text.lower()
    category = classify(lower)
    assets = extract_assets(lower)
    sentiment = score_sentiment(lower)
    impact = score_impact(lower)
    relevance = score_relevance(conn, lower, impact, sentiment)
    analogs = build_analogs(conn, title, summary, category, lower)
    thesis = build_thesis(title, category, assets, impact, sentiment)
    forecast = build_forecast(category, assets, impact, sentiment, analogs, market_context)
    enhanced = maybe_enhance_with_llm(title, summary, category, assets, market_context, analogs)
    if enhanced:
        thesis = enhanced.get("thesis", thesis) or thesis
        forecast = enhanced.get("forecast", forecast) or forecast
    return AnalysisResult(
        category=category,
        assets=assets,
        sentiment_score=sentiment,
        impact_score=impact,
        relevance_score=relevance,
        thesis=thesis,
        forecast=forecast,
        analogs=analogs,
    )


def classify(lower: str) -> str:
    finance_score = count_terms(lower, FINANCE_TERMS)
    politics_score = count_terms(lower, POLITICS_TERMS)
    return "politics" if politics_score > finance_score else "finance"


def extract_assets(lower: str) -> list[str]:
    assets = []
    for asset, terms in ASSET_TERMS.items():
        if count_terms(lower, terms):
            assets.append(asset)
    return assets or ["stocks", "crypto"]


def count_terms(lower: str, terms: set[str]) -> int:
    return sum(1 for term in terms if term in lower)


def score_sentiment(lower: str) -> float:
    positive = count_terms(lower, POSITIVE_TERMS)
    negative = count_terms(lower, NEGATIVE_TERMS)
    total = positive + negative
    if total == 0:
        return 0.0
    return round((positive - negative) / total, 2)


def score_impact(lower: str) -> int:
    score = 20
    for term, weight in MARKET_MOVERS.items():
        if term in lower:
            score += weight
    if re.search(r"\b(breaking|urgent|exclusive)\b", lower):
        score += 8
    return min(score, 100)


def score_relevance(conn: Any, lower: str, impact: int, sentiment: float) -> int:
    liked, disliked = recent_feedback_terms(conn)
    terms = tokenize_for_preferences(lower)
    preference = len(terms & liked) * 4 - len(terms & disliked) * 5
    sentiment_bias = int(abs(sentiment) * 8)
    return max(0, min(100, impact + preference + sentiment_bias))


def build_analogs(
    conn: Any,
    title: str,
    summary: str,
    category: str,
    lower: str,
) -> list[dict[str, Any]]:
    analogs = find_similar_articles(conn, title, summary, category)
    template_matches: list[dict[str, Any]] = []
    for template in HISTORICAL_TEMPLATES:
        overlap = count_terms(lower, template["keywords"])
        if overlap:
            template_matches.append(
                {
                    "title": template["name"],
                    "published_at": "historical pattern",
                    "url": "",
                    "reason": template["examples"],
                    "market_pattern": template["market_pattern"],
                    "watch": template["watch"],
                    "score": overlap,
                }
            )
    template_matches.sort(key=lambda item: item["score"], reverse=True)
    return template_matches[:2] + analogs


def build_thesis(title: str, category: str, assets: list[str], impact: int, sentiment: float) -> str:
    direction = "позитивный" if sentiment > 0.15 else "негативный" if sentiment < -0.15 else "смешанный"
    assets_text = ", ".join(assets)
    return (
        f"{category}: событие может иметь {direction} эффект для {assets_text}. "
        f"Оценка силы влияния: {impact}/100. Новость: {title}"
    )


def build_forecast(
    category: str,
    assets: list[str],
    impact: int,
    sentiment: float,
    analogs: list[dict[str, Any]],
    market_context: dict[str, Any],
) -> str:
    horizon = "1-7 дней" if impact >= 70 else "1-3 недели"
    confidence = "средняя" if analogs else "низкая"
    direction = "risk-on" if sentiment > 0.15 else "risk-off" if sentiment < -0.15 else "повышенная волатильность"
    market_hint = summarize_market_context(market_context)
    analog_hint = analogs[0]["title"] if analogs else "недостаточно исторических совпадений в базе"
    return (
        f"Базовый сценарий на {horizon}: {direction} для {', '.join(assets)}. "
        f"Уверенность: {confidence}. Ближайший аналог: {analog_hint}. {market_hint}"
    )


def summarize_market_context(market_context: dict[str, Any]) -> str:
    movers: list[str] = []
    for group in ("stocks", "crypto"):
        for item in market_context.get(group, []):
            change = item.get("change_24h")
            symbol = item.get("symbol")
            if isinstance(change, (int, float)) and symbol:
                movers.append(f"{symbol}: {change:+.2f}%")
    if not movers:
        return "Рыночный снимок недоступен, прогноз основан на тексте новости."
    return "Текущий фон: " + "; ".join(movers[:6]) + "."


def maybe_enhance_with_llm(
    title: str,
    summary: str,
    category: str,
    assets: list[str],
    market_context: dict[str, Any],
    analogs: list[dict[str, Any]],
) -> dict[str, str] | None:
    api_key = os.environ.get("OPENAI_API_KEY")
    model = os.environ.get("OPENAI_MODEL")
    if not api_key or not model:
        return None
    prompt = {
        "task": "Analyze this market-moving news item. Return compact JSON with thesis and forecast in Russian.",
        "title": title,
        "summary": summary[:1500],
        "category": category,
        "assets": assets,
        "market_context": market_context,
        "analogs": analogs[:3],
    }
    body = json.dumps(
        {
            "model": model,
            "input": [
                {
                    "role": "user",
                    "content": json.dumps(prompt, ensure_ascii=False),
                }
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    text = extract_response_text(data)
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"thesis": "", "forecast": text[:700]}
    return {
        "thesis": str(parsed.get("thesis", ""))[:700],
        "forecast": str(parsed.get("forecast", ""))[:900],
    }


def extract_response_text(data: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in data.get("output", []):
        for content in item.get("content", []):
            if content.get("type") in {"output_text", "text"}:
                parts.append(str(content.get("text", "")))
    return "\n".join(parts).strip()
