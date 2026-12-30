"""Render a 1080x1920 editorial news Reel from an approved draft pack.

Flow:
  reel_script frames -> Polly voiceover (cloned voice when active, else Matthew)
  -> synced 9:16 scene cards with multi-image backgrounds -> H.264/AAC MP4.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import time
import wave
from datetime import datetime
from pathlib import Path

import imageio_ffmpeg
from PIL import Image

from .config import ROOT, load_sources_config, resolve_path
from .db import connect, iso, utc_now
from .drafting import get_draft
from .render_carousel import THEMES, _launch_browser, pick_tag, pick_theme
from .voice import synthesize_mp3

END_CARD_SECONDS = 1.8
SCENE_GAP_SECONDS = 0.45


def esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def _split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if p.strip()]
    return parts or ([text.strip()] if text and text.strip() else [])


def _chunk_text(text: str, n: int) -> list[str]:
    sentences = _split_sentences(text)
    if not sentences:
        return []
    if n <= 1:
        return [" ".join(sentences)]
    # If there are enough short sentences, group them evenly; otherwise split words.
    if len(sentences) >= n:
        chunks: list[str] = []
        for i in range(n):
            start = round(i * len(sentences) / n)
            end = round((i + 1) * len(sentences) / n)
            chunks.append(" ".join(sentences[start:end]).strip())
        return [c for c in chunks if c]
    words = text.split()
    chunks = []
    for i in range(n):
        start = round(i * len(words) / n)
        end = round((i + 1) * len(words) / n)
        piece = " ".join(words[start:end]).strip()
        if piece:
            chunks.append(piece)
    return chunks


def _short_title(text: str, max_words: int = 9) -> str:
    words = re.sub(r"\s+", " ", (text or "").strip()).split()
    title = " ".join(words[:max_words]).strip(" ,.;:-")
    if len(words) > max_words:
        title += "..."
    return title or "AI news update"


def _reel_scenes(pack: dict) -> list[dict]:
    reel = pack.get("reel_script") or {}
    frames = [f for f in (reel.get("frames") or []) if isinstance(f, dict)]
    full = (reel.get("voiceover_full") or "").strip()
    slides = pack.get("carousel_slides") or []
    scenes: list[dict] = []
    if frames and any((f.get("voiceover") or "").strip() for f in frames):
        frames = [f for f in frames if (f.get("on_screen") or f.get("voiceover") or "").strip()]
        if full and any(not (f.get("voiceover") or "").strip() for f in frames):
            chunks = _chunk_text(full, len(frames))
            for i, f in enumerate(frames):
                if not (f.get("voiceover") or "").strip() and i < len(chunks):
                    f = dict(f)
                    f["voiceover"] = chunks[i]
        for f in frames:
            voice = (f.get("voiceover") or "").strip()
            if not voice:
                continue
            on_screen = (f.get("on_screen") or "").strip() or _short_title(voice, 9)
            scenes.append(
                {
                    "on_screen": on_screen,
                    "voiceover": voice,
                    "visual": (f.get("visual") or "").strip(),
                    "time": (f.get("time") or "").strip(),
                }
            )
    if not scenes:
        text = full or pack.get("summary") or pack.get("headline") or "AI news update"
        sentences = max(1, min(5, len(_split_sentences(text)) or 1))
        for i, chunk in enumerate(_chunk_text(text, sentences)):
            slide_title = ""
            if i < len(slides) and isinstance(slides[i], dict):
                slide_title = (slides[i].get("title") or "").strip()
            scenes.append(
                {
                    "on_screen": slide_title or _short_title(chunk, 9),
                    "voiceover": chunk,
                    "visual": "",
                    "time": "",
                }
            )
    if not scenes:
        raise ValueError("Draft has no usable reel_script / voiceover text")
    return scenes[:8]


def _prepare_images(pack: dict, base: Path) -> list[dict]:
    raw = list(pack.get("images") or [])
    if not raw and isinstance(pack.get("hero_image"), dict):
        raw = [pack["hero_image"]]
    specs: list[dict] = []
    for meta in raw:
        if not isinstance(meta, dict) or not meta.get("path"):
            continue
        src = resolve_path(meta["path"])
        if not src.exists():
            continue
        dest = base / f"hero_{len(specs) + 1}.jpg"
        try:
            Image.open(src).convert("RGB").save(dest, "JPEG", quality=92, optimize=True)
        except Exception as exc:  # noqa: BLE001
            print(f"Reel image warning: {type(exc).__name__}: {str(exc)[:100]}", flush=True)
            continue
        spec = dict(meta)
        spec["file"] = dest.name
        specs.append(spec)
    return specs


def _ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate() or 1)


def _build_voiceover(scenes: list[dict], base: Path) -> dict:
    audio_dir = base / "audio"
    if audio_dir.exists():
        shutil.rmtree(audio_dir)
    audio_dir.mkdir(parents=True)
    ffmpeg = _ffmpeg_exe()
    meta_rows = []
    wav_files: list[Path] = []
    for idx, scene in enumerate(scenes, 1):
        mp3 = audio_dir / f"voice_{idx:02d}.mp3"
        meta = synthesize_mp3(scene["voiceover"], mp3, prefer_custom=True)
        wav = audio_dir / f"voice_{idx:02d}.wav"
        proc = subprocess.run(
            [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(mp3), "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(wav)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"Audio conversion failed: {proc.stderr[-500:]}")
        duration = _wav_duration(wav)
        scene["audio_seconds"] = round(duration, 2)
        scene["seconds"] = round(max(1.8, duration + SCENE_GAP_SECONDS), 2)
        scene["voice"] = meta
        meta_rows.append(meta)
        wav_files.append(wav)

    # Concatenate padded per-scene wavs plus end-card silence.
    with wave.open(str(wav_files[0]), "rb") as first:
        params = first.getparams()
    combined_wav = base / "voiceover.wav"
    with wave.open(str(combined_wav), "wb") as out:
        out.setnchannels(params.nchannels)
        out.setsampwidth(params.sampwidth)
        out.setframerate(params.framerate)
        for scene, wav in zip(scenes, wav_files):
            with wave.open(str(wav), "rb") as w:
                frames = w.readframes(w.getnframes())
            target_frames = int(round(scene["seconds"] * params.framerate))
            frame_bytes = params.sampwidth * params.nchannels
            pad = target_frames * frame_bytes - len(frames)
            if pad > 0:
                frames += b"\x00" * pad
            elif pad < 0:
                frames = frames[: target_frames * frame_bytes]
            out.writeframes(frames)
        end_frames = int(round(END_CARD_SECONDS * params.framerate))
        out.writeframes(b"\x00" * (end_frames * params.sampwidth * params.nchannels))
    combined_mp3 = base / "voiceover.mp3"
    subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(combined_wav), "-c:a", "libmp3lame", "-b:a", "128k", str(combined_mp3)],
        capture_output=True, text=True,
    )
    used_custom = any(not m.get("fallback") for m in meta_rows)
    return {
        "rows": meta_rows,
        "wav": str(combined_wav),
        "mp3": str(combined_mp3),
        "custom_voice_used": used_custom,
        "voice_id": meta_rows[0].get("voice_id") if meta_rows else "",
        "voice_kind": "custom" if used_custom else "fallback",
        "total_seconds": round(sum(s["seconds"] for s in scenes) + END_CARD_SECONDS, 2),
    }


def scene_html(
    *, idx: int, total: int, scene: dict, pack: dict, tag: str, theme: dict[str, str],
    hero: dict | None, date_label: str, source_label: str,
) -> str:
    is_end = bool(scene.get("_end"))
    use_hero = bool(hero and hero.get("file") and not is_end)
    hero_mode = (hero or {}).get("mode", "half") if use_hero else ""
    hero_bg = f'<div class="hero-bg"><img src="../{esc((hero or {}).get("file"))}" alt=""></div>' if use_hero else ""
    body_class = f' class="has-hero has-hero-{hero_mode}"' if use_hero else ""
    credit = (hero or {}).get("credit") or ""

    if is_end:
        kicker = "SOURCE &amp; FURTHER READING"
        title = f"Source: {source_label}"
        spoken = ""
        main = f"""
          <div class="kicker">{kicker}</div>
          <h1 class="t-md">{esc(title)}</h1>
          <div class="hairline"></div>
          <p class="end-line">Reporting and context are linked in the caption.</p>
          <p class="end-handle">@theerebusofficial</p>
        """
    else:
        title = scene.get("on_screen") or "AI news update"
        n = len(title)
        title_cls = "t-xl" if n <= 38 else ("t-lg" if n <= 64 else ("t-md" if n <= 96 else "t-sm"))
        kicker = f"AI &amp; TECH BRIEFING &nbsp;&middot;&nbsp; {esc(date_label)}" if idx == 0 else f"THE DETAIL &nbsp;&middot;&nbsp; {idx + 1:02d}"
        spoken = scene.get("voiceover") or ""
        if len(spoken) > 230:
            spoken = spoken[:227].rstrip() + "..."
        main = f"""
          <div class="kicker">{kicker}</div>
          <h1 class="{title_cls}">{esc(title)}</h1>
          <div class="hairline"></div>
          <p class="spoken">{esc(spoken)}</p>
        """

    credit_html = f'<span class="credit">{esc(credit)}</span>' if credit and not is_end else '<span class="credit"></span>'
    footer_idx = total if is_end else idx + 1
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  :root {{
    --bg-a: {theme["bg_a"]};
    --bg-b: {theme["bg_b"]};
    --bg-c: {theme["bg_c"]};
    --ink: {theme["ink"]};
    --muted: {theme["muted"]};
    --soft: {theme["soft"]};
    --rule: {theme["rule"]};
    --accent: {theme["accent"]};
  }}
  * {{ box-sizing: border-box; }}
  html, body {{ margin: 0; padding: 0; width: 1080px; height: 1920px; overflow: hidden; }}
  body {{
    position: relative;
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    color: var(--ink);
    background: linear-gradient(165deg, var(--bg-a) 0%, var(--bg-b) 58%, var(--bg-c) 100%);
    -webkit-font-smoothing: antialiased;
  }}
  .hero-bg {{ position: absolute; inset: 0; z-index: 0; overflow: hidden; }}
  .hero-bg img {{ position: absolute; top: 0; height: 100%; object-fit: cover; filter: saturate(.84) contrast(1.02); }}
  .has-hero-half .hero-bg img {{ right: 0; width: 62%; object-position: 50% 16%; }}
  .has-hero-half .hero-bg::after {{ content: ""; position: absolute; inset: 0;
    background: linear-gradient(90deg, var(--bg-a) 0%, var(--bg-a) 32%, color-mix(in srgb, var(--bg-a) 90%, transparent) 46%, color-mix(in srgb, var(--bg-a) 30%, transparent) 64%, transparent 82%); }}
  .has-hero-full .hero-bg img {{ left: 0; width: 100%; object-position: 50% 27%; filter: saturate(.72) contrast(1.03); }}
  .has-hero-full .hero-bg::after {{ content: ""; position: absolute; inset: 0;
    background: linear-gradient(180deg, color-mix(in srgb, var(--bg-a) 88%, transparent) 0%, color-mix(in srgb, var(--bg-a) 80%, transparent) 46%, color-mix(in srgb, var(--bg-a) 92%, transparent) 100%); }}
  .grain {{ position: absolute; inset: 0; z-index: 1; opacity: .42;
    background-image: radial-gradient(color-mix(in srgb, var(--ink) 8%, transparent) 0.7px, transparent 0.7px);
    background-size: 5px 5px; pointer-events: none; }}
  .frame {{ position: relative; z-index: 2; width: 1080px; height: 1920px; padding: 150px 84px 250px; display: flex; flex-direction: column; }}
  .frame::before {{ content: ""; position: absolute; inset: 34px; border: 1px solid color-mix(in srgb, var(--ink) 16%, transparent); pointer-events: none; }}
  .frame::after {{ content: ""; position: absolute; left: 84px; right: 84px; top: 212px; height: 1px; background: color-mix(in srgb, var(--ink) 18%, transparent); }}
  header {{ display: flex; justify-content: space-between; align-items: center; height: 48px; }}
  .brand {{ display: flex; align-items: center; gap: 14px; font-size: 21px; font-weight: 800; letter-spacing: .17em; }}
  .brand-mark {{ width: 36px; height: 36px; border-radius: 50%; background: var(--ink); color: var(--bg-b); display: flex; align-items: center; justify-content: center; font-family: Georgia, "Times New Roman", serif; font-size: 20px; font-weight: 700; letter-spacing: 0; }}
  .tag {{ font-size: 18px; font-weight: 700; letter-spacing: .19em; color: var(--muted); }}
  .has-hero .tag {{ background: color-mix(in srgb, var(--bg-a) 76%, transparent); padding: 5px 10px; }}
  main {{ flex: 1; display: flex; flex-direction: column; justify-content: center; padding: 36px 0 10px; }}
  .kicker {{ font-size: 23px; line-height: 1.25; font-weight: 700; letter-spacing: .17em; color: var(--accent); margin-bottom: 38px; }}
  h1 {{ margin: 0; font-family: Georgia, "Times New Roman", serif; font-weight: 700; color: var(--ink); letter-spacing: -0.03em; line-height: 1.05; text-wrap: balance; }}
  h1.t-xl {{ font-size: 112px; }}
  h1.t-lg {{ font-size: 94px; }}
  h1.t-md {{ font-size: 80px; }}
  h1.t-sm {{ font-size: 66px; }}
  .hairline {{ width: 88px; height: 2px; background: var(--accent); margin: 38px 0 30px; opacity: .9; }}
  p {{ margin: 0; }}
  .spoken {{ color: var(--soft); font-size: 30px; font-weight: 400; line-height: 1.48; max-width: 780px; }}
  .end-line {{ color: var(--soft); font-size: 34px; line-height: 1.45; max-width: 760px; }}
  .end-handle {{ margin-top: 40px; font-size: 26px; font-weight: 700; letter-spacing: .05em; color: var(--ink); }}
  body.has-hero-half .frame main {{ max-width: 730px; }}
  body.has-hero-half h1.t-xl {{ font-size: 92px; }}
  body.has-hero-half h1.t-lg {{ font-size: 80px; }}
  body.has-hero-half h1.t-md {{ font-size: 68px; }}
  body.has-hero-half h1.t-sm {{ font-size: 56px; }}
  body.has-hero-half .spoken {{ max-width: 660px; }}
  body.has-hero-full .frame main {{ max-width: 900px; }}
  body.has-hero-full .spoken {{ max-width: 840px; }}
  footer {{ display: flex; justify-content: space-between; align-items: center; gap: 20px; height: 38px; font-size: 18px; font-weight: 600; color: var(--muted); letter-spacing: .04em; }}
  .handle {{ color: var(--ink); white-space: nowrap; }}
  .credit {{ flex: 1; text-align: center; font-size: 14px; font-weight: 500; letter-spacing: .01em; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .has-hero .credit {{ color: var(--soft); }}
  .idx {{ white-space: nowrap; }}
</style>
</head>
<body{body_class}>
  {hero_bg}
  <div class="grain"></div>
  <div class="frame">
    <header>
      <div class="brand"><span class="brand-mark">E</span><span>THE EREBUS OFFICIAL</span></div>
      <div class="tag">{esc(tag)}</div>
    </header>
    <main>{main}</main>
    <footer>
      <span class="handle">@theerebusofficial</span>
      {credit_html}
      <span class="idx">{footer_idx:02d} &nbsp;/&nbsp; {total:02d}</span>
    </footer>
  </div>
</body>
</html>"""


