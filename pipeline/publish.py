from __future__ import annotations

import functools
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import requests
from PIL import Image

from .config import ROOT, load_sources_config, resolve_path
from .db import connect, iso, utc_now
from .drafting import get_draft

GRAPH_BASE = "https://graph.facebook.com/v27.0"
CLOUDFLARED = ROOT / "tools" / "cloudflared.exe"


class PublishError(RuntimeError):
    pass


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):  # noqa: A003
        pass


class LocalMediaServer:
    def __init__(self, directory: Path):
        self.directory = directory
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = 0

    def __enter__(self):
        handler = functools.partial(_QuietHandler, directory=str(self.directory))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        return False


class CloudflareQuickTunnel:
    def __init__(self, local_url: str, log_path: Path, wait_seconds: int = 70):
        self.local_url = local_url
        self.log_path = log_path
        self.wait_seconds = wait_seconds
        self.proc: subprocess.Popen | None = None
        self.log_handle = None
        self.url = ""

    def __enter__(self):
        if not CLOUDFLARED.exists():
            raise PublishError(f"cloudflared.exe not found at {CLOUDFLARED}")
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_path.with_name(f"{self.log_path.stem}_{int(time.time())}{self.log_path.suffix}")
        self.log_handle = open(self.log_path, "w", encoding="utf-8", errors="replace")
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen(
            [str(CLOUDFLARED), "tunnel", "--url", self.local_url, "--no-autoupdate", "--protocol", "http2"],
            stdout=self.log_handle,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        deadline = time.time() + self.wait_seconds
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise PublishError(f"cloudflared exited early ({self.proc.returncode}): {self._tail()}")
            text = self.log_path.read_text(encoding="utf-8", errors="ignore") if self.log_path.exists() else ""
            match = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", text)
            if match:
                self.url = match.group(0)
                break
            time.sleep(0.5)
        if not self.url:
            self._terminate()
            raise PublishError(f"cloudflared did not provide a URL in {self.wait_seconds}s: {self._tail()}")
        # Wait until the public hostname actually reaches the local server.
        deadline = time.time() + 70
        while time.time() < deadline:
            try:
                r = requests.get(self.url, timeout=8, allow_redirects=False)
                if r.status_code in (200, 301, 302, 403, 404):
                    return self
            except requests.RequestException:
                pass
            time.sleep(1)
        self._terminate()
        raise PublishError(f"Quick tunnel URL did not become reachable: {self.url}")

    def _tail(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="ignore")[-500:]
        except OSError:
            return ""

    def _terminate(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.log_handle:
            try:
                self.log_handle.close()
            except OSError:
                pass
            self.log_handle = None

    def __exit__(self, exc_type, exc, tb):
        self._terminate()
        return False


def load_setup() -> dict:
    return json.loads((ROOT / "config" / "setup.json").read_text(encoding="utf-8"))


def load_token() -> str:
    token = (ROOT / ".secrets" / "instagram_token.txt").read_text(encoding="utf-8").strip()
    if not token:
        raise PublishError("Instagram token file is empty")
    return token


def prepare_carousel_jpegs(draft_id: int) -> tuple[dict, list[Path]]:
    from .render_carousel import render_carousel

    render_dir = ROOT / "data" / "renders" / f"draft_{draft_id}" / "carousel"
    manifest_path = render_dir / "manifest.json"
    if not manifest_path.exists():
        render_carousel(draft_id)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    slide_paths = [ROOT / p for p in manifest.get("slides", [])]
    if not slide_paths or any(not p.exists() for p in slide_paths):
        render_carousel(draft_id)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        slide_paths = [ROOT / p for p in manifest.get("slides", [])]

    out_dir = ROOT / "data" / "publish" / f"draft_{draft_id}" / "carousel"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink(missing_ok=True)
    jpegs: list[Path] = []
    for idx, png in enumerate(slide_paths, 1):
        out = out_dir / f"slide_{idx:02d}.jpg"
        img = Image.open(png).convert("RGB")
        if img.size != (1080, 1350):
            img = img.resize((1080, 1350), Image.LANCZOS)
        img.save(out, "JPEG", quality=92, subsampling=0, optimize=True, progressive=True)
        if out.stat().st_size > 8 * 1024 * 1024:
            raise PublishError(f"Slide {idx} JPEG is larger than 8 MB")
        jpegs.append(out)
    return manifest, jpegs


def _redact(text: str, token: str) -> str:
    return (text or "").replace(token, "[token]")


def graph_request(method: str, path: str, token: str, *, data: dict | None = None, params: dict | None = None) -> dict:
    url = GRAPH_BASE + path
    payload = dict(data or {})
    payload["access_token"] = token
    query = dict(params or {})
    query["access_token"] = token
    try:
        if method == "POST":
            response = requests.post(url, data=payload, timeout=90)
        else:
            response = requests.get(url, params=query, timeout=90)
    except requests.RequestException as exc:
        raise PublishError(f"Graph API request failed: {type(exc).__name__}: {_redact(str(exc), token)}") from exc
    try:
        body = response.json()
    except ValueError:
        body = {"error": {"message": response.text[:300]}}
    if response.status_code >= 400 or body.get("error"):
        err = body.get("error") or {}
        raise PublishError(f"Graph API {method} {path} failed (HTTP {response.status_code}): {_redact(str(err.get('message') or body), token)}")
    return body


def _verify_public_urls(urls: list[str]) -> None:
    for idx, url in enumerate(urls, 1):
        last_error = ""
        for attempt in range(3):
            try:
                with requests.get(url, timeout=40, stream=True) as response:
                    if response.status_code != 200:
                        last_error = f"HTTP {response.status_code}"
                    else:
                        content_type = response.headers.get("content-type", "")
                        first = next(response.iter_content(32), b"")
                        if not first.startswith(b"\xff\xd8"):
                            last_error = f"not a JPEG (content-type={content_type})"
                        else:
                            return
            except requests.RequestException as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:100]}"
            time.sleep(2 + attempt * 2)
        raise PublishError(f"Public URL check failed for slide {idx}: {last_error}")


