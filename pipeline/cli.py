from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .collector import _fetch_with_retries, _make_session, collect
from .config import load_sources_config, resolve_path
from .db import connect, iso, utc_now
from .digest import build_digest
from .drafting import DraftExistsError, create_draft, pick_story_ids
from .telegram import draft_status, listen, poll_once, send_draft_message


def _safe_stdout() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def cmd_collect(args: argparse.Namespace) -> int:
    config = load_sources_config(args.config)
    result = collect(config)
    stats = result["stats"]
    print(f"Run #{result['run_id']} completed in {result['duration_seconds']}s")
    print(
        f"Sources: {stats['sources_ok']} ok, {stats['sources_failed']} failed | "
        f"Fetched: {stats['items_fetched']} | New items: {stats['items_new']} | New stories: {stats['stories_new']}"
    )
    if result["errors"]:
        print("Source errors:")
        for err in result["errors"]:
            print(f"  - {err['source_id']}: {err['error']}")
    print("\nTop candidates:")
    for idx, story in enumerate(result["top_stories"], 1):
        print(
            f"{idx:>2}. [{story['rank_score']:>5.1f}] {story['title'][:100]} "
            f"({story['primary_source']}, {story['item_count']} item(s), {story['publisher_count']} publisher(s))"
        )

    if not args.no_digest:
        conn = connect(config["settings"].get("db_path", "data/news.db"))
        digest = build_digest(conn)
        conn.close()
        out_dir = resolve_path(config["settings"].get("digest_dir", "data/digests"))
        out_dir.mkdir(parents=True, exist_ok=True)
        date_tag = utc_now().strftime("%Y-%m-%d")
        path = out_dir / f"digest_{date_tag}.md"
        path.write_text(digest, encoding="utf-8")
        (out_dir / "latest.md").write_text(digest, encoding="utf-8")
        print(f"\nDigest written: {path}")
    return 0


def cmd_digest(args: argparse.Namespace) -> int:
    config = load_sources_config(args.config)
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    digest = build_digest(conn, limit=args.limit, hours=args.hours)
    conn.close()
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(digest, encoding="utf-8")
        print(f"Digest written: {out.resolve()}")
    else:
        print(digest)
    return 0


def cmd_sources(args: argparse.Namespace) -> int:
    config = load_sources_config(args.config)
    settings = config["settings"]
    sources = [s for s in config["sources"] if s.get("enabled", True)]
    if not args.test:
        for source in sources:
            print(f"{source['id']:<22} {source['type']:<12} tier={source.get('tier')} weight={source.get('weight')} {source.get('name')}")
        return 0

    session = _make_session(settings)
    ok = failed = 0
    for source in sources:
        started = time.time()
        try:
            items = _fetch_with_retries(source, settings, session)
            ok += 1
            first = items[0].title[:70] if items else ""
            print(f"OK   {source['id']:<22} {len(items):>3} items  {time.time()-started:4.1f}s  {first}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {source['id']:<22} {type(exc).__name__}: {str(exc)[:120]}")
        time.sleep(0.2)
    print(f"\n{ok} ok, {failed} failed")
    return 0 if failed == 0 else 1


def cmd_stats(args: argparse.Namespace) -> int:
    config = load_sources_config(args.config)
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    items = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    stories = conn.execute("SELECT COUNT(*) FROM stories").fetchone()[0]
    last_run = conn.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    print(f"Items: {items} | Stories: {stories}")
    if last_run:
        print(
            f"Last run #{last_run['id']} at {last_run['started_at']} | ok={last_run['sources_ok']} "
            f"failed={last_run['sources_failed']} new_items={last_run['items_new']} new_stories={last_run['stories_new']}"
        )
    rows = conn.execute(
        "SELECT source_name, COUNT(*) AS n, MAX(fetched_at) AS latest FROM items GROUP BY source_id ORDER BY n DESC"
    ).fetchall()
    print("\nItems by source:")
    for row in rows:
        print(f"  {row['n']:>4}  {row['source_name']} (latest {row['latest']})")
    conn.close()
    return 0


def cmd_draft(args: argparse.Namespace) -> int:
    config = load_sources_config(args.config)
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        if args.story_id:
            story_ids = [args.story_id]
        else:
            story_ids = pick_story_ids(conn, limit=args.limit)
        if not story_ids:
            print("No eligible un-drafted stories. Run collect first or pass --story-id.")
            return 0
        created = 0
        for story_id in story_ids:
            try:
                draft_id, pack = create_draft(conn, story_id, force=args.force)
            except DraftExistsError as exc:
                print(f"Story {story_id}: draft #{exc.draft_id} already exists (use --force to regenerate)")
                continue
            created += 1
            print(f"Draft #{draft_id} created for story {story_id}: {pack.get('headline', '')[:100]}")
            print(f"  Format: {pack.get('format_recommendation')} | needs_more_info={pack.get('needs_more_info')}")
            if not args.no_send:
                message_id = send_draft_message(conn, draft_id)
                print(f"  Sent to Telegram (message_id={message_id})")
        return 0 if created else 1
    finally:
        conn.close()


