# Safe Instagram AI-News Automation: Architecture, Tools and Costs

**Research date:** 24 December 2026. **Prices:** USD unless noted, excluding taxes/VAT unless noted. Pricing is live and region-dependent; verify at checkout. All URLs in the Source Register were accessed on 24 December 2026.

**Bottom line:** For a solo operator on Windows with coding help, the lowest-risk, lowest-cost MVP is a **local-first, human-approved publisher**: Python jobs scheduled by Windows Task Scheduler, SQLite as the source of truth, HTML/CSS → Playwright for 1080×1350 cards, Remotion + FFmpeg for 1080×1920 Reels, Supabase Storage public URLs for Meta to fetch media, a private Telegram bot for approvals, and direct publishing through Meta's official Instagram Content Publishing API. Paid no-code tools and cloud renderers are optional accelerators, not prerequisites. Cash cost can be near zero for a manual-first MVP; a 100–300 Reels/month pipeline is roughly **$50–$200/month** depending on whether rendering is local or cloud and which TTS voice is used. Those Reel volumes are cost-planning ceilings, not recommended posting cadence: one account should stay far below them to reduce spam and originality risk.

## 1. Reference pipeline, data model and state machine

### Takeaway
Build the pipeline as a **stateful, idempotent approval system**, not a chain of prompts. Ingest and cluster sources, extract a citation-bound brief, generate format-specific drafts and assets, require a human approval bound to a payload hash, then publish only through Meta's official API. Design for a self-imposed cap of **1–2 posts/day per account**, not the platform's 50–100 API-posting ceiling.