def _wait_container(token: str, container_id: str, timeout: int = 180) -> dict:
    deadline = time.time() + timeout
    last: dict = {}
    while time.time() < deadline:
        last = graph_request("GET", f"/{container_id}", token, params={"fields": "status_code,status"})
        code = str(last.get("status_code") or "").upper()
        if code in {"FINISHED", "PUBLISHED"}:
            return last
        if code in {"ERROR", "EXPIRED"}:
            raise PublishError(f"Container {container_id} failed: {last}")
        time.sleep(3)
    raise PublishError(f"Container {container_id} did not finish in {timeout}s: {last}")


def _record_publication(conn, draft_id: int, *, status: str, container_id: str = "", media_id: str = "", permalink: str = "", error: str = "", published_at: str | None = None) -> int:
    now = iso(utc_now())
    cur = conn.execute(
        """
        INSERT INTO publications (draft_id, platform, media_type, container_id, media_id, permalink, status, error, created_at, published_at)
        VALUES (?, 'instagram', 'carousel', ?, ?, ?, ?, ?, ?, ?)
        """,
        (draft_id, container_id, media_id, permalink, status, error[:1000], now, published_at),
    )
    conn.commit()
    return int(cur.lastrowid)


def publish_carousel(draft_id: int, *, dry_run: bool = False) -> dict:
    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        draft = get_draft(conn, draft_id)
        if draft["status"] != "approved":
            raise PublishError(f"Draft #{draft_id} is '{draft['status']}'; approve it in Telegram before publishing")
        pack = draft["pack"]
        caption = (pack.get("caption") or "").strip()
        if not caption:
            raise PublishError("Draft has no caption")
        if len(caption) > 2200:
            caption = caption[:2200]

        setup = load_setup()
        ig_id = str(setup["instagram"]["account_id"])
        token = load_token()

        manifest, jpegs = prepare_carousel_jpegs(draft_id)
        if len(jpegs) < 2 or len(jpegs) > 10:
            raise PublishError(f"Carousel needs 2-10 slides for this publisher; got {len(jpegs)}")

        log_path = ROOT / "data" / "publish" / f"draft_{draft_id}" / "cloudflared.log"
        child_ids: list[str] = []
        container_id = ""
        media_id = ""
        permalink = ""
        with LocalMediaServer(jpegs[0].parent) as server:
            with CloudflareQuickTunnel(f"http://127.0.0.1:{server.port}", log_path) as tunnel:
                urls = [f"{tunnel.url}/{p.name}" for p in jpegs]
                if len(urls) > 10:
                    raise PublishError(f"Carousel supports at most 10 slides; got {len(urls)}")
                _verify_public_urls(urls)

                for idx, (jpeg, url) in enumerate(zip(jpegs, urls), 1):
                    resp = graph_request(
                        "POST",
                        f"/{ig_id}/media",
                        token,
                        data={"image_url": url, "is_carousel_item": "true"},
                    )
                    child_ids.append(str(resp["id"]))
                    print(f"  child {idx}/{len(jpegs)}: {resp['id']}", flush=True)
                    time.sleep(1.0)

                parent = graph_request(
                    "POST",
                    f"/{ig_id}/media",
                    token,
                    data={
                        "media_type": "CAROUSEL",
                        "children": ",".join(child_ids),
                        "caption": caption,
                    },
                )
                container_id = str(parent["id"])
                print(f"  carousel container: {container_id}", flush=True)
                status = _wait_container(token, container_id)
                print(f"  container status: {status.get('status_code')}", flush=True)

                if dry_run:
                    pub_id = _record_publication(conn, draft_id, status="dry_run", container_id=container_id)
                    return {
                        "draft_id": draft_id,
                        "dry_run": True,
                        "container_id": container_id,
                        "children": child_ids,
                        "slide_count": len(jpegs),
                        "publication_row": pub_id,
                    }

                published = graph_request("POST", f"/{ig_id}/media_publish", token, data={"creation_id": container_id})
                media_id = str(published["id"])
                print(f"  published media id: {media_id}", flush=True)
                try:
                    info = graph_request("GET", f"/{media_id}", token, params={"fields": "id,permalink,media_type,timestamp"})
                    permalink = str(info.get("permalink") or "")
                except PublishError:
                    info = {"id": media_id}

                published_at = iso(utc_now())
                pub_id = _record_publication(
                    conn, draft_id, status="published", container_id=container_id, media_id=media_id,
                    permalink=permalink, published_at=published_at,
                )
                conn.execute("UPDATE drafts SET status = 'published', updated_at = ? WHERE id = ?", (iso(utc_now()), draft_id))
                conn.execute("UPDATE stories SET status = 'published', updated_at = ? WHERE id = ?", (iso(utc_now()), draft["story_id"]))
                conn.commit()

                receipt = {
                    "draft_id": draft_id,
                    "publication_row": pub_id,
                    "container_id": container_id,
                    "children": child_ids,
                    "media_id": media_id,
                    "permalink": permalink,
                    "media_type": info.get("media_type", "CAROUSEL_ALBUM"),
                    "timestamp": info.get("timestamp"),
                    "published_at": published_at,
                    "caption_sha256": hashlib.sha256(caption.encode("utf-8")).hexdigest()[:16],
                    "slide_count": len(jpegs),
                    "slides": [str(p) for p in jpegs],
                    "caption_length": len(caption),
                }
                receipt_path = ROOT / "data" / "publish" / f"draft_{draft_id}" / "receipt.json"
                receipt_path.parent.mkdir(parents=True, exist_ok=True)
                receipt_path.write_text(json.dumps(receipt, indent=2, ensure_ascii=False), encoding="utf-8")
                return receipt
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m pipeline.publish")
    parser.add_argument("--draft-id", type=int, required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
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


if __name__ == "__main__":
    raise SystemExit(main())
