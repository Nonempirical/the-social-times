# The Social Times – prototype

A printed A4 magazine made from the Instagram posts of the people you care about.
Participants log in with a study code, choose the creators they follow, say in their own
words what matters to them, and get a fixed-length PDF (default 2 A4 pages) right away
or on a daily / weekly / monthly schedule.

```
React (Vite) ──/api──▶ FastAPI ──▶ SQLite (users, magazines, post cache, issues)
                         │
                         ├─ background worker ─▶ Instaloader or Apify (public profiles, shared queue)
                         ├─ OpenAI / Groq / Claude ─▶ post labels + relevance to the participant's description
                         └─ Playwright/Chromium ─▶ HTML print template ─▶ PDF + thumbnail
```

## Run it locally (one command)

Requirements: Python 3.10+, Node.js 18+.

```bash
./start.sh
```

Open http://localhost:8000 and log in with any code, e.g. `P07`.
The first run creates `.env` from `.env.example`, installs everything (including Playwright's
Chromium) and builds the frontend. Later runs start in a few seconds.

* `SCRAPER_MODE=demo` (default in `.env.example`) generates sample posts for any username, so you
  can try the whole flow offline. Set `SCRAPER_MODE=instaloader` or `SCRAPER_MODE=apify` (with
  `APIFY_TOKEN`) for real public Instagram profiles.
