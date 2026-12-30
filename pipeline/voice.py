"""Polly voice synthesis with the channel's cloned voice when available.

Falls back to the generative Matthew voice if the custom voice is not yet
created/active, so Reel production is never blocked.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

from .config import ROOT

VOICE_CONFIG = ROOT / "config" / "voice.json"
DEFAULT_CONFIG = {
    "provider": "polly",
    "region": "us-east-1",
    "engine": "generative",
    "custom_voice_name": "ErebusChandra",
    "custom_voice_id": "",
    "custom_voice_status": "",
    "fallback_voice_id": "Matthew",
    "language_code": "en-US",
    "source_files": [
        "data/voice/from_channel/voice_intro.mp3",
        "data/voice/from_channel/voice_built.mp3",
        "data/voice/from_channel/voice_paradox.mp3",
    ],
}


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if VOICE_CONFIG.exists():
        try:
            cfg.update(json.loads(VOICE_CONFIG.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    VOICE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    VOICE_CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _client(cfg: dict | None = None, region: str | None = None):
    cfg = cfg or load_config()
    creds = ROOT / ".secrets" / "aws_credentials"
    if creds.exists() and "AWS_SHARED_CREDENTIALS_FILE" not in os.environ:
        os.environ["AWS_SHARED_CREDENTIALS_FILE"] = str(creds)
    return boto3.client("polly", region_name=region or cfg.get("region", "us-east-1"))


def create_custom_voice() -> dict:
    """Try once to create the Polly custom voice from the channel recordings."""
    cfg = load_config()
    client = _client(cfg)
    recordings = []
    for item in cfg.get("source_files", []):
        path = ROOT / item
        suffix = path.suffix.lower().lstrip(".")
        fmt = "ogg_vorbis" if suffix in ("ogg", "oga") else suffix
        recordings.append({"Format": fmt, "Data": {"Bytes": path.read_bytes()}})
    if not recordings:
        return {"ok": False, "error": "No source recordings configured"}
    try:
        resp = client.create_voice(
            Name=cfg.get("custom_voice_name", "ErebusChandra"),
            LanguageCode=cfg.get("language_code", "en-US"),
            TermsAccepted=True,
            VoiceCreationData={"Recordings": recordings},
        )
        voice = resp.get("Voice") or {}
        cfg["custom_voice_id"] = voice.get("Id") or cfg.get("custom_voice_id") or ""
        cfg["custom_voice_status"] = voice.get("Status") or ""
        cfg["custom_voice_arn"] = voice.get("Arn") or ""
        save_config(cfg)
        return {"ok": True, "voice_id": voice.get("Id"), "status": voice.get("Status"), "name": voice.get("Name")}
    except ClientError as exc:
        err = exc.response.get("Error") or {}
        return {"ok": False, "error_code": err.get("Code"), "error": err.get("Message") or str(exc)[:300]}


def voice_status() -> dict:
    cfg = load_config()
    voice_id = cfg.get("custom_voice_id") or ""
    if not voice_id:
        return {"ok": False, "configured": False, "custom_voice_id": "", "fallback_voice_id": cfg.get("fallback_voice_id")}
    try:
        client = _client(cfg)
        resp = client.get_voice(VoiceId=voice_id)
        voice = resp.get("Voice") or {}
        cfg["custom_voice_status"] = voice.get("Status") or cfg.get("custom_voice_status") or ""
        save_config(cfg)
        return {
            "ok": True,
            "configured": True,
            "custom_voice_id": voice_id,
            "status": voice.get("Status"),
            "status_reason": voice.get("StatusReason"),
            "supported_engines": voice.get("SupportedEngines"),
            "fallback_voice_id": cfg.get("fallback_voice_id"),
        }
    except ClientError as exc:
        err = exc.response.get("Error") or {}
        return {"ok": False, "configured": True, "custom_voice_id": voice_id, "error_code": err.get("Code"), "error": err.get("Message")}


def active_custom_voice_id() -> str:
    cfg = load_config()
    voice_id = (cfg.get("custom_voice_id") or "").strip()
    status = (cfg.get("custom_voice_status") or "").lower()
    if voice_id and status in ("active", ""):
        return voice_id
    return ""


def synthesize_mp3(text: str, out_path: str | Path, *, prefer_custom: bool = True) -> dict:
    """Synthesize text to MP3; use cloned voice if active, otherwise fallback."""
    cfg = load_config()
    client = _client(cfg)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    engine = cfg.get("engine", "generative")
    custom_id = active_custom_voice_id() if prefer_custom else ""
    attempts = []
    if custom_id:
        attempts.append(("custom", custom_id, engine))
    attempts.append(("fallback", cfg.get("fallback_voice_id", "Matthew"), engine))
    last_error = None
    for kind, voice_id, used_engine in attempts:
        try:
            resp = client.synthesize_speech(
                Text=text[:3000],
                OutputFormat="mp3",
                VoiceId=voice_id,
                Engine=used_engine,
            )
            out.write_bytes(resp["AudioStream"].read())
            return {
                "kind": kind,
                "voice_id": voice_id,
                "engine": used_engine,
                "fallback": kind != "custom",
                "file": str(out),
                "bytes": out.stat().st_size,
            }
        except ClientError as exc:
            err = exc.response.get("Error") or {}
            last_error = f"{err.get('Code')}: {err.get('Message')}"
            continue
    raise RuntimeError(f"Polly synthesis failed: {last_error}")


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "create":
        print(json.dumps(create_custom_voice(), indent=2, ensure_ascii=False))
    elif cmd == "status":
        print(json.dumps(voice_status(), indent=2, ensure_ascii=False))
    else:
        print(json.dumps(load_config(), indent=2, ensure_ascii=False))