def cmd_approval(args: argparse.Namespace) -> int:
    config = load_sources_config(args.config)
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        if args.action == "status":
            rows = draft_status(conn, limit=args.limit)
            if not rows:
                print("No drafts yet.")
            for row in rows:
                print(
                    f"#{row['id']} story={row['story_id']} status={row['status']} "
                    f"tokens={row['prompt_tokens']}+{row['completion_tokens']} | {row['title'][:80]}"
                )
        elif args.action == "poll":
            result = poll_once(conn, timeout=args.timeout)
            print(json.dumps(result, ensure_ascii=False))
        elif args.action == "listen":
            print("Listening for Telegram approvals... (Ctrl+C to stop)", flush=True)
            listen(conn, seconds=args.seconds, once=args.once)
        return 0
    finally:
        conn.close()


def cmd_publish(args: argparse.Namespace) -> int:
    from .publish import PublishError, publish_carousel

    try:
        result = publish_carousel(args.draft_id, dry_run=args.dry_run)
    except PublishError as exc:
        print("PUBLISH ERROR:", exc)
        return 1
    if result.get("dry_run"):
        print(f"DRY RUN OK: carousel container {result['container_id']} with {result['slide_count']} slides (not published).")
    else:
        print("PUBLISHED:", result.get("permalink") or result.get("media_id"))
    return 0


def cmd_auto_publish(args: argparse.Namespace) -> int:
    from .scheduler import auto_publish

    result = auto_publish(force=args.force)
    return 0 if result.get("status") in {"published", "no_slot", "slot_already_done", "no_approved_draft", "disabled", "daily_cap"} else 1


def cmd_schedule_cloud(args: argparse.Namespace) -> int:
    from .cloud_queue import next_slot, schedule_draft_to_cloud

    try:
        when = args.at
        if not when:
            when = next_slot()
        result = schedule_draft_to_cloud(args.draft_id, when)
    except Exception as exc:  # noqa: BLE001
        print("CLOUD SCHEDULE ERROR:", f"{type(exc).__name__}: {exc}")
        return 1
    print(f"Scheduled draft #{args.draft_id} to cloud: {result['publish_at']} (UTC {result['publish_at_utc']})")
    print(f"Queue: {result['queue_key']} | {result['slides']} slides | bucket {result['bucket']}")
    return 0


def cmd_cloud_status(args: argparse.Namespace) -> int:
    from .cloud_queue import list_cloud_queue

    try:
        rows = list_cloud_queue(limit=args.limit)
    except Exception as exc:  # noqa: BLE001
        print("CLOUD STATUS ERROR:", f"{type(exc).__name__}: {exc}")
        return 1
    if not rows:
        print("Cloud queue is empty.")
        return 0
    for row in rows:
        line = f"{row['queue_id']} | draft #{row['draft_id']} | {row['status']} | {row['publish_at']} | attempts={row['attempts']}"
        if row.get("permalink"):
            line += f" | {row['permalink']}"
        if row.get("last_error"):
            line += f" | error: {row['last_error'][:120]}"
        print(line)
    return 0


def cmd_reel(args: argparse.Namespace) -> int:
    from .render_reel import render_reel

    try:
        manifest = render_reel(args.draft_id, theme=args.theme)
    except Exception as exc:  # noqa: BLE001
        print("REEL ERROR:", f"{type(exc).__name__}: {exc}")
        return 1
    print(f"Rendered Reel in {manifest['seconds']}s: {manifest['video']} ({manifest['video_bytes']} bytes, {manifest['duration_seconds']}s)")
    print(f"Voice: {manifest['voice']['kind']} ({manifest['voice']['voice_id']}) | Images: {len(manifest['images'])} | Scenes: {manifest['scene_count']}")
    print("Preview:", manifest["preview"])
    return 0


def cmd_schedule_reel(args: argparse.Namespace) -> int:
    from .cloud_queue import next_slot, schedule_reel_to_cloud

    try:
        when = args.at or next_slot()
        result = schedule_reel_to_cloud(args.draft_id, when)
    except Exception as exc:  # noqa: BLE001
        print("SCHEDULE REEL ERROR:", f"{type(exc).__name__}: {exc}")
        return 1
    print(f"Scheduled Reel for draft #{args.draft_id} to cloud: {result['publish_at']} (UTC {result['publish_at_utc']})")
    print(f"Queue: {result['queue_key']} | {result['bytes']} bytes | bucket {result['bucket']}")
    return 0


def cmd_voice_create(args: argparse.Namespace) -> int:
    from .voice import create_custom_voice

    result = create_custom_voice()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


def cmd_voice_status(args: argparse.Namespace) -> int:
    from .voice import load_config, voice_status

    print(json.dumps({"config": load_config(), "status": voice_status()}, ensure_ascii=False, indent=2))
    return 0


def cmd_sync_cloud(args: argparse.Namespace) -> int:
    from .cloud_queue import sync_cloud_queue

    try:
        result = sync_cloud_queue()
    except Exception as exc:  # noqa: BLE001
        print("SYNC CLOUD ERROR:", f"{type(exc).__name__}: {exc}")
        return 1
    print(f"Cloud sync complete: {result['new_publications']} new publication(s) recorded.")
    return 0


