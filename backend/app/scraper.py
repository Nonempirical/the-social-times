"""Fetch recent posts for one creator and store them in the shared post cache.

Three back-ends:
  * instaloader - real *public* Instagram profiles. Anonymous by default; set
    IG_SESSION_USER / IG_SESSION_FILE to use a throwaway account's session.
  * apify       - real public profiles through Apify's hosted Instagram Scraper (APIFY_TOKEN).
    Faster and no account of ours at risk; several creators are fetched in one run.
  * demo        - deterministic generated posts, so the whole pipeline can be
    tested offline (or when Instagram rate-limits you during a study session).
"""
import io
import json
import logging
import random
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests
from PIL import Image, ImageDraw, ImageFont

from . import config
from .db import ex, now_iso, tx

log = logging.getLogger("scraper")


class RateLimited(Exception):
    pass


class ProfileUnavailable(Exception):
    def __init__(self, status: str, msg: str):
        super().__init__(msg)
        self.status = status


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


def store(username: str, full_name: str, posts: list[FetchedPost], source: str) -> list[str]:
    """Upsert posts; returns the shortcodes that are new."""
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
            "UPDATE creators SET full_name=?, status='ready', error='', last_fetched_at=?, post_count=?, source=?"
            " WHERE username=?",
            (full_name, now_iso(), count, source, username),
        )
    return new


def fetch(username: str) -> tuple[str, list[FetchedPost], str]:
    if config.SCRAPER_MODE == "demo":
        name, posts = demo_fetch(username)
        return name, posts, "demo"
    if config.SCRAPER_MODE == "apify":
        got = apify_fetch_many([username])[username]
        if isinstance(got, Exception):
            raise got
        return got[0], got[1], "instagram"
    name, posts = instaloader_fetch(username)
    return name, posts, "instagram"


def fetch_many(usernames: list[str]) -> dict[str, tuple[str, list[FetchedPost], str] | Exception]:
    """Several creators at once (one Apify run). Other modes fetch them one by one.
    A profile that can't be read maps to its ProfileUnavailable; RateLimited is raised for the whole batch."""
    if config.SCRAPER_MODE != "apify":
        out = {}
        for u in usernames:
            try:
                out[u] = fetch(u)
            except ProfileUnavailable as e:
                out[u] = e
        return out
    return {u: (v if isinstance(v, Exception) else (v[0], v[1], "instagram"))
            for u, v in apify_fetch_many(usernames).items()}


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
    if config.SCRAPER_MODE == "apify":
        _apify_details([username])
        return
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
# Apify (hosted scrapers; the token never leaves the server)
# --------------------------------------------------------------------------
class ApifyError(Exception):
    pass


def _apify_run(actor: str, payload: dict, timeout: int = 280) -> list[dict]:
    """Run an Actor, wait for it and return its dataset items."""
    if not config.APIFY_TOKEN:
        raise ApifyError("APIFY_TOKEN is not set.")
    try:
        r = requests.post(
            f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items",
            params={"timeout": timeout, "clean": "true", "format": "json"}, json=payload,
            headers={"Authorization": f"Bearer {config.APIFY_TOKEN}"}, timeout=timeout + 30,
        )
    except requests.RequestException as e:
        raise ApifyError(f"Apify connection error: {type(e).__name__}")
    if r.status_code == 429:
        raise RateLimited("Apify rate limit")
    if r.status_code == 402:
        raise ApifyError("The Apify account is out of credit.")
    if r.status_code not in (200, 201):
        raise ApifyError(f"Apify answered {r.status_code}: {r.text[:300]}")
    try:
        items = r.json()
    except ValueError:
        raise ApifyError("Apify sent an unreadable answer")
    return items if isinstance(items, list) else []


def _first(d: dict, *keys, default=None):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return default


def _owner(item: dict) -> str:
    u = _first(item, "ownerUsername", "username")
    if not u:  # error items only carry the URL that was asked for
        m = re.search(r"instagram\.com/([A-Za-z0-9._]+)", str(_first(item, "inputUrl", "url", default="")))
        u = m.group(1) if m else ""
    return u.lower()


def _apify_error(item: dict) -> ProfileUnavailable:
    text = f"{item.get('error', '')} {item.get('errorDescription', '')}".lower()
    if "private" in text or "restricted" in text:
        return ProfileUnavailable("private", "This profile is private. Only public profiles can be included.")
    return ProfileUnavailable("not_found", "No Instagram profile with this name.")


def _download(url: str | None) -> bytes | None:
    if not url:
        return None
    try:
        resp = requests.get(url, timeout=30)
        return resp.content if resp.ok else None
    except requests.RequestException as e:
        log.warning("image download failed: %s", type(e).__name__)
        return None


