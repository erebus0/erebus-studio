from __future__ import annotations

import calendar
import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import feedparser
import requests

from .dedupe import clean_text

AI_PATTERNS = [
    r"ai", r"ais", r"agi", r"llm", r"llms", r"gpt", r"chatgpt", r"openai", r"anthropic",
    r"claude", r"gemini", r"deepmind", r"copilot", r"grok", r"llama", r"mistral", r"qwen",
    r"deepseek", r"nvidia", r"gpu", r"gpus", r"chatbot", r"agentic", r"multimodal",
    r"artificial intelligence", r"machine learning", r"deep learning", r"neural network",
    r"language model", r"foundation model", r"generative", r"diffusion model",
    r"text to image", r"hugging face", r"reasoning model", r"ai agent", r"ai agents",
    r"superintelligence", r"vector database", r"computer vision", r"autonomous",
    r"inference", r"fine tuning", r"prompt engineering", r"model context protocol",
]
AI_RE = re.compile(
    r"(?i)(?<![a-z])(?:" + "|".join(AI_PATTERNS) + r")(?![a-z])"
)


def is_ai_related(*texts: str) -> bool:
    return bool(AI_RE.search(" ".join(t for t in texts if t)))


@dataclass
class RawItem:
    source_id: str
    source_name: str
    tier: int
    weight: float
    external_id: str
    url: str
    title: str
    summary: str = ""
    author: str = ""
    publisher: str = ""
    image_url: str = ""
    published_at: datetime | None = None
    score_hint: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)


