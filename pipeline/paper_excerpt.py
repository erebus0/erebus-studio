from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pymupdf as fitz
import requests

from .config import ROOT, resolve_path

ARXIV_RE = re.compile(r"arxiv\.org/(?:abs|pdf|html)/([0-9]{4}\.[0-9]{4,5}(?:v\d+)?)", re.I)
STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "from", "by",
    "at", "as", "is", "are", "was", "were", "be", "been", "being", "that", "this",
    "these", "those", "it", "its", "their", "they", "we", "our", "you", "your", "has",
    "have", "had", "will", "would", "can", "could", "should", "may", "might", "not",
    "but", "if", "then", "than", "so", "up", "out", "about", "into", "over", "after",
    "before", "new", "more", "most", "all", "any", "one", "two", "first", "best", "via",
    "while", "across", "between", "through", "also", "such", "using", "used", "use",
}


def extract_arxiv_id(url: str) -> str | None:
    match = ARXIV_RE.search(url or "")
    return match.group(1) if match else None


def find_paper_url(source_urls: list[str], fallback_urls: list[str] | None = None) -> str | None:
    for url in list(source_urls or []) + list(fallback_urls or []):
        arxiv_id = extract_arxiv_id(url)
        if arxiv_id:
            return f"https://arxiv.org/pdf/{arxiv_id}"
    return None


def download_pdf(url: str, timeout: int = 90) -> Path:
    arxiv_id = extract_arxiv_id(url)
    if not arxiv_id:
        raise ValueError(f"No arXiv id in {url}")
    out = ROOT / "data" / "papers" / f"{arxiv_id}.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size > 20_000:
        return out
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AINewsStudio/1.0"}
    last_error = ""
    try:
        with requests.get(url, headers=headers, timeout=(15, timeout), stream=True) as response:
            response.raise_for_status()
            tmp = out.with_suffix(".pdf.part")
            with tmp.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if chunk:
                        handle.write(chunk)
            tmp.replace(out)
            return out
    except Exception as exc:  # noqa: BLE001
        last_error = f"{type(exc).__name__}: {str(exc)[:120]}"
    # Windows fallback: curl is present on modern Windows and is more tolerant of slow TLS.
    try:
        subprocess.run(
            ["curl.exe", "-sS", "-L", "--max-time", str(timeout), "-A", headers["User-Agent"], "-o", str(out), url],
            check=True,
            capture_output=True,
            timeout=timeout + 15,
        )
        if out.exists() and out.stat().st_size > 20_000:
            return out
    except Exception as exc:  # noqa: BLE001
        last_error = f"{last_error}; curl: {type(exc).__name__}: {str(exc)[:100]}"
    raise RuntimeError(f"Could not download paper PDF: {last_error}")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2 and w not in STOPWORDS}


def _sentences(text: str) -> list[str]:
    text = _norm(text)
    if not text:
        return []
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", text)
    return [p.strip() for p in parts if p.strip()]


def choose_quote(pages: list[str], pack: dict) -> tuple[int, str] | None:
    context = " ".join(
        [str(pack.get("headline", "")), str(pack.get("summary", ""))]
        + [str(x) for x in pack.get("why_it_matters", [])]
    )
    context_words = _words(context)
    candidates: list[tuple[float, int, str]] = []
    for page_idx, page_text in enumerate(pages[:3]):
        for sent in _sentences(page_text):
            length = len(sent)
            if length < 70 or length > 330:
                continue
            if "references" in sent.lower()[:30]:
                continue
            words = _words(sent)
            overlap = len(words & context_words)
            score = overlap / max(1.0, len(words) ** 0.5)
            low = sent.lower()
            if re.search(r"\d+(?:\.\d+)?\s?%", sent):
                score += 2.2
            if any(term in low for term in ("benchmark", "outperform", "pass rate", "passed", "score", "model", "agent", "result", "found")):
                score += 0.8
            if page_idx == 0:
                score += 0.6
            # Avoid headings / author blocks / citation strings.
            if sent.count(",") > 8 or "university" in low or "department" in low:
                score -= 2.0
            candidates.append((score, page_idx, sent))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0], reverse=True)
    _score, page_idx, sent = candidates[0]
    return page_idx, sent


