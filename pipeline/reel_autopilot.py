"""Auto-pilot Reel producer.

Keeps a small buffer of Reels scheduled in AWS so the account posts Reels
consistently without waiting for a manual trigger. Every Reel is drafted from
fresh news, rendered with images/captions/voice, auto-scheduled to the next
free Reel slot, and announced in Telegram with a one-tap Cancel button.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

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

        story_ids = pick_story_ids(conn, limit=1, hours=48)
        if not story_ids:
            print("Autopilot: no eligible un-drafted story found.", flush=True)
            return {"status": "no_story"}
        story_id = story_ids[0]
        draft_id, pack = create_draft(conn, story_id)
        headline = pack.get("headline") or ""
        print(f"Autopilot: created draft #{draft_id} for story {story_id}: {headline[:100]}", flush=True)

        if pack.get("needs_more_info"):
            msg_id = send_draft_message(conn, draft_id)
            print(f"Autopilot: draft #{draft_id} needs more info; sent for manual review (msg {msg_id})", flush=True)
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
