"""Slot-based auto-publisher for approved Instagram drafts.

Run every 15 minutes (Windows Task Scheduler). It only acts inside an active
schedule window (slot + grace_minutes), publishes at most one approved draft,
and records the slot so the same slot never posts twice.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import ROOT, load_sources_config
from .db import connect, iso, parse_iso, utc_now
from .publish import PublishError, publish_carousel

SCHEDULE_PATH = ROOT / "config" / "schedule.json"
STATE_PATH = ROOT / "data" / "scheduler_state.json"


def load_schedule() -> dict:
    return json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))


def _read_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def _slots_for(schedule: dict, today_iso: str) -> list[str]:
    slots = list(schedule.get("routine_slots") or [])
    if today_iso in set(schedule.get("event_dates") or []):
        slots = list(schedule.get("event_day_slots") or slots)
    return slots


def active_slot(now_local: datetime, schedule: dict) -> datetime | None:
    grace = int(schedule.get("grace_minutes", 45))
    for slot in _slots_for(schedule, now_local.date().isoformat()):
        try:
            hour, minute = (int(part) for part in str(slot).split(":", 1))
        except ValueError:
            continue
        slot_dt = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if slot_dt <= now_local <= slot_dt + timedelta(minutes=grace):
            return slot_dt
    return None


def _published_today_local(conn, tz: ZoneInfo, today) -> int:
    count = 0
    for row in conn.execute("SELECT published_at FROM publications WHERE status = 'published' AND published_at IS NOT NULL"):
        dt = parse_iso(row["published_at"])
        if dt and dt.astimezone(tz).date() == today:
            count += 1
    return count


def auto_publish(now: datetime | None = None, *, force: bool = False) -> dict:
    schedule = load_schedule()
    tz = ZoneInfo(schedule.get("timezone", "Asia/Kolkata"))
    if not schedule.get("enabled", True) and not force:
        print("Auto-publish disabled in config/schedule.json", flush=True)
        return {"status": "disabled"}
    now_local = now.astimezone(tz) if now else datetime.now(tz)
    slot = active_slot(now_local, schedule) if not force else now_local.replace(second=0, microsecond=0)
    if slot is None and not force:
        print(f"[{now_local.isoformat(timespec='seconds')}] no active posting slot; nothing to do", flush=True)
        return {"status": "no_slot"}
    slot_key = slot.isoformat(timespec="minutes")

    state = _read_state()
    if state.get("last_slot") == slot_key and not force:
        print(f"[{now_local.isoformat(timespec='seconds')}] slot {slot_key} already handled; skipping", flush=True)
        return {"status": "slot_already_done", "slot": slot_key}

    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        max_posts = int(schedule.get("max_posts_per_day", 3))
        published_today = _published_today_local(conn, tz, now_local.date())
        if published_today >= max_posts:
            print(f"Daily cap reached ({published_today}/{max_posts}); not publishing", flush=True)
            return {"status": "daily_cap", "published_today": published_today}

        row = conn.execute(
            """
            SELECT d.id, d.story_id, s.title
            FROM drafts d JOIN stories s ON s.id = d.story_id
            WHERE d.status = 'approved'
              AND NOT EXISTS (
                  SELECT 1 FROM publications p
                  WHERE p.draft_id = d.id AND p.status = 'published'
              )
            ORDER BY COALESCE(d.approved_at, d.updated_at) ASC, d.id ASC
            LIMIT 1
            """
        ).fetchone()
        if not row:
            print(f"[{now_local.isoformat(timespec='seconds')}] slot {slot_key}: no approved draft waiting", flush=True)
            return {"status": "no_approved_draft", "slot": slot_key}
    finally:
        conn.close()

    draft_id = int(row["id"])
    print(f"[{now_local.isoformat(timespec='seconds')}] slot {slot_key}: publishing approved draft #{draft_id} — {row['title']}", flush=True)
    try:
        result = publish_carousel(draft_id, dry_run=False)
    except Exception as exc:  # noqa: BLE001 - leave the slot unmarked so the next 15-min run retries
        print(f"Auto-publish failed for draft #{draft_id}: {type(exc).__name__}: {str(exc)[:400]}", flush=True)
        state["last_error"] = {"at": iso(utc_now()), "draft_id": draft_id, "error": f"{type(exc).__name__}: {str(exc)[:300]}"}
        _write_state(state)
        return {"status": "failed", "draft_id": draft_id, "error": str(exc)[:300]}

    state.update(
        {
            "last_slot": slot_key,
            "last_published": {
                "draft_id": draft_id,
                "media_id": result.get("media_id"),
                "permalink": result.get("permalink"),
                "published_at": result.get("published_at"),
            },
        }
    )
    state.pop("last_error", None)
    _write_state(state)
    print(f"PUBLISHED draft #{draft_id}: {result.get('permalink') or result.get('media_id')}", flush=True)

    try:
        from .telegram import send_text

        send_text(f"Scheduled post is live: {result.get('permalink') or result.get('media_id')}\n\nDraft #{draft_id} was auto-published.")
    except Exception as exc:  # noqa: BLE001
        print(f"Telegram notification skipped: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    return {"status": "published", "draft_id": draft_id, **result}
