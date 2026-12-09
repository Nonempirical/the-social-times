"""Fetch recent posts for creators and store them in the shared post cache.

Three back-ends:
  * apify       - Apify's hosted Instagram scraper (paid per result). Runs on Apify's servers
    and proxies, so it is not blocked like requests from our own server. Many profiles per run.
  * instaloader - real *public* Instagram profiles, straight from this server. Anonymous by default;
    set IG_SESSION_USER / IG_SESSION_FILE to use a throwaway account's session.
  * demo        - deterministic generated posts, so the whole pipeline can be
    tested offline (or when Instagram rate-limits you during a study session).
"""
import io
import json
import logging
import random
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests
from PIL import Image, ImageDraw, ImageFont

from . import config
from .db import ex, now_iso, q1, tx

log = logging.getLogger("scraper")


class RateLimited(Exception):
    pass


class ProfileUnavailable(Exception):
    def __init__(self, status: str, msg: str):
        super().__init__(msg)
        self.status = status


class Transient(Exception):
    """The Apify run timed out, the connection dropped or Apify had a hiccup: worth retrying soon."""


class CollectionPaused(Exception):
    """The scraping service's credit or our own monthly limit is used up. Already loaded posts still print."""


@dataclass
class FetchedPost:
    shortcode: str
    taken_at: datetime
    caption: str
    likes: int
    comments: int
    typename: str
    is_video: bool
    image_bytes: bytes | None
    accessibility: str
    url: str


USERNAME_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")


def normalise_username(raw: str) -> str:
    u = raw.strip()
    m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", u)
    if m:
        u = m.group(1)
    u = u.lstrip("@").strip("/").lower()
    if not USERNAME_RE.match(u):
        raise ValueError("That doesn't look like an Instagram username.")
    return u


def _save_image(username: str, shortcode: str, data: bytes | None) -> str | None:
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None
    img.thumbnail((1200, 1200))
    folder = config.MEDIA_DIR / username
    folder.mkdir(parents=True, exist_ok=True)
    rel = f"{username}/{shortcode}.jpg"
    img.save(config.MEDIA_DIR / rel, "JPEG", quality=85)
    return rel


def store(username: str, full_name: str | None, posts: list[FetchedPost], source: str) -> list[str]:
    """Upsert posts; returns the shortcodes that are new. full_name None keeps the stored one."""
    new = []
    files = {p.shortcode: _save_image(username, p.shortcode, p.image_bytes) for p in posts}
    with tx() as c:
        for p in posts:
            exists = c.execute("SELECT 1 FROM posts WHERE shortcode=?", (p.shortcode,)).fetchone()
            if exists:
                c.execute(
                    "UPDATE posts SET likes=?, comments=?, caption=?, fetched_at=?,"
                    " image_file=COALESCE(?, image_file) WHERE shortcode=?",
                    (p.likes, p.comments, p.caption, now_iso(), files[p.shortcode], p.shortcode),
                )
            else:
                new.append(p.shortcode)
                c.execute(
                    "INSERT INTO posts(shortcode, username, taken_at, caption, likes, comments, typename,"
                    " is_video, image_file, accessibility, url, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (p.shortcode, username, p.taken_at.isoformat(timespec="seconds"), p.caption or "",
                     p.likes, p.comments, p.typename, int(p.is_video), files[p.shortcode],
                     p.accessibility or "", p.url, now_iso()),
                )
        count = c.execute("SELECT COUNT(*) FROM posts WHERE username=? AND (?='demo' OR shortcode NOT LIKE 'demo\\_%' ESCAPE '\\')",
                          (username, source)).fetchone()[0]
        c.execute(
            "UPDATE creators SET full_name=COALESCE(?, full_name), status='ready', error='', last_fetched_at=?, post_count=?, source=?"
            " WHERE username=?",
            (full_name, now_iso(), count, source, username),
        )
    return new


def fetch(username: str) -> tuple[str, list[FetchedPost], str]:
    if config.SCRAPER_MODE == "demo":
        name, posts = demo_fetch(username)
        return name, posts, "demo"
    if config.SCRAPER_MODE == "apify":
        res = apify_fetch_many([username])[username]
        if isinstance(res, ProfileUnavailable):
            raise res
        name, posts = res
        return name or username, posts, "instagram"
    name, posts = instaloader_fetch(username)
    return name, posts, "instagram"


# --------------------------------------------------------------------------
# Instaloader
# --------------------------------------------------------------------------
_loader = None