### Cited Findings
- Instagram Platform supports three setups: Unified Login (recommended for new integrations), Instagram Login (no Facebook Page required), and Facebook Login (Page-linked). Content publishing and insights are supported across setups; hashtag search is not supported with Instagram Login. [Meta: Instagram Platform overview](https://developers.facebook.com/documentation/instagram-platform/overview)
- **Standard Access is sufficient** for an app that serves only your own or managed Instagram professional accounts; Advanced Access, App Review and Business Verification are for serving accounts you do not own/manage. Apps serving only their own accounts do not need to implement a login flow, but must obtain long-lived tokens. [Meta: Instagram Platform overview](https://developers.facebook.com/documentation/instagram-platform/overview)
- Long-lived Instagram User access tokens are valid for **60 days** and can be refreshed when at least 24 hours old and still valid; the app secret must only be used server-side. [Meta: Business Login for Instagram](https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/business-login)
- Publishing requires media to be hosted on a **publicly accessible server** at the time of the attempt. The API cURLs the `image_url` or `video_url`. Only **JPEG** is supported for images. Carousels allow up to **20** images/videos; Reels use `media_type=REELS`; Trial Reels are also supported. [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
- Publish flow: create container via `POST /<IG_ID>/media`; poll `GET /<CONTAINER_ID>?fields=status_code` (recommended once per minute, no more than five minutes); call `POST /<IG_ID>/media_publish` with `creation_id`. Container states include `IN_PROGRESS`, `FINISHED`, `PUBLISHED`, `ERROR`, and `EXPIRED` (unpublished containers expire within 24 hours). [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
- `is_ai_generated=true` can be supplied when creating a container to self-disclose AI use; for carousels it is set only on the parent carousel container, not the children. [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
- Meta's own docs disagree on the publishing cap: the Content Publishing guide says **100 API-published posts within a 24-hour moving period**, while the `media_publish` endpoint and `content_publishing_limit` reference say **50** (and a carousel section also says 50). The quota endpoint currently returns `quota_total: 50` and `quota_duration: 86400`. Query it and enforce your own lower cap. [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing); [Meta: IG User Media Publish](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media_publish.md); [Meta: IG User Content Publishing Limit](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit)
- General API call quota is `4,800 × number of impressions` in a rolling 24-hour window, unique per app/app-user pair; publishing is additionally capped by the publish limit above. [Meta: Instagram Platform overview](https://developers.facebook.com/documentation/instagram-platform/overview)
- Instagram's Terms prohibit automated access/collection without express permission; the official API is the permitted route. Meta's Spam Community Standard prohibits posting at very high frequencies, manually or automatically, and allows restrictions at lower frequencies when content is repetitive or behavior looks inauthentic. [Instagram Terms of Use](https://help.instagram.com/581066165581870); [Meta: Spam Community Standard](https://transparency.meta.com/policies/community-standards/spam)
- Instagram's originality policy was extended to photos and carousels on 30 April 2026: accounts that primarily post unoriginal photos/carousels/Reels are ineligible for recommendations. "Material edits" that add new information, context or a point of view can qualify; adding only a border, watermark, subtitles or credit does not. [Instagram Creators: Rewarding original creators](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram)
- As of 2 December 2026, Instagram requires disclosure for realistic AI-generated or materially AI-edited images/videos and realistic-sounding audio; unlabeled realistic AI content can be made ineligible for recommendations, and repeat failures can affect the whole profile. Clearly stylized content (cartoons, digital art, animation) and minor AI edits do not require a label; correctly labeled content is not penalized merely for being labeled. [Instagram Creators: Evolving AI labelling](https://creators.instagram.com/blog/evolving-our-approach-to-labeling-ai-generated-content); [Meta Transparency Center: AI-Generated Media](https://transparency.meta.com/enforcement/taking-action/transparency-for-ai-generated-media)
- Metricool's Instagram publishing guide states posts are capped at 2,200 characters and, since December 2025, posts/Reels are limited to **5 hashtags**; it also summarizes API auto-publish exceptions (e.g., Stories with links/stickers, Reels with certain audio or interactive stickers). [Metricool Help: Schedule and post on Instagram](https://help.metricool.com/schedule-and-post-on-instagram-6b6q5)
- Supabase warns that a public storage bucket exposes every file to anyone with its path, regardless of RLS policies; use unguessable paths and short retention for media that must be publicly fetchable. [Supabase Docs: Control access to Storage files](https://supabase.com/docs/guides/storage/security/access-control)

### Inferences: Recommended reference architecture

**Core design:** local Windows PC as control plane (Python + SQLite + files), with object storage only for media that Meta must fetch. The PC must be awake at job times; for production, an always-on mini-PC or small VPS is safer. Do not expose the PC to inbound internet traffic: use Telegram long polling rather than webhooks.

| Stage | Recommended implementation | Output / guardrail |
|---|---|---|
| 1. Source ingestion | Python `feedparser` for RSS; HN Algolia API; arXiv API; lab blog RSS/sitemaps; optional official X API | Normalize URLs, timestamps, authors, raw text; hash content; record fetch errors |
| 2. Dedupe/cluster | Canonical URL + content hash; near-duplicate Jaccard/MinHash; embeddings for semantic clustering | One `story` per event, with multiple `source_items`; reject items older than freshness window |
| 3. Rank | Weighted score: source authority 30%, freshness 25%, cross-source confirmation 20%, topic fit 15%, novelty 10%; subtract duplicate/rumor penalty | Human-tunable config; top N sent to drafting; X posts never outrank a primary source alone |
| 4. Story brief | LLM extracts only from supplied source passages; output strict JSON with facts + exact citations + uncertainty | No brief without ≥1 primary-source URL; high-impact claims need 2 independent sources or explicit "unconfirmed" flag |
| 5. Script/caption/hashtags | Second LLM call receives only the verified brief; templates enforce length and style | JSON: hook, script/beats, caption, 3–5 targeted hashtags, alt text, AI-disclosure flag, source citations |
| 6. Visual assets | News cards/carousels: Jinja/HTML/CSS at 1080×1350 → Playwright screenshots. Reels: Remotion composition at 1080×1920 + TTS + FFmpeg | Output JPEG/PNG slides and MP4; store SHA-256; reject if dimensions/duration/audio checks fail |
| 7. Human review | Telegram private bot: preview album/video, caption, script, source links, checklist; inline buttons | Approve/Edit/Reject; approval binds payload hash; edits invalidate approval |
| 8. Scheduling | Scheduler table in DB; worker every 1–5 min claims due jobs atomically | Missed/expired slots do not publish stale news; require re-approval if older than freshness window |
| 9. Publish | Upload final assets to public object storage; create container → poll → check quota → publish | Idempotency key; never blind-retry `media_publish` after an ambiguous timeout; log every response |
| 10. Analytics | Poll Insights API at T+24h, T+72h and T+7d; store snapshots | Join to format/topic/hook features for weekly learning; no auto-optimization without human review |
| 11. Failure/retry | DB outbox + attempt log + exponential backoff with jitter; alert on permanent/policy errors | Auto-pause after repeated failures; kill switch checked immediately before `media_publish` |

**Ingestion specifics.** RSS, HN and arXiv are free/official: HN Algolia exposes a hosted search API; arXiv has a public API; lab blogs generally expose RSS/Atom. X is optional and now pay-per-usage: posts are read at **$0.005 per resource**, with a 3 million post-read monthly cap and spend limits. Polling curated X lists frequently can cost more than the rest of the pipeline, so use it as a tipping signal with a hard budget cap or skip it in MVP. [X API pricing](https://docs.x.com/x-api/getting-started/pricing); [HN Algolia API](https://hn.algolia.com/api); [arXiv API](https://info.arxiv.org/help/api/index.html)

**Suggested sources (free unless noted):** lab/product RSS feeds (OpenAI News RSS, Google DeepMind blog RSS, Hugging Face blog RSS, Anthropic news), arXiv `cs.AI`/`cs.LG`/`cs.CL`, Hacker News front page + Algolia search, major tech/news RSS, official company press pages. Prefer primary sources for factual claims.

#### Data model (SQLite or Postgres; all timestamps UTC)

| Table | Key fields | Purpose |
|---|---|---|
| `sources` | `id`, `name`, `kind` (rss/hn/arxiv/x/manual), `url`, `enabled`, `weight`, `poll_minutes`, `last_fetched_at` | Source registry and polling config |
| `source_items` | `id`, `source_id`, `external_id`, `url`, `canonical_url`, `title`, `author`, `published_at`, `fetched_at`, `raw_text`, `content_hash`, `metadata_json` | Immutable ingested items; unique on `(source_id, external_id)` and `content_hash` |
| `stories` | `id`, `primary_item_id`, `working_title`, `topic`, `entities_json`, `importance_score`, `novelty_score`, `confidence`, `first_seen_at`, `status` | Event clusters |
| `story_items` | `story_id`, `item_id`, `is_primary`, `similarity` | Many-to-many story/source link |
| `briefs` | `id`, `story_id`, `version`, `facts_json`, `quotes_json`, `uncertainty_notes`, `citations_json`, `model`, `prompt_version`, `created_at` | Citation-bound factual extraction |
| `content_packs` | `id`, `story_id`, `brief_id`, `format` (card/carousel/reel), `state`, `hook`, `script`, `caption`, `hashtags_json`, `alt_text`, `ai_disclosure`, `source_urls_json`, `style_version`, `checks_json`, `payload_hash`, `created_at`, `updated_at` | One publishable unit; `payload_hash` changes whenever publishable content/assets change |
| `assets` | `id`, `content_pack_id`, `kind`, `version`, `local_path`, `public_url`, `mime`, `width`, `height`, `duration_s`, `sha256`, `generator`, `created_at` | Versioned media; unique on `(content_pack_id, kind, version)` |
| `reviews` | `id`, `content_pack_id`, `payload_hash`, `reviewer_id`, `decision` (approved/changes_requested/rejected), `checklist_json`, `notes`, `decided_at`, `expires_at` | Approval evidence; approval valid only for matching hash and unexpired |
| `publications` | `id`, `content_pack_id`, `platform`, `scheduled_at`, `state`, `idempotency_key`, `container_id`, `media_id`, `permalink`, `attempt_count`, `next_attempt_at`, `last_error_code`, `last_error_message`, `published_at` | One row per platform post; unique `idempotency_key` |
| `publish_attempts` | `id`, `publication_id`, `attempt_no`, `action` (create_container/poll/publish), `request_hash`, `http_status`, `error_code`, `retryable`, `response_json`, `created_at` | Audit and debugging |
| `analytics_snapshots` | `id`, `publication_id`, `captured_at`, `metrics_json` | Time-series performance |
| `state_transitions` | `id`, `entity_type`, `entity_id`, `from_state`, `to_state`, `actor`, `reason`, `metadata_json`, `created_at` | Append-only audit log |
| `system_flags` | `key`, `value_json`, `updated_at`, `updated_by` | Kill switch, caps, feature flags |
| `style_rules` | `id`, `version`, `body`, `banned_phrases_json`, `active` | Versioned style guide and clickbait blocklist |

Secrets (Meta token, app secret, Telegram token, LLM key) must **not** live in these tables. Keep them in Windows Credential Manager or environment variables for local runs; in cloud use the platform's secret store. Store only a reference (e.g., `meta_token_id`) in the DB.

#### Content-pack state machine

```mermaid
stateDiagram-v2
    [*] --> BRIEF_READY
    BRIEF_READY --> DRAFTING
    DRAFTING --> ASSET_BUILDING: draft schema valid
    DRAFTING --> FAILED_RETRYABLE: transient error
    DRAFTING --> FAILED_PERMANENT: validation rejected
    ASSET_BUILDING --> READY_FOR_REVIEW: assets pass checks
    ASSET_BUILDING --> FAILED_RETRYABLE: render/upload error
    READY_FOR_REVIEW --> CHANGES_REQUESTED: reviewer edits/comments
    CHANGES_REQUESTED --> DRAFTING
    READY_FOR_REVIEW --> REJECTED: reviewer rejects
    READY_FOR_REVIEW --> APPROVED: approve + payload hash stored
    APPROVED --> SCHEDULED: slot assigned
    SCHEDULED --> PUBLISHING: worker claims due slot + kill switch off
    PUBLISHING --> PROCESSING: container created (video)
    PUBLISHING --> PUBLISHED: media_publish returns media id
    PROCESSING --> PUBLISHED: container FINISHED then publish succeeds
    PROCESSING --> FAILED_RETRYABLE: timeout/5xx
    PROCESSING --> FAILED_PERMANENT: ERROR/EXPIRED/policy
    PUBLISHING --> FAILED_RETRYABLE: 429/5xx/network
    PUBLISHING --> FAILED_PERMANENT: auth/validation/policy
    FAILED_RETRYABLE --> SCHEDULED: backoff, attempts left
    SCHEDULED --> NEEDS_REAPPROVAL: expired/stale or payload edited
    NEEDS_REAPPROVAL --> READY_FOR_REVIEW
    PUBLISHED --> MEASURED: T+7d snapshot complete
    APPROVED --> CANCELLED: reviewer cancels
    SCHEDULED --> PAUSED_BY_KILL_SWITCH: global pause
    PAUSED_BY_KILL_SWITCH --> SCHEDULED: resumed before expiry
    REJECTED --> [*]
    CANCELLED --> [*]
    MEASURED --> [*]
```

**State rules that matter more than the diagram:**
- `APPROVED` is valid only for one `(content_pack_id, payload_hash)` pair. Any caption, hashtag, alt-text, disclosure, script, or asset change returns the item to `CHANGES_REQUESTED`/`READY_FOR_REVIEW`.
- `APPROVED` expires (e.g., 24 hours) and cannot be scheduled beyond a freshness window for time-sensitive news.
- A scheduler slot is a **lease**: worker atomically sets `state=PUBLISHING`, `lease_owner`, `lease_expires_at`; a crashed worker's lease is reclaimed only after checking whether a container/media already exists.
- `FAILED_RETRYABLE` has a max attempt count and backoff; `FAILED_PERMANENT` never retries without a new human approval.
- `KILL_SWITCH` is checked at the last moment before `media_publish`, not only when the job is queued.

### Gaps
- Meta's own documentation currently gives conflicting 50 vs 100 daily API-publishing limits; design for 50 and read the quota endpoint at runtime.
- No source establishes a safe numeric posting frequency for a news account; the 1–2/day cap is a risk-management judgment, not a platform rule.
- Exact endpoint/version availability for editing captions or retrieving Reels insights was not tested; confirm in the current Graph API version before building corrections automation.

## 2. Automation and orchestration options

### Takeaway
For a beginner-friendly build in a Windows workspace, **Python + Windows Task Scheduler + SQLite + local files** is the best primary orchestrator. Use **n8n** only if you want a visual control plane later; use **Make** only if you prefer no-code and accept credit accounting; use **GitHub Actions** for tests/backups, not as the primary runtime for a media pipeline. Use Sheets/Airtable/Notion as human-readable views, and Supabase/Postgres only when you need multi-machine or web access.

### Cited Findings
- n8n Cloud: Starter **€20/month billed annually** (2,500 executions, 5 concurrent, 7-day log retention), Pro **€50/month billed annually** (10,000 executions, 20–50 concurrent), Business **€667/month billed annually** (40,000 executions, self-hosted only). Hosted data is stored in the EU (Frankfurt). [n8n Pricing](https://n8n.io/pricing/)
- Self-hosted n8n runs as the **free Community edition** without a license key; a license is needed for Business/Enterprise features. Installing locally requires Docker (Linux/macOS, or WSL on Windows) or a cloud host. [n8n Docs: Host n8n](https://docs.n8n.io/deploy/host-n8n)
- n8n's Sustainable Use License permits free Community-edition use when only you or your organization's people create/edit workflows; hosting n8n as a service, white-labeling, or letting outsiders configure workflows requires a commercial license. [n8n Help Center: Which license do I need?](https://support.n8n.io/article/can-i-use-your-license-for-my-use-case)
- Make: Free is **$0** with 1,000 credits/month, 2 active scenarios and a 15-minute minimum interval. The paid "Make Plan" displays **$9/month** on annual billing (save 15%), 5,000 credits/month, unlimited scenarios and a 1-minute minimum interval. Every module action consumes credits. [Make Pricing](https://www.make.com/en/pricing)
- Supabase: Free is **$0** with 500 MB database, 1 GB file storage, 5 GB egress; free projects pause after one week of inactivity. Pro is **from $25/month**, including 8 GB disk, 100 GB file storage, 250 GB egress, daily backups for 7 days, and projects are not paused for inactivity. [Supabase Pricing](https://supabase.com/pricing)
- GitHub Actions workflows can be triggered by schedules and repository events, but scheduled workflows run on GitHub-hosted runners and are not a persistent local machine. [GitHub Docs: Events that trigger workflows](https://docs.github.com/en/actions/reference/events-that-trigger-workflows#schedule)
- X API now uses pay-per-usage credits: post reads **$0.005/resource**, with spending limits and a 3 million post-read monthly cap. [X API pricing](https://docs.x.com/x-api/getting-started/pricing)

### Inferences: comparison for this use case

| Option | Indicative cash cost (Dec 2026) | Beginner fit on Windows | Fit for this pipeline |
|---|---|---|---|
| **Python + Task Scheduler + SQLite** | $0 software | Good with coding help | **Best MVP.** Full control over Playwright/Remotion/FFmpeg, state machine, retries and approval hashing; easy to test locally; runs when PC is awake |
| **n8n Cloud** | €20–€50/mo annual (Starter/Pro) | Very good UI; limited custom code | Good if you want visual workflows, credentials store and built-in retries; Starter's 2,500 executions is ample, but local rendering still needs a worker |
| **n8n self-hosted Community** | $0 license + server | Medium (Docker/WSL, TLS, backups) | Good later-stage option if you need a persistent cloud control plane; server cost not researched |
| **Make** | $0 free; ~$9/mo annual Make Plan (5,000 credits) | Very good no-code | Fine for RSS → Sheets → Slack/Telegram prototypes; credit use grows quickly with multi-step LLM/render loops; media rendering must happen elsewhere |
| **GitHub Actions** | Free tier for some repos; paid minutes above quota | Medium | Good for tests, linting, scheduled backups, static site checks; poor primary runtime for 300 video renders, local file state and human approval waits |
| **Google Sheets** | $0 with Google account | Excellent | Good review queue/calendar mirror and style guide. Weak as transactional state store (concurrent edits, no row locks, no idempotency, formula breakage) |
| **Airtable** | Free tier + paid plans (not verified) | Excellent | Good editorial database/interface; API rate limits and per-seat cost make it less attractive as the publish ledger |
| **Notion** | Free personal tier + paid plans (not verified) | Excellent | Best for style guide, source list and editorial calendar; do not use as the approval/publish ledger |
| **Supabase (Postgres + Storage)** | Free; Pro $25/mo | Medium | Best hosted option: transactional DB + public media bucket for Meta; overkill for MVP if running only on one PC |
| **Self-hosted Postgres** | $0 software + server | Harder | Good for multi-worker scale; unnecessary for solo MVP; SQLite → Postgres migration path is straightforward |

**Recommendation:** start with Python + Task Scheduler + SQLite + local asset folders. Use **Google Sheets only as a read-only dashboard** if helpful, fed from the DB; never make it the source of truth. Add n8n only when you need cloud scheduling, non-local integrations, or a visual audit of runs. If you later move the state store, choose Supabase Pro at $25/month over self-hosted Postgres.

**Suggested Windows setup:**
- Python 3.12 in a project virtualenv; Git repo with `.env` excluded; dependencies pinned.
- Four scheduled tasks: `ingest` every 20 minutes; `draft_and_render` every 30 minutes or after ingest; `approval_poll` every 15 seconds (or a long-running bot service via Task Scheduler "At startup"); `publish_worker` every 2–5 minutes.
- Configure "Run whether user is logged on or not", set "Start in" to the repo folder, and enable wake timers or use an always-on machine. Add a `healthcheck` task that alerts if no successful run occurred in 60 minutes.
- Keep the Telegram bot as a long-running process or poll from the worker; do not open a firewall port for webhooks.
- Every job writes a heartbeat row and exits nonzero on failure; a wrapper catches exceptions and sends a Telegram alert.

### Gaps
- Official n8n monthly-billing prices were not shown on the fetched pricing page (annual prices were); third-party trackers put monthly at about €24/€60, but that is not primary-source verified here.
- VPS/mini-PC hosting prices, Airtable and Notion current pricing, and GitHub Actions overage rates were not verified.
- Make's fetched page did not state whether $9/month is strictly annual-only; it appeared under an annual "Save 15%" toggle.

## 3. Asset generation tooling and costs

### Takeaway
Use **HTML/CSS → Playwright** for news cards and carousels and **Remotion + FFmpeg** locally for Reels if you want the lowest marginal cost and full template control. If you would rather not run a renderer locally, **Shotstack** or **JSON2Video** are cost-effective at 100–300 Reels/month; Creatomate is polished but pricier at this volume. For voice, **ElevenLabs Creator (~$22/mo)** is the best quality/cost middle ground; **OpenAI TTS** is cheaper; **edge-tts/Piper/Kokoro** are free but come with support/licensing trade-offs.

### Cited Findings
- Remotion is **free for individuals and companies of up to three people**, including commercial use. Ineligible companies pay $0.01/render with a $100/month minimum ("Remotion for Automators"), or $100/month for 10,000 renders; Enterprise starts at $500/month. [Remotion Pricing / Licensing](https://www.remotion.dev/pricing)
- JSON2Video: Hobby **$16.63/month billed yearly** ($199.50/year, up to 50 minutes/month); Professional **$49.95/month** (up to 200 minutes); Startup **$99.95/month** (up to 500 minutes). Prepaid: $49.95 for 7,200 credits / up to 120 minutes, or $99.95 for 15,600 credits / up to 260 minutes. Prices exclude taxes; external TTS/transcription may cost extra. [JSON2Video Pricing](https://json2video.com/pricing/)
- Creatomate: Essential **$45/month** (2,000 credits/month; page says that is 289 30-second 720p Shorts or 2,000 images); Growth **$108/month** (10,000 credits; 1,447 Shorts); Beyond **$274/month** (50,000 credits). Annual billing is two months free. Important: video credit examples are for 30-second 720p at 25 fps; 1080p and longer videos consume more, and finished files are kept 30 days. [Creatomate Pricing](https://creatomate.com/pricing)
- Shotstack: Pay-as-you-go **$10 for 50 minutes**; Starter **$39/month for 250 minutes**; Pro **$99/month for 750 minutes**; Scale **$199/month for 2,000 minutes**. Free tier has 10 credits. [Shotstack Pricing](https://shotstack.io/pricing/)
- FFmpeg is free/open source, licensed LGPL 2.1+ with optional GPL parts; builds that enable GPL components are GPL, and patent/licensing questions depend on use and jurisdiction. [FFmpeg Legal](https://ffmpeg.org/legal.html)
- ElevenLabs Creative: Starter **$6/month** (30,000 credits), Creator **$22/month** (121,000 credits), Pro **$99/month** (600,000 credits), monthly billing; annual billing is two months free. Commercial license starts at Starter. Text-to-speech is 1 credit/character for v4/v3/Multilingual v2, and **0.5 credit/character for Turbo/Flash/v3 Conversational through the API**. [ElevenLabs Pricing](https://elevenlabs.io/pricing)
- OpenAI API audio: `tts-1` is **$15 per 1M characters**; `tts-1-hd` is **$30 per 1M characters**. Whisper transcription is **$0.006/minute**; `gpt-4o-mini-transcribe` is **$0.003/minute**. [OpenAI API Pricing](https://developers.openai.com/api/docs/pricing.md)
- Canva Pro is listed on Canva's pricing page at **US$18/month for one person** on monthly billing (annual and regional prices differ; page content could not be loaded directly and was read from an indexed official snippet, so treat as low-confidence). Bulk Create is a Pro-tier feature. [Canva Pricing](https://www.canva.com/pricing/); [Canva Learn](https://www.canva.com/learn/canva-pro-vs-canva-enterprise/)
- `edge-tts` is a Python library/CLI that uses Microsoft Edge's online text-to-speech service, with no API key; it is an unofficial wrapper, not a contracted TTS API. [edge-tts GitHub](https://github.com/rany2/edge-tts)
- Free/open-source local alternatives worth prototyping: Piper (fast local neural TTS), Kokoro (local TTS models), and faster-whisper/Whisper for word-level caption timestamps. [Piper](https://github.com/OHF-Voice/piper1-gpl); [Kokoro](https://github.com/hexgrad/kokoro); [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
- Playwright is an open-source browser automation library suitable for headless screenshots from local HTML/CSS templates. [Playwright](https://playwright.dev/)

### Inferences: cost per 100–300 Reels/month

Assumptions (not vendor quotes): one Reel = **45–60 seconds**, 1080×1920, 30 fps, narration of **800–1,000 characters**, rendered once. 300 Reels ≈ 225–300 render-minutes. "Local" means rendering on the operator's PC using Remotion/FFmpeg, so cash cost is $0 apart from electricity and time.

| Cost component | 100 Reels/month | 300 Reels/month | Notes |
|---|---:|---:|---|
| Local render (Remotion + FFmpeg) | $0 | $0 | Solo operator qualifies for free Remotion license; requires Node/Chromium/FFmpeg and PC uptime |
| Shotstack | **$15** pay-as-you-go (100 × 45s = 75 min at 20¢/min) or **$39** Starter | **$39** if ≤250 min (45s each); **$99** if 60s each (300 min) | Starter covers 250 min; pay-as-you-go is 50 min for $10 |
| JSON2Video | **$49.95** (Professional, up to 200 min; Hobby's 50 min is too small at 45–60s/Reel) | **$99.95** (Startup, up to 500 min) or Professional + top-up | TTS voices are included per plan, but external services may add cost |
| Creatomate | **$45** (Essential; 2,000 credits) | **~$108** (Growth; 10,000 credits) | Page's 289-Shorts example is 30s/720p; 60s/1080p likely uses more credits, so 300 at 60s/1080p likely needs Growth or higher |
| TTS — ElevenLabs Creator $22 | Fits with full-credit models: 100 × 1,000 = 100k < 121k credits | Fits with Turbo/Flash at ~800 chars: 300 × 800 × 0.5 = 120k credits | Full-credit v3/v4 at 300 × 1,000 chars needs Pro ($99) or fewer characters |
| TTS — OpenAI `tts-1` / `tts-1-hd` | $1.50 / $3.00 (100k chars) | $4.50 / $9.00 (300k chars) | `tts-1` is the budget option |
| TTS — local Piper/Kokoro | $0 | $0 | CPU/GPU time only; voice quality and model licenses vary |
| Captions — OpenAI Whisper API | $0.60 (if 60s each) | $1.80 | Local Whisper or script-derived timing avoids this |
| News cards/carousels — Playwright | $0 | $0 | Free tooling; cost is dev time and design |
| Canva Bulk Create (manual/assisted) | ~$18/mo Pro (US monthly list) | ~$18/mo Pro | Convenient for manual-first static cards; not an automated pipeline by itself |

**Practical readings of the table:**
- **100 Reels/month:** Shotstack Starter ($39) + ElevenLabs Creator ($22) + OpenAI TTS alternative ($1.50–$3) + Whisper ($0.60) gives a cloud-rendered, premium-voice pipeline around **$45–$65/month** before LLM/storage; local Remotion drops rendering to $0, leaving mainly TTS.
- **300 Reels/month:** Shotstack Pro ($99, 300×60s) + ElevenLabs Creator ($22, short Turbo/Flash scripts) or OpenAI `tts-1` ($4.50) + Whisper ($1.80) gives roughly **$105–$125/month** cloud-rendered. A local Remotion stack with OpenAI TTS is under **$10/month** in tooling cash cost; with ElevenLabs Creator, ~$22/month. JSON2Video Startup ($99.95) is comparable to Shotstack Pro; Creatomate Growth ($108) is comparable only if its credit math holds for 1080p/60s.
- **Quality:** HTML/CSS → Playwright produces crisp, brand-consistent news cards and carousels but needs typography/overflow testing (long words, 1080×1350 safe margins, alt text). Remotion gives animated text, progress bars, scene transitions and word-synced captions; local renders of 300 videos can take hours, so batch overnight. Managed APIs (Shotstack/JSON2Video/Creatomate) save ops time and add templates/webhooks, but impose credit accounting and outbound data sharing.
- **Licensing:** Remotion free tier covers a solo operator/≤3-person company. FFmpeg is free but check GPL build implications if redistributing software. Use only fonts, music, icons and stock images you are licensed to use commercially. Do not use publisher photos or article screenshots merely with a credit; attribution is not a license. `edge-tts` is fine for experiments, but its unofficial status makes it a poor production dependency for a commercial account.
- **Recommended asset stack:** local HTML/CSS + Playwright for cards/carousels; local Remotion + FFmpeg for Reels; ElevenLabs Creator for voice once quality matters; start with OpenAI TTS or a local model during validation. Use Shotstack Starter/Pro as the fallback if the PC cannot stay awake or render times block publishing.

### Gaps
- Creatomate/JSON2Video exact credit consumption for 1080×1920, 45–60-second video is not published in the pages captured; test one real Reel on each platform before committing to a plan.
- Canva's official pricing page could not be fetched directly (browser-upgrade page); the US$18/month figure is from an indexed official snippet and should be verified in-app. Canva pricing varies materially by country and promotion.
- No listening test was done of TTS voices across news styles; voice quality is subjective and changes with model updates.
- Music licensing for Reels is not resolved here: Instagram's native music library is generally not available through the Content Publishing API; use owned/licensed audio or original voice-only soundtracks unless counsel advises otherwise. Metricool notes some audio may be unavailable via API. [Metricool Help](https://help.metricool.com/schedule-and-post-on-instagram-6b6q5)

## 4. AI drafting, fact-control and editorial safety

### Takeaway
Use LLMs to **compress and format verified source material**, never as the source of facts. Two-stage generation (extract brief → write script from brief) plus strict JSON schemas, visible citations, deterministic banned-phrase checks, near-duplicate detection and 100% human fact review is the minimum viable safety system. Treat every post as a correction risk until proven otherwise.

### Cited Findings
- BBC/EBU's October 2025 study of more than 3,000 AI assistant responses to news questions found **45% had at least one significant issue**, **31% had serious sourcing problems**, and **20% contained major accuracy issues including hallucinated details and outdated information**. [BBC Media Centre](https://www.bbc.co.uk/mediacentre/2025/new-ebu-research-ai-assistants-news-content)
- OpenAI researchers argue in "Why Language Models Hallucinate" that models guess when uncertain because training and evaluation reward confident answers rather than abstention; hallucinations persist in state-of-the-art systems. [OpenAI research paper (arXiv 2509.04664)](https://arxiv.org/abs/2509.04664)
- Gemini Developer API has a free tier and a paid tier; the free tier's content is used to improve Google's products, while paid-tier content is not. Example paid standard rates: Gemini 4 Hydrogen **$1.50 input / $7.50 output per 1M tokens**; Gemini 4 Neon $3/$15; Gemini 4 Carbon $4/$20. Batch tier is half the standard token price. [Gemini API Pricing](https://ai.google.dev/gemini-api/docs/pricing)
- OpenAI standard text rates: `gpt-6-luna` **$0.10 input / $0.50 output per 1M tokens**; `gpt-6.1-terra` **$1/$5**; `gpt-6.3-astra` **$8/$40**. `text-embedding-3-small` is **$0.02 per 1M input tokens**. [OpenAI API Pricing](https://developers.openai.com/api/docs/pricing.md)
- Meta's AI disclosure rules (effective 2 December 2026) require labels for realistic AI-generated images/video and realistic-sounding audio, and say correctly labeled content is not penalized for carrying the label. [Instagram Creators](https://creators.instagram.com/blog/evolving-our-approach-to-labeling-ai-generated-content)
- Metricool's guide says Instagram limits posts/Reels to five hashtags and recommends fewer targeted hashtags. [Metricool Help](https://help.metricool.com/schedule-and-post-on-instagram-6b6q5)

### Inferences: drafting cost at 300 stories/month
Assume each story uses **3,000 input tokens + 1,500 output tokens** for one drafting call; 300 stories = 0.9M input + 0.45M output tokens. Multiply by 2–3 if you add extraction, verification and regeneration calls.

| Model (standard tier) | One pass at 300 stories | With ~2.5× calls (extract + write + verify) |
|---|---:|---:|
| OpenAI `gpt-6-luna` | $0.32 | ~$0.80 |
| OpenAI `gpt-6.1-terra` | $3.15 | ~$8 |
| Gemini 4 Hydrogen | $4.73 | ~$12 |
| OpenAI `gpt-6.3-astra` | $25.20 | ~$63 |

Embedding 300 stories at ~2,000 tokens each for dedupe/clustering is 0.6M tokens ≈ **$0.012/month** with `text-embedding-3-small`. LLM cost is therefore trivial compared with render/TTS at this scale; the real cost is verification time. Use the cheapest model that reliably obeys the JSON schema, and reserve a stronger model only for edge cases or verification.

**Recommended drafting workflow:**
1. **Retrieve, don't recall.** Pass the LLM the article text/quote excerpts and metadata, not just a headline. Require the output to mark unsupported claims `"UNKNOWN"` and to include `source_quote` + `source_url` for every fact.
2. **Two-call structure.** Call A extracts `facts[]` with exact quotes and a confidence label. Deterministically verify each quote appears in the fetched text. Call B writes the script/caption using only `facts[]`. Reject output that introduces a number, name, date or entity absent from the brief.
3. **Strict schema.** Use JSON Schema/function calling: `hook`, `beats[]` (with `text`, `source_fact_ids`), `caption`, `hashtags[3–5]`, `alt_text`, `ai_disclosure`, `uncertainty_notes`. Validate before asset generation.
4. **Attribution in the artifact.** Card footer and caption show source name and primary URL. For Instagram captions, URLs are not clickable; also place the link in the bio/link-in-bio or first comment if that is part of your account workflow.
5. **Hashtags.** 3–5 specific topical tags, no generic tag walls, no repeated identical tag sets on every post. Keep caption under 2,200 characters.

**Fact-check checklist (human, per post):**
- [ ] Headline and hook are supported by the primary source and are not misleading or clickbait.
- [ ] Every number, name, date, version, company and location matches the source text.
- [ ] Quotes are exact, attributed, and not stitched from separate statements.
- [ ] The post distinguishes confirmed facts from rumors, leaks, predictions and "according to X."
- [ ] The primary source URL works and is the original source, not only an aggregator.
- [ ] The story is not already covered in the last N posts or by a near-duplicate cluster.
- [ ] Visuals/text do not imply an endorsement, real photo, or event that did not occur.
- [ ] AI disclosure checked (especially realistic voice or imagery); source credit present.
- [ ] No banned clickbait or unverified absolute claims ("everyone," "guaranteed," "just leaked," "shocking truth").
- [ ] Rights exist for all images, fonts, music and footage used.

**Style guide and clickbait control (versioned in DB):**
- Voice: calm, specific, explanatory; prefer "what happened / why it matters / what's next."
- Banned phrases (starting list): "You won't believe," "This changes everything," "Nobody is talking about," "The AI apocalypse is here," "Just leaked," "Guaranteed," "100%," "Shocking truth," "They don't want you to know." Expand from corrections.
- Required framing: source name, date, and a short "why it matters" line written or edited by the human.
- Headline rules: no claims not in the brief; no questions whose answer is not in the source; avoid "BREAKING" unless verified by a primary source within the freshness window.

**Duplicate and originality control:**
- Detect duplicates at source level (canonical URL/hash), story level (cosine similarity of embeddings; threshold tuned to your data), and output level (normalized caption shingles + hashtag set).
- Track `last_covered_at` per entity/topic; block or require manual reason if the same angle was published within 14–30 days.
- Add original value in the post itself: synthesis, context, a comparison or "what to watch," custom graphics and source annotation. Avoid reposting article screenshots or rewriting one article without adding perspective; this is what Instagram's originality policy targets. [Instagram Creators](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram)

**Corrections workflow:**
- Log corrections in `state_transitions` and a `corrections` table (add if needed): `publication_id`, `severity`, `what_was_wrong`, `fixed_how`, `approved_by`, `timestamp`.
- For material errors: pause all publishing, correct/delete the post via native app or API if the current endpoint supports it, post a correction or update the caption/comment with equal prominence, and require a second reviewer before resuming.
- For minor errors (typo, non-material date): edit if possible, note in log, update checklist/style rules if systemic.
- Add the failed claim pattern to verification tests and monitor comments/DMs for correction reports.

### Gaps
- No LLM-as-judge setup guarantees truth; quoted-source verification and human review reduce but do not eliminate hallucination risk.
- FCC-style "AI label neutral" statement is Meta policy; audience reaction to labels for a news brand is unknown.
- Cost estimates exclude automatic web search/grounding fees (Gemini charges $14 per 1,000 search requests after 5,000 free/month on Gemini 3+ models) and any human fact-check labor.

## 5. Scheduling and publishing tools

### Takeaway
If you are building a custom pipeline anyway, **publish directly through Meta's official API** and use **Meta Business Suite ($0)** for the manual-first phase. Paid schedulers are worth paying for only when you want their calendar, inbox, analytics and built-in approval UI instead of building one; among them, **Buffer Essentials/Team** and **Later Growth** are the leanest paths to built-in approvals, while Hootsuite is overkill for a solo account.

### Cited Findings
- **Meta Business Suite** is Meta's free first-party tool to create/schedule posts, stories and ads and view insights across Facebook and Instagram. [Meta Business Suite](https://www.facebook.com/business/tools/meta-business-suite)
- **Later**: Starter **$18.75/month billed annually** (25% off; $25 list monthly), 1 social set / 1 user / 30 scheduled posts per profile per month; Growth **$37.50/month annual** ($50 monthly), 2 users, 180 posts/profile, internal/external approval workflow; Scale **$82.50/month annual** ($110 monthly), unlimited posts. Auto Publish works for Instagram business and creator accounts. [Later Pricing](https://later.com/pricing/)
- **Buffer**: Free **$0** (3 channels, 10 scheduled posts per channel at a time, API access). Essentials **$6/channel/month monthly** ($5 billed yearly); Team **$12/channel/month monthly** ($10 yearly) adds approval workflows, access controls and unlimited team members. Instagram business and creator accounts support automatic publishing; API access is included on all plans. [Buffer Pricing](https://buffer.com/pricing.md)
- **Metricool**: Free **$0** (1 brand, 20 scheduled posts/month, 30 days analytics); Starter from **$20/month billed annually or $25 monthly (USD)**; Advanced from **$53/month annual or $67 monthly**, adding the post approval system and team/client management. Prices vary by currency/region and exclude VAT. Metricool's help center confirms auto-publishing of Instagram posts, Reels, Trial Reels and Stories for business/creator accounts and compatibility with API limits. [Metricool Pricing](https://www.metricool.com/en/pricing); [Metricool Help](https://help.metricool.com/schedule-and-post-on-instagram-6b6q5)
- **Hootsuite**: Essentials **$69/month annual or $99 monthly** (1 user, 5 accounts); Standard **$99/month annual or $149 monthly per user**; Advanced **$399/month annual or $499 monthly per user**, where post approval workflows appear. Prices exclude taxes. [Hootsuite Plans](https://www.hootsuite.com/plans)
- **n8n + official API**: n8n Cloud Starter is **€20/month annual** (2,500 executions) and Pro **€50/month annual** (10,000 executions); self-hosted Community is free. The Instagram publishing API itself has no listed per-post fee in Meta's docs; costs are engineering, media hosting and any automation platform. [n8n Pricing](https://n8n.io/pricing/); [Meta Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)

### Inferences: comparison

| Tool | Official API route? | 2026 cost for 1 Instagram account | Built-in approvals | Best use in this project |
|---|---|---|---|---|
| Meta Business Suite | First-party Meta tool (not a third-party API client) | $0 | Limited/native; not a custom approval ledger | Manual-first scheduling; emergency manual posting |
| Buffer | Yes — auto-publish for IG business/creator; API access included | Essentials $6/mo monthly ($5 annual); Team $12/mo monthly ($10 annual) for approvals | Team plan only | Cheapest paid scheduler with approvals; good if you want its calendar/analytics |
| Later | Yes — Auto Publish for IG business/creator | Starter $25/mo ($18.75 annual); Growth $50/mo ($37.50 annual) for approvals | Growth and above | Visual planner with IG-first features; annual discount is 25% |
| Metricool | Yes — auto-publish confirmed in help docs | Free; Starter $25/mo ($20 annual); Advanced $67/mo ($53 annual) for approvals | Advanced only | Best free tier and competitive analytics; approvals require Advanced |
| Hootsuite | Yes for IG business profiles (third-party API integration); some formats/account types may need native confirmation | Essentials $99/mo ($69 annual); Advanced $499/mo ($399 annual) for approvals | Advanced only | Overkill for solo operator; enterprise/social-care teams |
| n8n + official API | Yes — direct Graph API calls from HTTP nodes | n8n Cloud €20–€50/mo annual; self-hosted free + server | Build your own (Telegram/web app) | Best if you standardize on n8n; API credentials and retries are built into workflows |
| Custom Python + official API | Yes — direct Graph API calls | $0 platform fee + storage/LLM/TTS | Build your own (Telegram) | **Best for this custom pipeline**; full control over state, hash-bound approval and retries |

**Decision rule:**
- **Weeks 1–4 (manual-first):** use Meta Business Suite at $0. Validate content, cadence and audience before buying anything.
- **If you want a scheduler instead of custom publishing:** Buffer Team at $10–$12/month for one channel is the cheapest route that includes approval workflows; Later Growth at $37.50–$50/month is nicer for visual planning; Metricool Advanced is the choice only if you also need its analytics/team features.
- **If you build the custom pipeline:** direct API is cheaper and avoids double scheduling. Use a scheduler only as a fallback/backup publishing path or for formats the API cannot do natively (e.g., interactive Stories); never let two systems auto-publish the same slot.
- **Why not a scheduler as the core?** It sits between your approval system and Instagram, adding another state machine, another token/credential to secure, and limits on what metadata (AI label, alt text, source URLs, first comment) can be passed. If your content is generated in your own system, direct API reduces moving parts.

### Gaps
- Hootsuite's current support for Instagram creator accounts and all Reel/carousel options was not verified beyond its published plans and general business-profile API history; test on your account type.
- All scheduler prices are list prices, often promotional/regional; taxes, currency conversion and annual terms change totals.
- Meta API feature parity can change; for example, some audio/sticker/link features still require native manual publishing. [Metricool Help](https://help.metricool.com/schedule-and-post-on-instagram-6b6q5)

## 6. Human-in-the-loop, security and reliability

### Takeaway
Use a **private Telegram bot as the review UI**, with **SQLite as the system of record** and a dedicated `reviews` row bound to the payload hash. Add a two-step release (approve → arm/schedule) and a global kill switch checked immediately before publishing. For a solo operator, "two-key" means two distinct deliberate actions, not true dual control; if genuine two-person control is required, add a second reviewer's Telegram ID to the approval gate.

### Cited Findings
- Telegram Bot API is an HTTPS/JSON interface with methods for sending photos, videos, documents, media groups, inline keyboards and callback queries; bots authenticate with a unique token. [Telegram Bot API](https://core.telegram.org/bots/api)
- Telegram `sendMediaGroup` can send an album of photos/videos, allowing all carousel slides to be previewed in one approval message. [Telegram Bot API: sendMediaGroup](https://core.telegram.org/bots/api#sendmediagroup)
- Meta recommends polling a media container's status once per minute for no more than five minutes, and warns that containers expire after 24 hours. [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
- Media must be public at publishing time; Supabase public buckets serve any file to anyone with its path, so use unguessable object names and delete media after a short retention period. [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing); [Supabase Storage access control](https://supabase.com/docs/guides/storage/security/access-control)
- API access is permissioned; Instagram Terms prohibit automated access without express permission. [Instagram Terms of Use](https://help.instagram.com/581066165581870)

### Inferences: approval UI options

| UI | Preview quality | Security/ops notes | Verdict |
|---|---|---|---|
| **Telegram private bot** | Excellent: album for carousel, video for Reel, text for caption/script, inline buttons | Token in credential store; restrict to one chat ID and reviewer user ID; long polling avoids inbound ports; callback data must contain an opaque approval ID/nonce, never trusted content | **Recommended** for solo + coding help |
| Slack | Good: images/video, interactive buttons, threads | More expensive/complex workspace setup; good if already used by a team | Good for small teams already on Slack |
| WhatsApp Business Cloud API | Good media support, but template/24-hour-window and Meta app setup add friction | More setup and policy surface; not worth it for an approval bot | Not recommended for MVP |
| Notion | Good written context, poor for binding exact assets/hash and atomic decisions | Page edits are easy; buttons require integrations; no row lock | Editorial calendar/style guide only |
| Google Sheets | Basic: links to preview files, checkboxes | Familiar, but no locking, weak audit trail, easy accidental edits | Status dashboard only |
| Custom web review page | Best UX and strongest two-person auth if built | Extra hosting/auth/build effort; worth it only at scale | Phase 3+ optional |

**Approval UX that reduces mistakes:**
- One message per content pack: header (`story`, `format`, `source count`, `scheduled slot`, `AI label`), carousel album or Reel video, caption in full, script for Reels, checklist buttons and "Open source" links.
- Inline buttons: **Approve & schedule**, **Request changes**, **Reject**, **Open preview**, **Pause all publishing**. For the "Approve" action, require one confirmation step on the same screen; store `callback_query.from.id`, chat ID, timestamp and approval nonce.
- Telegram approvals are processed idempotently: first valid click for `(approval_id, payload_hash)` wins; later clicks are rejected and the message is edited to show the recorded decision.
- A "pending approvals" digest is sent once daily if items await review; stale items auto-expire.

**Two-key publishing and kill switch:**
- **Key 1:** reviewer approves the exact payload hash. **Key 2:** reviewer arms/schedules the slot (or confirms at publish time). If only one person is involved, this prevents accidental single-click publishing; it does not prevent a malicious solo operator.
- **Global kill switch:** `system_flags.publish_enabled=false`. Check it at the start of the publish worker, immediately before `media_publish`, and optionally via a local `PAUSE` file. Expose only `/pause` and `/resume` to the owner's verified Telegram user ID. Automatically pause on: any policy/permission error, 3 consecutive failed publications, quota usage reaching your self-imposed daily cap, data-integrity failure, or token expiry within 7 days.
- **Dry run:** a `DRY_RUN=true` flag creates containers and logs them but never calls `media_publish`; use it for onboarding and after any code change.
- **Daily caps:** config values such as `max_posts_per_day=2` and `min_gap_minutes=60`, enforced in code before calling Meta, independent of Meta's quota.

**Token and secret handling:**
- Store Meta app secret, long-lived IG token, Telegram bot token, LLM/TTS keys, Supabase service key in Windows Credential Manager or a `.env` not in git; for cloud use Supabase secrets/Edge Function secrets or a managed secret manager.
- Never put the Meta token in a caption, browser URL, Telegram message, spreadsheet cell, GitHub repo or log line. Redact `access_token`, `Authorization` and app secret from logs and error reports.
- Refresh the long-lived Meta token well before day 60 (e.g., weekly refresh or at T-14); alert at T-14, T-7 and T-1 days. If the token is issued in the App Dashboard and cannot be refreshed automatically, schedule a manual refresh reminder.
- Lock down Supabase RLS and use a service-role key only on the local machine; make the media bucket path unguessable and delete old media.

**Failure and retry matrix (recommended):**

| Failure class | Examples | Action |
|---|---|---|
| Transient network / 5xx / 429 | Timeout, connection reset, HTTP 429, 500–599 | Exponential backoff with jitter (e.g., 1, 5, 15, 60, 240 min), max 5 attempts; honor `Retry-After` if present |
| Ambiguous publish outcome | `media_publish` request timed out after sending | Do **not** blind-retry. Reconcile via container status, recent media list or permalink lookup; if still unknown, pause item and alert human |
| Container processing timeout | Video stuck `IN_PROGRESS` | Re-poll with backoff up to 5–10 min, then mark retryable; recreate container at most twice if still within approved freshness window |
| Container `ERROR` / `EXPIRED` | Bad video codec, expired container, unreachable URL | Mark retryable for one diagnostic re-create only if cause is fixable (e.g., re-upload); otherwise fail permanently and notify |
| Auth / permission | 401/403, token expired, missing `instagram_content_publish` | Pause queue; run token refresh or re-auth; alert owner; no automatic retry loop |
| Validation / policy | Caption rejected, unsupported media, spam/policy block, bad aspect ratio | Fail permanently; show full error to reviewer; do not retry same payload |
| Quota / rate limit | `content_publishing_limit` near cap, code 9/429 | Defer to next slot; lower self-imposed caps; never remove limits to force through |

**Logging, backups and monitoring:**
- Structured JSON logs with correlation ID (`content_pack_id`, `publication_id`, `attempt_no`); separate append-only `state_transitions` table; never log secrets or full signed URLs.
- SQLite online backup daily to an encrypted external drive and/or private cloud bucket; export style guide, source list and system flags weekly. Test restore monthly and after schema changes.
- Retain source snapshots (title, URL, quote text, fetched_at) so a correction investigation can reconstruct exactly what the LLM saw.
- Alert on: no heartbeat in 60 minutes, token expiry window, failed task exit, rejected review, publish result unknown, quota threshold, or account status warning.
- Run a monthly kill-switch drill and a quarterly restore drill.

### Gaps
- Telegram is a third-party processor; a private bot/chat still depends on Telegram availability and account security (2FA, session hygiene). For a full privacy review, a self-hosted web approval page may be preferable.
- True two-person approval is impossible with one operator; the design above provides deliberate two-step release, not separation of duties.
- The exact Graph API error codes for every validation/policy case were not enumerated; map them from live responses before enabling automated handling.

## 7. Phased rollout and success metrics

### Takeaway
Spend **2–4 weeks manual-first**, then add assisted drafting, then auto-generated assets with mandatory approval, and only after several clean weeks consider limited auto-publish for low-risk formats. Gate each phase on **factual accuracy, on-time publishing, human review time and account health**, not on output volume.

### Cited Findings
- Instagram's originality policy (photos/carousels added 30 April 2026) makes accounts primarily posting unoriginal content ineligible for recommendations. [Instagram Creators](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram)
- Unlabeled realistic AI content and repeat offenders can lose recommendation eligibility; correctly labeled AI content is not penalized for the label itself. [Instagram Creators](https://creators.instagram.com/blog/evolving-our-approach-to-labeling-ai-generated-content)
- Meta's Spam policy targets very high-frequency posting and repetitive content, even at lower frequencies when other inauthentic signals exist. [Meta: Spam](https://transparency.meta.com/policies/community-standards/spam)
- Meta's API allows far more posts than a safe editorial cadence; its docs tell apps to enforce their own publishing rate limits. [Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)

### Inferences: 12-week phased plan and gates

| Phase | Duration | What runs | What the human does | Exit metrics (proposed; calibrate to baseline) |
|---|---|---|---|---|
| **0. Manual-first** | Weeks 1–2 (optionally 4) | No automation except a source reading list and a simple content calendar | Research, write, design in Canva/HTML, publish manually via Meta Business Suite or native app; record production time and engagement | Publish ≥4 posts/week for 2 consecutive weeks; 0 material factual errors in self-audit; baseline saves/shares/reach and median production time per post recorded; style guide v1 written |
| **1. Assisted drafting** | Weeks 3–4 | Ingestion, dedupe/rank, source library, LLM brief + caption/script drafts in a review queue; human creates/publishes assets | Fact-check every draft, edit copy, design/produce assets, schedule/publish via Meta Business Suite | ≥80% of drafts approved after ≤15 minutes of edits; duplicate coverage <2% of published posts; time per post down ≥40% vs baseline; 0 material errors across all published posts |
| **2. Auto assets + manual approval** | Weeks 5–8 | Auto-generate cards/carousels and Reels; Telegram approval; direct API scheduling and publishing (dry run first, then live) | Approve/reject each item with checklist; review previews; monitor alerts | ≥95% asset render success; ≥98% of approved items publish without manual intervention; ≥95% on-time publishing; median approval time <10 minutes; 0 policy strikes/warnings; engagement (saves/shares per reach) no worse than baseline by more than 10% |
| **3. Limited auto-publish for low-risk formats** | Weeks 9–12 | Only low-risk, tightly templated formats (e.g., text-only "paper/benchmark" cards or quote-free data cards from whitelisted primary sources) may auto-publish after passing deterministic checks and a "pre-approved batch" action; Reels, rumors, layoffs, safety/legal/political stories remain individually reviewed | Review dashboard and exceptions; spot-audit 25–50% of auto-published items initially, tapering to 10%; operate kill switch | 4+ consecutive weeks with 0 material errors and 0 corrections; 0 policy/account warnings; 100% of auto-published items have verified source URL and AI flag if needed; human review time per auto item <3 minutes; error rate in spot audits <1% with no severe errors; kill-switch drill completed |
| **Stop/go rule** | Any phase | Pause publishing and return to prior phase on any material factual error, policy warning, account-status restriction, repeated ambiguous publish outcomes, or token compromise | — | Resume only after root-cause fix, style/checklist update and a clean dry-run cycle |

**How to measure success without vanity metrics:**
- **Trust/accuracy:** corrections per 100 posts; material-error rate (target 0); percentage of published items with a working primary-source citation; spot-audit error rate.
- **Process reliability:** render success rate, publish success rate, retry rate, median approval-to-publish time, on-time rate, stale/expired approval count, alert-to-acknowledgment time.
- **Audience quality:** saves + shares per 1,000 reach; follows per 1,000 reach; comments that add information vs spam; watch-through/retention for Reels; returning-viewer trend; compare against the manual baseline rather than against unrelated accounts.
- **Operational cost:** human minutes per published post; monthly cash cost per published post; percentage of posts requiring manual rework.

**Why not 300 Reels/month on one account?** Posting 10 Reels/day is far above the 1–2/day cap recommended here and sits much closer to the high-frequency/repetitive behavior Meta's Spam policy describes. Treat 300/month as a development/stress-test or multi-brand planning number; for a single news account, 30–60 posts/month is a more prudent operating range.

### Gaps
- The phase durations and thresholds are proposed operating targets, not benchmarks published by Meta or an industry body.
- There is no public dataset on enforcement rates for AI news accounts; platform enforcement is opaque and can change quickly.

## 8. Indicative monthly costs and dev effort

### Takeaway
The lean MVP should cost **$0–$30/month in cash** and roughly **40–80 hours of development** (less if using a scheduler instead of custom publishing). A 100–300 Reels/month setup with good voice and cloud rendering is roughly **$60–$170/month** plus one-time build effort; local rendering can keep ongoing cash under **$50–$80/month**. Scaled operations with a hosted controller, backups and optional n8n/Supabase Pro land around **$100–$250/month**. Labor, not APIs, dominates total cost.

### Cited Findings (cost anchors used in the estimates)
- n8n Cloud: €20/€50 per month annual for Starter/Pro; self-hosted Community free. [n8n Pricing](https://n8n.io/pricing/)
- Make: Free $0 (1,000 credits); Make Plan $9/month displayed annual (5,000 credits). [Make Pricing](https://www.make.com/en/pricing)
- Supabase Pro: from $25/month; Free $0. [Supabase Pricing](https://supabase.com/pricing)
- Buffer Essentials $5–$6/channel/month; Team $10–$12/channel/month (annual–monthly). [Buffer Pricing](https://buffer.com/pricing.md)
- Later Starter $18.75/month annual ($25 monthly); Growth $37.50 annual ($50 monthly). [Later Pricing](https://later.com/pricing/)
- Shotstack Starter $39/month (250 min), Pro $99/month (750 min). [Shotstack Pricing](https://shotstack.io/pricing/)
- JSON2Video Professional $49.95/month (200 min), Startup $99.95/month (500 min). [JSON2Video Pricing](https://json2video.com/pricing/)
- Creatomate Essential $45/month, Growth $108/month. [Creatomate Pricing](https://creatomate.com/pricing)
- ElevenLabs Creator $22/month (121k credits), Pro $99/month (600k). [ElevenLabs Pricing](https://elevenlabs.io/pricing)
- OpenAI `tts-1` $15/1M chars, Whisper $0.006/min; `gpt-6-luna` $0.10/$0.50 per 1M tokens. [OpenAI API Pricing](https://developers.openai.com/api/docs/pricing.md)
- Gemini 4 Hydrogen $1.50/$7.50 per 1M tokens (paid standard; free tier exists). [Gemini API Pricing](https://ai.google.dev/gemini-api/docs/pricing)
- X API post reads $0.005/resource, optional. [X API Pricing](https://docs.x.com/x-api/getting-started/pricing)

### Inferences: indicative monthly cash costs (excluding operator labor and taxes)

| Scenario | Tooling assumptions | Indicative monthly cash cost |
|---|---|---:|
| **Lean MVP** (manual-first → assisted drafting; 20–30 posts/month, mostly cards/carousels + a few Reels) | Meta Business Suite $0; local Python/SQLite $0; Playwright $0; local Remotion $0; OpenAI TTS or edge-tts $0–$3; Gemini/OpenAI drafting $0–$5; Supabase Free $0 with cleanup (or Pro $25 for stability); Telegram $0 | **$0–$30** (about $25–$40 if Supabase Pro included) |
| **100 Reels/month + 20 carousels, cloud render** | Shotstack Starter $39; ElevenLabs Creator $22 (100k chars); LLM ~$1–$5; Whisper $0.60; Supabase Free or Pro $0–$25; Buffer not needed (direct API) | **~$63–$92** ($88–$92 with Supabase Pro) |
| **100 Reels/month, local render** | Remotion/FFmpeg $0; ElevenLabs Creator $22 or OpenAI TTS $1.50; LLM $1–$5; Supabase Pro $25 (for 100 GB media/stability) | **~$28–$52** |
| **300 Reels/month, cloud render** | Shotstack Pro $99 (300×60s) or Starter $39 if ≤250 min; ElevenLabs Creator $22 (short scripts/Turbo) or OpenAI TTS $4.50; Whisper $1.80; LLM $1–$10; Supabase Pro $25 | **~$89–$158** (use JSON2Video Startup $99.95 instead of Shotstack for similar total; Creatomate Growth $108 may also work) |
| **300 Reels/month, local render** | Remotion/FFmpeg $0; ElevenLabs Creator $22 or OpenAI TTS $4.50; Whisper $0–$1.80; LLM $1–$10; Supabase Pro $25; optional n8n Cloud Pro €50 (~$55) if desired | **~$50–$115** (n8n optional; without it ~$30–$60) |
| **Scaled operations** (300 Reels + 100 carousels, hosted controller, audit/backup, optional X signals) | Cloud render $99–$108; TTS $22–$99; LLM $10–$25; Supabase Pro $25; n8n Cloud Pro €50 (~$55) or VPS (not priced); X API $20–$100; scheduler optional $10–$50 | **~$200–$400+** |

**Dev effort (estimates, not vendor quotes):**

| Build scope | One-time effort | Notes |
|---|---:|---|
| Manual-first playbook + style guide + 3 Canva/HTML templates | 8–16 hours | No code required beyond simple automation; defines quality bar |
| Lean assisted-drafting MVP (ingest, dedupe, brief/draft, simple card + simple Reel, Telegram approval, Meta app/token, dry-run publisher, logs) | **40–80 hours** | Experienced Python dev with coding-agent help; add 10–20 hours for Meta app setup, test account, API quirks and first live posts |
| Production-grade version (robust state machine, carousel templates, TTS/captions, retries/idempotency, analytics, corrections, backups, monitoring, kill switch, docs) | **+60–120 hours** | Total roughly 100–200 hours; cloud render APIs can cut some media/ops work at the cost of monthly fees |
| Scaled/multi-account version (hosted DB/storage, multi-tenant approvals, role separation, usage caps, dashboards) | **+80–200 hours** | Only justified by business demand; consider n8n/Supabase hosted services |

**Cost-control rules:**
- Set hard monthly spend caps with every vendor (OpenAI, Gemini, X API, Apify, ElevenLabs, Shotstack/JSON2Video/Creatomate); Apify's usage limits default to included credit and services pause at the limit, which is a useful pattern to emulate. [Apify Pricing](https://apify.com/pricing)
- Render a single test Reel per service before buying a monthly plan; compare 1080p/60s credit consumption, not 720p/30s marketing examples.
- Keep the public media bucket short-retention (delete after 7–30 days) to stay inside storage/egress quotas; remember Supabase Pro includes 100 GB storage and 250 GB egress, with overage at $0.0213/GB storage and $0.09/GB egress. [Supabase Pricing](https://supabase.com/pricing)
- Use local rendering and free tiers for the first 30 days; upgrade TTS/render only when approval and reliability metrics are green.

### Gaps
- VPS, electricity, domain, business email, stock/music licensing and human labor costs are not included; operator time dominates.
- Currency conversions are approximate and not hedged; EU prices (n8n) exclude VAT and vary by billing country.
- Apify and X were treated as optional signal/collection tools; no crawling of Instagram or X is recommended, so their costs only matter if used for legitimate supplementary data.

## 9. Source register (all accessed 24 December 2026)

**Platform rules and official APIs**
- Meta — Instagram Platform overview: https://developers.facebook.com/documentation/instagram-platform/overview
- Meta — Content Publishing: https://developers.facebook.com/documentation/instagram-platform/content-publishing
- Meta — IG User Media Publish: https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media_publish.md
- Meta — IG User Content Publishing Limit: https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit
- Meta — Business Login for Instagram: https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/business-login
- Meta Business Suite: https://www.facebook.com/business/tools/meta-business-suite
- Instagram Terms of Use: https://help.instagram.com/581066165581870
- Meta Transparency Center — Spam: https://transparency.meta.com/policies/community-standards/spam
- Meta Transparency Center — AI-Generated Media: https://transparency.meta.com/enforcement/taking-action/transparency-for-ai-generated-media
- Instagram Creators — Rewarding original creators (30 Apr 2026): https://creators.instagram.com/blog/rewarding-original-creators-on-instagram
- Instagram Creators — Evolving AI labelling (2 Dec 2026): https://creators.instagram.com/blog/evolving-our-approach-to-labeling-ai-generated-content
- TechCrunch — Instagram cracks down on undisclosed realistic AI content (2 Dec 2026): https://techcrunch.com/2026/12/02/instagram-cracks-down-on-undisclosed-realistic-ai-generated-content
- Telegram Bot API: https://core.telegram.org/bots/api

**Automation, data and hosting**
- n8n Pricing: https://n8n.io/pricing/
- n8n Docs — Host n8n: https://docs.n8n.io/deploy/host-n8n
- n8n Help Center — License FAQ: https://support.n8n.io/article/can-i-use-your-license-for-my-use-case
- Make Pricing: https://www.make.com/en/pricing
- Supabase Pricing: https://supabase.com/pricing
- Supabase Docs — Storage access control: https://supabase.com/docs/guides/storage/security/access-control
- GitHub Docs — Events that trigger workflows: https://docs.github.com/en/actions/reference/events-that-trigger-workflows#schedule
- APIFY Pricing: https://apify.com/pricing
- X API pricing: https://docs.x.com/x-api/getting-started/pricing
- HN Algolia API: https://hn.algolia.com/api
- arXiv API: https://info.arxiv.org/help/api/index.html

**Schedulers / publishing tools**
- Later Pricing: https://later.com/pricing/
- Buffer Pricing (machine-readable): https://buffer.com/pricing.md
- Metricool Pricing: https://www.metricool.com/en/pricing
- Metricool Help — Schedule and post on Instagram: https://help.metricool.com/schedule-and-post-on-instagram-6b6q5
- Hootsuite Plans: https://www.hootsuite.com/plans
- Hootsuite press release — scheduling/publishing for Instagram Business profiles: https://www.hootsuite.com/newsroom/press-releases/hootsuite-announces-scheduling-and-publishing-for-instagram

**Asset generation and AI**
- Remotion Pricing: https://www.remotion.dev/pricing
- Playwright: https://playwright.dev/
- FFmpeg Legal: https://ffmpeg.org/legal.html
- JSON2Video Pricing: https://json2video.com/pricing/
- Creatomate Pricing: https://creatomate.com/pricing
- Shotstack Pricing: https://shotstack.io/pricing/
- ElevenLabs Pricing: https://elevenlabs.io/pricing
- OpenAI API Pricing: https://developers.openai.com/api/docs/pricing.md
- Gemini API Pricing: https://ai.google.dev/gemini-api/docs/pricing
- edge-tts GitHub: https://github.com/rany2/edge-tts
- Piper: https://github.com/OHF-Voice/piper1-gpl
- Kokoro: https://github.com/hexgrad/kokoro
- faster-whisper: https://github.com/SYSTRAN/faster-whisper
- Canva Pricing: https://www.canva.com/pricing/
- Canva Learn — Pro vs Business/Enterprise: https://www.canva.com/learn/canva-pro-vs-canva-enterprise/
- BBC Media Centre — EBU/BBC AI news accuracy study (22 Oct 2025): https://www.bbc.co.uk/mediacentre/2025/new-ebu-research-ai-assistants-news-content
- OpenAI — Why Language Models Hallucinate: https://arxiv.org/abs/2509.04664
