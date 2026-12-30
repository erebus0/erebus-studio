r"""Always-on cloud studio worker.

At 07:30, 11:30 and 18:30 IST it runs the producer once:
  collect -> draft top new story -> render carousel -> send to Telegram.
The separate `approval listen` service handles: Approve -> render -> schedule to AWS.
"""
from __future__ import annotations

import json
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pipeline.config import ROOT
from pipeline.cloud_queue import sync_cloud_queue
from pipeline.producer import produce_once
from pipeline.telegram import send_text
from pipeline.voice import create_custom_voice, load_config as load_voice_config, voice_status

TZ = ZoneInfo("Asia/Kolkata")
SLOTS = ["07:30", "11:30", "18:30"]
STATE = ROOT / "data" / "worker_state.json"


def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def main() -> int:
    print("Studio worker started (producer slots 07:30, 11:30, 18:30 IST).", flush=True)
    last_sync = 0.0
    last_voice_check = 0.0
    while True:
        try:
            now = datetime.now(TZ)
            state = _state()
            if time.time() - last_voice_check >= 1800:
                last_voice_check = time.time()
                try:
                    vcfg = load_voice_config()
                    if not vcfg.get("custom_voice_id"):
                        vres = create_custom_voice()
                        print(f"Voice create attempt: {json.dumps(vres, ensure_ascii=False)}", flush=True)
                        if vres.get("ok"):
                            send_text(
                                f"Polly voice cloning access is live. Custom voice {vres.get('name')} is {vres.get('status')} "
                                f"({vres.get('voice_id')}). I will switch Reels to it once it becomes active."
                            )
                            state["voice_pending_notified"] = True
                            _save(state)
                    else:
                        vst = voice_status()
                        print(f"Voice status: {vst.get('status')} {vst.get('error_code') or ''}", flush=True)
                        if vst.get("status") == "active" and not state.get("voice_active_notified"):
                            send_text(
                                f"Cloned voice {vst.get('custom_voice_id')} is active. New Reels will use your cloned voice automatically."
                            )
                            state["voice_active_notified"] = True
                            _save(state)
                except Exception as vexc:  # noqa: BLE001
                    print(f"Voice check warning: {type(vexc).__name__}: {str(vexc)[:160]}", flush=True)
            if time.time() - last_sync >= 60:
                try:
                    sync_cloud_queue()
                except Exception as sync_exc:  # noqa: BLE001
                    print(f"Cloud sync warning: {type(sync_exc).__name__}: {str(sync_exc)[:160]}", flush=True)
                last_sync = time.time()
            for slot in SLOTS:
                hour, minute = (int(x) for x in slot.split(":"))
                slot_dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
                key = f"{now.date().isoformat()} {slot}"
                if slot_dt <= now < slot_dt + timedelta(minutes=20):
                    if state.get("last_slot") == key:
                        continue
                    print(f"[{now.isoformat(timespec='seconds')}] Running producer for slot {key}", flush=True)
                    out = produce_once(force=False)
                    state["last_slot"] = key
                    state["last_result"] = out
                    state["last_run_at"] = now.isoformat(timespec="seconds")
                    _save(state)
                    print(f"Producer result: {json.dumps(out, ensure_ascii=False)}", flush=True)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(20)


if __name__ == "__main__":
    raise SystemExit(main())