def _get_loader():
    global _loader
    if _loader is None:
        import instaloader

        L = instaloader.Instaloader(
            download_pictures=False, download_videos=False, download_video_thumbnails=False,
            download_geotags=False, download_comments=False, save_metadata=False,
            compress_json=False, quiet=True, max_connection_attempts=1, request_timeout=30,
        )
        if config.IG_SESSION_USER:
            try:
                L.load_session_from_file(config.IG_SESSION_USER, config.IG_SESSION_FILE or None)
                log.info("Loaded Instagram session for %s", config.IG_SESSION_USER)
            except Exception as e:  # keep going anonymously
                log.warning("Could not load Instagram session (%s); continuing anonymously", e)
        _loader = L
    return _loader


def save_avatar(L, profile) -> None:
    try:
        resp = L.context._session.get(profile.profile_pic_url, timeout=30)
        if resp.ok:
            _save_image(profile.username, "_avatar", resp.content)
    except Exception as e:
        log.warning("profile picture failed for %s: %s", profile.username, e)


def has_avatar(username: str) -> bool:
    return (config.MEDIA_DIR / username / "_avatar.jpg").exists()


def fetch_avatar(username: str) -> None:
    """For creators that were loaded before profile pictures existed (one request)."""
    import instaloader

    L = _get_loader()
    save_avatar(L, instaloader.Profile.from_username(L.context, username))


def instaloader_fetch(username: str) -> tuple[str, list[FetchedPost]]:
    import instaloader
    from instaloader import exceptions as ie

    L = _get_loader()
    cutoff = datetime.now(timezone.utc) - timedelta(days=config.MAX_POST_AGE_DAYS)
    try:
        profile = instaloader.Profile.from_username(L.context, username)
        if profile.is_private and not profile.followed_by_viewer:
            raise ProfileUnavailable("private", "This profile is private. Only public profiles can be included.")
        save_avatar(L, profile)
        out: list[FetchedPost] = []
        for i, post in enumerate(profile.get_posts()):
            taken = post.date_utc.replace(tzinfo=timezone.utc)
            if taken < cutoff:
                if i < 6:  # old pinned posts come first and Instagram no longer flags them
                    continue
                break
            img = None
            try:
                resp = L.context._session.get(post.url, timeout=30)  # same session/headers as instaloader
                if resp.ok:
                    img = resp.content
            except Exception as e:
                log.warning("image download failed for %s: %s", post.shortcode, e)
            out.append(FetchedPost(
                shortcode=post.shortcode, taken_at=taken, caption=post.caption or "",
                likes=max(post.likes or 0, 0), comments=max(post.comments or 0, 0),
                typename=post.typename, is_video=post.is_video, image_bytes=img,
                accessibility=getattr(post, "accessibility_caption", "") or "",
                url=f"https://www.instagram.com/p/{post.shortcode}/",
            ))
            if len(out) >= config.POSTS_PER_CREATOR:
                break
        return profile.full_name or username, out
    except ProfileUnavailable:
        raise
    except ie.ProfileNotExistsException:
        raise ProfileUnavailable("not_found", "No Instagram profile with this name.")
    except (ie.LoginRequiredException, ie.TooManyRequestsException) as e:
        raise RateLimited(str(e))
    except ie.ConnectionException as e:
        msg = str(e)
        if any(s in msg for s in ("429", "401", "Please wait", "rate", "redirected to login")):
            raise RateLimited(msg)
        raise


# --------------------------------------------------------------------------
# Apify (hosted scraper, paid per result)
# --------------------------------------------------------------------------
APIFY_URL = "https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
TYPENAMES = {"Image": "GraphImage", "Video": "GraphVideo", "Sidecar": "GraphSidecar"}


def _month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def usage_this_month(kind: str = "") -> int:
    """Billed results this month: posts and profiles (kind ""), or following-list lookups ("following")."""
    r = q1("SELECT results FROM usage WHERE month=?", (_month() + (f"-{kind}" if kind else ""),))
    return r["results"] if r else 0


def add_usage(n: int, kind: str = "") -> None:
    if n:
        ex("INSERT INTO usage(month, results) VALUES (?, ?)"
           " ON CONFLICT(month) DO UPDATE SET results = results + excluded.results",
           (_month() + (f"-{kind}" if kind else ""), n))


def results_per_profile() -> int:
    """What one profile costs, in billed results, at most."""
    return 1 if config.APIFY_RESULTS_TYPE == "details" else config.POSTS_PER_CREATOR


