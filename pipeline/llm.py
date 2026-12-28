from __future__ import annotations

import json
import os
import re
import time
from typing import Any

import requests

from .config import load_env


class LLMError(RuntimeError):
    pass


def _config() -> tuple[str, str, str]:
    load_env(override=True)
    key = os.environ.get("LLM_API_KEY", "").strip()
    base = os.environ.get("LLM_BASE_URL", "").strip().rstrip("/")
    model = os.environ.get("LLM_MODEL", "").strip()
    if not key or not base or not model:
        raise LLMError("LLM_API_KEY, LLM_BASE_URL and LLM_MODEL must be set in .env")
    return key, base, model


def _safe_error(response: requests.Response, key: str) -> str:
    text = response.text[:800].replace(key, "[redacted]")
    try:
        payload = response.json()
        message = (payload.get("error") or {}).get("message") or payload.get("message")
        if message:
            return f"HTTP {response.status_code}: {str(message)[:400]}"
    except Exception:
        pass
    return f"HTTP {response.status_code}: {text[:400]}"


def chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    max_tokens: int = 1200,
    json_mode: bool = False,
    timeout: int = 180,
    retries: int = 2,
) -> dict[str, Any]:
    key, base, model = _config()
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    last_error = ""
    for attempt in range(retries + 1):
        try:
            response = requests.post(base + "/chat/completions", headers=headers, json=body, timeout=timeout)
        except requests.RequestException as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            if attempt < retries:
                time.sleep(2 + attempt * 2)
                continue
            raise LLMError(f"LLM request failed: {last_error}") from exc

        if response.status_code in {429, 500, 502, 503, 504} and attempt < retries:
            time.sleep(3 + attempt * 3)
            continue
        if response.status_code >= 400:
            raise LLMError(_safe_error(response, key))

        payload = response.json()
        choices = payload.get("choices") or []
        if not choices:
            raise LLMError(f"LLM returned no choices: {str(payload)[:300]}")
        message = choices[0].get("message") or {}
        content = (message.get("content") or "").strip()
        if not content:
            raise LLMError("LLM returned an empty message")
        return {
            "content": content,
            "finish_reason": choices[0].get("finish_reason"),
            "model": payload.get("model") or model,
            "usage": payload.get("usage") or {},
        }
    raise LLMError(f"LLM request failed after retries: {last_error}")


def parse_json_response(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw, flags=re.I)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start == -1 or end <= start:
            raise LLMError(f"Could not parse JSON from LLM response: {raw[:200]}")
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"Could not parse JSON from LLM response: {raw[:200]}") from exc
    if not isinstance(data, dict):
        raise LLMError("LLM JSON response is not an object")
    return data


def chat_json(
    messages: list[dict[str, str]],
    **kwargs: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    result = chat(messages, json_mode=True, **kwargs)
    return parse_json_response(result["content"]), result
