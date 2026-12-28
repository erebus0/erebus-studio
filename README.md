# AI News Studio

Local-first pipeline for collecting AI news, drafting posts, rendering cards/Reels, and publishing to @theerebusofficial through Meta's official Instagram API.

## Current status

- [x] Meta app, business portfolio, Unified Login config, token and Instagram publishing quota verified
- [x] News source collector (17 sources, SQLite storage, dedupe/clustering, ranking, digest)
- [x] LLM drafting via Deploy (DeepSeek V4.1 Flash) with citation-bound briefs
- [x] Telegram approval bot (private chat, allow-listed)
- [x] Carousel renderer — subtle editorial style, The Erebus Official branding, arXiv paper excerpt with yellow highlight
- [x] Telegram multi-message labels + auto-render carousel on approval
- [x] Instagram carousel publisher (JPEG conversion, local staging + Cloudflare quick tunnel, Graph API, publication log)
- [x] Demo-compilation editor (folder-driven clip stitching with headline/caption/credit overlays)
- [ ] Reel renderer for scripted news (TTS + captions + video)
- [ ] Web approval dashboard (optional alternative to Telegram)
- [ ] YouTube Shorts / long-form publishing
- [ ] Analytics snapshots

## Quick commands

Run from the project root in PowerShell:

```powershell
# Test every configured source
.\.venv\Scripts\python -m pipeline.cli sources --test

# Fetch now, cluster stories, write data\digests\latest.md
.\.venv\Scripts\python -m pipeline.cli collect

# Print the latest candidate digest
.\.venv\Scripts\python -m pipeline.cli digest

# Show database counts and last run
.\.venv\Scripts\python -m pipeline.cli stats

# Draft a story and send it to Telegram for approval
.\.venv\Scripts\python -m pipeline.cli draft --story-id 80

# Listen for Telegram approvals (auto-renders the carousel on approval)
.\.venv\Scripts\python -m pipeline.cli approval listen

# Publish an approved draft carousel (dry-run first if you want)
.\.venv\Scripts\python -m pipeline.cli publish --draft-id 1 --dry-run
.\.venv\Scripts\python -m pipeline.cli publish --draft-id 1

# Build a demo compilation Reel from a folder of clips
.\.venv\Scripts\python -m pipeline.demo_compilation data\demo_clips\<slug>

# Local approval dashboard (works alongside Telegram)
.\.venv\Scripts\python -m pipeline.webapp
# open http://127.0.0.1:5000
```

## Design themes

The carousel renderer rotates through five editorial palettes automatically by draft id
(`cream`, `sage`, `slate`, `clay`, `charcoal`) so the feed does not repeat one look.
Override for a single render with `--theme sage` on `python -m pipeline.render_carousel`.

Batch wrappers for Task Scheduler live in `scripts\collect.bat` and `scripts\digest.bat`.

## Files

- `config/sources.json` — source list, tiers, weights, lookback settings
- `config/setup.json` — Meta app / Instagram IDs and setup status (no secrets)
- `.secrets/instagram_token.txt` — Instagram access token (local only, gitignored)
- `pipeline/fetchers.py` — RSS, Google News, Hacker News, arXiv, Hugging Face fetchers
- `pipeline/dedupe.py` — canonical URLs, title similarity, publisher normalization, ranking
- `pipeline/collector.py` — fetch orchestration and story clustering
- `pipeline/digest.py` — markdown candidate digest
- `data/news.db` — local SQLite store (gitignored)
- `data/digests/latest.md` — newest candidate digest

## Source notes

- Direct RSS works for OpenAI, DeepMind, Mistral, Hugging Face, Microsoft Research, NVIDIA, TechCrunch AI, The Verge AI, Ars Technica AI, MIT Technology Review, Axios and Techmeme.
- Anthropic and Meta AI do not expose usable RSS feeds right now; Google News lab queries cover their news, with duplicates clustered in the collector.
- X/Twitter is intentionally not scraped. Use manual Lists/bookmarks or the official X API later.
- The collector is read-only: it fetches public feeds/APIs and does not touch Instagram beyond the already-verified token.
