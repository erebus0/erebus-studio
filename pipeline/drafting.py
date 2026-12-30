from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from .config import load_sources_config
from .db import connect, iso, utc_now
from .llm import chat_json


class DraftExistsError(RuntimeError):
    def __init__(self, draft_id: int):
        super().__init__(f"Draft already exists: {draft_id}")
        self.draft_id = draft_id


SYSTEM_PROMPT = """You are the head editor for @theerebusofficial, an Instagram page that explains AI news quickly and accurately to a tech-curious audience.

You receive raw signals from one clustered news story: headlines, summaries/fragments and source links. Turn them into a draft pack a human can approve or reject in under 5 minutes.

HARD RULES
1. Use ONLY facts present in the supplied signals. Never invent numbers, quotes, dates, specs, names, reactions or capabilities. If the signals are thin, keep every claim high-level and set "needs_more_info": true.
2. Write in your own words. Do not copy sentences from the signals. If a claim is only a report or rumor, say "reportedly" or attribute it.
3. No clickbait, no "comment X" / "tag a friend" / follow-for-more bait, no financial advice, no unverified allegations stated as fact.
4. The post must add context, not just repeat a headline. Explain what happened and why it matters.
5. Keep a neutral, confident, slightly conversational tone. Short sentences. No emojis needed.

OUTPUT FORMAT
Return one strict JSON object with exactly these keys:
{
  "headline": "max 10 words, factual, no clickbait",
  "summary": "2-3 sentences explaining what happened",
  "why_it_matters": ["1-2 short bullets"],
  "image_subjects": ["up to 3 names of the main people, organizations or products in the story for contextual photos, most relevant first; [] if none"],
  "format_recommendation": "reel | carousel | both",
  "caption": "complete Instagram caption: first two lines carry hook + stake; then 2-4 short paragraphs; final lines include 'Source: <publisher>' and 3-5 hashtags",
  "hashtags": ["#tag1", "#tag2", "#tag3"],
  "reel_script": {
    "title": "short working title",
    "duration_seconds": 30,
    "frames": [
      {"time": "0-2s", "on_screen": "text on screen", "voiceover": "spoken line", "visual": "visual direction"}
    ],
    "voiceover_full": "full voiceover, 55-95 words, natural spoken rhythm"
  },
  "carousel_slides": [
    {"title": "max 8 words", "body": "max 28 words", "visual": "visual direction"}
  ],
  "fact_check_notes": ["up to 3 things the human should verify"],
  "source_urls": ["1-3 URLs copied from the supplied signals only"],
  "needs_more_info": false
}

FORMAT GUIDANCE
- Reels are the priority format. Default to "reel" for fast-moving news. Always include a complete reel_script (5-6 frames, 55-95 spoken words, 25-40 seconds) even when format_recommendation is "both".
- Reel: first frame is a 6-12 word headline. Give 4-6 frames with time ranges, on_screen text, voiceover and a visual direction. Start with the news, not "Hey guys".
- Carousel: only recommend "both" or "carousel" when the story has enough substance to add real context beyond a Reel. When used: 5-8 slides, slide 1 is a cover with a 6-10 word statement, one idea per slide, final slide points to the source.
- Still always fill carousel_slides as a fallback, even for Reel-first drafts.
"""