* Put an OpenAI key in `OPENAI_API_KEY` to switch on AI labelling and relevance, or a free Groq key
  in `GROQ_API_KEY` (https://console.groq.com/keys), or an Anthropic key in `ANTHROPIC_API_KEY`.
  Without a key the app falls back to keyword matching and tells the participant so.
* `./start.sh --dev` runs the backend with auto-reload and the Vite dev server on http://localhost:5173.

**Windows**: three options.

* PowerShell: `.\start.ps1` (or `.\start.ps1 -Dev`). If Windows refuses to run scripts, run
  `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
* Docker Desktop: `docker compose up -d --build` (see below).
* WSL (Ubuntu): `./start.sh`, exactly as on macOS/Linux.

## Move it to the server

Nothing in the code is machine-specific; everything is in `.env`.

**Docker (recommended)**

```bash
cp .env.example .env      # set SCRAPER_MODE, ANTHROPIC_API_KEY, PARTICIPANT_CODES, ADMIN_KEY
docker compose up -d --build
```

Data (SQLite database, image cache, PDFs) lives in `./data` on the host. Put a reverse proxy
(nginx/Caddy) with HTTPS in front of port 8000.

**Without Docker**: copy the folder, run `./start.sh` with `HOST=0.0.0.0` in `.env`, and keep it
running with systemd or `tmux`. Back up `backend/data/` (or your `DATA_DIR`).

## How the pieces work

### Scraping (`backend/app/scraper.py`, `worker.py`)
* Instaloader, anonymous by default. Optional throwaway account: run
  `instaloader --login THROWAWAY_USER` once on the server and set `IG_SESSION_USER` (and
  `IG_SESSION_FILE` if the session file isn't in the default place).
* As soon as a participant adds a creator, the creator is put at the front of one shared queue.
  Profiles are fetched one at a time with a random 20–45 s pause; after a rate-limit answer
  the whole queue pauses for 30 minutes and retries by itself.
* Posts are cached per creator and shared between participants, so 40 participants × 10
  creators is usually far fewer than 400 profiles. Stale creators are refreshed every 12 h.
* Private or unknown profiles are shown as such in the UI. Only the last 40 days / 24 posts
  are kept per creator.
* `SCRAPER_MODE=apify` fetches the same public data through Apify's hosted
  [Instagram Scraper](https://apify.com/apify/instagram-scraper) instead, so no account or IP of
  ours gets blocked. Up to `APIFY_BATCH` creators go into one run, without the polite pause; a
  second small run fetches profile pictures and tells private profiles apart. The token stays on
  the server. If Apify fails or runs out of credit, the queue pauses like after a rate limit.

### "Pick from the accounts you follow" (`scraper.following`, `POST /api/magazines/{id}/following`)
* Optional, next to adding creators by hand. A participant whose own profile is public types their
  username, and an Apify Actor (`APIFY_FOLLOWING_ACTOR`) lists the accounts it follows. They tick
  the ones they want; private accounts are counted but can't be picked.
* No Instagram login, no password or session of the participant's. GDPR: the list is sent to the
  participant's browser and never written to the database; only the accounts they add become
  subscriptions. One lookup per participant per minute, because each costs Apify credit.
* Following-list Actors are made by the community and differ in input. Pick one that needs no
  cookies, then set `APIFY_FOLLOWING_INPUT` to its input with `{username}` in place of the name.
  The answer is read leniently (`username`, `full_name`/`fullName`, `is_private`/`isPrivate`).
* In demo mode the list is made up, so the flow can be tried offline.

### Understanding posts (`backend/app/llm.py`, `chat.py`)
* Provider: OpenAI if `OPENAI_API_KEY` is set, else Groq, else Claude (`LLM_PROVIDER` forces one).
  OpenAI and Groq share `chat.py` (both use the chat-completions API with a strict JSON schema);
  scoring runs in the background and the preview shows how many posts are left.
  OpenAI's model is `OPENAI_MODEL` (default `gpt-5-mini`, reasoning effort `low`).
* **Labels (once per post, shared):** the AI returns the kind of post (photo, text, shared),
  whether it is sponsored, which topics apply (`backend/app/topics.py`) and a short description.
* **Relevance (per participant description, cached by its hash):** a text-only request scores
  every candidate 0–1 against the free-text "Description of filter" and gives a short reason.
  0 means "you asked not to see this", 0.5 neutral, 1 exactly what was asked for.
* Model is `LLM_MODEL` (default `claude-opus-5-5`, effort `low`). For a cheaper pilot you can
  set it to `claude-haiku-5-5`. Every failure (no key, API error, refusal) falls back to
  keyword heuristics, so an issue is always produced.

### Ranking: each participant's "model" (`backend/app/ranking.py`)
A transparent weighted mean of five components (all 0–1), with weights the participant can
change under "What matters most… (advanced)":

| component | meaning |
|---|---|
| creator rank | the 1–5 rank set per creator |
| relevance | Claude's score against the participant's own words |
| importance | max of the ticked importance filters (high engagement, or a topic such as life events, news or sports) |
| engagement | percentile of likes + 3×comments *within that creator's own posts*, so a grandchild with 30 likes competes fairly with a celebrity |
| recency | exponential decay over the issue window |

Hard filters: content types switched off (globally or per creator), and posts the description
clearly excludes (relevance < 0.15). Each further post from the same creator is multiplied by
0.8, so one account can't fill the issue. If the window (day/week/month) has too few posts it is
widened up to 3×. The full preference JSON is stored in `magazines.prefs`; the editor shows the
score breakdown and the reason for every post, including the ones left out.

Content types: photos, videos & reels (printed as a still), text-only posts, shared images & memes,
and sponsored posts. The last two are off by default.

### PDF (`backend/app/pdf.py`)
Slot-based layout so the page limit always holds: page 1 = masthead + top story + 4 posts,
every further page = 6 posts (2 pages ≈ 11 posts). Posts fill the slots in score order,
captions are trimmed word-by-word in the browser until they fit. The participant's text size
and typography (Account settings) are used in the print. Chromium renders the PDF and a PNG
thumbnail of page 1 for the dashboard.

## For the study

* `PARTICIPANT_CODES=P01,P02,…` restricts who can log in (empty = any code).
* `TEST_CODES=TEST1,TEST2,TEST3` are test accounts for trying the flow back to back: logging in with
  one deletes everything it had (magazines, creators, issues and their files) and starts with an empty
  magazine; Settings also has a "Clear test account" button. Scraped posts stay cached, so a new test
  doesn't wait for Instagram. Give each tester their own code: two people on one code wipe each other.
* `ADMIN_KEY=…` enables `GET /api/admin/export?key=…`: every participant's preferences, creators,
  ranks and the list of posts (with scores) in each issue, as JSON.
* `AUTO_ISSUE=true` makes scheduled issues by itself; "Print an issue now" always works.

## API overview

| | |
|---|---|
| `POST /api/login` `{code}` | creates the participant on first login (with one default magazine) |
| `GET/PUT /api/me` | name, email, text size, typography |
| `GET/POST /api/magazines`, `GET/PUT/DELETE /api/magazines/{id}` | magazine settings + prefs |
| `POST /api/magazines/{id}/subscriptions` `{username}` | add creator (starts fetching) |
| `PUT/DELETE /api/subscriptions/{id}`, `POST …/refresh` | rank, per-creator content types |
| `POST /api/magazines/{id}/page` | live A4 page, with the score breakdown of every candidate |
| `POST /api/magazines/{id}/issues` | generate an issue now |
| `GET /api/issues`, `GET /api/issues/{id}/pdf`, `…/thumb` | issue list and files |
| `GET /api/status` | scraper mode, AI on/off, queue |

Auth is the `X-Participant` header (participant code). This is a study prototype, not a
secure login: run it behind HTTPS and only give codes to participants.

## Known limits

* Instagram changes and rate-limits unofficial access often. Expect occasional 401/429 pauses,
  especially without a session; the queue handles this but fetching 400 profiles takes hours, so
  add creators a day before a session or use demo mode for walkthroughs.
* Only Instagram is implemented; Telegram/Facebook are shown as placeholders, as in the wireframes.
* Videos are represented by their thumbnail; carousels by their first image.
# the-social-times
# the-social-times
