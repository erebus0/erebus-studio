"""Auto-pilot Reel producer.

Keeps a small buffer of Reels scheduled in AWS so the account posts Reels
consistently without waiting for a manual trigger. Every Reel is drafted from
fresh news, rendered with images/captions/voice, auto-scheduled to the next
free Reel slot, and announced in Telegram with a one-tap Cancel button.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone

from .cloud_queue import cancel_cloud_item, list_cloud_queue, next_reel_slot, schedule_reel_to_cloud, sync_cloud_queue
from .collector import collect
from .config import load_sources_config
from .db import connect, iso, utc_now
from .drafting import create_draft, get_draft, pick_story_ids
from .render_reel import render_reel
from .scheduler import load_schedule
from .telegram import send_draft_message, send_text


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def scheduled_reels() -> list[dict]:
    now = datetime.now(timezone.utc)
    out = []
    for row in list_cloud_queue(limit=250):
        if row.get("media_type") != "reel" or row.get("status") != "scheduled":
            continue
        at = _parse_dt(row.get("publish_at"))
        if at and at > now:
            out.append(row)
    out.sort(key=lambda r: str(r.get("publish_at") or ""))
    return out


_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "after", "over", "from",
    "at", "by", "as", "is", "are", "was", "were", "be", "been", "its", "it", "this", "that",
    "new", "says", "said", "report", "reports", "reportedly", "up", "down", "out", "into", "about",
    "more", "than", "will", "could", "may", "amid", "against", "not", "no", "his", "her", "their",
    "they", "he", "she", "you", "your", "our", "we", "what", "why", "how", "when", "who", "where",
    "which", "while", "also", "just", "now", "ai", "tech", "technology", "news",
}


def _tokens(text: str) -> set[str]:
    return {tok for tok in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(tok) > 2 and tok not in _STOP}


def _is_duplicate(title: str, recent_titles: list[str]) -> str | None:
    tokens = _tokens(title)
    if not tokens:
        return None
    for other in recent_titles:
        other_tokens = _tokens(other)
        if not other_tokens:
            continue
        common = tokens & other_tokens
        if len(common) >= 2 and (len(common) / min(len(tokens), len(other_tokens)) >= 0.34 or len(common) / len(tokens | other_tokens) >= 0.45):
            return other
    return None


def _recent_titles(conn, hours: float = 72) -> list[str]:
    since = iso(utc_now() - timedelta(hours=hours))
    rows = conn.execute(
        """SELECT s.title FROM drafts d JOIN stories s ON s.id = d.story_id
           WHERE d.status IN ('draft','sent','approved','scheduled','published')
             AND d.updated_at >= ?
           ORDER BY d.id DESC LIMIT 60""",
        (since,),
    ).fetchall()
    return [row["title"] for row in rows if row["title"]]


def produce_autopilot_reel(*, buffer: int = 2, force: bool = False) -> dict:
    queued = scheduled_reels()
    if not force and len(queued) >= buffer:
        return {"status": "buffer_full", "scheduled_reels": len(queued), "buffer": buffer}

    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    draft_id = None
    story_id = None
    try:
        try:
            sync_cloud_queue(conn)
        except Exception as sync_exc:  # noqa: BLE001
            print(f"Autopilot cloud sync warning: {type(sync_exc).__name__}: {str(sync_exc)[:140]}", flush=True)

        print("Autopilot: collecting fresh news...", flush=True)
        result = collect(config)
        stats = result["stats"]
        print(
            f"Autopilot collect: {stats['items_fetched']} fetched, {stats['items_new']} new items, {stats['stories_new']} new stories",
            flush=True,
        )

        recent_titles = _recent_titles(conn, hours=72)
        story_id = None
        for candidate in pick_story_ids(conn, limit=25, hours=48):
            row = conn.execute("SELECT title FROM stories WHERE id = ?", (candidate,)).fetchone()
            candidate_title = row["title"] if row else ""
            duplicate_of = _is_duplicate(candidate_title, recent_titles)
            if duplicate_of:
                print(f"Autopilot: skipping duplicate story {candidate} ({candidate_title[:80]}) ~ {duplicate_of[:80]}", flush=True)
                conn.execute(
                    "UPDATE stories SET status = 'duplicate', updated_at = ? WHERE id = ?",
                    (iso(utc_now()), candidate),
                )
                conn.commit()
                continue
            story_id = candidate
            break
        if story_id is None:
            print("Autopilot: no eligible un-drafted story found.", flush=True)
            return {"status": "no_story"}

        try:
            draft_id, pack = create_draft(conn, story_id)
        except Exception as exc:  # noqa: BLE001
            now = iso(utc_now())
            conn.execute("UPDATE stories SET status = 'failed', updated_at = ? WHERE id = ?", (now, story_id))
            conn.commit()
            print(f"Autopilot: drafting failed for story {story_id}: {type(exc).__name__}: {str(exc)[:180]}", flush=True)
            return {"status": "error", "stage": "drafting", "story_id": story_id, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
        headline = pack.get("headline") or ""
        print(f"Autopilot: created draft #{draft_id} for story {story_id}: {headline[:100]}", flush=True)

        sources = pack.get("sources") or []
        summary_text = (pack.get("summary") or "").strip()
        frames = (pack.get("reel_script") or {}).get("frames") or []
        auto_ready = bool(headline and len(summary_text) >= 80 and len(sources) >= 2 and len(frames) >= 3 and (pack.get("caption") or "").strip())
        if not auto_ready:
            msg_id = send_draft_message(conn, draft_id)
            print(f"Autopilot: draft #{draft_id} did not meet auto-publish checks; sent for manual review (msg {msg_id})", flush=True)
            return {"status": "needs_review", "draft_id": draft_id, "story_id": story_id, "headline": headline}

        try:
            manifest = render_reel(draft_id)
        except Exception:
            now = iso(utc_now())
            conn.execute("UPDATE drafts SET status = 'failed', updated_at = ? WHERE id = ?", (now, draft_id))
            conn.execute("UPDATE stories SET status = 'failed', updated_at = ? WHERE id = ?", (now, story_id))
            conn.commit()
            raise

        now = iso(utc_now())
        conn.execute(
            "UPDATE drafts SET status = 'approved', approved_at = ?, updated_at = ?, notes = 'autopilot reel' WHERE id = ?",
            (now, now, draft_id),
        )
        conn.execute("UPDATE stories SET status = 'approved', updated_at = ? WHERE id = ?", (now, story_id))
        conn.commit()

        when = next_reel_slot()
        scheduled = schedule_reel_to_cloud(draft_id, when)
        conn.execute(
            "UPDATE drafts SET status = 'scheduled', updated_at = ? WHERE id = ? AND status != 'published'",
            (iso(utc_now()), draft_id),
        )
        conn.commit()

        voice_kind = manifest.get("voice", {}).get("kind", "fallback")
        voice_id = manifest.get("voice", {}).get("voice_id", "")
        voice_label = "your cloned voice" if voice_kind == "custom" else f"FALLBACK voice ({voice_id}) ? cloned voice not active"
        when_label = when.strftime("%Y-%m-%d %I:%M %p IST")
        try:
            send_text(
                f"AUTO-REEL scheduled for {when_label}\n\n"
                f"Headline: {headline}\n"
                f"Format: {manifest.get('duration_seconds')}s, {manifest.get('scene_count')} scenes, {len(manifest.get('images', []))} photo(s), theme {manifest.get('theme')}\n"
                f"Voice: {voice_label}\n\n"
                f"Tap Cancel if you do not want this Reel to publish.",
                reply_markup={
                    "inline_keyboard": [[{"text": "Cancel this Reel", "callback_data": f"cancelq:{scheduled['queue_id']}"}]]
                },
            )
        except Exception as tg_exc:  # noqa: BLE001
            print(f"Autopilot Telegram warning: {type(tg_exc).__name__}: {str(tg_exc)[:140]}", flush=True)

        print(f"Autopilot: scheduled Reel draft #{draft_id} at {scheduled['publish_at']} ({scheduled['queue_key']})", flush=True)
        return {
            "status": "scheduled",
            "draft_id": draft_id,
            "story_id": story_id,
            "headline": headline,
            "publish_at": scheduled["publish_at"],
            "queue_id": scheduled["queue_id"],
            "duration_seconds": manifest.get("duration_seconds"),
            "voice_kind": voice_kind,
            "images": len(manifest.get("images", [])),
        }
    finally:
        conn.close()


if __name__ == "__main__":
    print(json.dumps(produce_autopilot_reel(force=True), ensure_ascii=False, indent=2))