def cmd_produce(args: argparse.Namespace) -> int:
    from .producer import produce_once

    try:
        result = produce_once(force=args.force)
    except Exception as exc:  # noqa: BLE001
        print("PRODUCE ERROR:", f"{type(exc).__name__}: {exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m pipeline.cli", description="AI News Studio collector")
    parser.add_argument("--config", default=None, help="Path to sources config JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="Fetch sources, cluster items and write a digest")
    p_collect.add_argument("--no-digest", action="store_true", help="Do not write a markdown digest after collecting")
    p_collect.set_defaults(func=cmd_collect)

    p_digest = sub.add_parser("digest", help="Print or write a digest from the database")
    p_digest.add_argument("--limit", type=int, default=15)
    p_digest.add_argument("--hours", type=float, default=72)
    p_digest.add_argument("--out", default=None)
    p_digest.set_defaults(func=cmd_digest)

    p_sources = sub.add_parser("sources", help="List or test configured sources")
    p_sources.add_argument("--test", action="store_true", help="Fetch every enabled source once and report counts")
    p_sources.set_defaults(func=cmd_sources)

    p_stats = sub.add_parser("stats", help="Show database and last-run statistics")
    p_stats.set_defaults(func=cmd_stats)

    p_draft = sub.add_parser("draft", help="Draft a story from the DB and send it to Telegram for approval")
    p_draft.add_argument("--story-id", type=int, default=None)
    p_draft.add_argument("--limit", type=int, default=1, help="Draft up to N top un-drafted stories")
    p_draft.add_argument("--no-send", action="store_true", help="Create the draft without sending it to Telegram")
    p_draft.add_argument("--force", action="store_true", help="Create a new draft even if one already exists")
    p_draft.set_defaults(func=cmd_draft)

    p_approval = sub.add_parser("approval", help="Poll Telegram for approvals or show draft status")
    p_approval.add_argument("action", choices=["status", "poll", "listen"])
    p_approval.add_argument("--limit", type=int, default=15)
    p_approval.add_argument("--timeout", type=int, default=0)
    p_approval.add_argument("--seconds", type=int, default=0)
    p_approval.add_argument("--once", action="store_true")
    p_approval.set_defaults(func=cmd_approval)

    p_publish = sub.add_parser("publish", help="Publish an approved draft carousel to Instagram")
    p_publish.add_argument("--draft-id", type=int, required=True)
    p_publish.add_argument("--dry-run", action="store_true", help="Create containers and stage media, but do not publish")
    p_publish.set_defaults(func=cmd_publish)

    p_auto = sub.add_parser("auto_publish", help="Publish the oldest approved draft if a schedule slot is active")
    p_auto.add_argument("--force", action="store_true", help="Ignore the slot window (still requires an approved draft)")
    p_auto.set_defaults(func=cmd_auto_publish)

    p_cloud = sub.add_parser("schedule-cloud", help="Upload an approved draft to the AWS cloud publisher queue")
    p_cloud.add_argument("--draft-id", type=int, required=True)
    p_cloud.add_argument("--at", default=None, help="ISO time with offset, e.g. 2026-12-28T20:30:00+05:30")
    p_cloud.add_argument("--next-slot", action="store_true", help="Use the next routine slot from config/schedule.json")
    p_cloud.set_defaults(func=cmd_schedule_cloud)

    p_cloud_status = sub.add_parser("cloud-status", help="Show the AWS cloud publisher queue")
    p_cloud_status.add_argument("--limit", type=int, default=30)
    p_cloud_status.set_defaults(func=cmd_cloud_status)

    p_reel = sub.add_parser("reel", help="Render a 1080x1920 Reel from a draft's reel_script")
    p_reel.add_argument("--draft-id", type=int, required=True)
    p_reel.add_argument("--theme", default=None)
    p_reel.set_defaults(func=cmd_reel)

    p_sched_reel = sub.add_parser("schedule-reel", help="Upload a rendered Reel to the AWS publish queue")
    p_sched_reel.add_argument("--draft-id", type=int, required=True)
    p_sched_reel.add_argument("--at", default=None)
    p_sched_reel.set_defaults(func=cmd_schedule_reel)

    p_vc = sub.add_parser("voice-create", help="Create the Polly custom voice from channel recordings")
    p_vc.set_defaults(func=cmd_voice_create)

    p_vs = sub.add_parser("voice-status", help="Show voice clone config and status")
    p_vs.set_defaults(func=cmd_voice_status)

    p_sync = sub.add_parser("sync-cloud", help="Record cloud-published posts in the local database")
    p_sync.set_defaults(func=cmd_sync_cloud)

    p_produce = sub.add_parser("produce", help="Collect news, draft the top new story, render and send to Telegram")
    p_produce.add_argument("--force", action="store_true", help="Produce even if another draft is pending")
    p_produce.set_defaults(func=cmd_produce)
    return parser


def main(argv: list[str] | None = None) -> int:
    _safe_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
