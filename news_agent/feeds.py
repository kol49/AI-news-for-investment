from __future__ import annotations

import html
import re
import ssl
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from .config import Settings, Source


@dataclass(frozen=True)
class FeedItem:
    source_name: str
    title: str
    url: str
    summary: str
    published_at: str | None


def fetch_source(source: Source, settings: Settings) -> list[FeedItem]:
    request = urllib.request.Request(
        source.url,
        headers={"User-Agent": settings.user_agent},
    )
    with open_url(request, settings) as response:
        raw = response.read()
    root = ET.fromstring(raw)
    items = parse_rss(source, root) or parse_atom(source, root)
    return items[: settings.max_items_per_source]


def open_url(request: urllib.request.Request, settings: Settings):
    try:
        return urllib.request.urlopen(request, timeout=settings.request_timeout_seconds)
    except urllib.error.URLError as exc:
        if not settings.allow_insecure_ssl_fallback or not is_ssl_verify_error(exc):
            raise
        context = ssl._create_unverified_context()
        return urllib.request.urlopen(
            request,
            timeout=settings.request_timeout_seconds,
            context=context,
        )


def is_ssl_verify_error(exc: urllib.error.URLError) -> bool:
    return "CERTIFICATE_VERIFY_FAILED" in str(exc)


def parse_rss(source: Source, root: ET.Element) -> list[FeedItem]:
    result: list[FeedItem] = []
    for item in root.findall(".//item"):
        title = text_of(item, "title")
        url = text_of(item, "link") or text_of(item, "guid")
        if not title or not url:
            continue
        result.append(
            FeedItem(
                source_name=source.name,
                title=clean_text(title),
                url=url.strip(),
                summary=clean_text(text_of(item, "description")),
                published_at=parse_date(text_of(item, "pubDate")),
            )
        )
    return result


def parse_atom(source: Source, root: ET.Element) -> list[FeedItem]:
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    result: list[FeedItem] = []
    entries = root.findall(".//atom:entry", ns) or root.findall(".//entry")
    for entry in entries:
        title = text_of(entry, "atom:title", ns) or text_of(entry, "title")
        url = atom_link(entry, ns)
        if not title or not url:
            continue
        summary = (
            text_of(entry, "atom:summary", ns)
            or text_of(entry, "atom:content", ns)
            or text_of(entry, "summary")
        )
        published = (
            text_of(entry, "atom:published", ns)
            or text_of(entry, "atom:updated", ns)
            or text_of(entry, "published")
        )
        result.append(
            FeedItem(
                source_name=source.name,
                title=clean_text(title),
                url=url.strip(),
                summary=clean_text(summary),
                published_at=parse_date(published),
            )
        )
    return result


def text_of(element: ET.Element, selector: str, ns: dict[str, str] | None = None) -> str:
    child = element.find(selector, ns or {})
    return "".join(child.itertext()).strip() if child is not None else ""


def atom_link(entry: ET.Element, ns: dict[str, str]) -> str:
    links = entry.findall("atom:link", ns) or entry.findall("link")
    for link in links:
        rel = link.attrib.get("rel", "alternate")
        href = link.attrib.get("href")
        if href and rel == "alternate":
            return href
    if links:
        return links[0].attrib.get("href", "")
    return ""


def clean_text(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value or "")
    value = html.unescape(value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def parse_date(value: str) -> str | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).replace(microsecond=0).isoformat()
