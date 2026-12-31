"""Schedule approved drafts to the AWS cloud publisher (S3 queue + Lambda)."""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import boto3

from .config import ROOT, load_sources_config
from .db import connect, iso, utc_now
from .drafting import get_draft
from .publish import prepare_carousel_jpegs


def _aws_config() -> dict:
    path = ROOT / "config" / "aws.json"
    if not path.exists():
        raise RuntimeError("config/aws.json missing; run cloud/deploy_aws.py first")
    return json.loads(path.read_text(encoding="utf-8"))


def _client():
    creds = ROOT / ".secrets" / "aws_credentials"
    if creds.exists():
        os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(creds)
    cfg = _aws_config()
    session = boto3.Session(region_name=cfg["region"])
    return cfg, session.client("s3")


def _occupied_cloud_slots(cfg: dict, s3) -> list[datetime]:
    occupied: list[datetime] = []
    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=cfg["bucket"], Prefix="queue/"):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if not key.endswith(".json"):
                    continue
                try:
                    item = json.loads(s3.get_object(Bucket=cfg["bucket"], Key=key)["Body"].read().decode("utf-8"))
                except Exception:
                    continue
                if item.get("status") != "scheduled":
                    continue
                raw = item.get("publish_at_utc") or item.get("publish_at")
                if not raw:
                    continue
                at = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                if at.tzinfo is None:
                    at = at.replace(tzinfo=timezone.utc)
                occupied.append(at.astimezone(timezone.utc))
    except Exception:
        return []
    return occupied


def _next_free_slot(now: datetime | None, slots: list[str], *, min_lead_minutes: int = 5) -> datetime:
    from .scheduler import load_schedule

    schedule = load_schedule()
    tz = ZoneInfo(schedule.get("timezone", "Asia/Kolkata"))
    now_local = now.astimezone(tz) if now else datetime.now(tz)
    lead_minutes = int(schedule.get("approval_lead_minutes", 45))
    earliest = now_local + timedelta(minutes=min(lead_minutes, min_lead_minutes))
    occupied: list[datetime] = []
    try:
        cfg, s3 = _client()
        occupied = _occupied_cloud_slots(cfg, s3)
    except Exception:
        occupied = []
    candidates = []
    for day_offset in range(0, 8):
        day = (now_local + timedelta(days=day_offset)).date()
        for slot in slots:
            hour, minute = (int(x) for x in str(slot).split(":", 1))
            candidate = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
            if candidate < earliest:
                continue
            cand_utc = candidate.astimezone(timezone.utc)
            if any(abs((cand_utc - used).total_seconds()) < 300 for used in occupied):
                continue
            candidates.append(candidate)
    if not candidates:
        raise RuntimeError("No upcoming schedule slot found")
    return min(candidates)


def next_slot(now: datetime | None = None) -> datetime:
    from .scheduler import load_schedule

    schedule = load_schedule()
    slots = list(schedule.get("routine_slots") or ["09:00", "20:30"])
    return _next_free_slot(now, slots, min_lead_minutes=15)


def next_reel_slot(now: datetime | None = None) -> datetime:
    from .scheduler import load_schedule

    schedule = load_schedule()
    slots = list(schedule.get("reel_slots") or schedule.get("routine_slots") or ["08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00", "22:00"])
    return _next_free_slot(now, slots, min_lead_minutes=5)


def schedule_draft_to_cloud(draft_id: int, publish_at: str | datetime) -> dict:
    cfg, s3 = _client()
    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        draft = get_draft(conn, draft_id)
        if draft["status"] != "approved":
            raise RuntimeError(f"Draft #{draft_id} is '{draft['status']}'; approve it before scheduling to cloud")
        pack = draft["pack"]
        caption = (pack.get("caption") or "").strip()
        if not caption:
            raise RuntimeError("Draft has no caption")
        if isinstance(publish_at, str):
            at = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
            if at.tzinfo is None:
                at = at.replace(tzinfo=ZoneInfo(load_schedule_timezone()))
        else:
            at = publish_at
        if at.tzinfo is None:
            at = at.replace(tzinfo=ZoneInfo(load_schedule_timezone()))
        at_utc = at.astimezone(timezone.utc)
        if at_utc <= datetime.now(timezone.utc):
            raise RuntimeError("publish_at must be in the future")

        _manifest, jpegs = prepare_carousel_jpegs(draft_id)
        if len(jpegs) < 2 or len(jpegs) > 20:
            raise RuntimeError(f"Carousel must have 2-20 slides; got {len(jpegs)}")
        bundle_hash = hashlib.sha1(("%s:%s" % (draft_id, at_utc.isoformat())).encode()).hexdigest()[:8]
        prefix = f"posts/draft_{draft_id}/{bundle_hash}"
        keys = []
        for jpeg in jpegs:
            key = f"{prefix}/{jpeg.name}"
            s3.put_object(
                Bucket=cfg["bucket"], Key=key, Body=jpeg.read_bytes(), ContentType="image/jpeg",
                Metadata={"draft-id": str(draft_id)},
            )
            keys.append(key)
        created = datetime.now(timezone.utc)
        queue_id = f"draft-{draft_id}-{at_utc.strftime('%Y%m%dT%H%M')}-{uuid.uuid4().hex[:6]}"
        item = {
            "queue_id": queue_id,
            "draft_id": draft_id,
            "media_type": "carousel",
            "publish_at": at.isoformat(timespec="seconds"),
            "publish_at_utc": at_utc.isoformat(timespec="seconds"),
            "caption": caption[:2200],
            "media_keys": keys,
            "status": "scheduled",
            "created_at": created.isoformat(timespec="seconds"),
            "attempts": 0,
        }
        queue_key = f"queue/{queue_id}.json"
        s3.put_object(Bucket=cfg["bucket"], Key=queue_key, Body=json.dumps(item, ensure_ascii=False, indent=2).encode("utf-8"), ContentType="application/json")
        now = iso(utc_now())
        conn.execute("UPDATE drafts SET status = 'scheduled', updated_at = ? WHERE id = ?", (now, draft_id))
        conn.commit()
        local_dir = ROOT / "data" / "cloud_queue"
        local_dir.mkdir(parents=True, exist_ok=True)
        (local_dir / f"{queue_id}.json").write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"queue_id": queue_id, "queue_key": queue_key, "publish_at": item["publish_at"], "publish_at_utc": item["publish_at_utc"], "slides": len(keys), "bucket": cfg["bucket"]}
    finally:
        conn.close()


