# The Social Times – prototype

A printed A4 magazine made from the Instagram posts of the people you care about.
Participants log in with a study code, choose the creators they follow, say in their own
words what matters to them, and get a fixed-length PDF (default 2 A4 pages) right away
or on a daily / weekly / monthly schedule.

```
React (Vite) ──/api──▶ FastAPI ──▶ SQLite (users, magazines, post cache, issues)
                         │
                         ├─ background worker ─▶ Apify (hosted scraper) or Instaloader (public profiles)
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
  can try the whole flow offline. For real public Instagram profiles set `SCRAPER_MODE=apify`
  (recommended, see [Collecting posts with Apify](#collecting-posts-with-apify)) or `instaloader`.
  Real data also needs `PARTICIPANT_CODES`, otherwise the server refuses to start.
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

The app needs a server that keeps running (a background worker fetches posts and prints scheduled
issues), a disk that survives restarts (database, pictures, PDFs) and Chromium (for PDFs).
Serverless platforms such as Vercel don't offer these. Railway, Render, Fly.io or any VPS do.

**Railway (recommended: deploys from GitHub on every push)**

1. On https://railway.com create a project → *Deploy from GitHub repo* → pick this repository.
   Railway finds `railway.json` and builds the `Dockerfile`.
2. In the service: *Settings → Volumes → Add volume*, mount path `/data`. Without a volume every
   deploy starts with an empty database.
3. *Variables*: add at least `SCRAPER_MODE=apify`, `APIFY_TOKEN`, `PARTICIPANT_CODES`, `ADMIN_KEY`,
   and `GROQ_API_KEY` or `ANTHROPIC_API_KEY`. The rest of `.env.example` is optional.
4. *Settings → Networking → Generate domain* (or add your own). HTTPS is included.

The health check is `/api/status`. Every push to the connected branch deploys again; the data in
the volume stays. The app makes a database copy every night in `/data/backups` (the last 7 are
kept); download the newest with
`curl -H "X-Admin-Key: …" https://your-app/api/admin/backup -o backup.db`.

**Docker on your own server**

```bash
cp .env.example .env      # set SCRAPER_MODE, ANTHROPIC_API_KEY, PARTICIPANT_CODES, ADMIN_KEY
docker compose up -d --build
```

Data (SQLite database, image cache, PDFs) lives in `./data` on the host. Put a reverse proxy
(nginx/Caddy) with HTTPS in front of port 8000.

**Without Docker**: copy the folder, run `./start.sh` with `HOST=0.0.0.0` in `.env`, and keep it
running with systemd or `tmux`. Back up `backend/data/` (or your `DATA_DIR`).

## How the pieces work

