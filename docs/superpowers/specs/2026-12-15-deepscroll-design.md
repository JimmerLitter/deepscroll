# Deepscroll: design

Date: 2026-12-15. Status: approved by owner 2026-12-17, with topics made config-driven.

## Intent

A phone feed that replaces doomscrolling with frontier tech: AI, robotics and physical AI, electronics and EE, fusion and energy, and communications. It keeps what makes short-form feeds habit-forming (instant novelty, quick hits, a feed that reacts to what you like and never runs dry), but every card teaches something real. One user (the owner) on an iPhone, installed to the Home Screen.

Success: the owner opens this instead of Reels. A session lasts as long as they want without sliding into junk, and over weeks they pick up the fundamentals behind the news through rabbit holes.

## Goals

- **Daily dose:** the best ~70 new papers and news items a day. Each is a card with a hook, "why it matters", a short details blurb, and an image when one exists. Tapping through opens the source.
- **Rabbit holes:** every fresh card comes with 2-3 deeper cards on the fundamentals or classic work behind it. Liking a card pulls its rabbit holes into the feed a few cards later.
- **Deep cuts:** a library of evergreen fundamentals and landmark papers across the topics. It grows every day and keeps the feed going after the fresh cards run out.
- **Learns taste on the phone** from likes, saves, skips, dwell time and "less like this".
- **Costs $0 and needs no babysitting.** No server, no login. It opens instantly and works offline.
- **Installable PWA:** standalone, with its own icon. It should feel like an app, not a website.

## Non-goals (v1)

- A live backend: on-demand generation, an "explain more" button or chat. That is approach B, a later add-on, and nothing here should block it.
- Push notifications, accounts, multiple users, or syncing between devices.
- Native iOS or the App Store.
- An in-app "Add topic" button: type a topic, it files a GitHub issue, and an Action has the AI draft and verify the topic block. Later; v1 topics are added by editing `config/topics.toml`.
- The pipeline learning from likes. The pipeline uses a fixed interest profile; personalization happens on the phone.
- Reading full papers inside the app. Cards link out.

## Anti-goals (a failure even if everything technically works)

- **Hype or clickbait.** No hook may overstate a result. Banned register: "game-changer", "revolutionary", "you won't believe".
- **Sludge.** The feed fills with incremental, off-topic or contentless items: funding rounds, product deals, gadget reviews, AI drama.
- **Pop-sci dumbing down.** The reader is an EE-trained engineer. Technical terms are fine; explain only what is non-obvious.
- **Made-up facts.** Every rabbit hole and deep cut must link to a real, checked source. If the source can't be verified, the card is dropped.
- **Janky scrolling**, or anything that makes it feel like a web page.

## Constraints

- The owner builds and deploys from Windows (Node 24, Python 3.14, git, gh signed in) and reads on an iPhone.
- **Everything is free:**
  - GitHub: a public repo, Actions and Pages.
  - The Gemini API free tier is the primary model.
  - The Groq free tier is the fallback.
  - The owner creates both API keys and stores them as Actions secrets (`GEMINI_API_KEY`, `GROQ_API_KEY`). Keys are never committed and never pasted into chat.
- **Free-tier limits are unknown and can change.**
  - Google no longer publishes per-model free text limits; AI Studio shows them per key.
  - Groq's docs list about 10 RPM, 100 RPD, 8K TPM and 200K TPD per model. It isn't clear whether that is the free or the paid baseline.
  - The pipeline must batch, pace itself, back off on 429, and degrade to fewer cards rather than fail the run.
- **Gemini's free tier trains on prompts.** That is acceptable because inputs are only public papers and news. Nothing private is ever sent.
- **The repo is public,** so the feed, config and pipeline state are public too. The owner was told this and didn't object. Likes and saves never leave the phone.
- **GitHub disables scheduled workflows** in a public repo after 60 days with no repository activity. The workflow has to keep itself enabled.
- **Be polite to arXiv:** one RSS request per category set per run. If arXiv HTML pages are fetched, wait at least 3 s between requests and cap them per run.
- **Some sources block bots.** The Robot Report returned 403. A failing source is logged and skipped; it never fails the run. Requests use a generic User-Agent with no personal details.

## Approaches considered

- **A. Scheduled job + static app. Chosen by the owner.**
  - A GitHub Action fetches, ranks and writes everything a few times a day.
  - The phone loads finished JSON from GitHub Pages.
  - Free, simple and fast offline.
  - Downside: rabbit holes are written ahead of time for every item rather than for what was liked.
