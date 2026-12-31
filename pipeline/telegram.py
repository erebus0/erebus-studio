from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import requests

from .config import ROOT, load_env
from .db import iso, utc_now
from .drafting import create_draft, get_draft
from .llm import LLMError

OFFSET_FILE = ROOT / "data" / "telegram_offset.txt"


class TelegramError(RuntimeError):
    pass


def _config() -> tuple[str, str, str]:
    load_env(override=True)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip()
    user_id = os.environ.get("TELEGRAM_ALLOWED_USER_ID", "").strip()
    if not token or not chat_id or not user_id:
        raise TelegramError("Telegram token/chat/user id missing in .env")
    return token, chat_id, user_id


def tg_api(method: str, payload: dict | None = None, *, timeout: int = 30) -> dict:
    token, _, _ = _config()
    try:
        if payload is None:
            response = requests.get(f"https://api.telegram.org/bot{token}/{method}", timeout=timeout)
        else:
            response = requests.post(f"https://api.telegram.org/bot{token}/{method}", json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise TelegramError(f"Telegram request failed: {type(exc).__name__}: {str(exc)[:160]}") from exc
    try:
        data = response.json()
    except ValueError as exc:
        raise TelegramError(f"Telegram returned non-JSON (HTTP {response.status_code})") from exc
    if not data.get("ok"):
        raise TelegramError(f"Telegram {method} failed: {data.get('description') or data}")
    return data


def send_text(text: str, *, reply_markup: dict | None = None) -> int:
    _, chat_id, _ = _config()
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "text": text[:4096],
        "disable_web_page_preview": True,
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    data = tg_api("sendMessage", payload)
    return int(data["result"]["message_id"])


def _split_long(text: str, limit: int) -> list[str]:
    if len(text) <= limit:
        return [text]
    pieces: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(line) > limit:
            if current:
                pieces.append(current)
                current = ""
            for i in range(0, len(line), limit):
                pieces.append(line[i : i + limit])
            continue
        if len(current) + len(line) > limit:
            pieces.append(current)
            current = line
        else:
            current += line
    if current:
        pieces.append(current)
    return pieces


def build_draft_parts(draft_id: int, pack: dict) -> list[str]:
    parts: list[str] = []
    header_lines = [
        f"DRAFT #{draft_id} | @theerebusofficial",
        f"Format: {pack.get('format_recommendation', 'both').upper()} | Needs more info: {'YES' if pack.get('needs_more_info') else 'NO'}",
        "",
        f"HEADLINE\n{pack.get('headline', '')}",
        "",
        f"SUMMARY\n{pack.get('summary', '')}",
    ]
    if pack.get("why_it_matters"):
        header_lines += ["", "WHY IT MATTERS"] + [f"- {x}" for x in pack["why_it_matters"]]
    parts.append("\n".join(header_lines))

    parts.append("CAPTION\n" + (pack.get("caption") or ""))

    reel = pack.get("reel_script") or {}
    if reel.get("voiceover_full") or reel.get("frames"):
        rlines = [f"REEL SCRIPT ({reel.get('duration_seconds', 30)}s)"]
        if reel.get("title"):
            rlines.append(f"Title: {reel['title']}")
        if reel.get("voiceover_full"):
            rlines += ["", "Voiceover:", reel["voiceover_full"]]
        if reel.get("frames"):
            rlines += ["", "Frames:"]
            for frame in reel["frames"]:
                bits = []
                if frame.get("on_screen"):
                    bits.append(f"ON SCREEN: {frame['on_screen']}")
                if frame.get("visual"):
                    bits.append(f"VISUAL: {frame['visual']}")
                rlines.append(f"- {frame.get('time', '')}: " + " | ".join(bits))
        parts.append("\n".join(rlines))

    slides = pack.get("carousel_slides") or []
    if slides:
        slines = [f"CAROUSEL ({len(slides)} slides)"]
        for idx, slide in enumerate(slides, 1):
            slines.append(f"{idx}. {slide.get('title', '')} - {slide.get('body', '')}")
        parts.append("\n".join(slines))

    notes = pack.get("fact_check_notes") or []
    sources = pack.get("sources") or []
    if notes or sources:
        tail = []
        if notes:
            tail += ["FACT-CHECK BEFORE POSTING"] + [f"- {x}" for x in notes]
        if sources:
            if tail:
                tail.append("")
            tail.append("SOURCES")
            for source in sources[:6]:
                tail.append(f"- {source.get('publisher') or source.get('source_name')}: {source.get('url')}")
        parts.append("\n".join(tail))

    chunks: list[str] = []
    current = ""
    limit = 3600
    for part in parts:
        for piece in _split_long(part.strip(), limit):
            if not current:
                current = piece
            elif len(current) + 2 + len(piece) <= limit:
                current += "\n\n" + piece
            else:
                chunks.append(current)
                current = piece
    if current:
        chunks.append(current)
    return chunks


def send_draft_message(conn, draft_id: int) -> int:
    draft = get_draft(conn, draft_id)
    pack = draft["pack"]
    chunks = build_draft_parts(draft_id, pack)
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "Approve as Reel", "callback_data": f"approve_reel:{draft_id}"},
                {"text": "Approve carousel", "callback_data": f"approve:{draft_id}"},
            ],
            [
                {"text": "Regenerate", "callback_data": f"regen:{draft_id}"},
                {"text": "Reject", "callback_data": f"reject:{draft_id}"},
            ],
        ]
    }
    last_message_id = 0
    total_parts = len(chunks)
    for idx, chunk in enumerate(chunks):
        is_last = idx == total_parts - 1
        if total_parts > 1:
            if is_last:
                prefix = (
                    f"DRAFT #{draft_id} - PART {idx + 1} OF {total_parts}\n"
                    "Approve / Regenerate / Reject below applies to the WHOLE draft.\n\n"
                )
            else:
                prefix = (
                    f"DRAFT #{draft_id} - PART {idx + 1} OF {total_parts}\n"
                    "Full draft follows; approval buttons are on the last part.\n\n"
                )
            chunk = prefix + chunk
        last_message_id = send_text(chunk, reply_markup=keyboard if is_last else None)
        if not is_last:
            time.sleep(0.3)
    now = iso(utc_now())
    conn.execute("UPDATE drafts SET telegram_message_id = ?, updated_at = ? WHERE id = ?", (last_message_id, now, draft_id))
    conn.execute("UPDATE drafts SET status = 'sent' WHERE id = ? AND status = 'draft'", (draft_id,))
    conn.commit()
    return last_message_id