def _highlight_lines(page: fitz.Page, quote: str) -> tuple[list[fitz.Rect], list[str], list[fitz.Rect]] | None:
    quote_norm = _norm(quote)
    lines: list[dict] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = [span.get("text", "") for span in line.get("spans", [])]
            text = _norm("".join(spans))
            if text:
                lines.append({"text": text, "bbox": fitz.Rect(line.get("bbox"))})
    if not lines:
        return None

    joined = ""
    starts_ends: list[tuple[int, int]] = []
    for line in lines:
        if joined:
            joined += " "
        start = len(joined)
        joined += line["text"]
        starts_ends.append((start, len(joined)))

    match_span = None
    for needle in (quote_norm, quote_norm[:80], quote_norm[-70:]):
        if len(needle) < 20:
            continue
        pos = joined.find(needle)
        if pos != -1:
            match_span = (pos, pos + len(needle))
            break
    if match_span is None:
        # Search for a digit-rich fragment, which is usually on one line and searchable.
        for m in re.finditer(r"[^.]{25,90}\d+(?:\.\d+)?\s?%[^.]{0,60}", quote_norm):
            fragment = m.group(0).strip()
            pos = joined.find(fragment)
            if pos != -1:
                match_span = (pos, pos + len(fragment))
                break
    if match_span is None:
        return None

    start, end = match_span
    matched_rects: list[fitz.Rect] = []
    matched_text: list[str] = []
    for idx, (ls, le) in enumerate(starts_ends):
        if le < start or ls > end:
            continue
        # Skip tiny fragments (page headers, line numbers).
        if len(lines[idx]["text"]) < 12:
            continue
        matched_rects.append(lines[idx]["bbox"])
        matched_text.append(lines[idx]["text"])
    if not matched_rects:
        return None

    for rect in matched_rects:
        hl = fitz.Rect(rect.x0 - 2, rect.y0 + 1, rect.x1 + 2, rect.y1 - 1)
        page.draw_rect(hl, color=None, fill=(1.0, 0.88, 0.25), fill_opacity=0.52, overlay=False)
    all_rects = [line["bbox"] for line in lines if len(line["text"]) >= 12]
    return matched_rects, matched_text, all_rects


def render_paper_excerpt(pdf_path: Path, quote: str, page_idx: int, out_path: Path) -> dict:
    doc = fitz.open(pdf_path)
    if page_idx >= doc.page_count:
        page_idx = 0
    page = doc[page_idx]
    result = _highlight_lines(page, quote)
    if not result:
        # Try other pages around the chosen one.
        for alt in range(min(4, doc.page_count)):
            page = doc[alt]
            result = _highlight_lines(page, quote)
            if result:
                page_idx = alt
                break
    if not result:
        raise RuntimeError("Could not locate the chosen quote in the PDF layout")
    rects, lines, all_rects = result
    min_y = min(r.y0 for r in rects)
    max_y = max(r.y1 for r in rects)
    above = sorted([r for r in all_rects if r.y1 <= min_y + 2], key=lambda r: r.y1, reverse=True)[:3]
    below = sorted([r for r in all_rects if r.y0 >= max_y - 2], key=lambda r: r.y0)[:3]
    context = above + list(rects) + below
    min_x = min(r.x0 for r in context)
    max_x = max(r.x1 for r in context)
    clip = fitz.Rect(
        max(16, min_x - 26),
        max(16, min(r.y0 for r in context) - 2),
        min(page.rect.width - 16, max_x + 26),
        min(page.rect.height - 16, max(r.y1 for r in context) + 2),
    )
    matrix = fitz.Matrix(2.2, 2.2)
    pix = page.get_pixmap(matrix=matrix, clip=clip, alpha=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pix.save(str(out_path))
    doc.close()
    return {
        "image": str(out_path),
        "page": page_idx + 1,
        "quote": quote,
        "highlighted_lines": lines,
        "pixel_size": [pix.width, pix.height],
    }


def build_paper_excerpt(pack: dict, out_dir: Path) -> dict | None:
    urls = [s.get("url", "") for s in pack.get("sources", [])] + list(pack.get("source_urls") or [])
    pdf_url = find_paper_url(urls)
    if not pdf_url:
        return None
    try:
        pdf_path = download_pdf(pdf_url)
        doc = fitz.open(pdf_path)
        pages = [doc[i].get_text() for i in range(min(4, doc.page_count))]
        doc.close()
        chosen = choose_quote(pages, pack)
        if not chosen:
            return None
        page_idx, quote = chosen
        image_path = out_dir / "paper_excerpt.png"
        info = render_paper_excerpt(pdf_path, quote, page_idx, image_path)
        info["pdf_url"] = pdf_url
        info["arxiv_id"] = extract_arxiv_id(pdf_url) or ""
        info["image"] = str(image_path)
        (out_dir / "paper_excerpt.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
        return info
    except Exception as exc:  # noqa: BLE001
        (out_dir / "paper_excerpt_error.txt").write_text(f"{type(exc).__name__}: {exc}", encoding="utf-8")
        return None


def main(argv: list[str] | None = None) -> int:
    import argparse

    from .db import connect
    from .drafting import get_draft

    parser = argparse.ArgumentParser(prog="python -m pipeline.paper_excerpt")
    parser.add_argument("--draft-id", type=int, required=True)
    parser.add_argument("--out-dir", default="data/tmp/paper_test")
    args = parser.parse_args(argv)
    from .config import load_sources_config

    cfg = load_sources_config()
    conn = connect(cfg["settings"].get("db_path", "data/news.db"))
    draft = get_draft(conn, args.draft_id)
    conn.close()
    out = resolve_path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    info = build_paper_excerpt(draft["pack"], out)
    if not info:
        print("No paper excerpt generated (no arXiv source or extraction failed).")
        return 2
    print("page", info["page"], "size", info["pixel_size"])
    print("quote:", info["quote"])
    print("image:", info["image"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
