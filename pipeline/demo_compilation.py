r"""Turn a folder of short demo clips into a captioned 9:16 compilation Reel.

Drop clips into data/demo_clips/<slug>/ and add a clips.json:

{
  "headline": "What early access to Claude Opus 5.6 looks like",
  "subheadline": "People are already building full games",
  "clips": [
    {"file": "clip1.mp4", "start": 0, "duration": 6, "caption": "He built a full game from one prompt", "credit": "@creator"}
  ],
  "music": ""
}

Run: .\.venv\Scripts\python -m pipeline.demo_compilation data\demo_clips\<slug>
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import imageio_ffmpeg

from .config import ROOT, resolve_path

FONT_CANDIDATES = [
    Path(r"C:\Windows\Fonts\segoeuib.ttf"),
    Path(r"C:\Windows\Fonts\arialbd.ttf"),
    Path(r"C:\Windows\Fonts\segoeui.ttf"),
]


def _ffmpeg() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args: list[str], cwd: Path) -> None:
    proc = subprocess.run([_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error", *args], cwd=str(cwd), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr[-600:]}")


def _font_path(work: Path) -> str:
    for candidate in FONT_CANDIDATES:
        if candidate.exists():
            target = work / "font_bold.ttf"
            if not target.exists():
                shutil.copyfile(candidate, target)
            return target.name
    raise RuntimeError("No usable bold font found in C:\\Windows\\Fonts")


def _prepare_segment(work: Path, clip: Path, duration: float, caption: str, credit: str, headline: str, index: int, total: int) -> Path:
    headline_path = work / "headline.txt"
    caption_path = work / "caption.txt"
    credit_path = work / "credit.txt"
    headline_path.write_text(textwrap.fill(headline, width=26), encoding="utf-8")
    caption_path.write_text(textwrap.fill(caption, width=28), encoding="utf-8")
    credit_path.write_text(credit, encoding="utf-8")
    font = _font_path(work)

    filters = [
        "scale=1080:1920:force_original_aspect_ratio=increase",
        "crop=1080:1920",
        "fps=30",
        "format=yuv420p",
        # Top editorial headline card.
        f"drawtext=textfile=headline.txt:expansion=none:fontfile={font}:fontsize=46:fontcolor=0x1C1B18:line_spacing=8:box=1:boxcolor=0xF3EFE6@0.94:boxborderw=26:x=(w-text_w)/2:y=120",
        # Per-clip caption card.
        f"drawtext=textfile=caption.txt:expansion=none:fontfile={font}:fontsize=40:fontcolor=0x1C1B18:line_spacing=8:box=1:boxcolor=0xF3EFE6@0.94:boxborderw=24:x=(w-text_w)/2:y=h-560",
        # Small serial label.
        f"drawtext=textfile=credit.txt:expansion=none:fontfile={font}:fontsize=26:fontcolor=0xF3EFE6:box=1:boxcolor=0x1C1B18@0.72:boxborderw=14:x=64:y=h-170",
        f"drawtext=text=DEMO\\ {index}/{total}:expansion=none:fontfile={font}:fontsize=24:fontcolor=0x1C1B18:box=1:boxcolor=0xF3EFE6@0.9:boxborderw=12:x=w-text_w-64:y=120",
    ]
    seg = work / f"seg_{index:02d}.mp4"
    _run(
        [
            "-stream_loop", "-1",
            "-i", str(clip),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t", f"{duration:.3f}",
            "-vf", ",".join(filters),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "96k", "-shortest",
            seg.name,
        ],
        work,
    )
    return seg


def compile_demo(folder: str | Path, *, out: str | Path | None = None) -> dict:
    folder_path = resolve_path(folder)
    config_path = folder_path / "clips.json"
    if not config_path.exists():
        raise FileNotFoundError(f"Missing {config_path}")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    clips = config.get("clips") or []
    if not clips:
        raise ValueError("clips.json has no clips")
    work = folder_path / ".work"
    work.mkdir(parents=True, exist_ok=True)
    total = len(clips)
    headline = config.get("headline") or "AI demos"
    segments: list[Path] = []
    used_duration = 0.0
    for idx, clip_cfg in enumerate(clips, 1):
        clip_path = folder_path / clip_cfg["file"]
        if not clip_path.exists():
            raise FileNotFoundError(f"Clip not found: {clip_path}")
        duration = float(clip_cfg.get("duration") or 6)
        credit = clip_cfg.get("credit") or "via X"
        if not credit.lower().startswith("via"):
            credit = "via " + credit
        caption = clip_cfg.get("caption") or ""
        segments.append(
            _prepare_segment(work, clip_path, duration, caption, credit, headline, idx, total)
        )
        used_duration += duration

    concat_list = work / "concat.txt"
    concat_list.write_text("".join(f"file '{seg.name}'\n" for seg in segments), encoding="utf-8")
    concat_out = work / "concat.mp4"
    _run(["-f", "concat", "-safe", "0", "-i", concat_list.name, "-c", "copy", concat_out.name], work)

    music_cfg = (config.get("music") or "").strip()
    final = resolve_path(out) if out else folder_path / "final.mp4"
    if music_cfg:
        music_path = Path(music_cfg)
        if not music_path.is_absolute():
            music_path = (folder_path / music_path).resolve()
        if not music_path.exists():
            raise FileNotFoundError(f"Music not found: {music_path}")
        _run(
            [
                "-i", str(concat_out),
                "-stream_loop", "-1", "-i", str(music_path),
                "-map", "0:v:0", "-map", "1:a:0",
                "-t", f"{used_duration:.3f}",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest",
                str(final),
            ],
            work,
        )
    else:
        shutil.copyfile(concat_out, final)

    manifest = {
        "source_folder": str(folder_path),
        "output": str(final),
        "headline": headline,
        "clip_count": total,
        "duration_seconds": round(used_duration, 2),
        "size": [1080, 1920],
        "music": bool(music_cfg),
        "clips": clips,
    }
    (folder_path / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m pipeline.demo_compilation")
    parser.add_argument("folder")
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    manifest = compile_demo(args.folder, out=args.out)
    print(f"Built demo compilation: {manifest['output']} ({manifest['duration_seconds']}s, {manifest['clip_count']} clips)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