def apify_budget_left() -> int | None:
    """Billed results left this month under APIFY_MONTHLY_POST_LIMIT (None = no limit)."""
    if config.APIFY_MONTHLY_POST_LIMIT <= 0:
        return None
    return max(0, config.APIFY_MONTHLY_POST_LIMIT - usage_this_month())


def _dt(s: str) -> datetime:
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _username_of(item: dict) -> str | None:
    for k in ("ownerUsername", "username"):
        if item.get(k):
            return str(item[k]).lower()
    for k in ("inputUrl", "url"):
        m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", str(item.get(k) or ""))
        if m and m.group(1) not in ("p", "reel", "explore"):
            return m.group(1).lower()
    return None


def _download(url: str | None) -> bytes | None:
    if not url:
        return None
    try:
        r = requests.get(url, timeout=30)
        return r.content if r.ok else None
    except requests.RequestException as e:
        log.warning("image download failed: %s", type(e).__name__)
        return None


def _apify_error(item: dict) -> ProfileUnavailable:
    text = f"{item.get('error', '')} {item.get('errorDescription', '')}".lower()
    if "private" in text:
        return ProfileUnavailable("private", "This profile is private. Only public profiles can be included.")
    if any(s in text for s in ("not_found", "not found", "does not exist", "doesn't exist", "no such")):
        return ProfileUnavailable("not_found", "No Instagram profile with this name.")
    return ProfileUnavailable("error", "Couldn't load this profile. Will retry later.")


def _apify_request(usernames: list[str], since: datetime | None) -> list[dict]:
    body = {
        "directUrls": [f"https://www.instagram.com/{u}/" for u in usernames],
        "resultsType": config.APIFY_RESULTS_TYPE,
        "resultsLimit": config.POSTS_PER_CREATOR,
        "addParentData": False,
    }
    if since:
        body["onlyPostsNewerThan"] = since.date().isoformat()
    try:
        r = requests.post(APIFY_URL.format(actor=config.APIFY_ACTOR.replace("/", "~")),
                          params={"format": "json", "clean": "true", "timeout": 280}, json=body, timeout=320,
                          headers={"Authorization": f"Bearer {config.APIFY_TOKEN}"})
    except requests.RequestException as e:
        raise Transient(f"Apify connection error: {type(e).__name__}") from e
    text = r.text.lower()
    if r.status_code == 429:
        raise RateLimited("Apify asked us to slow down")
    if r.status_code in (402, 403) and "memory" in text:  # too many runs at once, not out of credit
        raise Transient(f"Apify memory limit reached: {r.text[:200]}")
    if r.status_code in (402, 403) and any(s in text for s in ("limit", "usage", "credit", "plan")):
        raise CollectionPaused("Apify's monthly credit is used up.")
    if r.status_code == 401:
        raise RuntimeError("Apify rejected APIFY_TOKEN")
    if r.status_code == 408:
        raise Transient("Apify run took longer than 5 minutes")
    if r.status_code >= 500:
        raise Transient(f"Apify error {r.status_code}")
    if not r.ok:
        raise RuntimeError(f"Apify error {r.status_code}: {r.text[:300]}")
    items = r.json()
    return items if isinstance(items, list) else []