def _remove_keyboard(chat_id: str, message_id: int | None) -> None:
    if not message_id:
        return
    try:
        tg_api("editMessageReplyMarkup", {"chat_id": chat_id, "message_id": int(message_id), "reply_markup": {"inline_keyboard": []}})
    except TelegramError:
        pass


def _answer_callback(callback_id: str, text: str, alert: bool = False) -> None:
    try:
        tg_api("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200], "show_alert": alert})
    except TelegramError:
        pass


def handle_update(conn, update: dict) -> bool:
    callback = update.get("callback_query")
    if not callback:
        return False
    _, chat_id, user_id = _config()
    callback_id = str(callback.get("id") or "")
    from_id = str((callback.get("from") or {}).get("id") or "")
    message = callback.get("message") or {}
    msg_chat_id = str((message.get("chat") or {}).get("id") or "")
    message_id = message.get("message_id")

    if from_id != user_id or msg_chat_id != chat_id:
        _answer_callback(callback_id, "Not authorized for this bot.", alert=True)
        return True

    data = str(callback.get("data") or "")
    if ":" not in data:
        _answer_callback(callback_id, "Unknown action.")
        return True
    action, raw_id = data.split(":", 1)
    if action == "cancelq":
        queue_id = raw_id.strip()
        _answer_callback(callback_id, "Cancelling...")
        try:
            from .cloud_queue import cancel_cloud_item

            res = cancel_cloud_item(queue_id)
            _remove_keyboard(chat_id, message_id)
            send_text(f"Cancelled scheduled post {queue_id} (draft #{res.get('draft_id')}). Nothing will publish.")
        except Exception as exc:  # noqa: BLE001
            send_text(f"Could not cancel {queue_id}: {type(exc).__name__}: {str(exc)[:180]}")
        return True
    try:
        draft_id = int(raw_id)
    except ValueError:
        _answer_callback(callback_id, "Bad draft id.")
        return True

    try:
        draft = get_draft(conn, draft_id)
    except ValueError:
        _answer_callback(callback_id, "Draft not found.", alert=True)
        return True

    story_id = int(draft["story_id"])
    now = iso(utc_now())

    if action == "approve_reel":
        if draft["status"] in ("scheduled", "published", "rejected", "superseded"):
            _answer_callback(callback_id, f"Already {draft['status']}.")
            return True
        if draft["status"] != "approved":
            conn.execute(
                "UPDATE drafts SET status = 'approved', approved_at = ?, updated_at = ? WHERE id = ?",
                (now, now, draft_id),
            )
            conn.execute("UPDATE stories SET status = 'approved', updated_at = ? WHERE id = ?", (now, story_id))
            conn.commit()
        _remove_keyboard(chat_id, message_id)
        _answer_callback(callback_id, "Approved - rendering Reel")
        send_text(f"Draft #{draft_id} approved as a Reel. Rendering now (about a minute)...",)
        try:
            from .cloud_queue import next_slot, schedule_reel_to_cloud
            from .render_reel import render_reel

            manifest = render_reel(draft_id)
            when = next_slot()
            result = schedule_reel_to_cloud(draft_id, when)
            conn.execute(
                "UPDATE drafts SET status = 'scheduled', updated_at = ? WHERE id = ? AND status NOT IN ('published')",
                (iso(utc_now()), draft_id),
            )
            conn.commit()
            voice_kind = manifest.get("voice", {}).get("kind", "fallback")
            if voice_kind == "custom":
                voice_label = "your cloned voice"
            else:
                voice_label = f"FALLBACK voice ({manifest.get('voice', {}).get('voice_id', 'Matthew')}) ? cloned voice is not active yet"
            send_text(
                f"Reel for Draft #{draft_id} is rendered ({manifest.get('duration_seconds')}s, {manifest.get('scene_count')} scenes, "
                f"{len(manifest.get('images', []))} photo(s)) and scheduled in AWS for {when.strftime('%Y-%m-%d %I:%M %p %Z')}. "
                f"Voice: {voice_label}. You can close the laptop."
            )
        except Exception as exc:  # noqa: BLE001
            send_text(f"Could not render/schedule Reel for Draft #{draft_id}: {type(exc).__name__}: {str(exc)[:220]}")
        return True

    if action == "approve":
        if draft["status"] == "approved":
            _answer_callback(callback_id, "Already approved.")
            return True
        conn.execute(
            "UPDATE drafts SET status = 'approved', approved_at = ?, updated_at = ? WHERE id = ?",
            (now, now, draft_id),
        )
        conn.execute("UPDATE stories SET status = 'approved', updated_at = ? WHERE id = ?", (now, story_id))
        conn.commit()
        _remove_keyboard(chat_id, message_id)
        _answer_callback(callback_id, "Approved - rendering carousel")
        send_text(f"Draft #{draft_id} approved. Rendering the carousel now...")
        try:
            from .render_carousel import render_carousel

            manifest = render_carousel(draft_id)
            try:
                from .cloud_queue import next_slot, schedule_draft_to_cloud

                when = next_slot()
                result = schedule_draft_to_cloud(draft_id, when)
                send_text(
                    f"Draft #{draft_id} approved, rendered ({manifest['slide_count']} slides, {manifest.get('theme')} theme) "
                    f"and scheduled in AWS for {when.strftime('%Y-%m-%d %I:%M %p %Z')}. You can close the laptop.",
                    reply_markup={
                        "inline_keyboard": [
                            [{"text": "Render & schedule Reel", "callback_data": f"reel:{draft_id}"}]
                        ]
                    },
                )
            except Exception as cloud_exc:  # noqa: BLE001
                send_text(
                    f"Draft #{draft_id} is approved and rendered ({manifest['slide_count']} slides), but cloud scheduling failed: "
                    f"{type(cloud_exc).__name__}: {str(cloud_exc)[:160]}"
                )
        except Exception as exc:  # noqa: BLE001
            send_text(f"Draft #{draft_id} is approved, but carousel rendering failed: {type(exc).__name__}: {str(exc)[:180]}")
        return True

    if action == "reject":
        conn.execute(
            "UPDATE drafts SET status = 'rejected', rejected_at = ?, updated_at = ? WHERE id = ?",
            (now, now, draft_id),
        )
        conn.execute("UPDATE stories SET status = 'rejected', updated_at = ? WHERE id = ?", (now, story_id))
        conn.commit()
        _remove_keyboard(chat_id, message_id)
        _answer_callback(callback_id, "Rejected")
        send_text(f"Draft #{draft_id} rejected. Nothing will be posted for this story.")
        return True

    if action == "regen":
        _answer_callback(callback_id, "Regenerating draft...")
        conn.execute(
            "UPDATE drafts SET status = 'superseded', updated_at = ? WHERE id = ? AND status != 'approved'",
            (now, draft_id),
        )
        conn.commit()
        _remove_keyboard(chat_id, message_id)
        try:
            new_id, _pack = create_draft(conn, story_id, force=True)
            send_draft_message(conn, new_id)
        except (LLMError, Exception) as exc:  # noqa: BLE001
            send_text(f"Could not regenerate draft #{draft_id}: {str(exc)[:300]}")
        return True

    if action == "reel":
        _answer_callback(callback_id, "Rendering Reel...")
        _remove_keyboard(chat_id, message_id)
        send_text(f"Rendering the Reel for Draft #{draft_id}. This takes about a minute...")
        try:
            from .cloud_queue import next_slot, schedule_reel_to_cloud
            from .render_reel import render_reel

            manifest = render_reel(draft_id)
            when = next_slot()
            result = schedule_reel_to_cloud(draft_id, when)
            voice_kind = manifest.get("voice", {}).get("kind", "fallback")
            voice_label = "cloned voice" if voice_kind == "custom" else f"fallback voice ({manifest.get('voice', {}).get('voice_id', 'Matthew')})"
            send_text(
                f"Reel for Draft #{draft_id} is rendered ({manifest.get('duration_seconds')}s, {manifest.get('scene_count')} scenes, {voice_label}, {len(manifest.get('images', []))} photo(s)) "
                f"and scheduled in AWS for {when.strftime('%Y-%m-%d %I:%M %p %Z')}. You can close the laptop."
            )
        except Exception as exc:  # noqa: BLE001
            send_text(f"Could not render/schedule Reel for Draft #{draft_id}: {type(exc).__name__}: {str(exc)[:220]}")
        return True

    _answer_callback(callback_id, "Unknown action.")
    return True


def _read_offset() -> int:
    try:
        return int(OFFSET_FILE.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def _write_offset(value: int) -> None:
    OFFSET_FILE.parent.mkdir(parents=True, exist_ok=True)
    OFFSET_FILE.write_text(str(value), encoding="utf-8")


def _get_updates(offset: int, timeout: int) -> list[dict]:
    token, _, _ = _config()
    params = {"timeout": timeout, "allowed_updates": json.dumps(["callback_query", "message"])}
    if offset:
        params["offset"] = offset
    response = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", params=params, timeout=timeout + 10)
    data = response.json()
    if not data.get("ok"):
        raise TelegramError(f"getUpdates failed: {data.get('description') or data}")
    return data.get("result", [])


def poll_once(conn, *, timeout: int = 0) -> dict:
    offset = _read_offset()
    updates = _get_updates(offset, timeout)
    handled = 0
    next_offset = offset
    for update in updates:
        update_id = int(update.get("update_id") or 0)
        next_offset = max(next_offset, update_id + 1)
        if handle_update(conn, update):
            handled += 1
        _write_offset(next_offset)
        offset = next_offset
    if updates:
        _write_offset(next_offset)
    return {"updates": len(updates), "handled": handled, "next_offset": next_offset}


def listen(conn, *, seconds: int = 0, once: bool = False) -> None:
    started = time.time()
    offset = _read_offset()
    failures = 0
    while True:
        if seconds and time.time() - started >= seconds:
            break
        try:
            updates = _get_updates(offset, 25)
            failures = 0
        except (requests.RequestException, TelegramError, ValueError) as exc:
            failures += 1
            wait = min(30, 2 + failures * 2)
            print(f"Telegram poll error ({type(exc).__name__}); retrying in {wait}s", flush=True)
            if once:
                raise
            time.sleep(wait)
            continue

        for update in updates:
            update_id = int(update.get("update_id") or 0)
            offset = max(offset, update_id + 1)
            try:
                if handle_update(conn, update):
                    print(f"Handled update {update_id}", flush=True)
            except Exception as exc:  # noqa: BLE001 - keep the approval listener alive
                print(f"Handler error on update {update_id}: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
            _write_offset(offset)
        if once:
            break
        if not updates:
            time.sleep(0.5)


def draft_status(conn, limit: int = 15) -> list[dict]:
    rows = conn.execute(
        """
        SELECT d.id, d.story_id, d.status, d.model, d.prompt_tokens, d.completion_tokens,
               d.created_at, d.approved_at, d.rejected_at, s.title
        FROM drafts d JOIN stories s ON s.id = d.story_id
        ORDER BY d.id DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]
