r"""Build the GlueIt Build Grant campaign Reel (1080x1920, VO + 5 scenes).

Run: .\.venv\Scripts\python campaigns\glueit-build-grant\build_reel.py
Uses AWS Polly generative voice in us-east-1 and Brave headless for scene rendering.
"""
from __future__ import annotations

import html
import shutil
import subprocess
from pathlib import Path

import boto3
import imageio_ffmpeg
from PIL import Image
from playwright.sync_api import sync_playwright

BASE = Path(__file__).resolve().parent
REEL = BASE / "reel"
REEL.mkdir(parents=True, exist_ok=True)

VOICEOVER_TEXT = (
    "Want two hundred dollars in cloud compute to build your next AI idea? "
    "We're giving ten builders two hundred dollars each in GlueIt Compute Credits, "
    "to run AI agents, query real data, and ship something people can use. "
    "No follow needed. No long essay. Just tell us what you'd build, and why it matters. "
    "We'll pick ten ideas based on usefulness, originality, and feasibility. "
    "Comment GRANT, and we'll send you the application link. "
    "GlueIt Build Grant. Build something real."
)

SCENES = [
    {
        "seconds": 8.4,
        "kicker": "THE EREBUS OFFICIAL &nbsp;×&nbsp; GLUEIT",
        "title": "10 builders.<br><em>$200 each.</em><br>Cloud compute.",
        "body": "The GlueIt Build Grant — for people who want to build, not just talk about AI.",
        "note": "Applications open · 10 grants",
    },
    {
        "seconds": 5.5,
        "kicker": "WHAT YOU GET",
        "title": "<em>$200</em> in GlueIt<br>Compute Credits",
        "bullets": ["Run AI agents", "Query real data", "Ship something people can use"],
        "note": "Infrastructure powered by AWS",
    },
    {
        "seconds": 4.6,
        "kicker": "THE RULES, KEPT SIMPLE",
        "title": "No follow.<br>No long essay.",
        "body": "Just tell us what you'd build — and why it matters.",
        "note": "Open to builders 18+",
    },
    {
        "seconds": 5.1,
        "kicker": "HOW WE CHOOSE",
        "title": "10 ideas.",
        "body": "Judged on usefulness, originality, and feasibility.",
        "note": "Applications close Jan 12, 2027 · 11:59 PM IST",
    },
    {
        "seconds": 4.8,
        "kicker": "READY TO BUILD?",
        "title": "Comment<br><em>GRANT</em>",
        "body": "We'll DM you the application link.",
        "note": "GlueIt Build Grant · Terms apply · Not affiliated with Instagram, Meta or AWS",
    },
]

ACCENT = "#9A5B32"
INK = "#1C1B18"
MUTED = "#6C665B"
SOFT = "#3E3B35"


