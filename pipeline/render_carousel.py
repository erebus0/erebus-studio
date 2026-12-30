from __future__ import annotations

import html
import json
import re
import time
from datetime import datetime
from pathlib import Path

from PIL import Image

from .config import ROOT, load_sources_config, resolve_path
from .db import connect, iso, utc_now
from .drafting import get_draft

# Curated editorial palettes. One palette per post, rotating so the feed does not
# look like a single template repeated forever, while the typography and brand
# system stay consistent.
THEMES: dict[str, dict[str, str]] = {
    "cream": {
        "bg_a": "#F7F4EC", "bg_b": "#F3EFE6", "bg_c": "#EDE7DB",
        "ink": "#1C1B18", "muted": "#6C665B", "soft": "#3E3B35",
        "rule": "#CFC6B6", "accent": "#9A5B32",
    },
    "sage": {
        "bg_a": "#EEF1EA", "bg_b": "#E7EBE3", "bg_c": "#DCE3D7",
        "ink": "#1D2620", "muted": "#5D6A61", "soft": "#3A463E",
        "rule": "#BEC8BD", "accent": "#4F6B57",
    },
    "slate": {
        "bg_a": "#ECEEF2", "bg_b": "#E5E8ED", "bg_c": "#D8DDE6",
        "ink": "#15171C", "muted": "#5C6470", "soft": "#353B45",
        "rule": "#BFC5CF", "accent": "#3E5C76",
    },
    "clay": {
        "bg_a": "#F6EEE5", "bg_b": "#F1E6DC", "bg_c": "#E8D8CA",
        "ink": "#231A15", "muted": "#7A6457", "soft": "#4B3A31",
        "rule": "#D8C3B3", "accent": "#A4512E",
    },
    "charcoal": {
        "bg_a": "#252623", "bg_b": "#20211F", "bg_c": "#1A1B19",
        "ink": "#F2EEE5", "muted": "#A8A398", "soft": "#D9D4C9",
        "rule": "#3B3C37", "accent": "#D7B36A",
    },
}
THEME_ORDER = ["cream", "sage", "slate", "clay", "charcoal"]


def pick_theme(draft_id: int, override: str | None = None) -> tuple[str, dict[str, str]]:
    if override and override in THEMES:
        return override, THEMES[override]
    name = THEME_ORDER[(max(1, draft_id) - 1) % len(THEME_ORDER)]
    return name, THEMES[name]


def esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def pick_tag(pack: dict) -> str:
    text = " ".join(
        [str(pack.get("headline", ""))]
        + [str(x) for x in pack.get("hashtags", [])]
        + [str(s.get("url", "")) for s in pack.get("sources", [])[:2]]
    ).lower()
    if any(k in text for k in ("arxiv", "paper", "benchmark", "research", "study")):
        return "RESEARCH"
    if any(k in text for k in ("funding", "raises", "valuation", "stock", "revenue", "market")):
        return "BUSINESS"
    if any(k in text for k in ("policy", "regulation", "lawsuit", "court", "ban", "government")):
        return "POLICY"
    return "AI & TECH"