def schedule_reel_to_cloud(draft_id: int, publish_at: str | datetime) -> dict:
    """Upload an already-rendered Reel MP4 to S3 queue without changing carousel status."""
    cfg, s3 = _client()
    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        draft = get_draft(conn, draft_id)
        if draft["status"] in ("rejected", "superseded"):
            raise RuntimeError(f"Draft #{draft_id} is '{draft['status']}'; cannot schedule a Reel")
        pack = draft["pack"]
        caption = (pack.get("caption") or "").strip()
        if not caption:
            raise RuntimeError("Draft has no caption")
        video = ROOT / "data" / "renders" / f"draft_{draft_id}" / "reel" / f"draft_{draft_id}_reel.mp4"
        if not video.exists() or video.stat().st_size < 50_000:
            raise RuntimeError(f"Reel video missing for draft #{draft_id}; render it first")
        if isinstance(publish_at, str):
            at = datetime.fromisoformat(publish_at.replace("Z", "+00:00"))
            if at.tzinfo is None:
                at = at.replace(tzinfo=ZoneInfo(load_schedule_timezone()))
        else:
            at = publish_at
        if at.tzinfo is None:
            at = at.replace(tzinfo=ZoneInfo(load_schedule_timezone()))
        at_utc = at.astimezone(timezone.utc)
        if at_utc <= datetime.now(timezone.utc):
            raise RuntimeError("publish_at must be in the future")
        bundle_hash = hashlib.sha1(("reel:%s:%s" % (draft_id, at_utc.isoformat())).encode()).hexdigest()[:8]
        media_key = f"posts/draft_{draft_id}/{bundle_hash}/draft_{draft_id}_reel.mp4"
        s3.put_object(
            Bucket=cfg["bucket"], Key=media_key, Body=video.read_bytes(), ContentType="video/mp4",
            Metadata={"draft-id": str(draft_id), "media-type": "reel"},
        )
        created = datetime.now(timezone.utc)
        queue_id = f"reel-{draft_id}-{at_utc.strftime('%Y%m%dT%H%M')}-{uuid.uuid4().hex[:6]}"
        item = {
            "queue_id": queue_id,
            "draft_id": draft_id,
            "media_type": "reel",
            "media_key": media_key,
            "publish_at": at.isoformat(timespec="seconds"),
            "publish_at_utc": at_utc.isoformat(timespec="seconds"),
            "caption": caption[:2200],
            "status": "scheduled",
            "created_at": created.isoformat(timespec="seconds"),
            "attempts": 0,
        }
        queue_key = f"queue/{queue_id}.json"
        s3.put_object(Bucket=cfg["bucket"], Key=queue_key, Body=json.dumps(item, ensure_ascii=False, indent=2).encode("utf-8"), ContentType="application/json")
        return {"queue_id": queue_id, "queue_key": queue_key, "publish_at": item["publish_at"], "publish_at_utc": item["publish_at_utc"], "media_key": media_key, "bytes": video.stat().st_size, "bucket": cfg["bucket"]}
    finally:
        conn.close()