def scene_html(idx: int, scene: dict) -> str:
    bullets = scene.get("bullets") or []
    bullet_html = ""
    if bullets:
        bullet_html = '<div class="bullets">' + "".join(f'<div class="bullet"><span class="num">0{i}</span>{html.escape(b)}</div>' for i, b in enumerate(bullets, 1)) + "</div>"
    body_html = f'<p class="body-text">{html.escape(scene["body"])}</p>' if scene.get("body") else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><style>
  * {{ box-sizing: border-box; }}
  html, body {{ margin:0; padding:0; width:1080px; height:1920px; overflow:hidden; }}
  body {{ font-family:"Segoe UI","Helvetica Neue",Arial,sans-serif; color:{INK}; background:linear-gradient(165deg,#F8F5EE 0%,#F3EFE6 58%,#EBE4D8 100%); -webkit-font-smoothing:antialiased; }}
  .grain {{ position:absolute; inset:0; opacity:.45; background-image:radial-gradient(rgba(28,27,24,.055) 0.7px, transparent 0.7px); background-size:5px 5px; }}
  .frame {{ position:relative; width:1080px; height:1920px; padding:78px 78px 64px; display:flex; flex-direction:column; }}
  .frame::before {{ content:""; position:absolute; inset:30px; border:1px solid rgba(28,27,24,.13); }}
  header {{ display:flex; justify-content:space-between; align-items:center; height:52px; padding-bottom:26px; border-bottom:1px solid rgba(28,27,24,.16); }}
  .brand {{ display:flex; align-items:center; gap:14px; font-size:22px; font-weight:800; letter-spacing:.16em; }}
  .mark {{ width:40px; height:40px; border-radius:50%; background:{INK}; color:#F3EFE6; display:flex; align-items:center; justify-content:center; font-family:Georgia,serif; font-size:22px; font-weight:700; letter-spacing:0; }}
  .tag {{ font-size:18px; font-weight:700; letter-spacing:.18em; color:{MUTED}; }}
  main {{ flex:1; display:flex; flex-direction:column; justify-content:center; padding:40px 0 20px; }}
  .kicker {{ font-size:23px; line-height:1.25; font-weight:700; letter-spacing:.16em; color:{ACCENT}; margin-bottom:42px; }}
  h1 {{ margin:0; font-family:Georgia,"Times New Roman",serif; font-weight:700; font-size:132px; line-height:1.02; letter-spacing:-.04em; }}
  h1 em {{ font-style:italic; color:{ACCENT}; }}
  .body-text {{ margin:42px 0 0; font-size:40px; line-height:1.4; color:{SOFT}; max-width:840px; }}
  .bullets {{ margin-top:38px; display:flex; flex-direction:column; gap:22px; }}
  .bullet {{ display:flex; align-items:baseline; gap:24px; font-family:Georgia,serif; font-size:56px; line-height:1.15; font-weight:700; color:{INK}; }}
  .num {{ font-family:"Segoe UI",sans-serif; font-size:22px; letter-spacing:.1em; color:{ACCENT}; font-weight:800; min-width:38px; }}
  .note {{ margin-top:42px; padding-top:24px; border-top:1px solid rgba(28,27,24,.16); font-size:25px; line-height:1.45; color:{MUTED}; max-width:880px; }}
  footer {{ display:flex; justify-content:space-between; align-items:center; height:40px; font-size:21px; font-weight:600; color:{MUTED}; letter-spacing:.04em; }}
  .handle {{ color:{INK}; }}
  .dots {{ display:flex; gap:10px; }}
  .dot {{ width:10px; height:10px; border-radius:50%; background:rgba(28,27,24,.18); }}
  .dot.on {{ background:{ACCENT}; }}
</style></head><body>
  <div class="grain"></div>
  <div class="frame">
    <header>
      <div class="brand"><span class="mark">E</span><span>THE EREBUS OFFICIAL</span></div>
      <div class="tag">BUILD GRANT</div>
    </header>
    <main>
      <div class="kicker">{scene["kicker"]}</div>
      <h1>{scene["title"]}</h1>
      {body_html}
      {bullet_html}
      <div class="note">{html.escape(scene["note"])}</div>
    </main>
    <footer>
      <span class="handle">@theerebusofficial</span>
      <span class="dots">{"".join(f'<span class="dot {"on" if i == idx else ""}"></span>' for i in range(len(SCENES)))}</span>
      <span>{idx + 1:02d} / {len(SCENES):02d}</span>
    </footer>
  </div>
</body></html>"""


def ensure_voiceover() -> Path:
    out = REEL / "voiceover.mp3"
    if out.exists() and out.stat().st_size > 20_000:
        return out
    boto3.setup_default_session(region_name="us-east-1")
    polly = boto3.client("polly", region_name="us-east-1")
    response = polly.synthesize_speech(Text=VOICEOVER_TEXT, Engine="generative", VoiceId="Matthew", OutputFormat="mp3")
    out.write_bytes(response["AudioStream"].read())
    return out


def main() -> int:
    voice = ensure_voiceover()
    scenes_dir = REEL / "scenes"
    if scenes_dir.exists():
        shutil.rmtree(scenes_dir)
    scenes_dir.mkdir(parents=True)

    brave = Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=str(brave), headless=True) if brave.exists() else p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
        for idx, scene in enumerate(SCENES):
            html_path = scenes_dir / f"scene_{idx + 1:02d}.html"
            png_path = scenes_dir / f"scene_{idx + 1:02d}.png"
            html_path.write_text(scene_html(idx, scene), encoding="utf-8")
            page.goto(html_path.as_uri(), wait_until="load")
            page.screenshot(path=str(png_path), type="png")
        browser.close()

    # Contact sheet preview
    thumbs = []
    for idx in range(len(SCENES)):
        img = Image.open(scenes_dir / f"scene_{idx + 1:02d}.png").convert("RGB")
        tw = 270
        thumbs.append(img.resize((tw, int(tw * 1920 / 1080)), Image.LANCZOS))
    gap = 12
    sheet = Image.new("RGB", (len(thumbs) * 270 + (len(thumbs) + 1) * gap, thumbs[0].height + 2 * gap), "#D9D2C5")
    for i, thumb in enumerate(thumbs):
        sheet.paste(thumb, (gap + i * (270 + gap), gap))
    sheet.save(REEL / "scenes_preview.png")

    concat = scenes_dir / "scenes.txt"
    lines = []
    total = 0.0
    for idx, scene in enumerate(SCENES):
        lines.append(f"file 'scene_{idx + 1:02d}.png'")
        lines.append(f"duration {scene['seconds']}")
        total += scene["seconds"]
    lines.append(f"file 'scene_{len(SCENES):02d}.png'")
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    output = REEL / "glueit_build_grant_reel.mp4"
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", "scenes.txt",
        "-i", str(voice),
        "-vf", "fps=30,format=yuv420p",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k", "-shortest",
        str(output),
    ]
    proc = subprocess.run(cmd, cwd=str(scenes_dir), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-1000:])
    print(f"Built {output} ({output.stat().st_size} bytes, ~{total:.1f}s of scenes)")
    print("Preview:", REEL / "scenes_preview.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