def _entry_datetime(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(key)
        if parsed:
            try:
                return datetime.fromtimestamp(calendar.timegm(parsed), tz=timezone.utc)
            except (ValueError, OverflowError, OSError):
                continue
    return None


def _parse_iso_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _entry_image(entry: Any) -> str:
    for key in ("media_content", "media_thumbnail"):
        for media in entry.get(key) or []:
            url = media.get("url")
            if url:
                return url
    for enc in entry.get("enclosures") or []:
        if (enc.get("type") or "").startswith("image/") and enc.get("href"):
            return enc["href"]
    for link in entry.get("links") or []:
        if (link.get("type") or "").startswith("image/") and link.get("href"):
            return link["href"]
    return ""


def _entry_author(entry: Any) -> str:
    author = entry.get("author") or ""
    if not author:
        names = [a.get("name") for a in (entry.get("authors") or []) if a.get("name")]
        author = ", ".join(names[:2])
    return clean_text(author)[:160]


def fetch_rss(source: dict, settings: dict, session: requests.Session, google_news: bool = False) -> list[RawItem]:
    if google_news:
        params = {
            "q": source["query"],
            "hl": source.get("hl", "en-US"),
            "gl": source.get("gl", "US"),
            "ceid": source.get("ceid", "US:en"),
        }
        url = "https://news.google.com/rss/search?" + urlencode(params)
    else:
        url = source["url"]

    response = session.get(url, timeout=settings.get("request_timeout_seconds", 20))
    response.raise_for_status()
    feed = feedparser.parse(response.content)
    entries = list(feed.entries)

    dated = sorted(
        ((_entry_datetime(entry), idx, entry) for idx, entry in enumerate(entries)),
        key=lambda row: (row[0] or datetime.min.replace(tzinfo=timezone.utc), -row[1]),
        reverse=True,
    )

    limit = int(source.get("limit", settings.get("max_per_source", 25)))
    require_ai = bool(source.get("require_ai"))
    items: list[RawItem] = []

    for dt, _idx, entry in dated:
        if len(items) >= limit:
            break
        raw_title = clean_text(entry.get("title") or "")
        if not raw_title:
            continue
        title = raw_title
        publisher = source["name"]
        if google_news:
            # Google News titles are "Headline - Publisher" or "Headline - Publisher - Tagline".
            match = re.match(
                r"^(?P<title>.+?)\s+-\s+(?P<publisher>[^-|]{2,60})(?:\s+-\s+[^-|]{2,120})?$",
                raw_title,
            )
            if match:
                publisher = match.group("publisher").strip()
                title = match.group("title").strip()

        summary = "" if google_news else clean_text(entry.get("summary") or entry.get("description") or "")
        if summary == title:
            summary = ""
        summary = summary[:900]
        if require_ai and not is_ai_related(title, summary):
            continue

        link = (entry.get("link") or "").strip()
        external_id = str(entry.get("id") or entry.get("guid") or link or hashlib.sha1(raw_title.encode()).hexdigest())
        if not link:
            continue
        items.append(
            RawItem(
                source_id=source["id"],
                source_name=source["name"],
                tier=int(source.get("tier", 9)),
                weight=float(source.get("weight", 0)),
                external_id=external_id,
                url=link,
                title=title[:400],
                summary=summary,
                author=_entry_author(entry),
                publisher=publisher[:160],
                image_url=_entry_image(entry),
                published_at=dt,
                raw={"published": entry.get("published") or entry.get("updated") or "", "feed_title": feed.feed.get("title", "")},
            )
        )

    if not entries:
        raise RuntimeError(f"Feed returned no entries (bozo={feed.bozo}, status={response.status_code})")
    return items


def fetch_google_news(source: dict, settings: dict, session: requests.Session) -> list[RawItem]:
    return fetch_rss(source, settings, session, google_news=True)


def fetch_hn(source: dict, settings: dict, session: requests.Session) -> list[RawItem]:
    limit = int(source.get("limit", 20))
    params = {
        "query": source.get("query", "AI"),
        "tags": "story",
        "hitsPerPage": max(limit * 3, 50),
    }
    response = session.get("https://hn.algolia.com/api/v1/search_by_date", params=params, timeout=settings.get("request_timeout_seconds", 20))
    response.raise_for_status()
    hits = response.json().get("hits", [])
    min_points = int(source.get("min_points", 0))
    require_ai = bool(source.get("require_ai"))
    items: list[RawItem] = []

    for hit in hits:
        if len(items) >= limit:
            break
        title = clean_text(hit.get("title") or "")
        points = int(hit.get("points") or 0)
        if not title or points < min_points:
            continue
        if require_ai and not is_ai_related(title):
            continue
        object_id = str(hit.get("objectID") or "")
        hn_url = f"https://news.ycombinator.com/item?id={object_id}"
        url = hit.get("url") or hn_url
        created = hit.get("created_at_i")
        published = datetime.fromtimestamp(int(created), tz=timezone.utc) if created else None
        comments = int(hit.get("num_comments") or 0)
        domain = hit.get("url") and hit.get("url").split("/")[2].replace("www.", "") or "news.ycombinator.com"
        items.append(
            RawItem(
                source_id=source["id"],
                source_name=source["name"],
                tier=int(source.get("tier", 3)),
                weight=float(source.get("weight", 0)),
                external_id=f"hn:{object_id}",
                url=url,
                title=title[:400],
                summary=f"Hacker News discussion: {points} points, {comments} comments. Original link: {domain}.",
                author=str(hit.get("author") or ""),
                publisher="Hacker News",
                image_url="",
                published_at=published,
                score_hint=float(points),
                raw={"hn_url": hn_url, "points": points, "num_comments": comments},
            )
        )
    return items


def fetch_arxiv(source: dict, settings: dict, session: requests.Session) -> list[RawItem]:
    limit = int(source.get("limit", 15))
    params = {
        "search_query": "cat:cs.AI OR cat:cs.CL OR cat:cs.LG",
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": str(limit),
    }
    response = session.get("https://export.arxiv.org/api/query", params=params, timeout=max(30, settings.get("request_timeout_seconds", 20)))
    response.raise_for_status()
    feed = feedparser.parse(response.content)
    items: list[RawItem] = []
    for entry in feed.entries[:limit]:
        title = clean_text(entry.get("title") or "")
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue
        items.append(
            RawItem(
                source_id=source["id"],
                source_name=source["name"],
                tier=int(source.get("tier", 2)),
                weight=float(source.get("weight", 0)),
                external_id=str(entry.get("id") or link),
                url=link,
                title=title[:400],
                summary=clean_text(entry.get("summary") or "")[:1000],
                author=_entry_author(entry),
                publisher="arXiv",
                image_url="",
                published_at=_entry_datetime(entry),
                score_hint=0.0,
                raw={"arxiv_id": entry.get("id", "")},
            )
        )
    if not feed.entries:
        raise RuntimeError("arXiv returned no entries")
    return items


def fetch_hf_papers(source: dict, settings: dict, session: requests.Session) -> list[RawItem]:
    limit = int(source.get("limit", 15))
    response = session.get(
        "https://huggingface.co/api/daily_papers",
        params={"limit": str(limit)},
        timeout=settings.get("request_timeout_seconds", 20),
    )
    response.raise_for_status()
    rows = response.json()
    items: list[RawItem] = []
    for row in rows:
        if len(items) >= limit:
            break
        paper = row.get("paper") or row
        paper_id = str(paper.get("id") or "")
        title = clean_text(paper.get("title") or "")
        if not paper_id or not title:
            continue
        authors = [a.get("fullname") or a.get("name") or "" for a in (paper.get("authors") or []) if isinstance(a, dict)]
        published = _parse_iso_date(paper.get("submittedOnDailyAt") or paper.get("publishedAt") or row.get("publishedAt"))
        summary = clean_text(paper.get("ai_summary") or paper.get("summary") or "")[:1000]
        items.append(
            RawItem(
                source_id=source["id"],
                source_name=source["name"],
                tier=int(source.get("tier", 2)),
                weight=float(source.get("weight", 0)),
                external_id=f"hf:{paper_id}",
                url=f"https://huggingface.co/papers/{paper_id}",
                title=title[:400],
                summary=summary,
                author=", ".join([a for a in authors[:2] if a])[:160],
                publisher="Hugging Face",
                image_url=str(row.get("thumbnail") or ""),
                published_at=published,
                score_hint=float(paper.get("upvotes") or 0),
                raw={"paper_id": paper_id, "github": paper.get("githubRepo") or ""},
            )
        )
    if not rows:
        raise RuntimeError("Hugging Face daily papers returned no rows")
    return items


FETCHERS = {
    "rss": fetch_rss,
    "google_news": fetch_google_news,
    "hn": fetch_hn,
    "arxiv": fetch_arxiv,
    "hf_papers": fetch_hf_papers,
}


def fetch_source(source: dict, settings: dict, session: requests.Session) -> list[RawItem]:
    fetcher = FETCHERS.get(source.get("type", ""))
    if not fetcher:
        raise ValueError(f"Unknown source type: {source.get('type')!r} for {source.get('id')}")
    return fetcher(source, settings, session)