- **B. A plus a serverless function holding the key.**
  - Rabbit holes written on demand, plus "explain more" or ask-a-question on any card.
  - More parts, it needs a guard against quota abuse, and rate limits can hit mid-scroll.
  - Deferred.
- **C. A Claude artifact. Dropped.**
  - It would use up the owner's Claude plan.
  - It lives inside the Claude app rather than on the Home Screen.
  - Pulling outside feeds from inside an artifact is unreliable.
- **Model provider.** The Claude API was set aside for cost; the owner asked for free APIs. Chosen: Gemini free as primary, Groq free as fallback.

## Decided by the owner

- The content model is **dose + rabbit holes**. Rejected: a daily dose alone, and a firehose of everything.
- **Approach A.**
- **Free LLM APIs** (Gemini, Groq).
- **Topics must be addable later without code changes.** Each topic is one block in `config/topics.toml`. Start with the five default topics.

## Design

### Shape

```
GitHub Actions (cron, 3x/day)
  fetch sources -> normalize + dedupe -> triage (LLM) -> write cards + rabbit holes (LLM)
  -> enrich (verify links, images) -> deep cuts (LLM) -> publish
        |
        v  force-push one orphan commit each run (no history growth)
  gh-pages branch = PWA files + data/*.json + pipeline state  ->  GitHub Pages
        |
        v
  iPhone: https://<owner>.github.io/deepscroll/  ->  Add to Home Screen
```

Suggested layout (the builder may adjust):

```
app/        index.html, app.js, styles.css, sw.js, manifest.webmanifest, icons/
pipeline/   Python package: sources, triage, writer, enrich, deepcuts, llm, publish, main
config/     topics.toml (one block per topic), sources.toml (wide-net sources only), profile.toml (reader, anti-interests, tone), llm.toml (provider chain)
.github/workflows/feed.yml
```

### Topics are config-driven

Each topic is a block in `config/topics.toml` with these fields:

- `id`
- `label`
- `color`
- `interests`: a short description of what to look for, which feeds triage and the deep-cut prompts
- `sources`: RSS/Atom feeds, arXiv categories, and optional arXiv keyword queries (`export.arxiv.org/api/query?search_query=...`) for niche areas without feeds

Nothing in the pipeline or app hard-codes topics:

- triage and the card writer take their topic list from the file, plus `other`
- deep cuts spread across the configured topics
- publish writes the topic list (id, label, color) into `meta.json`, and the app builds chips, colors and Settings sliders from it

Adding a topic means adding a block, for example from GitHub's web editor on a phone. It takes effect on the next run. Removing a topic stops new cards for it; old cards age out. A source item's topic is a hint, and triage makes the final call.

### Sources

Each topic's sources live in its block in `topics.toml`. The wide-net sources live in `sources.toml`. Every URL below responded on 2026-12-15, and these are the defaults for the five starting topics.

- **AI:**
  - Hugging Face Daily Papers API (`https://huggingface.co/api/daily_papers`). JSON with title, abstract, upvotes, `ai_keywords`, `thumbnail` and `mediaUrls`.
  - Lab blogs: Google DeepMind, OpenAI News, Google Research, NVIDIA, BAIR.
  - Newsletters: Import AI, Interconnects.
- **Robotics and physical AI:** arXiv cs.RO; IEEE Spectrum robotics.
- **EE, electronics and chips:**
  - IEEE Spectrum (full feed), Semiconductor Engineering, EE Times, Hackaday.
  - arXiv eess.SY, eess.SP, cs.AR.
- **Fusion and energy:** arXiv physics.plasm-ph; Fusion Industry Association; Phys.org plasma physics.
- **Communications:** arXiv cs.NI and cs.IT; Light Reading.
- **Wide net, where triage keeps only on-topic items:** Hacker News front page (`hn.algolia.com/api/v1/search?tags=front_page`), Quanta, MIT Technology Review.
- **arXiv details:**
  - Use the RSS feeds. Categories combine with `+`, for example `rss.arxiv.org/rss/eess.SY+eess.SP+cs.NI`.
  - Volume runs to hundreds of entries a day; cs.RO alone had about 190 including cross-lists.
  - Keep `new` and `cross` announce types and skip replacements.
- **Dropped:** The Robot Report (blocks bots).

### Pipeline (Python on GitHub Actions)

- **Triggers:**
  - Cron 3x/day, around 05:30, 12:30 and 19:30 Pacific, written in UTC.
  - Manual run (`workflow_dispatch`).
  - A push to `main` runs a *publish-only* mode: it redeploys the app with the existing data and makes no fetch or LLM calls.
