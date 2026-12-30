"""Cloud studio producer: collect news, draft the best new story, render, and send to Telegram."""
from __future__ import annotations

import json
import traceback

from .cloud_queue import sync_cloud_queue
from .collector import collect
from .config import load_sources_config
from .db import connect
from .drafting import create_draft, pick_story_ids
from .render_carousel import render_carousel
from .telegram import send_draft_message


def produce_once(*, force: bool = False) -> dict:
    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        try:
            sync_cloud_queue(conn)
        except Exception as sync_exc:  # noqa: BLE001
            print(f"Cloud sync warning: {type(sync_exc).__name__}: {str(sync_exc)[:160]}", flush=True)
        pending = conn.execute(
            "SELECT id, status FROM drafts WHERE status IN ('sent','approved','scheduled') ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if pending and not force:
            print(f"Skipping production: draft #{pending['id']} is still {pending['status']} (waiting for approval/publish).", flush=True)
            return {"status": "pending_exists", "draft_id": pending["id"], "draft_status": pending["status"]}
    finally:
        conn.close()

    print("Collecting fresh news...", flush=True)
    result = collect(config)
    print(
        f"Collected: {result['stats']['items_fetched']} fetched, {result['stats']['items_new']} new items, "
        f"{result['stats']['stories_new']} new stories.",
        flush=True,
    )

    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        ids = pick_story_ids(conn, limit=1, hours=72)
        if not ids:
            print("No eligible un-drafted story found; will retry next slot.", flush=True)
            return {"status": "no_story"}
        story_id = ids[0]
        draft_id, pack = create_draft(conn, story_id)
        print(f"Created draft #{draft_id} for story {story_id}: {pack.get('headline', '')[:90]}", flush=True)
        manifest = render_carousel(draft_id)
        print(f"Rendered {manifest['slide_count']} slides, theme={manifest.get('theme')}", flush=True)
        message_id = send_draft_message(conn, draft_id)
        print(f"Sent draft #{draft_id} to Telegram (message_id={message_id}).", flush=True)
        return {
            "status": "sent",
            "draft_id": draft_id,
            "story_id": story_id,
            "theme": manifest.get("theme"),
            "slide_count": manifest["slide_count"],
            "telegram_message_id": message_id,
        }
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        out = produce_once(force=True)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        raise SystemExit(1)
    print(json.dumps(out, ensure_ascii=False))