def apify_fetch_many(usernames: list[str], since: datetime | None = None
                     ) -> dict[str, tuple[str | None, list[FetchedPost]] | ProfileUnavailable]:
    """One Apify run for several profiles. Per username: (full name or None, posts) or ProfileUnavailable.

    `since`: only posts newer than this are requested (refreshes then pay only for new posts).
    """
    if not config.APIFY_TOKEN:
        raise RuntimeError("SCRAPER_MODE=apify needs APIFY_TOKEN")
    items = _apify_request(usernames, since)
    add_usage(len(items))
    wanted = set(usernames)
    cutoff = datetime.now(timezone.utc) - timedelta(days=config.MAX_POST_AGE_DAYS)
    names: dict[str, str | None] = {}
    raw: dict[str, list[dict]] = {u: [] for u in usernames}
    errors: dict[str, ProfileUnavailable] = {}
    avatars: dict[str, str] = {}

    for it in items:
        u = _username_of(it)
        if u not in wanted:
            continue
        if it.get("error") or it.get("errorDescription"):
            if "no_items" in str(it.get("error")).lower():  # nothing new since the last fetch
                continue
            errors[u] = _apify_error(it)
            continue
        if "latestPosts" in it or "followersCount" in it:  # a profile ("details" mode)
            names[u] = it.get("fullName") or None
            if it.get("profilePicUrlHD") or it.get("profilePicUrl"):
                avatars[u] = it.get("profilePicUrlHD") or it.get("profilePicUrl")
            if it.get("private") and not it.get("latestPosts"):
                errors[u] = ProfileUnavailable("private", "This profile is private. Only public profiles can be included.")
            raw[u] += it.get("latestPosts") or []
        else:  # a post ("posts" mode)
            names.setdefault(u, it.get("ownerFullName") or None)
            raw[u].append(it)

    out: dict[str, tuple[str | None, list[FetchedPost]] | ProfileUnavailable] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        for u in usernames:
            if u in errors and not raw[u]:
                out[u] = errors[u]
                continue
            posts = []
            for p in raw[u]:
                if not p.get("shortCode") or not p.get("timestamp"):
                    continue
                taken = _dt(p["timestamp"])
                if taken < cutoff or (since and taken < since - timedelta(days=1)):
                    continue  # also skips old pinned posts
                posts.append((taken, p))
            posts.sort(key=lambda x: x[0], reverse=True)
            posts = posts[:config.POSTS_PER_CREATOR]
            images = list(pool.map(lambda x: _download(x[1].get("displayUrl")), posts))
            out[u] = (names.get(u), [FetchedPost(
                shortcode=p["shortCode"], taken_at=taken, caption=p.get("caption") or "",
                likes=max(int(p.get("likesCount") or 0), 0), comments=max(int(p.get("commentsCount") or 0), 0),
                typename=TYPENAMES.get(p.get("type"), str(p.get("type") or "")), is_video=p.get("type") == "Video",
                image_bytes=img, accessibility=p.get("alt") or "",
                url=p.get("url") or f"https://www.instagram.com/p/{p['shortCode']}/",
            ) for (taken, p), img in zip(posts, images)])
            pic = avatars.get(u) or next((x.get("ownerProfilePicUrl") for _, x in posts if x.get("ownerProfilePicUrl")), None)
            if pic:
                _save_image(u, "_avatar", _download(pic))
    return out


# --------------------------------------------------------------------------
# "Who does this participant follow?" (public profiles only, nothing is stored)
# --------------------------------------------------------------------------
class FollowingUnavailable(Exception):
    pass


def following(username: str) -> list[dict]:
    """The accounts a public profile follows: [{username, full_name, is_private}].
    The list is returned to the participant's browser only; it is not written to the database."""
    if config.SCRAPER_MODE == "demo":
        return demo_following(username)
    if not (config.APIFY_TOKEN and config.APIFY_FOLLOWING_ACTOR):
        raise FollowingUnavailable("Loading the accounts you follow is not switched on.")
    payload = json.loads(config.APIFY_FOLLOWING_INPUT.replace("{username}", username))
    try:
        r = requests.post(APIFY_URL.format(actor=config.APIFY_FOLLOWING_ACTOR.replace("/", "~")),
                          params={"format": "json", "clean": "true", "timeout": 280}, json=payload, timeout=320,
                          headers={"Authorization": f"Bearer {config.APIFY_TOKEN}"})
        items = r.json() if r.ok else None
    except (requests.RequestException, ValueError) as e:
        log.warning("following lookup failed: %s", type(e).__name__)
        items = None
    if not isinstance(items, list):
        if items is None and "r" in locals():
            log.warning("following lookup: Apify answered %s: %s", r.status_code, r.text[:300])
        raise FollowingUnavailable("We couldn't load the accounts you follow right now. Please try again later.")
    # Counted on its own: one lookup can return thousands of accounts, and that must never use up
    # the monthly limit for posts (which would stop all collection). Size is capped by the Actor input.
    add_usage(len(items), "following")
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict) or it.get("error"):
            continue
        u = str(next((it[k] for k in ("username", "userName", "user_name") if it.get(k)), "")).lower().lstrip("@")
        if not USERNAME_RE.match(u) or u == username or u in seen:
            continue
        seen.add(u)
        name = next((it[k] for k in ("full_name", "fullName", "name") if it.get(k)), "")
        private = next((it[k] for k in ("is_private", "isPrivate", "private") if k in it), False)
        out.append({"username": u, "full_name": str(name), "is_private": bool(private)})
    if not out:
        raise FollowingUnavailable("We found no accounts. Is your profile public?")
    return out


def demo_following(username: str) -> list[dict]:
    rnd = random.Random(sum(ord(c) for c in username))
    first = ["anna", "erik", "maja", "johan", "sara", "lars", "elin", "oskar", "lisa", "nils", "ida", "karl"]
    last = ["svensson", "lind", "berg", "holm", "nyberg", "ek", "dahl", "strom"]
    names = sorted({f"{rnd.choice(first)}.{rnd.choice(last)}" for _ in range(30)})
    return [{"username": u, "full_name": u.replace(".", " ").title(), "is_private": rnd.random() < 0.25} for u in names]


