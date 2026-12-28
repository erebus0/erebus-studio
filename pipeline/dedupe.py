from __future__ import annotations

import html
import math
import re
from datetime import datetime, timezone
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .db import parse_iso

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "from", "by",
    "at", "as", "is", "are", "was", "were", "be", "been", "being", "that", "this",
    "these", "those", "it", "its", "their", "his", "her", "they", "we", "you", "i",
    "he", "she", "them", "us", "our", "your", "has", "have", "had", "will", "would",
    "can", "could", "should", "may", "might", "do", "does", "did", "not", "no", "but",
    "if", "then", "than", "so", "up", "out", "about", "into", "over", "after", "before",
    "new", "says", "say", "said", "report", "reports", "reported", "today", "now",
    "just", "how", "why", "what", "when", "who", "which", "where", "more", "most",
    "all", "any", "one", "two", "first", "best", "top", "via", "vs", "versus", "amp",
    "news", "update", "updates", "live", "here", "what", "will", "you", "need", "know",
    "ai", "artificial", "intelligence", "opinion", "analysis", "exclusive",
}

# Company/product names identify the subject but not the event. Two headlines that only
# share "OpenAI" are not the same story; sharing "wedding" or "benchmark" as well is signal.
ENTITY_TOKENS = {
    "openai", "anthropic", "google", "deepmind", "meta", "microsoft", "nvidia", "apple",
    "amazon", "xai", "mistral", "hugging", "face", "claude", "chatgpt", "gemini", "gpt",
    "llama", "grok", "qwen", "deepseek", "model", "models",
}

TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "gbraid", "wbraid", "igshid", "mc_cid", "mc_eid",
    "ref", "ref_src", "ref_url", "cmpid", "oc", "smid", "guccounter", "guce_referrer",
    "guce_referrer_sig", "__coig_login",
}


def clean_text(value: str | None) -> str:
    text = html.unescape(value or "")
    text = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def canonicalize_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    # Google News article links are opaque redirects; their path identifies the item.
    if host in {"news.google.com", "news.google.co.in"}:
        return urlunsplit((parts.scheme or "https", parts.netloc, parts.path, "", ""))
    query = []
    for key, value in parse_qsl(parts.query, keep_blank_values=False):
        lk = key.lower()
        if lk.startswith("utm_") or lk in TRACKING_PARAMS:
            continue
        query.append((key, value))
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme or "https", host, path, urlencode(sorted(query)), ""))


def normalize_title(title: str) -> str:
    text = html.unescape(title or "").lower()
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"\ba\.?\s*i\.?\b", " ai ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"^(breaking|developing|report|watch|update|just in)\s*[:\-–—]\s*", "", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_tokens(title: str) -> set[str]:
    tokens = set()
    for token in normalize_title(title).split():
        if len(token) < 2 or token in STOPWORDS:
            continue
        if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        tokens.add(token)
    return tokens


def title_similarity(a: str, b: str) -> float:
    na, nb = normalize_title(a), normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = title_tokens(a), title_tokens(b)
    if not ta or not tb:
        return round(SequenceMatcher(None, na, nb).ratio(), 3)
    inter_set = ta & tb
    inter = len(inter_set)
    jaccard = inter / len(ta | tb)
    containment = inter / min(len(ta), len(tb))
    seq = SequenceMatcher(None, na, nb).ratio()
    if min(len(ta), len(tb)) < 3:
        return round(max(jaccard, seq), 3)
    score = max(jaccard, containment * 0.82, seq * 0.72)
    distinctive = len(inter_set - ENTITY_TOKENS)
    if inter >= 3 and distinctive >= 2 and containment >= 0.42:
        score = max(score, 0.60)
    elif inter >= 3 and distinctive >= 1 and containment >= 0.60:
        score = max(score, 0.58)
    return round(min(1.0, score), 3)


def publisher_key(name: str) -> str:
    text = (name or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    for suffix in (" official blog", " newsroom", " news", " blog", " ai"):
        if text.endswith(suffix) and len(text) > len(suffix) + 2:
            text = text[: -len(suffix)].strip()
    return text


HIGH_INTEREST_TERMS = [
    "openai", "anthropic", "google", "deepmind", "meta", "microsoft", "nvidia", "apple",
    "amazon", "xai", "mistral", "hugging face", "gpt", "claude", "gemini", "llama",
    "grok", "qwen", "deepseek", "sora", "copilot", "launch", "release", "unveil",
    "open source", "open-source", "benchmark", "state of the art", "state-of-the-art",
    "sota", "funding", "raise", "valuation", "acquire", "acquisition", "lawsuit", "sue",
    "settlement", "regulat", "ban", "pricing", "price cut", "partnership", "deal",
    "agent", "reasoning", "robotics", "chip", "data center", "safety", "copyright",
]


def rank_story(items: list[dict], now: datetime, lookback_hours: float) -> tuple[float, dict]:
    if not items:
        return 0.0, {}
    base = max(float(item.get("weight") or 0) for item in items)
    pub_keys = sorted({publisher_key(item.get("publisher") or item.get("source_name") or item["source_id"]) for item in items})
    pub_keys = [p for p in pub_keys if p]
    has_tier1 = any(int(item.get("tier") or 9) == 1 for item in items)

    dates = []
    for item in items:
        dt = parse_iso(item.get("published_at")) or parse_iso(item.get("fetched_at"))
        if dt:
            dates.append(dt)
    newest = max(dates) if dates else now
    age_hours = max(0.0, (now - newest).total_seconds() / 3600.0)
    recency = max(0.0, 20.0 * (1.0 - age_hours / max(1.0, lookback_hours * 1.5)))

    confirmation = min(12.0, max(0, len(pub_keys) - 1) * 5.0)
    if has_tier1:
        confirmation += 3.0

    max_hint = max(float(item.get("score_hint") or 0) for item in items)
    engagement = min(8.0, math.log10(1.0 + max(0.0, max_hint)) * 3.0)

    text = " ".join(
        f"{item.get('title') or ''} {item.get('summary') or ''}" for item in items
    ).lower()
    hits = sorted({term for term in HIGH_INTEREST_TERMS if term in text})
    keyword_bonus = min(8.0, len(hits) * 1.5)

    total = round(min(100.0, base + recency + confirmation + engagement + keyword_bonus), 1)
    reasons = {
        "base": round(base, 1),
        "recency": round(recency, 1),
        "confirmation": round(confirmation, 1),
        "engagement": round(engagement, 1),
        "keyword_bonus": round(keyword_bonus, 1),
        "keyword_hits": hits[:10],
        "publishers": pub_keys,
        "has_tier1": has_tier1,
        "age_hours": round(age_hours, 1),
    }
    return total, reasons
