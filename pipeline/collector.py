from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from .config import load_sources_config
from .db import connect, iso, parse_iso, utc_now
from .dedupe import canonicalize_url, normalize_title, publisher_key, rank_story, title_similarity
from .fetchers import RawItem, fetch_source

RESEARCH_TYPES = {"arxiv", "hf_papers"}
AGGREGATOR_SOURCE_IDS = {"google_news_ai", "google_news_labs", "techmeme", "hackernews"}


def _make_session(settings: dict) -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": settings.get("user_agent", "AINewsStudio/1.0"),
            "Accept": "application/rss+xml, application/atom+xml, application/json, application/xml, text/xml, */*",
        }
    )
    return session


def _fetch_with_retries(source: dict, settings: dict, session: requests.Session) -> list[RawItem]:
    attempts = int(settings.get("request_retries", 2)) + 1
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            return fetch_source(source, settings, session)
        except Exception as exc:  # noqa: BLE001 - per-source isolation is intentional
            last_error = exc
            if attempt < attempts - 1:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"{type(last_error).__name__}: {last_error}")


def _story_candidates(conn, cutoff_iso: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT id, title, primary_url, canonical_key
        FROM stories
        WHERE last_seen_at >= ? AND status != 'rejected'
        ORDER BY last_seen_at DESC
        LIMIT 600
        """,
        (cutoff_iso,),
    ).fetchall()
    return [dict(row) for row in rows]


def _refresh_story(conn, story_id: int, now: datetime, settings: dict, lookback_hours: float) -> None:
    rows = conn.execute(
        """
        SELECT i.*
        FROM items i
        JOIN story_items si ON si.item_id = i.id
        WHERE si.story_id = ?
        """,
        (story_id,),
    ).fetchall()
    items = [dict(row) for row in rows]
    if not items:
        return

    def sort_key(item: dict):
        dt = parse_iso(item.get("published_at")) or parse_iso(item.get("fetched_at")) or now
        is_aggregator = 1 if item.get("source_id") in AGGREGATOR_SOURCE_IDS else 0
        return (
            int(item.get("tier") or 9),
            is_aggregator,
            -float(item.get("weight") or 0),
            dt,
            int(item["id"]),
        )

    primary = min(items, key=sort_key)
    pubs = sorted(
        {
            publisher_key(item.get("publisher") or item.get("source_name") or item["source_id"])
            for item in items
        }
        - {""}
    )
    score, reasons = rank_story(items, now, lookback_hours)
    first_seen = min(item["fetched_at"] for item in items)
    last_seen = max(
        item.get("published_at") or item["fetched_at"] for item in items
    )
    canonical_key = hashlib.sha1(normalize_title(primary["clean_title"]).encode("utf-8")).hexdigest()[:16]

    conn.execute(
        """
        UPDATE stories SET
            canonical_key = ?, title = ?, summary = ?, primary_item_id = ?, primary_url = ?,
            primary_source = ?, primary_publisher = ?, primary_tier = ?, first_seen_at = ?,
            last_seen_at = ?, item_count = ?, publisher_count = ?, rank_score = ?,
            rank_reasons_json = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            canonical_key,
            primary["clean_title"],
            primary["summary"] or "",
            primary["id"],
            primary["url"],
            primary["source_name"],
            primary["publisher"] or primary["source_name"],
            int(primary["tier"]),
            first_seen,
            last_seen,
            len(items),
            len(pubs),
            score,
            json.dumps(reasons, ensure_ascii=False),
            iso(now),
            story_id,
        ),
    )
    conn.execute(
        "UPDATE story_items SET is_primary = CASE WHEN item_id = ? THEN 1 ELSE 0 END WHERE story_id = ?",
        (primary["id"], story_id),
    )


