"""Resolve a free-licensed contextual photo for a story subject (Wikipedia/Wikimedia).

Only accepts clearly free licenses (CC BY, CC BY-SA, CC0, public domain).
Non-free / fair-use / unknown images are rejected. Credit is stored so the
renderer and caption can attribute the photographer/source and license.
"""
from __future__ import annotations

import hashlib
import html
import io
import json
import re
from pathlib import Path

import requests
from PIL import Image

from .config import ROOT

UA = "ErebusStudio/1.0 (editorial research; contact erebus0007@gmail.com)"
ACCEPTED_PREFIXES = ("CC BY", "CC BY-SA", "CC BY-NC", "CC0", "PUBLIC DOMAIN", "PD")
API_TIMEOUT = 15


def _clean_html(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")[:60] or "subject"


def _acceptable(license_short: str, usage: str) -> bool:
    low = (license_short or "").upper()
    if any(bad in low for bad in ("NON-FREE", "FAIR USE", "ALL RIGHTS", "COPYRIGHT", "BY-NC", "BY-ND", "NONCOMMERCIAL", "NO DERIV")):
        return False
    if low.startswith("CC BY") or low.startswith("CC0") or "PUBLIC DOMAIN" in low or low.startswith("PD"):
        return True
    return False


def resolve_wikipedia_image(subject: str, *, folder: str = "data/assets/hero") -> dict | None:
    subject = (subject or "").strip()
    if not subject:
        return None
    session = requests.Session()
    session.headers.update({"User-Agent": UA})
    try:
        r = session.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query", "titles": subject, "redirects": 1,
                "prop": "pageimages", "piprop": "name|original|thumbnail",
                "pithumbsize": 1800, "format": "json",
            },
            timeout=API_TIMEOUT,
        )
        r.raise_for_status()
        pages = r.json().get("query", {}).get("pages", {})
        if not pages:
            return None
        page = next(iter(pages.values()))
        if "missing" in page:
            return None
        pageimage = page.get("pageimage") or ""
        if not pageimage:
            return None
        title = page.get("title") or subject
        r2 = session.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "titles": f"File:{pageimage}", "prop": "imageinfo",
                "iiprop": "url|extmetadata", "iiurlwidth": 1800, "format": "json",
            },
            timeout=API_TIMEOUT,
        )
        r2.raise_for_status()
        pages2 = r2.json().get("query", {}).get("pages", {})
        if not pages2:
            return None
        info = (next(iter(pages2.values())).get("imageinfo") or [None])[0]
        if not info:
            return None
        md = info.get("extmetadata") or {}
        def meta(key: str) -> str:
            return _clean_html(str((md.get(key) or {}).get("value") or ""))
        license_short = meta("LicenseShortName") or meta("UsageTerms")
        usage = meta("UsageTerms")
        license_url = meta("LicenseUrl")
        if not _acceptable(license_short, usage):
            print(f"Hero image rejected for {subject}: license={license_short or usage or 'unknown'}", flush=True)
            return None
        image_url = info.get("thumburl") or info.get("url") or ""
        if not image_url:
            return None
        artist = meta("Artist") or meta("Credit") or "Wikimedia Commons contributor"
        if len(artist) > 90:
            artist = artist[:87].rstrip() + "..."
        file_page = f"https://commons.wikimedia.org/wiki/File:{pageimage.replace(' ', '_')}"
        out_dir = ROOT / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        stem = _slug(title) + "_" + hashlib.sha1(pageimage.encode("utf-8")).hexdigest()[:6]
        out_path = out_dir / f"{stem}.jpg"
        img_resp = session.get(image_url, timeout=30)
        img_resp.raise_for_status()
        img = Image.open(io.BytesIO(img_resp.content)).convert("RGB")
        max_side = 2000
        if max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.LANCZOS)
        img.save(out_path, "JPEG", quality=90, optimize=True)
        rel_path = out_path.relative_to(ROOT).as_posix()
        credit = f"Photo: {artist} / {license_short}"
        return {
            "path": rel_path,
            "subject": title,
            "query": subject,
            "credit": credit,
            "artist": artist,
            "license": license_short,
            "license_url": license_url,
            "source_url": file_page,
            "image_url": image_url,
        }
    except Exception as exc:  # noqa: BLE001
        print(f"Hero image lookup failed for {subject}: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
        return None


def resolve_wikipedia_images(subjects: list[str], *, limit: int = 4) -> list[dict]:
    images: list[dict] = []
    seen_paths: set[str] = set()
    for subject in subjects:
        if len(images) >= limit:
            break
        subject = (subject or "").strip()
        if not subject:
            continue
        hero = resolve_wikipedia_image(subject)
        if hero and hero.get("path") not in seen_paths:
            images.append(hero)
            seen_paths.add(hero["path"])
    return images


def _add_photo_credits(caption: str, images: list[dict]) -> str:
    if not images:
        return caption
    if "photo:" in caption.lower() or "photos:" in caption.lower():
        return caption
    lines = []
    for hero in images:
        credit = hero.get("credit") or ""
        if not credit:
            continue
        if hero.get("license_url"):
            credit = f"{credit} ({hero['license_url']})"
        lines.append(credit)
    if not lines:
        return caption
    prefix = "Photo: " if len(lines) == 1 else "Photos: "
    body = "; ".join(line[len("Photo: "):] if line.startswith("Photo: ") else line for line in lines)
    credit_line = prefix + body
    rows = caption.splitlines()
    idx = next((i for i, line in enumerate(rows) if line.strip().startswith("#")), len(rows))
    rows.insert(idx, "")
    rows.insert(idx + 1, credit_line)
    return "\n".join(rows).strip()[:2200]


def attach_hero_image(pack: dict) -> dict | None:
    """Find and attach up to four contextual photos to a draft pack (non-fatal)."""
    if pack.get("images"):
        return pack["images"][0]
    if pack.get("hero_image"):
        return pack["hero_image"]
    subjects = pack.get("image_subjects") or []
    if not isinstance(subjects, list):
        subjects = [subjects]
    if pack.get("image_subject"):
        subjects = list(subjects) + [pack["image_subject"]]
    images = resolve_wikipedia_images([str(x) for x in subjects if x], limit=4)
    if not images:
        return None
    pack["images"] = images
    pack["hero_image"] = images[0]
    pack["image_subjects"] = [str(x) for x in subjects if x][:4]
    pack["caption"] = _add_photo_credits((pack.get("caption") or "").strip(), images)
    return images[0]


if __name__ == "__main__":
    import sys
    subject = " ".join(sys.argv[1:]) or "Alexandr Wang"
    print(json.dumps(resolve_wikipedia_image(subject), indent=2, ensure_ascii=False))