- **Job timeout:** about 45 min. A Groq fallback with 8K TPM pacing is slow, and that's acceptable.
- **Keepalive:** the job re-enables its own workflow through the GitHub API (`actions: write`) so the 60-day rule never applies.

Steps:

1. **Load state** from the `gh-pages` branch:
   - seen item IDs with first-seen dates (keep 45 days),
   - the fresh-card window,
   - the deep-cuts library,
   - the deep-cuts topic ledger.

   On the first run, start empty.

2. **Fetch** all sources concurrently, with timeouts and gzip handling. Normalize each item to:
   - `id`: the arXiv ID for papers, otherwise a hash of the canonical URL
   - `kind`: paper or news
   - `source`, `title`, `url`, `published`
   - `summary`: HTML stripped, capped at ~1,500 chars
   - `image`: if the feed has one
   - `signals`: HF upvotes, HN points, and similar

   Then dedupe:
   - Merge the same paper arriving from different sources; HF supplies upvotes and thumbnail, arXiv supplies the abstract.
   - Drop anything already seen.
   - Record per-source health: OK, failed, or item count.

3. **Triage.**
   - Send a compact list (id, source, title, first ~200 chars) in large chunks with the interest profile.
   - Get back a score from 0 to 10 and a topic per item.
   - The bar: real technical substance, novelty, and "would a sharp engineer stop scrolling for this". Upvotes and points are hints only.
   - Pick about 70 a day across runs.
   - Soft topic balance: no topic above ~40% of a day, and each topic gets a few if good candidates exist.

4. **Write cards** in batches, sized to the provider (about 10 items per call on Gemini, about 3 on Groq). For each item:
   - `hook`: at most ~120 chars. Concrete: what is new and how big, with numbers when the source has them.
   - `why`: at most ~220 chars on what it unlocks, or how it compares with the prior state of the art.
   - `details`: at most ~100 words on what they did and how. Shown when the card is tapped.
   - `topic`: a configured topic id, or `other`. The defaults are ai, robotics, ee, fusion-energy, comms.
   - `tags`: 3-5 lowercase tags.
   - `rabbit_holes`: 2-3 items, each with `title`, `hook`, `body` (≤120 words), and either `wiki` (an exact English Wikipedia article title) or `url` (arXiv or DOI for a classic paper).

   Use JSON mode and validate in code. On invalid output, retry once with the error message; if it fails again, drop that item.

5. **Enrich.**
   - **Rabbit holes and deep cuts:** resolve `wiki` through the Wikipedia REST summary API (`/api/rest_v1/page/summary/<title>`), which returns the canonical URL and a thumbnail. Check `url` links respond. Drop anything that doesn't verify.
   - **Images, best effort:**
     - Papers: the first figure from `arxiv.org/html/<id>` (polite rate, capped per run), else the HF media or thumbnail, else none.
     - News: the feed's media or enclosure image, else none.
     - Cards with no image get a styled text layout.

6. **Deep cuts.** Each run writes about 6-8 evergreen cards (≈20 a day) on fundamentals and landmark work, tilted toward topics that were hot in that run's triage. The covered-titles ledger is included in the prompt to avoid repeats. They use the same shape and the same link check as rabbit holes. The first run seeds about 40 if quota allows.

7. **Publish.** Write:
   - fresh cards for the last 14 days, with rabbit holes embedded,
   - the deep-cuts library,
   - `meta.json`: generation time, counts, which provider and model were used, source health.

   Assemble the site from `app/` plus the data plus a `.nojekyll` file, and force-push it to `gh-pages` as a single orphan commit. Whether data is one file or split by day is the builder's call.

### LLM layer

- **One client:** the `openai` Python SDK pointed at OpenAI-compatible endpoints.
  - Gemini: `https://generativelanguage.googleapis.com/v1beta/openai/`. Verified live; it rejects calls without an auth header.
  - Groq: `https://api.groq.com/openai/v1`. Verified live.
- **Provider chain in `llm.toml`:** an ordered list of (provider, model) pairs, each with its own free quota. For example: Gemini 3.8 Flash, then 3.6 Flash, then a Flash-Lite model, then Groq gpt-oss-120b, then Qwen.
  - On 429 or 5xx, back off.
  - When a model's quota is exhausted, move down the chain.
  - When the chain is exhausted, publish what is finished. A partial publish still counts as a successful run.
  - Model IDs are checked against what the owner's keys can actually see on the first run (`/models`).