### Collecting posts with Apify
Participants never need Instagram themselves: the server collects the public posts of the creators
they choose. Instagram quickly blocks requests that come straight from a server, so the
recommended mode uses [Apify](https://apify.com)'s Instagram scraper, which runs on Apify's own
servers and proxies.

1. Create a free Apify account (no credit card; $5 of usage every month).
2. Copy the API token from *Settings → API & Integrations* into `APIFY_TOKEN`, set `SCRAPER_MODE=apify`.
3. Choose a limit: `APIFY_MONTHLY_POST_LIMIT` counts billed results and pauses collection when it
   is reached. Already loaded posts keep printing, and creators show "collection paused".

Cost: about $1.50–2.70 per 1,000 posts (check the Actor's pricing tab). Each creator is fetched
once for all participants who follow them, and refreshes only ask for posts newer than the last
fetch. Up to `APIFY_BATCH` profiles go into one Apify run.

`APIFY_RESULTS_TYPE=details` asks for one result per profile (its latest ~12 posts and its profile
picture) instead of one per post. Try it once and compare the cost in the Apify console: if it is
billed as one result, it is about 10× cheaper.

**A one-off study session within the free plan** (e.g. 20 participants × 15 creators, one issue each):

```
SCRAPER_MODE=apify
POSTS_PER_CREATOR=4           # the default
REFRESH_HOURS=720            # don't fetch anyone again
AUTO_ISSUE=false             # participants print once, by hand
APIFY_MONTHLY_POST_LIMIT=2500
```

Add the creators a few hours before the session, so everything has loaded when participants arrive.

### Scraping (`backend/app/scraper.py`, `worker.py`)
* Apify: see above.
* Instaloader, anonymous by default. Optional throwaway account: run
  `instaloader --login THROWAWAY_USER` once on the server and set `IG_SESSION_USER` (and
  `IG_SESSION_FILE` if the session file isn't in the default place).
* Finding creators costs nothing extra: while a participant types, the field suggests creators
  that are already loaded (no Instagram search). To keep one person's family accounts private,
  only creators followed by at least `SUGGEST_MIN_FOLLOWERS` participants (default 2) are
  suggested. Once a newly added creator has loaded, the editor shows their name and latest post
  and asks "Is this the right person?", with a one-click remove.
* As soon as a participant adds a creator, the creator is put at the front of one shared queue.
  Profiles are fetched one at a time with a random 20–45 s pause; after a rate-limit answer
  the whole queue pauses for 30 minutes and retries by itself.
* Posts are cached per creator and shared between participants, so 40 participants × 10
  creators is usually far fewer than 400 profiles. Stale creators are refreshed every 12 h.
* Private or unknown profiles are shown as such in the UI. Only the last 40 days / 4 posts (`POSTS_PER_CREATOR`)
  are kept per creator.

### "Pick from the accounts you follow" (`scraper.following`, `POST /api/magazines/{id}/following`)
* Optional, next to adding creators by hand. A participant whose own profile is public types their
  username, and an Apify Actor (`APIFY_FOLLOWING_ACTOR`) lists the accounts it follows. They tick
  the ones they want; private accounts are counted but can't be picked.
* No Instagram login, no password or session of the participant's. GDPR: the list is sent to the
  participant's browser and never written to the database; only the accounts they add become
  subscriptions. One lookup per participant per minute. Its results are counted separately
  (`following_results_this_month` in `/api/status`), so they never use up `APIFY_MONTHLY_POST_LIMIT`;
  the size of one lookup is capped by `maxItems` in `APIFY_FOLLOWING_INPUT`.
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
| creator level | the level the participant drags each creator into: 5 always, 4 often, 3 normal, 2 sometimes, 1 rarely (0.9, 0.7, 0.5, 0.3, 0.1); creators in the same level are equal |
| relevance | Claude's score against the participant's own words |
| importance | 1 when the post has a ticked topic ("Most important to me": life events, everyday moments, travel & holidays, news & events, hobbies & sports, tips & how-tos); engagement counts only in its own row |
| engagement | percentile of likes + 3×comments *within that creator's own posts*, so a grandchild with 30 likes competes fairly with a celebrity |
| recency | exponential decay over the issue window |

Hard filters: content types switched off (globally or per creator), and posts the description
clearly excludes (relevance < 0.15). Each further post from the same creator is multiplied by
0.8, so one account can't fill the issue, and a participant can cap any creator at 1–4 posts per
issue ("Max" on the creator's card). New creators join at the bottom of level 3 (normal). If the window (day/week/month) has too few posts it is
widened up to 3×. The full preference JSON is stored in `magazines.prefs`; the editor shows the
score breakdown and the reason for every post, including the ones left out.

Content types: photos, videos & reels (printed as a still), text-only posts, shared images & memes,
and sponsored posts. The last two are off by default.

### PDF (`backend/app/pdf.py`)
Slot-based layout so the page limit always holds: page 1 = masthead + top story + 4 posts,
every further page = 6 posts (2 pages ≈ 11 posts). Posts fill the slots in score order,
and a caption that fits its box is printed exactly as posted. Only a caption that is too long
is first cleaned up (`clean_caption`): hashtag-only lines and trailing hashtags, "link in bio"
sentences, spacer lines (". . .") and empty lines are removed, and rows of more than 3 emoji are
cut to 3 (the words themselves and @mentions are never changed). If it still doesn't fit, it is
trimmed word by word with "…". The AI always reads the full caption. The participant's text size
and typography (Account settings) are used in the print. Chromium renders the PDF and a PNG
thumbnail of page 1 for the dashboard.

## For the study

* `PARTICIPANT_CODES=P01,P02,…` restricts who can log in. It is required with real Instagram data
  (`ALLOW_OPEN_LOGIN=true` overrides this for a private test). Prefer codes that are hard to
  guess; after 30 wrong codes from one address in 15 minutes, logins from it wait 15 minutes.
* `TEST_CODES=TEST1,…,TEST10` (the default) are test accounts for trying the flow back to back: logging in with
  one deletes everything it had (magazines, creators, issues and their files) and starts with an empty
  magazine; Settings also has a "Clear test account" button. They work even with `PARTICIPANT_CODES`.
  Scraped posts stay cached, so a new test doesn't wait for Instagram. Give each tester their own
  code: two people on one code wipe each other.
* `ADMIN_KEY=…` enables `GET /api/admin/export` (header `X-Admin-Key: …`): every participant's
  preferences, creators, ranks and the list of posts (with scores) in each issue, as JSON.
  `GET /api/admin/backup` downloads the newest database copy.
* `AUTO_ISSUE=true` makes scheduled issues by itself; "Print an issue now" always works.
  Scheduled issues are skipped while there is nothing to print.
* Participants can delete all their data (settings, magazines, printed issues) under Settings.
  Posts that no issue shows are deleted once they are 3 × `MAX_POST_AGE_DAYS` old.
* Pictures and PDF links are signed links that expire after 1–2 days, so the participant code
  never appears in a URL and the image cache isn't public.

## API overview

| | |
|---|---|
| `POST /api/login` `{code}` | creates the participant on first login (with one default magazine) |
| `GET/PUT /api/me` | name, email, text size, typography |
| `GET/POST /api/magazines`, `GET/PUT/DELETE /api/magazines/{id}` | magazine settings + prefs |
| `POST /api/magazines/{id}/subscriptions` `{username}` | add creator (starts fetching) |
| `PUT /api/magazines/{id}/order` `{items: [{id, rank}]}` | each creator's level (1–5) and the order within the levels, top first |
| `PUT/DELETE /api/subscriptions/{id}`, `POST …/refresh` | max posts per issue, group, per-creator content types |
| `POST /api/magazines/{id}/page` | live A4 page, with the score breakdown of every candidate |
| `POST /api/magazines/{id}/issues` | generate an issue now |
| `GET /api/issues`, `GET /api/issues/{id}/pdf`, `…/thumb` | issue list and files (signed links) |
| `DELETE /api/me` | delete the participant and all their data |
| `GET /api/status` | scraper mode, AI on/off, queue, Apify usage this month (also the health check) |
| `GET /api/admin/export`, `GET /api/admin/backup` | study export and database copy (`X-Admin-Key`) |

Auth is the `X-Participant` header (participant code). This is a study prototype, not a
secure login: run it behind HTTPS and only give codes to participants.

## Known limits

* Instagram changes and rate-limits unofficial access often. With Instaloader expect occasional
  401/429 pauses, especially without a session; the queue handles this but fetching 400 profiles
  takes hours, so add creators a day before a session or use demo mode for walkthroughs. Apify
  avoids most of this but costs money per result.
* Only Instagram is implemented; Telegram/Facebook are shown as placeholders, as in the wireframes.
* Videos are represented by their thumbnail; carousels by their first image.
# the-social-times
# the-social-times

## User Study II: three versions

Each participant goes through three personalisation versions, each showing only its own controls:
**A Prompt** (the "In your own words" field), **B Ranking** (creator levels) and **C Checkboxes**
("Type of content" and "Most important to me"). The order comes from the participant code: P*n* gets
sequence ((*n* − 1) mod 6) + 1 of ABC, ACB, BAC, BCA, CAB, CBA. Test accounts and other codes get A, B, C.

The bar under the header shows "Version *x* of 3" and the order. **Next version →** (and **← Previous**)
clears the preferences (prompt, levels, per-creator limits, checkboxes) in all of the participant's
magazines; the creators stay. The ranking ignores the controls of the versions not in use.

Focusing "Add a creator" lists the study's creators (`STUDY_CREATORS`, comma-separated, to change them);
typing filters the list.

### Version A: how the description is matched

One AI call turns the description into preferences: topics to boost or drop, ads and kinds of post to
leave out, and themes with the words that point to them in English, Swedish and German. Every post is then
scored at once from its cached labels, those words and, with `GEMINI_API_KEY`, the closeness of the post
to each theme (Gemini `gemini-embedding-001` vectors, 768 numbers stored as float16, 1.5 KB a post), so the
preview updates instantly. Posts are embedded when they are labelled; a background job catches up on the
rest at 80 a minute, inside the free tier's 100 a minute. If Gemini is missing, errors or rate-limits,
words and labels carry on alone. The best
`RERANK_TOP` (20) posts are read by the AI in the background, with the picture when there is hardly any
caption, and the preview refines itself. Without an AI key, keywords read the description.

### Post pool and daily fetch

Every creator someone follows, and the study's creator list, is fetched again once a day (`REFRESH_HOURS`)
and new posts are labelled right away. A new creator is loaded with its `POSTS_PER_CREATOR` (30) newest
posts, however old (up to `MAX_POST_AGE_DAYS`, 365); a daily refresh asks for at most `POSTS_PER_REFRESH`
(4) new ones. Issues choose from each creator's `KEEP_PER_CREATOR` (30) newest posts, whatever "Issued"
says, so all participants and versions draw from the same pool, even for creators who have not posted
lately. "How recent" decays gently (`RECENCY_DAYS`, 60: a month-old post still scores 0.6), so older posts
stay in the running. To fit a small data volume, only those 30 posts per creator are kept, plus any post a
printed issue shows.