def collect(config: dict | None = None) -> dict[str, Any]:
    config = config or load_sources_config()
    settings = config["settings"]
    sources = [s for s in config.get("sources", []) if s.get("enabled", True)]
    now = utc_now()
    started = time.time()
    conn = connect(settings.get("db_path", "data/news.db"))
    session = _make_session(settings)

    run_cur = conn.execute(
        "INSERT INTO runs (started_at) VALUES (?)",
        (iso(now),),
    )
    run_id = int(run_cur.lastrowid)
    conn.commit()

    stats = {
        "sources_ok": 0,
        "sources_failed": 0,
        "items_fetched": 0,
        "items_new": 0,
        "items_skipped_old": 0,
        "stories_new": 0,
    }
    errors: list[dict] = []
    touched: set[int] = set()
    lookback_hours = float(settings.get("lookback_hours", 48))
    cluster_hours = float(settings.get("cluster_window_hours", 72))
    threshold = float(settings.get("cluster_similarity_threshold", 0.56))

    for source in sources:
        source_id = source["id"]
        try:
            items = _fetch_with_retries(source, settings, session)
            stats["sources_ok"] += 1
            stats["items_fetched"] += len(items)
        except Exception as exc:  # noqa: BLE001
            stats["sources_failed"] += 1
            errors.append({"source_id": source_id, "error": f"{type(exc).__name__}: {exc}"})
            conn.execute(
                "UPDATE runs SET sources_ok = ?, sources_failed = ?, items_fetched = ?, errors_json = ? WHERE id = ?",
                (stats["sources_ok"], stats["sources_failed"], stats["items_fetched"], json.dumps(errors, ensure_ascii=False), run_id),
            )
            conn.commit()
            if source.get("type") not in RESEARCH_TYPES:
                time.sleep(0.25)
            continue

        source_lookback = max(lookback_hours, 72.0) if source.get("type") in RESEARCH_TYPES else lookback_hours
        cutoff = now - timedelta(hours=source_lookback)
        candidate_cutoff = iso(now - timedelta(hours=cluster_hours)) or ""
        candidates = _story_candidates(conn, candidate_cutoff)

        for item in items:
            if item.published_at and item.published_at < cutoff:
                stats["items_skipped_old"] += 1
                continue

            fetched_at = utc_now()
            fetched_iso = iso(fetched_at) or iso(now)
            clean_title = item.title.strip()
            canonical_url = canonicalize_url(item.url)
            external_id = str(item.external_id or hashlib.sha1((clean_title + canonical_url).encode("utf-8")).hexdigest())
            raw_json = json.dumps(item.raw, ensure_ascii=False)[:3000]

            cur = conn.execute(
                """
                INSERT OR IGNORE INTO items (
                    source_id, source_name, tier, weight, external_id, url, canonical_url, title,
                    clean_title, summary, author, publisher, image_url, published_at, fetched_at,
                    score_hint, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.source_id, item.source_name, int(item.tier), float(item.weight), external_id,
                    item.url, canonical_url, clean_title, clean_title, item.summary, item.author,
                    item.publisher or item.source_name, item.image_url, iso(item.published_at),
                    fetched_iso, float(item.score_hint or 0), raw_json,
                ),
            )
            if cur.rowcount == 0:
                continue
            item_db_id = int(cur.lastrowid)
            stats["items_new"] += 1

            best_story_id = None
            best_score = 0.0
            for cand in candidates:
                if canonical_url and cand.get("primary_url") == canonical_url and "news.google.com" not in canonical_url:
                    score = 1.0
                else:
                    score = title_similarity(clean_title, cand.get("title") or "")
                if score > best_score:
                    best_score = score
                    best_story_id = int(cand["id"])

            published_iso = iso(item.published_at) or fetched_iso
            if best_story_id is not None and best_score >= threshold:
                story_id = best_story_id
                conn.execute(
                    "INSERT OR IGNORE INTO story_items (story_id, item_id, similarity, is_primary, added_at) VALUES (?, ?, ?, 0, ?)",
                    (story_id, item_db_id, round(best_score, 3), fetched_iso),
                )
                conn.execute(
                    "UPDATE stories SET last_seen_at = MAX(last_seen_at, ?), updated_at = ? WHERE id = ?",
                    (published_iso, fetched_iso, story_id),
                )
                # Keep every accepted headline variant as a matching surface for the rest
                # of this run; the story's display title is refreshed after clustering.
                candidates.append(
                    {
                        "id": story_id,
                        "title": clean_title,
                        "primary_url": item.url,
                        "canonical_key": "",
                    }
                )
            else:
                canonical_key = hashlib.sha1(normalize_title(clean_title).encode("utf-8")).hexdigest()[:16]
                story_cur = conn.execute(
                    """
                    INSERT INTO stories (
                        canonical_key, title, summary, primary_item_id, primary_url, primary_source,
                        primary_publisher, primary_tier, first_seen_at, last_seen_at, status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'new', ?, ?)
                    """,
                    (
                        canonical_key, clean_title, item.summary, item_db_id, item.url, item.source_name,
                        item.publisher or item.source_name, int(item.tier), fetched_iso, published_iso,
                        fetched_iso, fetched_iso,
                    ),
                )
                story_id = int(story_cur.lastrowid)
                conn.execute(
                    "INSERT OR IGNORE INTO story_items (story_id, item_id, similarity, is_primary, added_at) VALUES (?, ?, 1.0, 1, ?)",
                    (story_id, item_db_id, fetched_iso),
                )
                stats["stories_new"] += 1
                candidates.append(
                    {"id": story_id, "title": clean_title, "primary_url": item.url, "canonical_key": canonical_key}
                )

            touched.add(story_id)

        conn.commit()
        if source.get("type") not in RESEARCH_TYPES:
            time.sleep(0.2)

    for story_id in touched:
        _refresh_story(conn, story_id, now, settings, lookback_hours)
    conn.commit()

    finished = utc_now()
    conn.execute(
        """
        UPDATE runs SET finished_at = ?, sources_ok = ?, sources_failed = ?, items_fetched = ?,
            items_new = ?, stories_new = ?, errors_json = ?
        WHERE id = ?
        """,
        (
            iso(finished), stats["sources_ok"], stats["sources_failed"], stats["items_fetched"],
            stats["items_new"], stats["stories_new"], json.dumps(errors, ensure_ascii=False), run_id,
        ),
    )
    conn.commit()

    top = conn.execute(
        """
        SELECT id, title, primary_source, primary_publisher, primary_tier, last_seen_at,
               item_count, publisher_count, rank_score, status, primary_url, summary
        FROM stories
        WHERE last_seen_at >= ? AND status != 'rejected'
        ORDER BY rank_score DESC, last_seen_at DESC
        LIMIT 15
        """,
        (iso(now - timedelta(hours=cluster_hours)),),
    ).fetchall()

    conn.close()
    return {
        "run_id": run_id,
        "started_at": iso(now),
        "finished_at": iso(finished),
        "duration_seconds": round(time.time() - started, 2),
        "stats": stats,
        "errors": errors,
        "top_stories": [dict(row) for row in top],
    }
