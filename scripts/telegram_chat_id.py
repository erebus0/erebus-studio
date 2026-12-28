r"""Find the chat id for the private approval chat and save it to .env.

Usage:
  1. Put TELEGRAM_BOT_TOKEN in .env.
  2. Open the bot in Telegram and send /start (or any message).
  3. Run: .\.venv\Scripts\python scripts\telegram_chat_id.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.config import load_env  # noqa: E402


def set_env_value(path: Path, key: str, value: str) -> None:
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    replaced = False
    for idx, line in enumerate(lines):
        if line.strip().startswith(key + "="):
            lines[idx] = f"{key}={value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{key}={value}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    load_env(override=True)
    token = __import__("os").environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print("TELEGRAM_BOT_TOKEN is empty in .env. Create the bot with @BotFather first.")
        return 1

    api = f"https://api.telegram.org/bot{token}"
    me = requests.get(api + "/getMe", timeout=20)
    if me.status_code != 200 or not me.json().get("ok"):
        print("Telegram rejected the bot token. Check TELEGRAM_BOT_TOKEN in .env.")
        print("Status:", me.status_code, me.text[:200])
        return 1
    bot = me.json()["result"]
    print(f"Bot: @{bot.get('username')} ({bot.get('first_name')})")

    updates = requests.get(api + "/getUpdates", params={"timeout": 0, "allowed_updates": json.dumps(["message"])}, timeout=20)
    data = updates.json()
    if not data.get("ok"):
        print("getUpdates failed:", data)
        return 1

    chats: dict[int, dict] = {}
    for update in data.get("result", []):
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        if chat.get("id") is not None:
            chats[int(chat["id"])] = {
                "chat_id": int(chat["id"]),
                "type": chat.get("type"),
                "title": chat.get("title") or chat.get("username") or chat.get("first_name") or "",
                "user_id": sender.get("id"),
                "username": sender.get("username") or "",
                "text": message.get("text") or "",
            }

    if not chats:
        print("No messages found. Open your bot in Telegram, send /start, then run this script again.")
        print("If you already sent a message, send /start once more and rerun.")
        return 2

    for chat in chats.values():
        print(f"chat_id={chat['chat_id']} type={chat['type']} title={chat['title']!r} user_id={chat['user_id']} text={chat['text'][:40]!r}")

    if len(chats) != 1:
        print("More than one chat found. Send /start from the private chat you want to use, or edit .env manually.")
        return 3

    chat = next(iter(chats.values()))
    env_path = ROOT / ".env"
    set_env_value(env_path, "TELEGRAM_ALLOWED_CHAT_ID", str(chat["chat_id"]))
    if chat.get("user_id"):
        set_env_value(env_path, "TELEGRAM_ALLOWED_USER_ID", str(chat["user_id"]))
    print("Saved TELEGRAM_ALLOWED_CHAT_ID and TELEGRAM_ALLOWED_USER_ID to .env")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