def validate_pack(data: dict[str, Any], items: list[dict[str, Any]]) -> dict[str, Any]:
    allowed_urls = []
    for item in items:
        if item.get("url") and item["url"] not in allowed_urls:
            allowed_urls.append(item["url"])

    def as_list(value: Any) -> list:
        if isinstance(value, list):
            return value
        if value in (None, ""):
            return []
        return [value]

    def as_text(value: Any) -> str:
        return str(value).strip() if value is not None else ""

    pack: dict[str, Any] = {
        "headline": as_text(data.get("headline"))[:180],
        "summary": as_text(data.get("summary"))[:900],
        "why_it_matters": [as_text(x) for x in as_list(data.get("why_it_matters"))][:3],
        "image_subjects": [as_text(x)[:90] for x in as_list(data.get("image_subjects")) if as_text(x)][:4],
        "image_subject": as_text(data.get("image_subject"))[:90],
        "format_recommendation": as_text(data.get("format_recommendation")).lower() or "both",
        "caption": as_text(data.get("caption"))[:2200],
        "hashtags": [],
        "reel_script": {},
        "carousel_slides": [],
        "fact_check_notes": [as_text(x) for x in as_list(data.get("fact_check_notes"))][:4],
        "source_urls": [],
        "needs_more_info": bool(data.get("needs_more_info", False)),
    }
    if not pack["image_subjects"] and pack["image_subject"]:
        pack["image_subjects"] = [pack["image_subject"]]

    if pack["format_recommendation"] not in {"reel", "carousel", "both"}:
        pack["format_recommendation"] = "both"

    hashtags = []
    for tag in as_list(data.get("hashtags")):
        tag = as_text(tag).replace(" ", "")
        if tag and not tag.startswith("#"):
            tag = "#" + tag
        if tag and tag not in hashtags:
            hashtags.append(tag)
    pack["hashtags"] = hashtags[:6]

    reel = data.get("reel_script") or {}
    if isinstance(reel, str):
        reel = {"voiceover_full": reel, "frames": []}
    if isinstance(reel, dict):
        frames = []
        for frame in as_list(reel.get("frames")):
            if isinstance(frame, dict):
                frames.append(
                    {
                        "time": as_text(frame.get("time"))[:20],
                        "on_screen": as_text(frame.get("on_screen"))[:180],
                        "voiceover": as_text(frame.get("voiceover"))[:500],
                        "visual": as_text(frame.get("visual"))[:180],
                    }
                )
        pack["reel_script"] = {
            "title": as_text(reel.get("title"))[:120],
            "duration_seconds": int(reel.get("duration_seconds") or 30) if str(reel.get("duration_seconds") or "30").isdigit() else 30,
            "frames": frames[:8],
            "voiceover_full": as_text(reel.get("voiceover_full"))[:1600],
        }

    slides = []
    for slide in as_list(data.get("carousel_slides")):
        if isinstance(slide, dict):
            slides.append(
                {
                    "title": as_text(slide.get("title"))[:120],
                    "body": as_text(slide.get("body"))[:320],
                    "visual": as_text(slide.get("visual"))[:180],
                }
            )
    pack["carousel_slides"] = slides[:9]

    urls = []
    for url in as_list(data.get("source_urls")):
        url = as_text(url)
        if url in allowed_urls and url not in urls:
            urls.append(url)
    if not urls:
        urls = allowed_urls[:2]
    pack["source_urls"] = urls[:3]

    # Deterministic guardrails for the final caption.
    caption = pack["caption"]
    if pack["hashtags"] and not any(tag in caption for tag in pack["hashtags"]):
        caption = (caption + "\n\n" + " ".join(pack["hashtags"])).strip()
    elif pack["hashtags"]:
        # Make sure every hashtag we store is actually in the caption.
        missing = [tag for tag in pack["hashtags"] if tag not in caption]
        if missing:
            caption = (caption + "\n" + " ".join(missing)).strip()
    if "source:" not in caption.lower() and items:
        publisher = items[0].get("publisher") or items[0].get("source_name") or "original report"
        caption = (caption + f"\n\nSource: {publisher}").strip()
    pack["caption"] = caption[:2200]

    pack["sources"] = [
        {
            "source_name": item.get("source_name") or "",
            "publisher": item.get("publisher") or "",
            "tier": int(item.get("tier") or 9),
            "title": item.get("clean_title") or item.get("title") or "",
            "url": item.get("url") or "",
            "published_at": item.get("published_at") or "",
        }
        for item in items[:8]
    ]
    return pack


def _story_bundle(conn, story_id: int) -> tuple[dict, list[dict]]:
    story = conn.execute("SELECT * FROM stories WHERE id = ?", (story_id,)).fetchone()
    if not story:
        raise ValueError(f"Story {story_id} not found")
    items = conn.execute(
        """
        SELECT i.*
        FROM items i
        JOIN story_items si ON si.item_id = i.id
        WHERE si.story_id = ?
        ORDER BY si.is_primary DESC, i.tier ASC, COALESCE(i.published_at, i.fetched_at) ASC
        """,
        (story_id,),
    ).fetchall()
    return dict(story), [dict(row) for row in items]


