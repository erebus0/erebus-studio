# Publish AI news safely through Meta's official API

**Bottom line:** You can automate 90–95% of an AI-news Instagram page with no paid API and without risking a ban — but only through Meta's free, official Instagram Content Publishing API, with a human approving every post. Fully hands-off bots built on browser scripts, private mobile APIs or scrapers are not ban-safe: Instagram's Terms prohibit automated access "without our express permission … regardless of whether such automated access … is undertaken while logged-in" ([Instagram Terms of Use](https://help.instagram.com/581066165581870)). The official API publishes images, carousels and Reels to your own Business or Creator account using an OAuth token, not a password, and a solo creator can run it in Development mode with Standard Access — no App Review, no Business Verification, no paid tier ([Meta: Get started](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started)). It cannot play trending music, apply filters, add Story stickers or per-slide captions, read other accounts or run engagement ([Meta: Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)). Below: a local-first pipeline, sourcing and content playbooks, costs, a 30/60/90-day rollout and the decisions I need from you. General research, not legal advice.

> **TL;DR**
> - **Recommendation:** official API + human-approved, local-first pipeline — Python jobs on your PC, SQLite, Playwright cards, Remotion Reels, a Telegram approval bot, direct publishing via Meta's API.
> - **Automated:** sourcing, dedupe, ranking, briefing, drafting, rendering, publishing, analytics. **Human:** a 5–10 minute approval per post, plus music, stickers, comments/DMs and corrections.
> - **Not browser or private-API bots:** prohibited, detected by behaviour, brittle and account-threatening. Being logged in is not permission. On X/Twitter, use human Lists, notifications and bookmarks or a tiny pay-per-use API budget — never Nitter, cookie bridges or scrapers.
> - **"Memewars"** could not be verified as an AI-news Instagram page; send the handle.
> - **Cost:** $0–$30/month for the lean MVP, roughly $5–$55 at normal cadence; **40–80 build hours**. **The real risk is content, not publishing:** originality, copyright, AI labelling and repetitive posts.

**Labels:** **[Official]** = primary documentation; **[Vendor data]** = tool-company study; **[Third-party]** = reporting or vendor help; **[Unverified]** = not confirmed by a primary source; **[Inference]** = my judgment. URLs accessed **24 December 2026**; conflicts flagged in place.

---

## 1. Executive answer: 90–95% automated, 100% human-approved

**Build the "official API + human-approved local-first pipeline."** On your Windows PC, an AI coding agent builds a small system that collects and clusters AI news from free feeds, has an LLM write a citation-bound brief and then a caption and script, renders 1080×1350 JPEG cards/carousels and 1080×1920 MP4 Reels from templates, and sends each finished post to a private Telegram chat. You approve it in 5–10 minutes; the pipeline schedules and publishes it through Meta's API. At 5–7 posts a week, everything except that approval is automatic — hence 90–95%, and far less in manual-first weeks. Meta publishes no per-call API price but does "not guarantee that Platform will always be free" ([Meta Platform Terms §11.f](https://developers.facebook.com/terms/dfc_platform_terms/)).

**What the API can do [Official]:** publish **single JPEGs, carousels, Reels (3 s–15 min) and Stories** with 2,200-character captions, **alt text**, up to **3 collaborators**, **Trial Reels** and an **AI info label** (`is_ai_generated=true`); delete media; read insights with permission ([IG User Media](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media); [changelog](https://developers.facebook.com/documentation/instagram-platform/changelog)). For your own account, **Development mode with Standard Access** and your account as an Instagram Tester are enough — **no App Review, Business Verification or Live mode** ([Get started](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started)). It publishes **on demand**; scheduling lives in your pipeline or Meta Business Suite.

**What it cannot do:** trending or licensed music (original audio only; the 2026 Audio API adds Sound Collection tracks for Facebook Login apps only); filters, effects, auto-captions, Story stickers; product tags on Instagram Login; Reels in carousels; per-slide carousel captions; editing published posts; grid crop; GIFs; reading other accounts at scale; unsolicited DMs; mass liking, following or commenting ([Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing); [Metricool](https://help.metricool.com/api-limitations-per-social-network-n7zlr)).

**Why not automate the browser you already use?** Browser access is the opposite of authorization.

1. **Prohibited.** Instagram bans automated access "regardless of whether … logged-in" ([Terms](https://help.instagram.com/581066165581870)); its Help Center lists automating access and using "an app or service to interact with Instagram in unauthorized ways" as scraping-restriction reasons ([Help](https://help.instagram.com/740480200552298)).
2. **Detected by behaviour.** Instagram restricts "very high frequencies" and lower-frequency accounts showing "repetitive content" or "signals of inauthenticity" ([Spam policy](https://transparency.meta.com/policies/community-standards/spam)); scripts posting on a clock are what classifiers catch.
3. **The whole asset is at risk.** Outcomes run from removed engagement and feature limits to disablement or termination ([Help](https://help.instagram.com/263751177667145); [§7.e](https://developers.facebook.com/terms/dfc_platform_terms/)); one event costs the handle, followers and history.
4. **Brittle and pointless.** The API already does all a news page needs; browser scripts break with UI changes, hit checkpoints and need a stored password or cookie. The same applies to scripting x.com (Section 5).

---

## 2. What "safe automation" actually means

Safe automation passes **three gates**: **authorised access** (Meta's OAuth-token API, never a password, copied session cookie or emulated app), **authentic behaviour** (human-scale volume — I recommend **1–2 posts a day maximum** — varied templates) and **compliant content** (own words and graphics, no unlicensed media, realistic AI disclosed, no engagement bait). Most creators watch gate one and fail gate three: **the API does not immunise you from content enforcement**, and a bot posting one template 50 times a day still triggers "repetitive content" indicators ([Spam policy](https://transparency.meta.com/policies/community-standards/spam)).

| Approach | Status | What can happen | Verdict |
|---|---|---|---|
| **Official Content Publishing API** (Unified Login, own account) | **Allowed** [Official] | Content rules still apply; automation authorised | **Primary recommendation** |
| **Meta Business Suite / Instagram app scheduler** | **Allowed** [Official] | Lowest operational risk | Manual-first phase; fallback |
| **Third-party schedulers** (Later, Buffer, Metricool, Hootsuite) | **Allowed**: same API + notification fallback | Same as API; extra vendor | Fine; unneeded here |
| **Browser automation on Instagram** (Playwright/Selenium, logged-in session) | **Prohibited**: automated access without permission, "regardless of … logged-in" [Official] | Scraping restriction, feature limits, disablement | **Reject** |
| **Private mobile APIs** ("instagrapi", `sessionid` cookies) | **Prohibited**; equals password sharing [Official] | Checkpoints, removed engagement, disablement | **Reject** |
| **Scraping Instagram profiles, posts or comments** | **Prohibited** [Official] | Restriction; legal exposure | **Reject** |
| **Engagement automation** (auto-like/follow/comment, pods, bought followers, "comment YES") | **Prohibited** by Spam and Inauthentic Behavior policies [Official] | Removed engagement, limits, disablement | **Reject** |
| **Password-sharing bots; same-IP multi-account, proxies, anti-detect browsers** | Password sharing **prohibited** [Official]; no official rule on same-IP accounts **[Unverified]**; evasion contradicts the terms in spirit | Termination risk; unpredictable | **Reject** |
| **X:** Nitter/XCancel, RSSHub `auth_token`, "X to RSS", Apify X scrapers, scripting x.com | **Prohibited** by X Terms, Automation Rules, Developer Guidelines [Official] | Suspension, cease-and-desist, litigation | **Reject**; use manual Lists or the official API |

And **the API grants no grace on content**: originality and AI-labelling rules apply however a post was published.

---

## 3. The recommended system end-to-end

**Design principle:** a **stateful, idempotent approval system**, not a chain of prompts: every item has a status, every approval is bound to the exact content reviewed, and a kill switch is checked immediately before publishing. The PC is the control plane; the only external calls are the Meta API and a short-lived public media URL.

```
 SOURCES                     LOCAL PC (Python + SQLite + Task Scheduler)                        META / INSTAGRAM
 +---------------------+     +-----------------------------------------------------------+     +--------------------+
 | Lab RSS, arXiv, HN, |     | 1 ingest -> 2 dedupe/cluster -> 3 rank -> 4 LLM brief ->  |     | Graph API          |
 | Google News, blogs  | --> | 5 draft -> 6 render (HTML to JPEG, Remotion to MP4) ->    | --> | create container ->|
 +---------------------+     | 7 Telegram APPROVE -> 8 schedule -> 9 publish -> 10 measure|     | poll status ->     |
 +---------------------+     |                                                           |     | media_publish      |
 | X Lists, notifs,    | --> | SQLite = source of truth; kill switch checked immediately |     +---------+----------+
 | bookmarks (human)   |     | before media_publish; approval valid only for that payload|               |
 +---------------------+     +-----------------------------------------------------------+               v
                                                                                               @you + insights
                                                                                               T+24h / 72h / 7d
```

| # | Stage | Tool and output | Auto or manual |
|---|---|---|---|
| 1 | Ingest and dedupe | Python every 20 min: lab RSS, arXiv, HN, Google News, optional X API; URL + hash clustering → one `story` per event | Auto |
| 2 | Rank | Authority, freshness, confirmation, topic fit, novelty; X never outranks a primary source | Auto |
| 3 | Brief | LLM call A: facts, quotes, citations, uncertainty as JSON; needs a primary-source URL | Auto |
| 4 | Draft | LLM call B from brief only + style guide → hook, caption, hashtags, alt text, AI flag | Auto |
| 5 | Render | Playwright JPEG cards/carousels; Remotion + FFmpeg + TTS Reels; checksums, spec checks | Auto |
| 6 | Review | Private Telegram bot: approve / changes / reject, bound to payload hash | **Manual, 5–10 min** |
| 7 | Publish | Due slot → public URL → container → poll → quota check → `media_publish`; kill switch last moment | Auto |

### MVP build spec (hand this to your coding agent)

```text
STACK
  Python 3.12 (venv) · SQLite · Windows Task Scheduler · git (secrets excluded) · local asset folders
  Render: HTML/CSS + Playwright (cards, 1080×1350) · Remotion + FFmpeg + TTS (Reels, 1080×1920)
  Public media: Supabase Storage bucket, unguessable paths, delete after 7–30 days
  Approval: private Telegram bot, allow-list one chat ID and user ID, long polling
  Meta: Unified Login app, Development mode, Standard Access, own account as Instagram Tester;
        scopes instagram_basic + instagram_content_publish (+ instagram_manage_insights)
JOBS
  ingest 20 min · draft_and_render 30 min · approval_poll 15 s (or long-running bot) · publish_worker 2–5 min ·
  analytics T+24h/72h/7d · healthcheck 10 min (heartbeat 60 min, token expiry, 3 failed publishes) · daily backup
TABLES
  sources, source_items, stories, briefs, content_packs (caption, hashtags_json, alt_text, ai_disclosure, payload_hash,
  state), assets (public_url, sha256), reviews (payload_hash, decision, expires_at), publications (idempotency_key,
  container_id, media_id, attempt_count), publish_attempts, analytics_snapshots, state_transitions, system_flags, style_rules
STATES
  BRIEF_READY -> DRAFTING -> ASSET_BUILDING -> READY_FOR_REVIEW -> APPROVED -> SCHEDULED -> PUBLISHING -> PROCESSING
  -> PUBLISHED -> MEASURED; plus CHANGES_REQUESTED, REJECTED, CANCELLED, NEEDS_REAPPROVAL, FAILED_RETRYABLE,
  FAILED_PERMANENT, PAUSED_BY_KILL_SWITCH
RULES
  Approval valid only for (content_pack_id, payload_hash); any edit invalidates it; approvals expire (e.g., 24 h);
  two-step release (approve payload, then arm slot). Caps in code: max 2 posts/day, min gap 60 min; read
  content_publishing_limit, stay far below quota_total. Kill switch checked immediately before media_publish.
  DRY_RUN creates containers but never publishes. Never blind-retry media_publish after an ambiguous timeout —
  reconcile, else pause and alert. Auto-pause on auth/policy errors, 3 consecutive failures or token expiring < 7 days.
  Secrets never in DB or logs. Test is_ai_generated and trial_params on Unified Login.
```

**On your phone** the bot sends one message per item — header, carousel album or Reel, caption and script, source links and checklist — with buttons **Approve & schedule**, **Request changes**, **Reject**, **Pause all publishing**; stale items expire. **Editorial safety:** a BBC/EBU study found **45% of AI news answers had a significant issue** ([BBC Media Centre](https://www.bbc.co.uk/mediacentre/2025/new-ebu-research-ai-assistants-news-content)), so the pipeline writes only from a citation-bound brief and a human checks it.

---

## 4. Instagram publishing specifics and hard limits

**Which setup:** use **Instagram API with Unified Login** — recommended for new integrations, no Facebook Page needed, configurable token expiry ([Meta](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login)). Instagram Login is legacy and closed to new apps ([migration guide](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/migration-guide)); Facebook Login is Page-linked and still home to the 2026 Audio API and product tagging ([Meta](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-facebook-login)).

**Solo setup (Unified Login) [Official, except where marked]:** switch the account to Professional; create a Meta app with the "Manage messaging & content on Instagram" use case owned by your business portfolio; add a configuration with `instagram_basic` + `instagram_content_publish` and an HTTPS redirect URL; in Development mode add your own account as an Instagram Tester and Generate token (or run the OAuth exchange) *[Inference: Meta has no solo-creator tutorial; this follows its Get started page]*; host media at a public HTTPS URL; `POST /<IG_ID>/media` → for video poll `status_code` once a minute (up to 5 minutes) → `POST /<IG_ID>/media_publish` with `creation_id`.

| Format | What the API accepts | Limits |
|---|---|---|
| **Image** | JPEG only; 4:5 to 1.91:1; sRGB; 320–1440 px width | **≤8 MB**; alt text ≤1,000 characters; up to 3 collaborators |
| **Carousel** | 2–20 images/videos (Meta docs), cropped to the first item's ratio; one caption | **Meta says 20; Later and Metricool say auto-publish caps at 10; Buffer says 20** — test 11+ first. No per-slide captions via API |
| **Reel** | MOV/MP4, H.264/HEVC, AAC, 23–60 fps, 9:16 recommended | **3 s–15 min, ≤300 MB**; separate JPEG cover; no trending music |
| **Caption** | 2,200 characters; API reference lists 30 hashtags | **Conflict:** Later, Metricool, Hootsuite report a **5-hashtag cap** since 18 December 2025, not on any official page. Plan for **3–5 tags** |
| **Containers** | From a public URL; `IN_PROGRESS`, `FINISHED`, `PUBLISHED`, `ERROR`, `EXPIRED` | **Expire after 24 h**; **400 per rolling 24 h** |

**The quota conflict.** Meta's Content Publishing guide says **100** API-published posts per 24 hours in its Rate Limit section and **50** in its carousel Limitations section; `media_publish` says **50**, and `GET /<IG_ID>/content_publishing_limit` returns `quota_total: 50` ([Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing); [content_publishing_limit](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit)). Major schedulers plan for **50**; Hootsuite documents 25, likely its older Page-linked route *[Inference]* ([Later](https://help.later.com/en/articles/14681281)). Read `quota_total` at runtime and self-cap at **1–2 posts a day**. Carousels count as one post; manual in-app posts do not count; general API calls are limited to `4,800 × impressions` per rolling 24 h ([overview](https://developers.facebook.com/documentation/instagram-platform/overview)).

**Gotchas.** Test `is_ai_generated` and `trial_params` on the real app — the AI label is confirmed only for Facebook Login and Instagram Login setups, not yet Unified Login. Permissions unused for **28 days** can be suspended ([§7.e.iii](https://developers.facebook.com/terms/dfc_platform_terms/)), and Reels publishing glitched for several schedulers in December 2025 — poll status and reconcile.

---

## 5. News sourcing: use X as a radar, not a firehose

**X's self-serve API is pay-per-use credits, not a subscription [Official]:** **$0.005 per Post read**, $0.010 per User read, **$0.001 per Owned Read** of your own bookmarks, $0.015 to create a Post ($0.20 with a URL); capped at **3 million Post reads per monthly billing cycle**, deduplicated within a 24-hour UTC window ([X API pricing](https://docs.x.com/x-api/getting-started/pricing)). New accounts can earn **$70 in starter credits**, expiring after 3 months ([changelog](https://docs.x.com/changelog)). Legacy $200/month Basic and $5,000/month Pro appear closed to new sign-ups and the free tier discontinued — **conflict:** X's changelog says Basic and Pro "remain available", while one secondary source also cites a 2M read cap against the official 3M ([Postproxy](https://postproxy.dev/blog/x-api-pricing-2026/)). *[Inference]* Reading your own bookmarks (100/day) costs **~$3/month**; one List of 30 accounts posting ~10×/day costs **~$45/month**; recent search as a firehose costs hundreds of dollars a day.

**X rules.** The Terms prohibit crawling or scraping "in any form, for any purpose without our prior written consent" ([X ToS](https://web.archive.org/web/20260220081214/https://x.com/en/tos)); the Automation Rules say scripting the X website "may result in the permanent suspension of your account" ([Automation Rules](https://help.x.com/en/rules-and-policies/x-automation)); the Developer Guidelines list browser-automation scraping as "Permanent suspension — API only" ([Guidelines](https://docs.x.com/developer-guidelines)), and X has sued over a "Twitter scraping library" ([Eliza Labs filing](https://storage.courtlistener.com/recap/gov.uscourts.cand.455311/gov.uscourts.cand.455311.37.0.pdf)). **Manual** logged-in reading via Lists, notifications and bookmarks is allowed *[Inference]*. Safe toolkit: Lists, notifications for ~10 core accounts, bookmarks as a capture inbox, manual verification, and the official API only for own bookmarks or a small List. Never Nitter, XCancel, RSSHub X routes with `auth_token`, "X to RSS" bridges, Apify X scrapers or scripts on your session.

**Key X accounts, by role** *(8 October 2026 snapshot; "verify" = not confirmed this session)* ([Fireply](https://fireply.ai/best-ai-twitter-accounts)):

| Role | Handles and use |
|---|---|
| Labs / companies | @OpenAI, @AnthropicAI, @GoogleDeepMind, @AIatMeta, @huggingface, @MistralAI, @NVIDIAAI, @cohere; verify @xAI, @deepseek_ai — confirm launches on the blog, model card or paper |
| Executives (interested parties) | @sama, @gdb, @DarioAmodei, @demishassabis, @ylecun, @drfeifei — strategy hints; never neutral on performance claims |
| Researchers / practitioners | @karpathy, @DrJimFan, @fchollet, @lilianweng, @simonw, @emollick, @natolambert — explainers, tests, reality checks |
| Journalists / accountability | @_KarenHao, @jackclarkSF, @timnitGebru, @GaryMarcus, @swyx; verify @TechCrunch, @TheVerge — layoffs, funding, lawsuits; cite the article |
| Aggregators (radar only) | @Techmeme (verify), @TheRundownAI, @DeepLearningAI — fastest signal, most errors; never the cited source |

**Non-X open sources (free unless noted) [Official / Secondary].** Reddit is now manual only: RSS ended 13 November 2026 and public API access ends by March 2027 ([TechCrunch](https://techcrunch.com/2026/09/30/reddit-is-killing-rss-feeds-ending-public-api-access-because-of-ai-bots/)).

| Source | Access and limit | Best use |
|---|---|---|
| OpenAI News; DeepMind, Mistral, Hugging Face blogs | RSS `openai.com/news/rss.xml`, `deepmind.google/blog/rss.xml`, `mistral.ai/news/rss`, `huggingface.co/blog/feed.xml` (only OpenAI's directly observed; confirm others); for Anthropic, Meta AI, Microsoft AI, NVIDIA and xAI use RSS where offered, Google News `site:` queries or RSSHub for non-X sites | Primary sources |
| arXiv; Hugging Face Daily Papers | API `export.arxiv.org/api/query`, RSS `rss.arxiv.org/rss/cs.AI` (max 30,000 results/call, 3 s between calls, daily batch — cache); `huggingface.co/papers` | New-paper radar; preprints are not peer-reviewed — label them |
| Google News RSS; Techmeme; Hacker News; Bluesky | `news.google.com/rss/search?q=...` (`when:1d`, `site:`); `techmeme.com/feed.xml`; HN Algolia; `public.api.bsky.app` — no SLA, duplicates | Catch-all watchlist, daily "big story" check, sentiment |

**Verification — your five minutes.** **Tier the source:** Tier 1 = lab blog, paper, model card, GitHub release, filing, regulator; Tier 2 = two genuinely independent outlets; Tier 3 = scoops, anonymous sources, newsletters, screenshots — hedge ("reportedly") or skip. **Read past the chart:** check the version, prompts and tools. **Separate artefact from claim.** **Archive at discovery** and **dedupe by canonical key, not headline** (primary URL, arXiv ID, `owner/repo` + release, company + model + version), tracking `rumor` → `single-source` → `confirmed` → `official`. **Rumour markers:** "in talks", "sources say", leaked memos, "🚨 BREAKING" aggregators. Correct visibly and log it.

---

## 6. Content playbook

**"Memewars" is unverified as an AI-news Instagram page.** `instagram.com/memewars` is a dormant "Meme Wars 2012" page; `memewars.co` is a meme-battling mobile game (@memewarsapp); X's `@memewars` is a meme/political-humour account ([instagram.com/memewars](https://www.instagram.com/memewars/); [x.com/memewars](https://x.com/memewars)). **Send the handle or a link.** Closest analogues: **@acknowledge.ai** (Pubity; 727.3K followers, [Hafi](https://hafi.pro/top/most-followed-instagram/ai-tech)) — text photos and screenshot/meme Reels, long captions, "comment 'Link'" DM bait; **@memes.technews** — a meme image as hook, real news and source in the caption ([post](https://www.instagram.com/p/DbQbF74DIr9)). Copy the consistent frame, speed and contextual captions; skip tweet screenshots and comment-keyword bait.

**What wins.** Ranking runs on **watch time, likes and sends**, with sends weighted more for non-followers; Instagram stresses a **hook in the first 3 seconds** ([Instagram Creators](https://creators.instagram.com/blog/helping-creators-of-all-sizes-break-through?locale=en_US)), and Mosseri (October 2026) says **carousels "tend to do better than single photos because they get you multiple at bats"** — they can be re-shown from a later slide, so **slide 2 must stand alone** ([Mosseri](https://www.instagram.com/p/DFFyRp-pINJ); [ZoomSphere](https://www.zoomsphere.com/blog/instagram-algorithm-2026-what-actually-gets-reach)). **Reading: Reels for reach (Metricool's 24.4M-post study: 4×+ the interactions of single images, 8.5 s average Reel watch time), carousels for saves (9×), single cards for fast single-fact news** ([Metricool](https://metricool.com/press-release-instagram-study-2026)).

**Pillars and cadence.** (1) **Breaking** — headline card or 15–25 s Reel, one verifiable fact, primary source; 1–2 a week. (2) **"Why it matters" explainer** — carousel, 5–8 slides, 4:5; 1–2 a week. (3) **AI news as a meme** — your own text or illustration on your template, real news and source in the caption, labelled commentary/satire; 1 a week, with you writing the punchline. (4) **Weekly recap** — 5-slide carousel; 1 a week. In total, **3–5 feed posts a week** is the best-supported baseline ([Buffer](https://buffer.com/resources/how-often-to-post-on-instagram)): start with **3 Reels + 2 carousels/cards**, plus **1–2 Trial Reels a week** once eligible (third-party readings: ≥200 followers for Business/Creator; never re-post the same Reel) ([Trial Reels help](https://help.instagram.com/1013292530224018); [Working Marketer](https://workingmarketer.com/articles/instagram-trial-reels)).

**Reels (text-first, 20–40 s).** Buffer's 2.7M-Reel study found 90–179 s gained +7.4% reach while **under-15 s lost 1.5%**; Socialinsider's 9.8M-Reel study found **45–60 s** best for engagement ([Buffer](http://buffer.com/resources/instagram-reels-length); [Socialinsider](https://www.socialinsider.io/blog/instagram-reels-length)). Skip rates average **60–65%** in the first 3 seconds; **92% of 700+ viral news Reels used on-screen text** ([Aubrium](https://aubrium.com/blog/how-to-go-viral-in-news-and-media), viral-only sample).

| Time | On screen | Notes |
|---|---|---|
| 0.0–0.3 s | Headline of ~6–12 words: subject + stake ("OpenAI just cut API prices 50%") | Visible in frame 1 with motion; no logo intro |
| 0.3–2 s | The single most surprising verifiable fact | Voiceover starts on word 1; no "Hey guys" |
| 2–8 s | "What actually happened": your annotated screenshot of the official blog or paper, a chart or your own recording | Third-party visual framed inside your graphic, with source and date |
| 8–25/40 s | "Why it matters" in 2–3 beats, captions burned in; end on a forwardable line | Own TTS over a royalty-free bed; test 20–35 s and 45–60 s cuts |

**Carousels (1080×1350, 5–8 slides).** **1** statement cover of 6–10 words with "swipe →"; **2** what happened, standing alone, with source and date; **3–4** evidence, one claim per slide; **5–6** why it matters; **7** what to watch next; **8** recap and sources. **Caption:** first two lines carry the summary and stake, then context, "Source: [name, date, URL]" and 3–5 hashtags; **300–800 characters** is a reasonable default ([Social Media Today](https://www.socialmediatoday.com/news/instagram-stresses-the-importance-of-captions/828554/)).

**Rules that will actually threaten the page.**

- **Originality (30 April 2026).** Now covers **photos and carousels**, judged over a rolling ~30 days: accounts that mostly post unoriginal content "will no longer be shown in places where we recommend content". Material edits must add "unique text … that provides more context" or "creative graphics that offer new information"; **borders, watermarks, subtitles and credits do not count**, and a credited screenshot of someone else's work is still not original ([Creators blog](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram); [Guidelines](https://creators.instagram.com/original-content-guidelines)). **No screenshot carousels, no tweet round-ups.**
- **AI labelling (2 December 2026).** Unlabelled **photorealistic** AI images/video and **realistic-sounding audio** can lose recommendations until labelled, and repeat offenders face profile-level limits; cartoons, digital art and minor AI edits are exempt ([Creators blog](https://creators.instagram.com/blog/evolving-our-approach-to-labeling-ai-generated-content); [TechCrunch](https://techcrunch.com/2026/12/02/instagram-cracks-down-on-undisclosed-realistic-ai-generated-content)). Set `is_ai_generated=true` for photorealistic AI. Realistic TTS labelling is **unresolved** — if in doubt, disclose.
- **Music.** Use **your TTS or original audio plus a royalty-free or commercially licensed bed**: Instagram's licensed pop library is for personal, non-commercial use, and API auto-publish has no trending audio ([Help: audio](https://help.instagram.com/329208821595430); [Help: licensed library](https://help.instagram.com/402084904469945)).
- **Copyright.** Credit, disclaimers and fair use do not protect you; repeat infringers "may be disabled" ([Help](https://help.instagram.com/354736791367645)). Write facts in your own words on your own graphics; no press photos, paper figures or logos without a licence.

---

## 7. Tool stack and monthly costs

**Recommended stack: local-first** — Python + Windows Task Scheduler + SQLite + local files — adding tools only where they save real time. Prices are list prices on vendor pages on 24 December 2026; they vary by region and billing period and will drift.

| Layer | Recommended | Alternative | Cost |
|---|---|---|---|
| Orchestration + feeds | Python 3.12 + Task Scheduler + SQLite + Inoreader/Feedly Free | n8n self-hosted (free) or Cloud €20/€50 a month annual; Make free (1,000 credits) or ~$9/mo annual; Inoreader Pro ~$7.50–$9.99/mo | $0 |
| Cards | HTML/CSS → Playwright | Canva Pro manual (US$18/mo list, low-confidence) | $0 |
| Reels | Remotion (free for individuals and companies of ≤3 people) + FFmpeg + TTS | Shotstack $39–$99/mo; JSON2Video $49.95/mo; Creatomate $45–$108/mo | $0–$99 |
| Voice | OpenAI `tts-1` $15 per 1M characters (`tts-1-hd` $30) or local Piper/Kokoro | ElevenLabs Starter $6/mo, Creator $22/mo (121K credits); `edge-tts` is unofficial | $0–$22 |
| LLM drafting | `gpt-6-luna` ($0.10/$0.50 per 1M tokens) or Gemini 4 Hydrogen ($1.50/$7.50) | `gpt-6.1-terra` ($1/$5); `gpt-6.3-astra` ($8/$40); embeddings `text-embedding-3-small` ($0.02/1M) | $0–$12 |
| Hosting | Supabase Free (1 GB storage, 5 GB egress; pauses after a week idle) | Supabase Pro $25/mo; delete media after 7–30 days | $0–$25 |
| Approval + publishing | Private Telegram bot + direct Meta API (free) | Buffer Team $12/mo ($10 annual); Later Growth $50/mo ($37.50 annual); Metricool Advanced $67/mo ($53 annual) | $0 |
| X radar | Manual Lists, notifications, bookmarks | X API pay-per-use: own bookmarks $0.001/read or one List $0.005/read | $0–$45 |

| Monthly scenario | Assumption | Cash cost |
|---|---|---|
| **Lean MVP** (manual-first → assisted drafting, 20–30 posts/month) | Local tools, free Supabase, budget TTS + LLM | **$0–$30** (≈$25–$40 with Supabase Pro) |
| **Normal cadence** (30–60 posts/month, 3–5 a week, local render, good voice) | ElevenLabs Creator $22 or OpenAI TTS ~$2–5; LLM ~$1–$5; Supabase $0–$25 | **≈$5–$55** |

**LLM cost is trivial; your review time is the real cost.** At 300 stories a month one drafting pass costs about **$0.32** on the cheapest listed model and **$25.20** on the most expensive ([OpenAI API pricing](https://developers.openai.com/api/docs/pricing.md)). **300 Reels a month is a cost-planning ceiling, not a posting plan:** one account should sit near **30–60 posts a month** *[Inference]*; if you ever stress-tested 100–300 Reels a month it would cost roughly **$28–$52 locally or $89–$158 with cloud rendering**. Build effort: **8–16 hours** for the playbook and templates; **40–80 hours** for the lean MVP with an AI coding agent (plus 10–20 hours for Meta app setup); **+60–120 hours** for the production-grade version.

---

## 8. 30/60/90-day rollout with gates

The sequence proves the editorial product by hand, lets software speed it up, lets the API publish what a human approved, and only then lets a narrow class of low-risk posts go out under batch approval. **Stop/go rule:** on any material factual error, policy warning, account restriction, repeated ambiguous publish outcome or token compromise, pause, fix the root cause, update the checklist and complete a clean dry run before resuming.

| Days | Phase | What runs automatically | What you do | Exit gate |
|---|---|---|---|---|
| **1–30** | **Manual-first, then assisted drafting** (weeks 1–2 manual; 3–4 assisted) | Source list; assisted draft queue (ingest, dedupe, LLM brief, caption/script drafts) | Weeks 1–2: research, write, design in templates, publish via Meta Business Suite or the app, log time and engagement. Weeks 3–4: fact-check drafts, edit, produce assets, schedule manually | ≥4 posts/week for 2 weeks; **0 material errors**; style guide v1; ≥80% of drafts approved after ≤15 min edits; duplicates <2%; time per post down ≥40% |
| **31–60** | **Auto assets + mandatory approval + direct API publishing** | Rendering of cards, carousels and Reels; Telegram approval; dry-run first, then live via the API; self-cap 1–2 a day | Approve or reject each item with the checklist; watch alerts, token expiry and error logs | ≥95% render success; **≥98% publish without manual intervention**; median approval <10 min; **0 policy strikes**; saves + shares per reach within 10% of baseline; kill-switch drill done |
| **61–90** | **Limited auto-publish for low-risk formats** | Only tightly templated, whitelisted formats (e.g., "new paper/benchmark" data cards from arXiv or lab primary sources, no quotes) after deterministic checks and one batch approval | Review dashboard and exceptions; spot-audit 25–50% of auto-published items, tapering to 10%; Reels, memes, rumours, layoffs and safety/legal/political stories stay individually reviewed | 4+ weeks with **0 material errors and 0 corrections**; 0 warnings; 100% of auto-published items have a verified source URL and AI flag; human time <3 min per auto item; spot-audit error rate <1% |

**Metrics** (against your own baseline). **Trust:** corrections per 100 posts; material-error rate (target 0); citation coverage (target 100%). **Process:** render success; publish success without intervention; median approval-to-publish time; on-time rate. **Audience:** saves + shares per 1,000 reach (the closest proxy for "sends"); follows per 1,000 reach; average watch time and skip rate on Reels (skip rate = views skipped in the first 3 seconds ÷ initial views; norms 60–65%, so compare with yourself). **Cost:** human minutes and cash per post.

---

## 9. What not to do — and the myths worth dropping

| Myth or temptation | What the evidence says |
|---|---|
| "Browser automation is fine because I'm logged in." | No. Instagram bans automated access "regardless of whether … logged-in" ([Terms](https://help.instagram.com/581066165581870); [Help](https://help.instagram.com/740480200552298)). |
| "Use a private-API library, my `sessionid` cookie, proxies or an anti-detect browser." | Prohibited; equivalent to password sharing, and evasion is the opposite of compliance. The "same-IP multi-account" ban is **unverified folklore**. |
| "The API allows 50–100 posts a day, so post near that." | The quota is not a posting strategy; Meta can restrict repetitive content at lower frequencies. Self-cap at 1–2 a day ([Spam policy](https://transparency.meta.com/policies/community-standards/spam)). |
| "Post 10 Reels a day to beat the algorithm." | No study supports volume as a growth lever; 3–5 feed posts a week is the best-supported baseline ([Buffer](https://buffer.com/resources/how-often-to-post-on-instagram)). |
| "Screenshot viral tweets — that's how big pages grow." | Instagram names tweet round-ups, viral-tweet photo dumps and credited screenshots as unoriginal; aggregator accounts lose recommendations ([Creators blog](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram); [The Verge](https://www.theverge.com/news/920999/instagram-says-it-doesnt-want-your-tweet-round-ups)). |
| "A credit or disclaimer makes it fair use." | Credit, disclaimers and fair-use beliefs do not protect you; repeat infringers can lose their accounts ([Help](https://help.instagram.com/354736791367645)). |
| "More hashtags = more reach." | Hashtags are labels, not reach levers; a 5-hashtag cap has been reported since December 2025 (not confirmed officially); one large study linked any hashtag to 31.7% fewer views, cross-account caveat ([Metricool](https://metricool.com/press-release-instagram-study-2026)). Use 3–5 tags. |
| "Trending music can be scheduled through the API." | Only original audio, or Sound Collection and authorized audio through Facebook Login setups; otherwise finish the Reel in the app ([Meta](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media)). |
| "Using AI gets you throttled." | AI content is not throttled for being AI, but realistic AI imagery and audio must be labelled; the label is not a penalty ([ZoomSphere](https://www.zoomsphere.com/blog/instagram-algorithm-2026-what-actually-gets-reach)). |
| "Comment 'AI' and I'll DM you the link is just a growth tactic." | The classic engagement-bait pattern; Meta bans requiring engagement before promised content ([Spam policy](https://transparency.meta.com/policies/community-standards/spam); [Social Media Today](https://www.socialmediatoday.com/news/instagram-clarifies-advice-single-word-ctas-longer-reels/718151/)). |
| "Nitter, RSSHub X routes or an Apify X scraper gives me X for free." | Prohibited by X's Terms, Automation Rules and Developer Guidelines; X has sent cease-and-desist letters and deactivated accounts over scraping tools. |

---

## 10. Decisions I need from you before building

1. **The "Memewars" reference.** Which handle, post or screenshot did you mean, and what should be copied — meme tone, layout, pacing or news/humour mix? *No such AI-news account could be verified.*
2. **Audience, language, timezone.** Who is it for, in what language, and which timezone sets posting slots? *Default: English, global tech-curious audience, US/EU afternoons.*
3. **Voice, face and meme tone.** Will you appear on camera or voice Reels, or go faceless with synthetic voiceover? How edgy or political should the meme pillar be, and do you accept a "commentary/satire" label? Faces and own voices travel best in the data, faceless AI Reels often underperform, and realistic synthetic voice may need an AI label. *Default: faceless, stylised graphics, synthetic voiceover, mild satire.*
4. **Account type and Facebook Page.** Is the account already Business or Creator, and do you have or want a Facebook Page (it decides whether API music or legacy features are possible later)? *Default: Creator account, Unified Login, no Page.*
5. **Approval habit and uptime.** Is a private Telegram bot acceptable, how many minutes a day will you give it, can you approve before scheduled slots, and is your PC awake at posting times or do you want an always-on mini-PC/VPS (not priced here)? *Default: Telegram, 10–15 minutes a day, 1–2 posts a day maximum, PC awake 9 a.m.–9 p.m.*
6. **Budget and X credits.** What monthly cash ceiling do you accept ($0–$30 lean, ~$50 with a premium voice, more for cloud rendering), and do you want optional X API starter credits ($20–$70) or manual X reading at $0?
7. **Scope, rumours and monetisation.** Which topics are in scope — launches, papers, funding and lawsuits, policy, safety, tips? Breaking news, a daily digest, or both? Confirmed facts only, or hedged "reportedly" coverage? Any ads, sponsorships or paid partnerships in the next 6 months, and any reuse of Reels on TikTok, YouTube Shorts or X (affects commercial-use audio, X API terms and music licensing)? *Default: launches, research and major business/policy; breaking only for Tier-1 official news; confirmed only; no monetisation for 90 days; no cross-posting.*
8. **Corrections, community time and exclusions.** Who monitors comments and DMs, and what is the rule for a published error (edit vs follow-up post)? Any stories you never want covered — named-individual layoffs, political endorsements, unverified safety alarms, competitor attacks — or legal/brand constraints? *Default: follow-up post plus logged correction; no exclusions.*

---

## 11. Sources (all accessed 24 December 2026)

**Meta / Instagram — official:** [Platform overview](https://developers.facebook.com/documentation/instagram-platform/overview) · [Unified Login](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login) · [Get started](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-unified-login/get-started) · [Instagram Login migration](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-instagram-login/migration-guide) · [Facebook Login](https://developers.facebook.com/documentation/instagram-platform/instagram-api-with-facebook-login) · [Content Publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing) · [IG User Media](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media) · [Media Publish](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/media_publish) · [Content Publishing Limit](https://developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/content_publishing_limit) · [Changelog](https://developers.facebook.com/documentation/instagram-platform/changelog) · [Platform Terms](https://developers.facebook.com/terms/dfc_platform_terms/) · [Developer Policies](https://developers.facebook.com/devpolicy) · [Spam](https://transparency.meta.com/policies/community-standards/spam) · [Inauthentic Behavior](https://transparency.meta.com/policies/community-standards/inauthentic-behavior) · [Instagram Terms of Use](https://help.instagram.com/581066165581870) · [Creators: original content](https://creators.instagram.com/blog/rewarding-original-creators-on-instagram) · [Original Content Guidelines](https://creators.instagram.com/original-content-guidelines) · [Creators: AI labelling](https://creators.instagram.com/blog/evolving-our-approach-to-labeling-ai-generated-content).

**X — official:** [API pricing](https://docs.x.com/x-api/getting-started/pricing) · [Changelog](https://docs.x.com/changelog) · [Terms of Service (Wayback)](https://web.archive.org/web/20260220081214/https://x.com/en/tos) · [Automation Rules](https://help.x.com/en/rules-and-policies/x-automation) · [Developer Guidelines](https://docs.x.com/developer-guidelines) · [X v. Eliza Labs filing](https://storage.courtlistener.com/recap/gov.uscourts.cand.455311/gov.uscourts.cand.455311.37.0.pdf).

**Research, tools and pricing:** [Metricool study](https://metricool.com/press-release-instagram-study-2026) · [ZoomSphere algorithm 2026](https://www.zoomsphere.com/blog/instagram-algorithm-2026-what-actually-gets-reach) · [Buffer: posting frequency](https://buffer.com/resources/how-often-to-post-on-instagram) · [Buffer: Reels length](http://buffer.com/resources/instagram-reels-length) · [Socialinsider: Reels length](https://www.socialinsider.io/blog/instagram-reels-length) · [The Verge on tweet round-ups](https://www.theverge.com/news/920999/instagram-says-it-doesnt-want-your-tweet-round-ups) · [TechCrunch: AI labelling](https://techcrunch.com/2026/12/02/instagram-cracks-down-on-undisclosed-realistic-ai-generated-content) · [BBC/EBU accuracy study](https://www.bbc.co.uk/mediacentre/2025/new-ebu-research-ai-assistants-news-content) · [OpenAI API pricing](https://developers.openai.com/api/docs/pricing.md) · [Gemini API](https://ai.google.dev/gemini-api/docs/pricing) · [ElevenLabs](https://elevenlabs.io/pricing) · [Shotstack](https://shotstack.io/pricing/) · [Supabase](https://supabase.com/pricing) · [n8n](https://n8n.io/pricing/) · [Buffer pricing](https://buffer.com/pricing.md) · [Telegram Bot API](https://core.telegram.org/bots/api).

*Other sources — Instagram Help Center pages, competitor profiles, arXiv/HN/Bluesky/Hugging Face docs, RSSHub, vendor help and remaining pricing pages — are linked inline above. Items labelled [Unverified], [Third-party] or [Inference] should be re-checked at build time. Nothing here is legal advice.*