def cancel_cloud_item(queue_id: str) -> dict:
    """Cancel a scheduled queue item (Reel or carousel) before it publishes."""
    cfg, s3 = _client()
    key = f"queue/{queue_id}.json"
    try:
        item = json.loads(s3.get_object(Bucket=cfg["bucket"], Key=key)["Body"].read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Queue item {queue_id} not found") from exc
    if item.get("status") != "scheduled":
        raise RuntimeError(f"Queue item {queue_id} is already {item.get('status')}")
    item["status"] = "cancelled"
    item["cancelled_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    item["cancel_reason"] = "cancelled by user" 
    s3.put_object(Bucket=cfg["bucket"], Key=key, Body=json.dumps(item, ensure_ascii=False, indent=2).encode("utf-8"), ContentType="application/json")
    draft_id = item.get("draft_id")
    if draft_id:
        config = load_sources_config()
        conn = connect(config["settings"].get("db_path", "data/news.db"))
        try:
            conn.execute(
                "UPDATE drafts SET status = 'cancelled', updated_at = ? WHERE id = ? AND status = 'scheduled'",
                (iso(utc_now()), draft_id),
            )
            conn.commit()
        finally:
            conn.close()
    return {"queue_id": queue_id, "draft_id": draft_id, "status": "cancelled", "publish_at": item.get("publish_at")}


def sync_cloud_queue(conn=None) -> dict:
    """Pull final cloud publish results back into the local SQLite DB."""
    cfg, s3 = _client()
    own = conn is None
    if own:
        config = load_sources_config()
        conn = connect(config["settings"].get("db_path", "data/news.db"))
    updated = 0
    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=cfg["bucket"], Prefix="queue/"):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if not key.endswith(".json"):
                    continue
                try:
                    item = json.loads(s3.get_object(Bucket=cfg["bucket"], Key=key)["Body"].read().decode("utf-8"))
                except Exception:
                    continue
                if item.get("status") != "published":
                    continue
                draft_id = item.get("draft_id")
                if not draft_id:
                    continue
                result = item.get("result") or {}
                if result.get("dry_run"):
                    continue
                media_id = str(result.get("media_id") or "")
                permalink = str(result.get("permalink") or "")
                existing = conn.execute(
                    "SELECT id FROM publications WHERE draft_id = ? AND media_id = ? AND status = 'published'",
                    (draft_id, media_id),
                ).fetchone()
                published_at = item.get("published_at") or item.get("publish_at_utc")
                now = iso(utc_now())
                if not existing:
                    created_at = now
                    conn.execute(
                        """INSERT INTO publications
                        (draft_id, platform, media_type, container_id, media_id, permalink, status, error, created_at, published_at)
                        VALUES (?, 'instagram', ?, ?, ?, ?, 'published', '', ?, ?)""",
                        (draft_id, item.get("media_type", "carousel"), str(result.get("container_id") or ""), media_id, permalink, created_at, published_at),
                    )
                    updated += 1
                conn.execute(
                    "UPDATE drafts SET status = 'published', updated_at = ? WHERE id = ? AND status != 'published'",
                    (now, draft_id),
                )
                row = conn.execute("SELECT story_id FROM drafts WHERE id = ?", (draft_id,)).fetchone()
                if row:
                    conn.execute(
                        "UPDATE stories SET status = 'published', updated_at = ? WHERE id = ? AND status != 'published'",
                        (now, row["story_id"]),
                    )
        conn.commit()
        return {"new_publications": updated}
    finally:
        if own:
            conn.close()


def load_schedule_timezone() -> str:
    from .scheduler import load_schedule

    return load_schedule().get("timezone", "Asia/Kolkata")


def list_cloud_queue(limit: int = 30) -> list[dict]:
    cfg, s3 = _client()
    rows = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=cfg["bucket"], Prefix="queue/"):
        for obj in page.get("Contents", []):
            if not obj["Key"].endswith(".json"):
                continue
            try:
                item = json.loads(s3.get_object(Bucket=cfg["bucket"], Key=obj["Key"])["Body"].read().decode("utf-8"))
                rows.append(
                    {
                        "queue_id": item.get("queue_id"),
                        "draft_id": item.get("draft_id"),
                        "status": item.get("status"),
                        "publish_at": item.get("publish_at"),
                        "media_type": item.get("media_type"),
                        "media_id": (item.get("result") or {}).get("media_id"),
                        "permalink": (item.get("result") or {}).get("permalink"),
                        "attempts": item.get("attempts"),
                        "last_error": item.get("last_error", ""),
                        "key": obj["Key"],
                    }
                )
            except Exception:
                continue
    rows.sort(key=lambda r: str(r.get("publish_at") or ""), reverse=True)
    return rows[:limit]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_s = sub.add_parser("schedule")
    p_s.add_argument("--draft-id", type=int, required=True)
    p_s.add_argument("--at", default=None)
    p_s.add_argument("--next-slot", action="store_true")
    sub.add_parser("list")
    args = parser.parse_args()
    if args.cmd == "schedule":
        when = next_slot() if args.next_slot or not args.at else args.at
        print(json.dumps(schedule_draft_to_cloud(args.draft_id, when), indent=2, ensure_ascii=False))
    else:
        for row in list_cloud_queue():
            print(json.dumps(row, ensure_ascii=False))