def _build_messages(story: dict, items: list[dict]) -> list[dict[str, str]]:
    lines = [
        f"STORY TITLE: {story.get('title') or ''}",
        f"PRIMARY SOURCE: {story.get('primary_source') or ''} / {story.get('primary_publisher') or ''}",
        f"CLUSTER SIGNAL SCORE: {story.get('rank_score') or 0}",
        "",
        "SIGNALS (use only these facts):",
    ]
    for idx, item in enumerate(items[:8], 1):
        summary = (item.get("summary") or "").strip()
        lines.extend(
            [
                f"[{idx}] source={item.get('source_name')} | publisher={item.get('publisher')} | tier={item.get('tier')} | published={item.get('published_at') or item.get('fetched_at')}",
                f"URL: {item.get('url')}",
                f"HEADLINE: {item.get('clean_title') or item.get('title')}",
                f"SUMMARY: {summary[:1100] if summary else '(none - only headline available)'}",
                "",
            ]
        )
    lines.append("Write the best possible accurate draft pack from these signals. If there is not enough substance for specific claims, say so via needs_more_info and stay high-level.")
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


def pick_story_ids(conn, limit: int = 1, hours: float = 72) -> list[int]:
    since = iso(utc_now() - timedelta(hours=hours))
    rows = conn.execute(
        """
        SELECT s.id
        FROM stories s
        WHERE s.status = 'new'
          AND s.last_seen_at >= ?
          AND NOT EXISTS (
              SELECT 1 FROM drafts d
              WHERE d.story_id = s.id AND d.status IN ('draft', 'sent', 'approved')
          )
        ORDER BY s.rank_score DESC, s.last_seen_at DESC
        LIMIT ?
        """,
        (since, limit),
    ).fetchall()
    return [int(row["id"]) for row in rows]


def create_draft(conn, story_id: int, *, force: bool = False) -> tuple[int, dict[str, Any]]:
    if not force:
        existing = conn.execute(
            "SELECT id FROM drafts WHERE story_id = ? AND status IN ('draft','sent','approved') ORDER BY id DESC LIMIT 1",
            (story_id,),
        ).fetchone()
        if existing:
            raise DraftExistsError(int(existing["id"]))

    story, items = _story_bundle(conn, story_id)
    messages = _build_messages(story, items)
    data, result = chat_json(messages, temperature=0.35, max_tokens=4200, timeout=240)
    pack = validate_pack(data, items)
    try:
        from .hero_image import attach_hero_image

        attach_hero_image(pack)
    except Exception as exc:  # noqa: BLE001
        print(f"Hero image warning: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    now = iso(utc_now())
    model_name = (result.get("model") or "")[:120]
    usage = result.get("usage") or {}
    cur = conn.execute(
        """
        INSERT INTO drafts (story_id, status, pack_json, model, prompt_tokens, completion_tokens, created_at, updated_at)
        VALUES (?, 'draft', ?, ?, ?, ?, ?, ?)
        """,
        (
            story_id,
            json.dumps(pack, ensure_ascii=False),
            model_name,
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            now,
            now,
        ),
    )
    draft_id = int(cur.lastrowid)
    conn.execute("UPDATE stories SET status = 'drafted', updated_at = ? WHERE id = ?", (now, story_id))
    conn.commit()
    return draft_id, pack


def get_draft(conn, draft_id: int) -> dict:
    row = conn.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if not row:
        raise ValueError(f"Draft {draft_id} not found")
    draft = dict(row)
    draft["pack"] = json.loads(draft["pack_json"])
    return draft


def latest_draft_for_story(conn, story_id: int) -> dict | None:
    row = conn.execute("SELECT id FROM drafts WHERE story_id = ? ORDER BY id DESC LIMIT 1", (story_id,)).fetchone()
    return get_draft(conn, int(row["id"])) if row else None


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m pipeline.drafting", description="Test drafting a story")
    parser.add_argument("--story-id", type=int, required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    config = load_sources_config()
    conn = connect(config["settings"].get("db_path", "data/news.db"))
    draft_id, pack = create_draft(conn, args.story_id, force=args.force)
    print(f"Draft #{draft_id} created for story {args.story_id}")
    print("Headline:", pack["headline"])
    print("Format:", pack["format_recommendation"], "| needs_more_info:", pack["needs_more_info"])
    print("Caption:", pack["caption"][:500])
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