- **Keep reasoning low** (`reasoning_effort` where supported). Thinking tokens count against free limits.
- **Prompt profile** (`profile.toml`, owner-editable). It describes the reader: an EE-trained engineer.
  - **Interests:**
    - AI: frontier models, agents, reasoning, efficiency, interpretability.
    - Robotics: humanoids, manipulation, VLA/robot foundation models, sim-to-real.
    - EE: power electronics and electric machines, semiconductors and chips, analog/RF.
    - Fusion: tokamaks and stellarators, HTS magnets, inertial fusion.
    - Comms: 6G, optical, satellite, RF.
  - **Anti-interests:** funding and business news without technical content, crypto, gadget reviews, politics, AI drama.
  - **Tone rules,** with examples of good and bad hooks.

### App (PWA, plain HTML/CSS/JS, no build step)

```
┌───────────────────────────┐
│   [figure / image]        │
│                           │
│ ROBOTICS · arXiv · 3h     │
│                           │
│ A $300 arm learns cloth   │
│ folding from 50 demos,    │
│ 90% success               │
│                           │
│ Why it matters: ...       │
│                           │
│   ♥     🔖     👎     ↗   │
└───────────────────────────┘
  tap → details + rabbit-hole previews + "Read source"
```

- **Feel:** one card per screen with vertical scroll-snap, dark theme, big type and topic colors. Only the few cards around the viewport are rendered, so it stays smooth with thousands of cards.
- **Actions:**
  - like, or double-tap
  - save
  - "less like this"
  - share (Web Share API)
  - tap to expand
  - "Read source" opens Safari
- **Feed order:**
  1. Unseen fresh cards, ranked by triage score × taste × freshness decay.
  2. Liking a card inserts its rabbit holes 2-3 cards later, marked with a rabbit-hole chip.
  3. When fresh cards run out, show a "Caught up on today's drops" divider. After it come: queued rabbit holes from liked cards (across days), then deep cuts ranked by taste, then older unseen fresh cards.
  4. A card is never shown twice. Saved cards live in the Saved tab.
- **Taste model (on the phone):**
  - Per-tag and per-topic weights.
  - Starting values: like +1, save +1.5, dwell over ~6 s +0.3, skip under ~1.5 s −0.2, "less like this" −1.5. Old weights decay slowly.
  - About 15% of slots ignore taste, to keep it surprising and avoid a filter bubble.
- **Screens:**
  - Feed.
  - Saved.
  - Settings: boost or mute topics, reset taste, export/import likes and saves as JSON for backup, last update time, source health.
- **Storage and offline:**
  - IndexedDB or localStorage.
  - The service worker caches the app shell, plus data fetched network-first with a cache fallback.
  - Home Screen web apps are exempt from Safari's 7-day storage eviction. Export/import is still there as a backup.
- **iOS details:**
  - Manifest with standalone display, icons and theme color.
  - `apple-touch-icon` and `apple-mobile-web-app-*` meta tags.
  - Safe-area insets.
  - Relative URLs so it works under `/deepscroll/`.

### Owner setup (before the first real run)

1. Create a Gemini key in Google AI Studio and a Groq key at console.groq.com. Both are free and need no card.
2. Store them as secrets yourself: `gh secret set GEMINI_API_KEY` and `gh secret set GROQ_API_KEY`. Each prompts for the value.
3. On the iPhone, open the Pages URL in Safari, then Share → Add to Home Screen.

### Calls made for the owner (change any)

- The name "Deepscroll".
- 3 runs a day.
- About 70 fresh cards a day, 2-3 rabbit holes each, about 20 deep cuts a day.
- A 14-day fresh window.
- Dark theme.
- Engineer reading level.
- The interest and anti-interest lists above. Power electronics and electric machines are included because of the owner's motor work.
- The source list above.
- The taste-model constants.

### Left to the builder

- The exact module split, prompt wording, JSON field names, data file layout, ranking constants, icon design, and library choices (feedparser is recommended for RSS and Atom).
- The test approach, with one requirement: a **fake LLM provider and recorded fixture feeds**. That lets the whole pipeline and app run locally and in tests with no keys, and lets the app be built and checked before the owner has created keys.

### Risks

- **Free tiers shrink or models get renamed.** Mitigated by the config-driven chain, the `/models` check, and partial publishing.
- **Feed URLs rot.** Source health appears in `meta.json` and in Settings.
- **Hallucinated rabbit holes.** Every card needs a verified link, or it is dropped.
- **The scheduled workflow gets disabled.** Handled by the keepalive.
- **iOS PWA quirks** (scroll-snap, safe areas, storage). Test on a real iPhone before calling it done.