def slide_html(*, index: int, total: int, slide: dict, kind: str, pack: dict, tag: str, date_label: str, theme: dict[str, str], hero: dict | None = None) -> str:
    title = slide.get("title") or ""
    body = slide.get("body") or ""

    if kind == "cover":
        title_cls = "t-xl" if len(title) <= 44 else ("t-lg" if len(title) <= 70 else "t-md")
        body_cls = "b-lg" if len(body) <= 130 else "b-md"
        main = f"""
          <div class="kicker">AI &amp; TECH BRIEFING &nbsp;&middot;&nbsp; {esc(date_label)}</div>
          <h1 class="{title_cls}">{esc(title)}</h1>
          <div class="hairline"></div>
          <p class="cover-sub {body_cls}">{esc(body)}</p>
          <div class="swipe"><span>Swipe</span><span class="arrow">&rarr;</span></div>
        """
    elif kind == "paper":
        arxiv_id = slide.get("arxiv_id") or ""
        main = f"""
          <div class="kicker">FROM THE PAPER</div>
          <h2 class="t-sm">{esc(title or 'What the paper says')}</h2>
          <div class="paper-frame">
            <img src="../paper_excerpt.png" alt="Excerpt from the research paper with a highlighted line">
          </div>
          <p class="paper-caption">Excerpt from arXiv:{esc(arxiv_id)} &mdash; key line highlighted.</p>
        """
    elif kind == "end":
        main = f"""
          <div class="kicker">SOURCE &amp; FURTHER READING</div>
          <h1 class="t-sm">{esc(title or 'Source')}</h1>
          <div class="hairline"></div>
          <div class="end-box">{esc(body)}</div>
        """
    else:
        title_cls = "t-md" if len(title) <= 38 else ("t-sm" if len(title) <= 56 else "t-xs")
        body_cls = "b-xl" if len(body) <= 110 else ("b-lg" if len(body) <= 165 else "b-md")
        main = f"""
          <div class="kicker">THE DETAIL &nbsp;&middot;&nbsp; {index + 1:02d}</div>
          <h2 class="{title_cls}">{esc(title)}</h2>
          <div class="hairline short"></div>
          <p class="body-text {body_cls}">{esc(body)}</p>
        """

    use_hero = bool(hero and hero.get("file") and kind in ("cover", "content"))
    hero_mode = (hero or {}).get("mode", "half") if use_hero else ""
    hero_bg = f'<div class="hero-bg"><img src="../{esc((hero or {}).get("file"))}" alt=""></div>' if use_hero else ""
    credit = (hero or {}).get("credit") or ""
    photo_credit = f'<div class="photo-credit">{esc(credit)}</div>' if use_hero and credit else ""
    body_class = f' class="has-hero has-hero-{hero_mode}"' if use_hero else ""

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
  html, body {{ margin: 0; padding: 0; width: 1080px; height: 1350px; overflow: hidden; }}
  body {{
    position: relative;
    font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    color: var(--ink);
    background: linear-gradient(165deg, var(--bg-a) 0%, var(--bg-b) 58%, var(--bg-c) 100%);
    -webkit-font-smoothing: antialiased;
  }}
  .grain {{ position: absolute; inset: 0; z-index: 1; opacity: .45;
    background-image: radial-gradient(color-mix(in srgb, var(--ink) 8%, transparent) 0.7px, transparent 0.7px);
    background-size: 5px 5px; pointer-events: none; }}
  .hero-bg {{ position: absolute; inset: 0; z-index: 0; overflow: hidden; }}
  .hero-bg img {{ position: absolute; top: 0; height: 100%; object-fit: cover; filter: saturate(.82) contrast(1.02); }}
  .has-hero-half .hero-bg img {{ right: 0; width: 64%; object-position: 50% 18%; }}
  .has-hero-half .hero-bg::after {{ content: ""; position: absolute; inset: 0;
    background: linear-gradient(90deg, var(--bg-a) 0%, var(--bg-a) 34%, color-mix(in srgb, var(--bg-a) 88%, transparent) 47%, color-mix(in srgb, var(--bg-a) 26%, transparent) 63%, transparent 80%); }}
  .has-hero-full .hero-bg img {{ left: 0; width: 100%; object-position: 50% 28%; filter: saturate(.70) contrast(1.03); }}
  .has-hero-full .hero-bg::after {{ content: ""; position: absolute; inset: 0;
    background: linear-gradient(180deg, color-mix(in srgb, var(--bg-a) 87%, transparent) 0%, color-mix(in srgb, var(--bg-a) 79%, transparent) 48%, color-mix(in srgb, var(--bg-a) 91%, transparent) 100%); }}
  .frame {{ position: relative; z-index: 2; width: 1080px; height: 1350px; padding: 58px 72px 50px; display: flex; flex-direction: column; }}
  .frame::before {{ content: ""; position: absolute; inset: 26px; border: 1px solid color-mix(in srgb, var(--ink) 16%, transparent); pointer-events: none; }}
  .frame::after {{ content: ""; position: absolute; left: 72px; right: 72px; top: 120px; height: 1px; background: color-mix(in srgb, var(--ink) 18%, transparent); }}
  header {{ display: flex; justify-content: space-between; align-items: center; height: 46px; }}
  .brand {{ display: flex; align-items: center; gap: 13px; font-size: 20px; font-weight: 800; letter-spacing: .17em; }}
  .brand-mark {{ width: 34px; height: 34px; border-radius: 50%; background: var(--ink); color: var(--bg-b); display: flex; align-items: center; justify-content: center; font-family: Georgia, "Times New Roman", serif; font-size: 19px; font-weight: 700; letter-spacing: 0; }}
  .tag {{ font-size: 17px; font-weight: 700; letter-spacing: .19em; color: var(--muted); }}
  main {{ flex: 1; display: flex; flex-direction: column; justify-content: center; padding: 48px 0 28px; }}
  .kicker {{ font-size: 20px; line-height: 1.2; font-weight: 700; letter-spacing: .18em; color: var(--accent); margin-bottom: 34px; }}
  h1, h2 {{ margin: 0; font-family: Georgia, "Times New Roman", serif; font-weight: 700; color: var(--ink); letter-spacing: -0.025em; text-wrap: balance; }}
  h1 {{ line-height: 1.055; }}
  h1.t-xl {{ font-size: 104px; }}
  h1.t-lg {{ font-size: 88px; }}
  h1.t-md {{ font-size: 76px; }}
  h1.t-sm {{ font-size: 64px; }}
  h2 {{ line-height: 1.09; }}
  h2.t-md {{ font-size: 82px; }}
  h2.t-sm {{ font-size: 68px; }}
  h2.t-xs {{ font-size: 58px; }}
  .hairline {{ width: 86px; height: 2px; background: var(--accent); margin: 36px 0 32px; opacity: .85; }}
  .hairline.short {{ width: 56px; margin: 30px 0 28px; }}
  p {{ margin: 0; }}
  .cover-sub {{ color: var(--soft); font-weight: 400; line-height: 1.46; max-width: 880px; }}
  .cover-sub.b-lg {{ font-size: 37px; }}
  .cover-sub.b-md {{ font-size: 32px; }}
  .swipe {{ display: inline-flex; align-items: center; gap: 14px; width: fit-content; margin-top: 48px; padding-bottom: 8px; border-bottom: 1.5px solid var(--ink); font-size: 21px; font-weight: 700; letter-spacing: .15em; text-transform: uppercase; }}
  .arrow {{ font-family: Georgia, serif; font-size: 28px; line-height: .8; }}
  .body-text {{ color: var(--soft); font-weight: 400; line-height: 1.48; max-width: 900px; }}
  .body-text.b-xl {{ font-size: 45px; }}
  .body-text.b-lg {{ font-size: 40px; }}
  .body-text.b-md {{ font-size: 35px; }}
  .paper-frame {{ margin-top: 30px; background: #FFFFFF; border: 1px solid var(--rule); padding: 16px 18px; box-shadow: 0 18px 44px rgba(43, 36, 24, .10); border-radius: 4px; }}
  .paper-frame img {{ display: block; width: 100%; height: auto; max-height: 640px; object-fit: contain; object-position: left center; }}
  .paper-caption {{ margin-top: 24px; font-size: 21px; line-height: 1.4; color: var(--muted); letter-spacing: .01em; }}
  .end-box {{ border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); padding: 30px 2px; color: var(--soft); font-size: 30px; line-height: 1.5; }}
  footer {{ display: flex; justify-content: space-between; align-items: center; height: 38px; font-size: 19px; font-weight: 600; color: var(--muted); letter-spacing: .04em; }}
  .handle {{ color: var(--ink); }}
  body.has-hero .tag {{ background: color-mix(in srgb, var(--bg-a) 76%, transparent); padding: 5px 10px; }}
  body.has-hero footer span:last-child {{ background: color-mix(in srgb, var(--bg-a) 76%, transparent); padding: 3px 8px; }}
  body.has-hero-half .frame main {{ max-width: 620px; }}
  body.has-hero-half h1.t-xl {{ font-size: 92px; }}
  body.has-hero-half h1.t-lg {{ font-size: 80px; }}
  body.has-hero-half h1.t-md {{ font-size: 70px; }}
  body.has-hero-half h2.t-md {{ font-size: 68px; }}
  body.has-hero-half h2.t-sm {{ font-size: 58px; }}
  body.has-hero-half h2.t-xs {{ font-size: 50px; }}
  body.has-hero-half .cover-sub {{ max-width: 580px; }}
  body.has-hero-half .cover-sub.b-lg {{ font-size: 33px; }}
  body.has-hero-half .cover-sub.b-md {{ font-size: 29px; }}
  body.has-hero-half .body-text {{ max-width: 580px; }}
  body.has-hero-half .body-text.b-xl {{ font-size: 37px; }}
  body.has-hero-half .body-text.b-lg {{ font-size: 34px; }}
  body.has-hero-half .body-text.b-md {{ font-size: 30px; }}
  body.has-hero-full .frame main {{ max-width: 900px; }}
  body.has-hero-full .cover-sub {{ max-width: 820px; }}
  body.has-hero-full .body-text {{ max-width: 820px; }}
  .photo-credit {{ position: absolute; right: 72px; bottom: 104px; z-index: 3; max-width: 390px; padding: 6px 10px;
    font-size: 14px; line-height: 1.28; letter-spacing: .015em; text-align: right; color: var(--soft);
    background: color-mix(in srgb, var(--bg-a) 82%, transparent); border: 1px solid color-mix(in srgb, var(--ink) 12%, transparent); border-radius: 2px; }}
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
      <span>{index + 1:02d} &nbsp;/&nbsp; {total:02d}</span>
    </footer>
    {photo_credit}
  </div>
</body>
</html>"""


def _launch_browser(p, *, headless: bool = True):
    """Use Brave locally; bundled Chromium on Linux/cloud when Brave is absent."""
    brave = Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe")
    if brave.exists():
        return p.chromium.launch(executable_path=str(brave), headless=headless)
    msedge = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if msedge.exists():
        return p.chromium.launch(channel="msedge", headless=headless)
    return p.chromium.launch(headless=headless)


def _slide_list(pack: dict) -> list[dict]:
    slides = list(pack.get("carousel_slides") or [])
    if not slides:
        slides = [
            {"title": pack.get("headline", "AI news update"), "body": pack.get("summary", "")},
            {"title": "Why it matters", "body": " ".join(pack.get("why_it_matters") or []) or pack.get("summary", "")},
        ]
    return slides[:10]


def _make_preview(images: list[Path], out_path: Path, columns: int = 4, thumb_w: int = 340) -> tuple[int, int]:
    thumbs = []
    for path in images:
        img = Image.open(path).convert("RGB")
        ratio = thumb_w / img.width
        thumbs.append(img.resize((thumb_w, int(img.height * ratio)), Image.LANCZOS))
    if not thumbs:
        raise ValueError("No images to preview")
    thumb_h = thumbs[0].height
    gap = 14
    rows = (len(thumbs) + columns - 1) // columns
    width = columns * thumb_w + (columns + 1) * gap
    height = rows * thumb_h + (rows + 1) * gap
    sheet = Image.new("RGB", (width, height), "#D9D2C5")
    for i, thumb in enumerate(thumbs):
        row, col = divmod(i, columns)
        sheet.paste(thumb, (gap + col * (thumb_w + gap), gap + row * (thumb_h + gap)))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path, "PNG", optimize=True)
    return sheet.size


def render_carousel(draft_id: int, *, out_dir: str | Path | None = None, headless: bool = True, theme: str | None = None) -> dict:
    from playwright.sync_api import sync_playwright

    from .paper_excerpt import build_paper_excerpt

    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    try:
        draft = get_draft(conn, draft_id)
    finally:
        conn.close()

    pack = draft["pack"]
    slides = _slide_list(pack)
    tag = pick_tag(pack)
    theme_name, theme_vars = pick_theme(draft_id, theme)
    date_label = datetime.now().astimezone().strftime("%b %d, %Y").upper()
    base = resolve_path(out_dir) if out_dir else ROOT / "data" / "renders" / f"draft_{draft_id}" / "carousel"
    html_dir = base / "html"
    base.mkdir(parents=True, exist_ok=True)
    html_dir.mkdir(parents=True, exist_ok=True)
    for stale in list(base.glob("slide_*.png")) + list(html_dir.glob("slide_*.html")):
        stale.unlink(missing_ok=True)

    # Research stories: download the arXiv PDF, crop an excerpt and highlight the key line.
    paper_info = build_paper_excerpt(pack, base)
    if paper_info and len(slides) >= 2:
        slides = [slides[0], {"_type": "paper", "title": "What the paper says", "arxiv_id": paper_info.get("arxiv_id", "")}] + slides[1:]

    hero_specs: list[dict] = []
    raw_images = list(pack.get("images") or [])
    if not raw_images and isinstance(pack.get("hero_image"), dict):
        raw_images = [pack["hero_image"]]
    for meta in raw_images:
        if not isinstance(meta, dict) or not meta.get("path"):
            continue
        hero_src = resolve_path(meta["path"])
        if not hero_src.exists():
            continue
        try:
            hero_dest = base / f"hero_{len(hero_specs) + 1}.jpg"
            Image.open(hero_src).convert("RGB").save(hero_dest, "JPEG", quality=92, optimize=True)
            spec = dict(meta)
            spec["file"] = hero_dest.name
            hero_specs.append(spec)
        except Exception as exc:  # noqa: BLE001
            print(f"Hero image render warning: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    hero = hero_specs[0] if hero_specs else None

    total = len(slides)
    html_files: list[tuple[Path, Path]] = []
    generic_tokens = {
        "building", "times", "platforms", "corporation", "company", "group", "news", "media",
        "technologies", "technology", "foundation", "university", "institute", "headquarters",
    }
    fallback_idx = 1 % len(hero_specs) if len(hero_specs) >= 2 else 0
    last_idx = None
    content_k = 0
    overrides = pack.get("slide_images") or {}
    for idx, slide in enumerate(slides):
        explicit_type = slide.get("_type")
        if explicit_type:
            kind = explicit_type
        elif idx == 0:
            kind = "cover"
        elif idx == total - 1:
            kind = "end"
        else:
            kind = "content"
        slide_hero = None
        if hero_specs and kind in ("cover", "content"):
            if kind == "content":
                content_k += 1
            override = overrides.get(str(idx + 1)) if isinstance(overrides, dict) else None
            if override is None and isinstance(overrides, dict):
                override = overrides.get(idx + 1)
            override_idx = None
            override_mode = None
            if isinstance(override, int):
                override_idx = override
            elif isinstance(override, dict):
                override_idx = override.get("index")
                override_mode = override.get("mode")
            if override_idx is not None and 0 <= int(override_idx) < len(hero_specs):
                spec = dict(hero_specs[int(override_idx)])
                default_mode = "half" if kind == "cover" else ("full" if content_k % 2 == 1 else "half")
                spec["mode"] = override_mode or default_mode
                slide_hero = spec
                last_idx = int(override_idx)
            elif kind == "cover":
                spec = dict(hero_specs[0])
                spec["mode"] = "half"
                slide_hero = spec
                last_idx = 0
            else:
                probe = " ".join(
                    [str(slide.get("title") or ""), str(slide.get("body") or ""), str(slide.get("visual") or "")]
                ).lower()
                candidate_idx = None
                for image_idx, spec in enumerate(hero_specs):
                    subject = str(spec.get("subject") or spec.get("query") or "").lower().strip()
                    if not subject:
                        continue
                    tokens = [
                        tok for tok in re.split(r"[^a-z0-9]+", subject)
                        if len(tok) >= 4 and tok not in generic_tokens
                    ]
                    if subject in probe or (tokens and any(tok in probe for tok in tokens)):
                        candidate_idx = image_idx
                        break
                if len(hero_specs) == 1:
                    candidate_idx = 0 if content_k % 2 == 1 else None
                elif candidate_idx is None:
                    candidate_idx = fallback_idx % len(hero_specs)
                    if candidate_idx == last_idx:
                        fallback_idx += 1
                        candidate_idx = fallback_idx % len(hero_specs)
                    fallback_idx += 1
                if candidate_idx is not None:
                    spec = dict(hero_specs[candidate_idx])
                    spec["mode"] = "full" if content_k % 2 == 1 else "half"
                    slide_hero = spec
                    last_idx = candidate_idx
        markup = slide_html(index=idx, total=total, slide=slide, kind=kind, pack=pack, tag=tag, date_label=date_label, theme=theme_vars, hero=slide_hero)
        html_path = html_dir / f"slide_{idx + 1:02d}.html"
        html_path.write_text(markup, encoding="utf-8")
        png_path = base / f"slide_{idx + 1:02d}.png"
        html_files.append((html_path, png_path))

    with sync_playwright() as p:
        browser = _launch_browser(p, headless=headless)
        page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
        for html_path, png_path in html_files:
            page.goto(html_path.as_uri(), wait_until="load")
            page.screenshot(path=str(png_path), type="png", full_page=False)
        browser.close()

    images = [png for _, png in html_files]
    preview_path = base / "preview.png"
    preview_size = _make_preview(images, preview_path)
    manifest = {
        "draft_id": draft_id,
        "story_id": draft["story_id"],
        "headline": pack.get("headline"),
        "tag": tag,
        "theme": theme_name,
        "slide_count": len(images),
        "size": [1080, 1350],
        "slides": [str(path.relative_to(ROOT)) for path in images],
        "preview": str(preview_path.relative_to(ROOT)),
        "preview_size": list(preview_size),
        "hero_image": (
            {"credit": hero.get("credit"), "license": hero.get("license"), "source_url": hero.get("source_url"), "subject": hero.get("subject")}
            if hero
            else None
        ),
        "images": [
            {"subject": spec.get("subject"), "credit": spec.get("credit"), "license": spec.get("license"), "source_url": spec.get("source_url"), "file": spec.get("file")}
            for spec in hero_specs
        ],
        "paper_excerpt": {
            "page": paper_info.get("page"),
            "quote": paper_info.get("quote"),
            "arxiv_id": paper_info.get("arxiv_id"),
            "image": paper_info.get("image"),
        }
        if paper_info
        else None,
        "created_at": iso(utc_now()),
    }
    (base / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m pipeline.render_carousel")
    parser.add_argument("--draft-id", type=int, required=True)
    parser.add_argument("--theme", default=None, choices=THEME_ORDER)
    args = parser.parse_args(argv)
    started = time.time()
    manifest = render_carousel(args.draft_id, theme=args.theme)
    print(f"Rendered {manifest['slide_count']} slides in {time.time() - started:.1f}s (theme: {manifest.get('theme')})")
    print("Preview:", manifest["preview"])
    if manifest.get("paper_excerpt"):
        print("Paper excerpt:", manifest["paper_excerpt"].get("quote"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