def _make_preview(images: list[Path], out_path: Path, thumb_w: int = 270) -> None:
    thumbs = []
    for path in images:
        img = Image.open(path).convert("RGB")
        ratio = thumb_w / img.width
        thumbs.append(img.resize((thumb_w, int(img.height * ratio)), Image.LANCZOS))
    if not thumbs:
        return
    gap = 12
    height = thumbs[0].height + 2 * gap
    sheet = Image.new("RGB", (len(thumbs) * thumb_w + (len(thumbs) + 1) * gap, height), "#D9D2C5")
    for i, thumb in enumerate(thumbs):
        sheet.paste(thumb, (gap + i * (thumb_w + gap), gap))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "PNG", optimize=True)


def render_reel(draft_id: int, *, out_dir: str | Path | None = None, headless: bool = True, theme: str | None = None) -> dict:
    from playwright.sync_api import sync_playwright

    started = time.time()
    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        draft = get_draft(conn, draft_id)
    finally:
        conn.close()
    pack = draft["pack"]
    scenes = _reel_scenes(pack)
    tag = pick_tag(pack)
    theme_name, theme_vars = pick_theme(draft_id, theme)
    date_label = datetime.now().astimezone().strftime("%b %d, %Y").upper()
    sources = pack.get("sources") or []
    source_label = "The Verge"
    if sources:
        source_label = sources[0].get("publisher") or sources[0].get("source_name") or source_label
    base = resolve_path(out_dir) if out_dir else ROOT / "data" / "renders" / f"draft_{draft_id}" / "reel"
    base.mkdir(parents=True, exist_ok=True)
    scenes_dir = base / "scenes"
    if scenes_dir.exists():
        shutil.rmtree(scenes_dir)
    scenes_dir.mkdir(parents=True)

    hero_specs = _prepare_images(pack, base)
    voice_info = _build_voiceover(scenes, base)
    all_scenes = list(scenes) + [{"_end": True, "on_screen": "", "voiceover": "", "seconds": END_CARD_SECONDS}]
    total = len(all_scenes)
    html_files: list[tuple[Path, Path]] = []
    generic_tokens = {
        "building", "times", "platforms", "corporation", "company", "group", "news", "media",
        "technologies", "technology", "foundation", "university", "institute", "headquarters",
    }
    fallback_idx = 1 % len(hero_specs) if len(hero_specs) >= 2 else 0
    last_image_idx = None
    for idx, scene in enumerate(all_scenes):
        hero = None
        if hero_specs and not scene.get("_end"):
            if idx == 0:
                chosen = 0
            else:
                probe = " ".join(
                    [str(scene.get("on_screen") or ""), str(scene.get("voiceover") or ""), str(scene.get("visual") or "")]
                ).lower()
                chosen = None
                for image_idx, spec in enumerate(hero_specs):
                    subject = str(spec.get("subject") or spec.get("query") or "").lower().strip()
                    if not subject:
                        continue
                    tokens = [
                        tok for tok in re.split(r"[^a-z0-9]+", subject)
                        if len(tok) >= 4 and tok not in generic_tokens
                    ]
                    if subject in probe or (tokens and any(tok in probe for tok in tokens)):
                        chosen = image_idx
                        break
                if chosen is None:
                    chosen = fallback_idx % len(hero_specs)
                    if chosen == last_image_idx and len(hero_specs) > 1:
                        fallback_idx += 1
                        chosen = fallback_idx % len(hero_specs)
                    fallback_idx += 1
            spec = dict(hero_specs[chosen])
            spec["mode"] = "half" if idx % 2 == 0 else "full"
            hero = spec
            last_image_idx = chosen
        markup = scene_html(
            idx=idx, total=total, scene=scene, pack=pack, tag=tag, theme=theme_vars,
            hero=hero, date_label=date_label, source_label=source_label,
        )
        html_path = scenes_dir / f"scene_{idx + 1:02d}.html"
        png_path = scenes_dir / f"scene_{idx + 1:02d}.png"
        html_path.write_text(markup, encoding="utf-8")
        html_files.append((html_path, png_path))

    with sync_playwright() as p:
        browser = _launch_browser(p, headless=headless)
        page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
        for html_path, png_path in html_files:
            page.goto(html_path.as_uri(), wait_until="load")
            page.screenshot(path=str(png_path), type="png", full_page=False)
        browser.close()

    images = [png for _, png in html_files]
    preview_path = base / "preview.png"
    _make_preview(images, preview_path)

    concat = scenes_dir / "scenes.txt"
    lines = []
    for idx, scene in enumerate(all_scenes):
        lines.append(f"file 'scene_{idx + 1:02d}.png'")
        lines.append(f"duration {float(scene['seconds']):.3f}")
    lines.append(f"file 'scene_{len(all_scenes):02d}.png'")
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")

    output = base / f"draft_{draft_id}_reel.mp4"
    cmd = [
        _ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", "scenes.txt",
        "-i", str(voice_info["wav"]),
        "-vf", "fps=30,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart",
        str(output),
    ]
    proc = subprocess.run(cmd, cwd=str(scenes_dir), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"Reel encode failed: {proc.stderr[-1000:]}")
    manifest = {
        "draft_id": draft_id,
        "story_id": draft["story_id"],
        "headline": pack.get("headline"),
        "tag": tag,
        "theme": theme_name,
        "size": [1080, 1920],
        "seconds": round(time.time() - started, 1),
        "duration_seconds": voice_info["total_seconds"],
        "scene_count": total,
        "scenes": [
            {
                "index": i + 1,
                "on_screen": s.get("on_screen", ""),
                "voiceover": s.get("voiceover", ""),
                "seconds": s.get("seconds", END_CARD_SECONDS),
                "audio_seconds": s.get("audio_seconds"),
            }
            for i, s in enumerate(all_scenes)
        ],
        "voice": {
            "kind": voice_info["voice_kind"],
            "voice_id": voice_info["voice_id"],
            "fallback": voice_info["voice_kind"] != "custom",
            "voiceover_mp3": voice_info["mp3"],
        },
        "images": [
            {"subject": s.get("subject"), "credit": s.get("credit"), "license": s.get("license"), "source_url": s.get("source_url")}
            for s in hero_specs
        ],
        "video": str(output),
        "video_bytes": output.stat().st_size,
        "preview": str(preview_path),
        "created_at": iso(utc_now()),
    }
    (base / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m pipeline.render_reel")
    parser.add_argument("--draft-id", type=int, required=True)
    parser.add_argument("--theme", default=None, choices=list(THEMES))
    args = parser.parse_args(argv)
    manifest = render_reel(args.draft_id, theme=args.theme)
    print(f"Rendered Reel in {manifest['seconds']}s: {manifest['video']} ({manifest['video_bytes']} bytes, {manifest['duration_seconds']}s)")
    print(f"Voice: {manifest['voice']['kind']} ({manifest['voice']['voice_id']}) | Images: {len(manifest['images'])} | Scenes: {manifest['scene_count']}")
    print("Preview:", manifest["preview"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