TYPENAMES = {"Image": "GraphImage", "Video": "GraphVideo", "Sidecar": "GraphSidecar"}


def _apify_post(item: dict) -> FetchedPost | None:
    sc = _first(item, "shortCode", "shortcode")
    ts = _first(item, "timestamp", "takenAt")
    if not sc or not ts:
        return None
    try:
        taken = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None
    if taken.tzinfo is None:
        taken = taken.replace(tzinfo=timezone.utc)
    kind = str(item.get("type") or "Image")
    return FetchedPost(
        shortcode=sc, taken_at=taken, caption=item.get("caption") or "",
        likes=max(int(item.get("likesCount") or 0), 0),  # -1 when the creator hides likes
        comments=max(int(item.get("commentsCount") or 0), 0),
        typename=TYPENAMES.get(kind, kind), is_video=kind == "Video" or item.get("productType") == "clips",
        image_bytes=_download(_first(item, "displayUrl", "thumbnailUrl")),
        accessibility=item.get("alt") or "", url=item.get("url") or f"https://www.instagram.com/p/{sc}/",
    )


def _apify_details(usernames: list[str]) -> dict[str, dict]:
    """Profile details (name, picture, private flag); saves the profile pictures."""
    items = _apify_run(config.APIFY_POSTS_ACTOR, {
        "directUrls": [f"https://www.instagram.com/{u}/" for u in usernames],
        "resultsType": "details", "resultsLimit": 1,
    })
    out = {}
    for it in items:
        u = _owner(it)
        if u not in usernames:
            continue
        out[u] = it
        if not it.get("error"):
            data = _download(_first(it, "profilePicUrlHD", "profilePicUrl"))
            if data:
                _save_image(u, "_avatar", data)
    return out


def apify_fetch_many(usernames: list[str]) -> dict[str, tuple[str, list[FetchedPost]] | ProfileUnavailable]:
    try:
        items = _apify_run(config.APIFY_POSTS_ACTOR, {
            "directUrls": [f"https://www.instagram.com/{u}/" for u in usernames],
            "resultsType": "posts",
            "resultsLimit": config.POSTS_PER_CREATOR,
            "onlyPostsNewerThan": f"{config.MAX_POST_AGE_DAYS} days",
        })
    except ApifyError as e:
        log.warning("%s", e)
        raise RateLimited(str(e))  # the worker pauses and retries later
    cutoff = datetime.now(timezone.utc) - timedelta(days=config.MAX_POST_AGE_DAYS)
    posts: dict[str, list[FetchedPost]] = {u: [] for u in usernames}
    names: dict[str, str] = {}
    errors: dict[str, ProfileUnavailable] = {}
    for it in items:
        u = _owner(it)
        if u not in posts:
            continue
        if it.get("error"):
            errors[u] = _apify_error(it)
            continue
        names[u] = names.get(u) or it.get("ownerFullName") or ""
        p = _apify_post(it)
        if p and p.taken_at >= cutoff and len(posts[u]) < config.POSTS_PER_CREATOR:  # pinned posts can be old
            posts[u].append(p)
    # Profile pictures, and why a profile gave nothing, come from a second (cheap) run.
    need = [u for u in usernames if u not in errors and (not has_avatar(u) or not posts[u])]
    details = {}
    if need:
        try:
            details = _apify_details(need)
        except (ApifyError, RateLimited) as e:
            log.warning("profile details failed: %s", e)
    out = {}
    for u in usernames:
        d = details.get(u, {})
        if u in errors and not posts[u]:
            out[u] = errors[u]
        elif d.get("error") and not posts[u]:
            out[u] = _apify_error(d)
        elif d.get("private") and not posts[u]:
            out[u] = ProfileUnavailable("private", "This profile is private. Only public profiles can be included.")
        else:  # a public profile without recent posts is fine: it just has nothing to print
            out[u] = (d.get("fullName") or names.get(u) or u, posts[u])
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
        items = _apify_run(config.APIFY_FOLLOWING_ACTOR, payload)
    except (ApifyError, RateLimited) as e:
        log.warning("following lookup failed: %s", e)
        raise FollowingUnavailable("We couldn't load the accounts you follow right now. Please try again later.")
    out, seen = [], set()
    for it in items:
        if it.get("error"):
            continue
        u = str(_first(it, "username", "userName", "user_name", default="")).lower().lstrip("@")
        if not USERNAME_RE.match(u) or u == username or u in seen:
            continue
        seen.add(u)
        out.append({"username": u, "full_name": str(_first(it, "full_name", "fullName", "name", default="")),
                    "is_private": bool(_first(it, "is_private", "isPrivate", "private", default=False))})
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
