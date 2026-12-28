from __future__ import annotations

from datetime import timedelta

from .db import iso, parse_iso, utc_now


def get_top_stories(conn, limit: int = 15, hours: float = 72) -> list[dict]:
    now = utc_now()
    since = iso(now - timedelta(hours=hours))
    rows = conn.execute(
        """
        SELECT id, title, summary, primary_source, primary_publisher, primary_tier,
               primary_url, first_seen_at, last_seen_at, item_count, publisher_count,
               rank_score, rank_reasons_json, status
        FROM stories
        WHERE last_seen_at >= ?
          AND status NOT IN ('rejected', 'published', 'archived')
        ORDER BY rank_score DESC, last_seen_at DESC
        LIMIT ?
        """,
        (since, limit),
    ).fetchall()
    return [dict(row) for row in rows]


def get_story_items(conn, story_id: int) -> list[dict]:
    rows = conn.execute(
        """
        SELECT i.source_name, i.publisher, i.tier, i.url, i.title, i.published_at, i.fetched_at
        FROM items i
        JOIN story_items si ON si.item_id = i.id
        WHERE si.story_id = ?
        ORDER BY si.is_primary DESC, i.tier ASC, COALESCE(i.published_at, i.fetched_at) ASC
        """,
        (story_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def _md_link(label: str, url: str) -> str:
    safe_label = (label or "link").replace("[", "(").replace("]", ")")
    return f"[{safe_label}]({url})"


def build_digest(conn, limit: int = 15, hours: float = 72) -> str:
    now = utc_now()
    stories = get_top_stories(conn, limit=limit, hours=hours)
    total_items = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    total_stories = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
    lines = [
        f"# AI News Candidate Digest - {now.strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        f"Window: last {hours:g}h | Showing {len(stories)} stories | DB: {total_items} items, {total_stories} stories",
        "",
    ]
    if not stories:
        lines.append("_No candidate stories in this window._")
        return "\n".join(lines) + "\n"

    for idx, story in enumerate(stories, 1):
        items = get_story_items(conn, int(story["id"]))
        lines.append(f"## {idx}. [{story['rank_score']:.1f}] {story['title']}")
        lines.append("")
        primary = items[0] if items else None
        if primary:
            lines.append(
                f"**Primary:** {primary['source_name']} (tier {primary['tier']}) - "
                f"{_md_link('open', primary['url'])}"
            )
        others = []
        seen = set()
        for item in items[1:]:
            key = (item["publisher"] or item["source_name"]).lower()
            if key == (story["primary_publisher"] or "").lower() or key in seen:
                continue
            seen.add(key)
            others.append(item["publisher"] or item["source_name"])
        if others:
            lines.append(f"**Also covered by:** {', '.join(others[:8])}")
        last = parse_iso(story["last_seen_at"])
        last_txt = last.strftime("%Y-%m-%d %H:%M UTC") if last else "?"
        lines.append(
            f"**Signal:** {story['item_count']} items | {story['publisher_count']} publishers | "
            f"latest {last_txt} | tier {story['primary_tier']}"
        )
        if story.get("summary"):
            lines.append("")
            lines.append(f"**Summary:** {story['summary'][:700]}")
        if items:
            lines.append("")
            lines.append("**Links:** " + " | ".join(_md_link(item["source_name"], item["url"]) for item in items[:5]))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