# --------------------------------------------------------------------------
# Demo generator (offline, deterministic per username)
# --------------------------------------------------------------------------
DEMO_CAPTIONS = [
    ("photo", "Sunday pancakes with the whole family 🥞 Grandma's recipe never fails."),
    ("photo", "First day at my new job! Nervous but so excited. Thank you all for the support ❤️"),
    ("photo", "We got engaged!!! 💍 Still can't believe it. #engaged"),
    ("photo", "Two weeks of sun in Crete ☀️ Back home tomorrow. #holiday #greece"),
    ("photo", "Midsummer by the lake, flower crowns and herring as tradition demands 🌼"),
    ("photo", "Happy 80th birthday to the best grandpa in the world 🎂"),
    ("photo", "Graduated! Five years of hard work, finally done 🎓"),
    ("photo", "Little Elsa was born on Tuesday, 3.4 kg and perfectly healthy 👶"),
    ("photo", "Our new apartment in Majorna, boxes everywhere 📦 #movingday"),
    ("photo", "Autumn walk in Slottsskogen, the leaves are unreal today 🍂"),
    ("photo", "Football practice in the rain. We won 3-1 ⚽"),
    ("photo", "Made cinnamon buns for kanelbullens dag, way too many of them"),
    ("photo", "Skiing trip in Åre with the uni crew ⛷️ #vacation"),
    ("photo", "Coffee and a good book, perfect slow Saturday ☕"),
    ("photo", "Concert night! Absolutely incredible show 🎶"),
    ("shared", "When you open the fridge for the 5th time hoping something new appeared 😂 #meme"),
    ("shared", "Repost: 10 tips for a better morning routine (via @wellnessdaily)"),
    ("shared", "Monday mood. #relatable #memes"),
    ("shared", "Sale! 30% off everything this weekend only, link in bio #ad"),
    ("photo", "Milkshake Monday 🥤 trying every flavour in town"),
    ("photo", "Another milkshake, salted caramel this time 🥤"),
    ("photo", "Christmas market in Liseberg, the lights are magical 🎄"),
]
PALETTE = [(232, 93, 4), (35, 110, 190), (40, 150, 90), (190, 50, 90), (120, 80, 170), (220, 170, 30), (60, 60, 60)]


def _demo_image(seed: int, label: str, kind: str) -> bytes:
    rnd = random.Random(seed)
    w, h = 1080, 1080
    a, b = rnd.sample(PALETTE, 2)
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3)))
    for _ in range(6):
        x, y, r = rnd.randint(0, w), rnd.randint(0, h), rnd.randint(60, 260)
        d.ellipse([x - r, y - r, x + r, y + r], outline=(255, 255, 255), width=6)
    try:
        font = ImageFont.load_default(size=64)
    except TypeError:
        font = ImageFont.load_default()
    text = ("SHARED" if kind == "shared" else "DEMO PHOTO") + "\n" + label[:28]
    d.multiline_text((60, h - 220), text, fill=(255, 255, 255), font=font, spacing=12)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def demo_fetch(username: str) -> tuple[str, list[FetchedPost]]:
    seed = sum(ord(c) * (i + 1) for i, c in enumerate(username))
    rnd = random.Random(seed)
    now = datetime.now(timezone.utc)
    n = rnd.randint(8, 14)
    base_likes = rnd.choice([30, 80, 200, 1500])
    posts = []
    picks = rnd.sample(DEMO_CAPTIONS, n)
    for i, (kind, caption) in enumerate(picks):
        age = timedelta(days=rnd.uniform(0, config.MAX_POST_AGE_DAYS - 5), hours=rnd.uniform(0, 23))
        sc = f"demo_{username}_{i}"
        likes = int(base_likes * rnd.uniform(0.3, 2.5) * (1.8 if "!" in caption else 1))
        posts.append(FetchedPost(
            shortcode=sc, taken_at=now - age, caption=caption, likes=likes,
            comments=int(likes * rnd.uniform(0.02, 0.15)), typename="GraphImage", is_video=False,
            image_bytes=_demo_image(seed + i, caption.split(" ")[0] + " " + caption.split(" ")[1], kind),
            accessibility="", url="",
        ))
    full = username.replace("_", " ").replace(".", " ").title()
    return full, posts


def mark(username: str, status: str, error: str = ""):
    ex("UPDATE creators SET status=?, error=? WHERE username=?", (status, error, username))
