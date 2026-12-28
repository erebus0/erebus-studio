r"""Wait for the first message to the approval bot and save the chat id to .env.

Usage:
  .\.venv\Scripts\python scripts\telegram_watch.py 1800
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.config import load_env  # noqa: E402
from scripts.telegram_chat_id import set_env_value  # noqa: E402


def main() -> int:
    seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 1800
    load_env(override=True)
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("TELEGRAM_BOT_TOKEN is empty in .env")
        return 1
    api = f"https://api.telegram.org/bot{token}"
    deadline = time.time() + seconds
    offset = None
    while time.time() < deadline:
        params = {"timeout": 25, "allowed_updates": json.dumps(["message"])}
        if offset is not None:
            params["offset"] = offset
        try:
            response = requests.get(api + "/getUpdates", params=params, timeout=35)
            payload = response.json()
        except Exception as exc:  # noqa: BLE001
            print("poll error:", type(exc).__name__, str(exc)[:120], flush=True)
            time.sleep(3)
            continue
        for update in payload.get("result", []):
            offset = int(update.get("update_id", 0)) + 1
            message = update.get("message") or {}
            chat = message.get("chat") or {}
            sender = message.get("from") or {}
            if chat.get("id") is None:
                continue
            env_path = ROOT / ".env"
            set_env_value(env_path, "TELEGRAM_ALLOWED_CHAT_ID", str(chat["id"]))
            if sender.get("id") is not None:
                set_env_value(env_path, "TELEGRAM_ALLOWED_USER_ID", str(sender["id"]))
            ready = ROOT / "data" / "telegram_ready.txt"
            ready.parent.mkdir(parents=True, exist_ok=True)
            ready.write_text(
                f"chat_id={chat['id']}\nuser_id={sender.get('id')}\ntype={chat.get('type')}\ntitle={chat.get('title') or chat.get('first_name') or ''}\n",
                encoding="utf-8",
            )
            print(
                f"saved chat_id={chat['id']} type={chat.get('type')} user_id={sender.get('id')} "
                f"text={(message.get('text') or '')[:40]!r}",
                flush=True,
            )
            return 0
    print("timed out waiting for a Telegram message", flush=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
