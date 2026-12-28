"""AWS Lambda: publish due Instagram queue items stored in S3.

Environment variables:
  BUCKET_NAME, IG_USER_ID, IG_ACCESS_TOKEN, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, DRY_RUN

Reads queue/*.json, publishes items whose publish_at <= now, updates the queue JSON,
and sends a Telegram confirmation. Media stays private in S3 and is exposed to Meta
through short-lived presigned URLs generated at publish time.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import boto3
from botocore.config import Config

GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v27.0")
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_VERSION}"
BUCKET = os.environ["BUCKET_NAME"]
IG_USER_ID = os.environ["IG_USER_ID"]
IG_TOKEN = os.environ["IG_ACCESS_TOKEN"]
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
DRY_RUN = os.environ.get("DRY_RUN", "0") == "1"

s3 = boto3.client("s3", config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))


def _http(method: str, url: str, data: dict | None = None, timeout: int = 90) -> dict:
    encoded = urllib.parse.urlencode(data or {}).encode("utf-8") if data is not None else None
    request = urllib.request.Request(url, data=encoded, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:800].replace(IG_TOKEN, "[token]")
        raise RuntimeError(f"HTTP {exc.code}: {body}") from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"{type(exc).__name__}: {str(exc)[:300]}") from exc


def graph(method: str, path: str, data: dict | None = None) -> dict:
    payload = dict(data or {})
    payload["access_token"] = IG_TOKEN
    if method == "GET":
        sep = "&" if "?" in path else "?"
        return _http("GET", GRAPH_BASE + path + sep + urllib.parse.urlencode(payload), None)
    return _http(method, GRAPH_BASE + path, payload)


def send_telegram(text: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        return
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        _http("POST", url, {"chat_id": TELEGRAM_CHAT_ID, "text": text[:4000], "disable_web_page_preview": "true"}, timeout=25)
    except Exception as exc:  # noqa: BLE001
        print("Telegram error:", type(exc).__name__, str(exc)[:120])


def presign(key: str) -> str:
    return s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=3600)


def parse_time(value: str) -> datetime:
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def wait_container(container_id: str, timeout: int = 240) -> str:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        last = graph("GET", f"/{container_id}?fields=status_code,status")
        code = str(last.get("status_code") or "").upper()
        if code in {"FINISHED", "PUBLISHED"}:
            return code
        if code in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Container {container_id} failed: {last}")
        time.sleep(4)
    raise RuntimeError(f"Container {container_id} timed out: {last}")


def publish_carousel(item: dict) -> dict:
    keys = item.get("media_keys") or []
    if len(keys) < 2 or len(keys) > 20:
        raise RuntimeError(f"carousel needs 2-20 images, got {len(keys)}")
    child_ids = []
    for idx, key in enumerate(keys, 1):
        resp = graph("POST", f"/{IG_USER_ID}/media", {"image_url": presign(key), "is_carousel_item": "true"})
        child_ids.append(resp["id"])
        print(f"child {idx}/{len(keys)}: {resp['id']}", flush=True)
        time.sleep(1.0)
    parent = graph(
        "POST",
        f"/{IG_USER_ID}/media",
        {"media_type": "CAROUSEL", "children": ",".join(child_ids), "caption": item.get("caption", "")[:2200]},
    )
    container_id = parent["id"]
    print("carousel container:", container_id, flush=True)
    wait_container(container_id)
    if DRY_RUN:
        return {"dry_run": True, "container_id": container_id, "children": child_ids}
    published = graph("POST", f"/{IG_USER_ID}/media_publish", {"creation_id": container_id})
    media_id = published["id"]
    info = graph("GET", f"/{media_id}?fields=id,permalink,media_type,timestamp")
    return {"dry_run": False, "container_id": container_id, "children": child_ids, "media_id": media_id, "permalink": info.get("permalink", ""), "timestamp": info.get("timestamp", "")}


def publish_reel(item: dict) -> dict:
    key = item.get("media_key") or ""
    if not key:
        raise RuntimeError("reel is missing media_key")
    parent = graph(
        "POST",
        f"/{IG_USER_ID}/media",
        {"media_type": "REELS", "video_url": presign(key), "caption": item.get("caption", "")[:2200]},
    )
    container_id = parent["id"]
    print("reel container:", container_id, flush=True)
    wait_container(container_id, timeout=300)
    if DRY_RUN:
        return {"dry_run": True, "container_id": container_id}
    published = graph("POST", f"/{IG_USER_ID}/media_publish", {"creation_id": container_id})
    media_id = published["id"]
    info = graph("GET", f"/{media_id}?fields=id,permalink,media_type,timestamp")
    return {"dry_run": False, "container_id": container_id, "media_id": media_id, "permalink": info.get("permalink", ""), "timestamp": info.get("timestamp", "")}


def handle_item(key: str, item: dict) -> None:
    now = datetime.now(timezone.utc)
    publish_at = parse_time(item["publish_at"])
    if item.get("status") != "scheduled" or publish_at > now:
        return
    draft_id = item.get("draft_id")
    print(f"Due: {key} draft={draft_id} publish_at={item['publish_at']}", flush=True)
    try:
        if item.get("media_type", "carousel") == "carousel":
            result = publish_carousel(item)
        elif item.get("media_type") == "reel":
            result = publish_reel(item)
        else:
            raise RuntimeError(f"Unsupported media_type: {item.get('media_type')}")
        item["attempts"] = int(item.get("attempts", 0)) + 1
        item["last_attempt_at"] = now.isoformat(timespec="seconds")
        if result.get("dry_run"):
            item["status"] = "dry_run"
            item["dry_run_result"] = result
            print(f"DRY RUN OK draft={draft_id} container={result.get('container_id')}", flush=True)
        else:
            item["status"] = "published"
            item["published_at"] = now.isoformat(timespec="seconds")
            item["result"] = result
            item.pop("last_error", None)
            link = result.get("permalink") or result.get("media_id")
            send_telegram(f"Scheduled post is live: {link}\n\nDraft #{draft_id} was published from AWS.")
            print(f"PUBLISHED draft={draft_id}: {link}", flush=True)
    except Exception as exc:  # noqa: BLE001
        item["attempts"] = int(item.get("attempts", 0)) + 1
        item["last_attempt_at"] = now.isoformat(timespec="seconds")
        item["last_error"] = f"{type(exc).__name__}: {str(exc)[:500]}"
        if item["attempts"] >= 6:
            item["status"] = "failed"
            send_telegram(f"Cloud publish failed for draft #{draft_id} after {item['attempts']} attempts. It needs attention.")
        print(f"ERROR draft={draft_id}: {item['last_error']}", flush=True)
    s3.put_object(Bucket=BUCKET, Key=key, Body=json.dumps(item, indent=2, ensure_ascii=False).encode("utf-8"), ContentType="application/json")


def handler(event, context):
    now = datetime.now(timezone.utc)
    print(f"Run at {now.isoformat(timespec='seconds')} dry_run={DRY_RUN}", flush=True)
    due = []
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix="queue/"):
        for obj in page.get("Contents", []):
            key = obj["Key"]
            if not key.endswith(".json"):
                continue
            try:
                body = s3.get_object(Bucket=BUCKET, Key=key)["Body"].read()
                item = json.loads(body.decode("utf-8"))
                if item.get("status") == "scheduled" and parse_time(item["publish_at"]) <= now:
                    due.append((parse_time(item["publish_at"]), key, item))
            except Exception as exc:  # noqa: BLE001
                print(f"Skipping {key}: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
    due.sort(key=lambda row: row[0])
    processed = 0
    for _publish_at, key, item in due[:3]:
        handle_item(key, item)
        processed += 1
    return {"processed": processed, "due": len(due)}
