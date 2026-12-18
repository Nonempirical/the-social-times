import hmac
import html
import json
import logging
import re
import shutil
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, embed, issues, labelling, links, llm, mailer, pdf, scraper, study
from .db import ex, init_db, jload, now_iso, q, q1, tx
from .ranking import merged_prefs, rank_magazine, slots_for
from .worker import BACKUP_DIR, make_backup, worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def login_restricted() -> bool:
    """Only listed codes may log in: when PARTICIPANT_CODES is set, and always with real Instagram data."""
    return bool(config.PARTICIPANT_CODES) or (config.SCRAPER_MODE != "demo" and not config.ALLOW_OPEN_LOGIN)


def check_config():
    """Refuse to start in setups that would expose real people's posts or can't collect anything."""
    if config.SCRAPER_MODE not in ("demo", "instaloader", "apify"):
        raise RuntimeError(f"SCRAPER_MODE must be demo, instaloader or apify (got {config.SCRAPER_MODE!r})")
    if login_restricted() and not (config.PARTICIPANT_CODES or config.STUDY_CODES):
        raise RuntimeError("With real Instagram data, set PARTICIPANT_CODES or STUDY_CODES (or ALLOW_OPEN_LOGIN=true for a private test).")
    if config.SCRAPER_MODE == "apify" and not config.APIFY_TOKEN:
        raise RuntimeError("SCRAPER_MODE=apify needs APIFY_TOKEN")
    if config.MAIL_MODE not in ("", "log", "smtp", "resend"):
        raise RuntimeError(f"MAIL_MODE must be empty, log, smtp or resend (got {config.MAIL_MODE!r})")
    if config.MAIL_MODE in ("smtp", "resend") and not (config.PUBLIC_URL and "@localhost" not in config.MAIL_FROM):
        raise RuntimeError(f"MAIL_MODE={config.MAIL_MODE} needs PUBLIC_URL and MAIL_FROM")
    if config.MAIL_MODE == "smtp" and not config.SMTP_HOST:
        raise RuntimeError("MAIL_MODE=smtp needs SMTP_HOST (and usually SMTP_USER and SMTP_PASSWORD)")
    if config.MAIL_MODE == "resend" and not config.RESEND_API_KEY:
        raise RuntimeError("MAIL_MODE=resend needs RESEND_API_KEY")


@asynccontextmanager
async def lifespan(app: FastAPI):
    check_config()
    init_db()
    worker.start()
    yield
    worker.stop()


app = FastAPI(title="The Social Times", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])

CODE_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")


# --------------------------------------------------------------- media ----
@app.get("/media/{path:path}", include_in_schema=False)
def media(path: str, e: str = "", s: str = ""):
    """Cached pictures, only through signed links handed out to logged-in participants."""
    if not links.valid("/media/" + quote(path), e, s):
        raise HTTPException(401, "This link has expired. Reload the page.")
    f = (config.MEDIA_DIR / path).resolve()
    if config.MEDIA_DIR not in f.parents or not f.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(f, headers={"Cache-Control": "private, max-age=86400"})


# ---------------------------------------------------------------- auth ----
def current_user(x_participant: str = Header(default="")) -> dict:
    u = q1("SELECT * FROM users WHERE code=?", (x_participant.strip().upper(),))
    if not u:
        raise HTTPException(401, "Please log in with your participant code.")
    return u


class LoginIn(BaseModel):
    code: str


_failed_logins: dict[str, deque] = defaultdict(deque)
_login_lock = threading.Lock()
# wrong codes per IP address and window (seconds); generous, as a study room may share one address
LOGIN_TRIES, LOGIN_WINDOW = 30, 15 * 60


def _login_failed(ip: str, status: int, msg: str):
    with _login_lock:
        _failed_logins[ip].append(time.time())
    raise HTTPException(status, msg)


@app.post("/api/login")
def login(body: LoginIn, request: Request):
    ip = request.client.host if request.client else "?"
    with _login_lock:
        tries = _failed_logins[ip]
        while tries and tries[0] < time.time() - LOGIN_WINDOW:
            tries.popleft()
        if len(tries) >= LOGIN_TRIES:
            raise HTTPException(429, "Too many wrong codes. Please wait 15 minutes and try again.")
    code = body.code.strip().upper()
    if not CODE_RE.match(code):
        _login_failed(ip, 400, "Participant codes are 2-20 letters or digits, e.g. P07.")
    if login_restricted() and code not in config.PARTICIPANT_CODES | config.STUDY_CODES | config.TEST_CODES:
        _login_failed(ip, 403, "Unknown participant code.")
    u = q1("SELECT * FROM users WHERE code=?", (code,))
    if u and code in config.TEST_CODES:  # every test starts from scratch
        _wipe_user(u)
        u = None
    return user_public(u or _new_user(code))


def _new_user(code: str) -> dict:
    uid = ex("INSERT INTO users(code, name, created_at) VALUES (?,?,?)", (code, "", now_iso()))
    ex("INSERT INTO magazines(user_id, title, interval, page_limit, prefs, created_at, updated_at)"
       " VALUES (?,?,?,?,?,?,?)", (uid, "Slow Social Times", "week", 1, json.dumps(study.START_PREFS),
                                    now_iso(), now_iso()))
    return q1("SELECT * FROM users WHERE id=?", (uid,))


def _wipe_user(u: dict):
    """Everything of one participant: profile, magazines, creators chosen, groups, issues and their files.
    Scraped posts stay in the shared cache, so the next test doesn't wait for Instagram again."""
    shutil.rmtree(config.ISSUE_DIR / f"user{u['id']}", ignore_errors=True)
    ex("DELETE FROM users WHERE id=?", (u["id"],))  # magazines, subscriptions, groups, issues cascade


def user_public(u: dict) -> dict:
    return {k: u[k] for k in ("code", "name", "email", "text_size", "font", "lang")} | {"test": u["code"] in config.TEST_CODES,
                                                                                  "study": study.state(u)}


class MeIn(BaseModel):
    name: str | None = None
    email: str | None = None
    text_size: int | None = Field(default=None, ge=70, le=180)
    font: str | None = None
    lang: str | None = Field(default=None, pattern="^(en|sv|de)$")


@app.get("/api/me")
def me(u=Depends(current_user)):
    return user_public(u)


@app.post("/api/me/reset")
def reset_me(u=Depends(current_user)):
    """Clear a test account and start again with an empty magazine."""
    if u["code"] not in config.TEST_CODES:
        raise HTTPException(403, "Only test accounts can be cleared.")
    _wipe_user(u)
    return user_public(_new_user(u["code"]))


class StudyIn(BaseModel):
    step: int = Field(ge=0, le=2)


@app.post("/api/me/study")
def set_study_step(body: StudyIn, u=Depends(current_user)):
    """Move to another version of the study. Every version keeps its own settings (the ranking ignores the
    other versions' controls), so nothing is cleared; the settings of the version left are logged."""
    if body.step != study.state(u)["step"]:
        study.log_settings(u, body.step)
    ex("UPDATE users SET study_step=? WHERE id=?", (body.step, u["id"]))
    return user_public(q1("SELECT * FROM users WHERE id=?", (u["id"],)))


@app.put("/api/me")
def update_me(body: MeIn, u=Depends(current_user)):
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        ex(f"UPDATE users SET {k}=? WHERE id=?", (v, u["id"]))
    return user_public(q1("SELECT * FROM users WHERE id=?", (u["id"],)))


@app.delete("/api/me")
def delete_me(u=Depends(current_user)):
    """Deletes the participant: settings, magazines, creators chosen and every printed issue.
    Posts in the shared cache stay until no one follows the creator and they get old."""
    _wipe_user(u)
    logging.getLogger("api").info("participant %s deleted their data", u["code"])
    return {"ok": True}


# ----------------------------------------------------------- magazines ----
def own_magazine(mag_id: int, u: dict) -> dict:
    m = q1("SELECT * FROM magazines WHERE id=? AND user_id=?", (mag_id, u["id"]))
    if not m:
        raise HTTPException(404, "Magazine not found")
    return m


def magazine_public(m: dict, full: bool = False) -> dict:
    last = q1("SELECT * FROM issues WHERE magazine_id=? AND pdf_file IS NOT NULL AND hidden_at IS NULL ORDER BY id DESC LIMIT 1", (m["id"],))
    out = {
        "id": m["id"], "title": m["title"], "interval": m["interval"], "page_limit": m["page_limit"],
        "orientation": m.get("orientation") or "portrait",
        "last_published": last["created_at"] if last else None,
        "next_issue_at": issues.next_issue_at(m).isoformat(timespec="seconds"),
        "slots": slots_for(m["page_limit"]),
        "auto_mail": bool(m.get("auto_mail")),
        "mail": mailer.counts(m["id"]) if mailer.enabled() else None,
    }
    if full:
        out["prefs"] = merged_prefs(m["prefs"])
        subs = q("SELECT s.*, c.full_name, c.status, c.error, c.post_count, c.last_fetched_at, c.source FROM subscriptions s"
                 " LEFT JOIN creators c USING(username) WHERE s.magazine_id=? ORDER BY s.rank DESC, s.position IS NULL, s.position, s.id",
                 (m["id"],))
        for s in subs:
            if s["status"] == "ready" and not issues.creator_loaded(s):
                s["status"], s["post_count"] = "queued", 0
        out["loading"] = issues.loading_creators(m["id"])
        out["scoring"] = issues.scoring_left(m)
        out["following_lookup"] = config.FOLLOWING_LOOKUP
        out["groups"] = q("SELECT id, name FROM groups WHERE magazine_id=? ORDER BY id", (m["id"],))
        previews = latest_pictures([s["username"] for s in subs])
        out["subscriptions"] = [{
            "id": s["id"], "username": s["username"], "full_name": config.STUDY_CREATOR_NAMES.get(s["username"]) or s["full_name"] or "", "rank": s["rank"] or 3, "position": s["position"], "max_posts": s["max_posts"] or 0,
            "group_id": s["group_id"], "content_types": jload(s["content_types"], None), "status": s["status"] or "queued",
            "error": s["error"] or "", "post_count": s["post_count"] or 0, "last_fetched_at": s["last_fetched_at"],
            "avatar_url": links.avatar_url(s["username"]), "preview_url": previews.get(s["username"]),
        } for s in subs]
    return out


def latest_pictures(usernames: list[str]) -> dict[str, str]:
    """Signed link to each creator's newest picture, so participants can check they added the right person."""
    if not usernames:
        return {}
    rows = q(f"SELECT username, image_file, shortcode FROM posts WHERE image_file IS NOT NULL"
             f" AND username IN ({','.join('?' * len(usernames))}) ORDER BY taken_at DESC", usernames)
    out = {}
    for r in rows:
        if r["username"] not in out and (config.SCRAPER_MODE == "demo") == r["shortcode"].startswith("demo_"):
            out[r["username"]] = links.media_url(r["image_file"])
    return out


@app.get("/api/magazines")
def list_magazines(u=Depends(current_user)):
    return [magazine_public(m) for m in q("SELECT * FROM magazines WHERE user_id=? ORDER BY id", (u["id"],))]


class MagazineIn(BaseModel):
    title: str | None = Field(default=None, max_length=60)
    interval: str | None = Field(default=None, pattern="^(day|week|month)$")
    page_limit: int | None = Field(default=None, ge=1, le=6)
    orientation: str | None = Field(default=None, pattern="^(portrait|landscape)$")
    prefs: dict | None = None
    auto_mail: bool | None = None


@app.post("/api/magazines")
def create_magazine(body: MagazineIn, u=Depends(current_user)):
    mid = ex("INSERT INTO magazines(user_id, title, interval, page_limit, orientation, prefs, created_at, updated_at)"
             " VALUES (?,?,?,?,?,?,?,?)",
             (u["id"], body.title or "New magazine", body.interval or "week", body.page_limit or 1,
              body.orientation or "portrait",
              json.dumps(merged_prefs(body.prefs or study.START_PREFS)), now_iso(), now_iso()))
    return magazine_public(q1("SELECT * FROM magazines WHERE id=?", (mid,)), full=True)


@app.get("/api/magazines/{mag_id}")
def get_magazine(mag_id: int, u=Depends(current_user)):
    return magazine_public(own_magazine(mag_id, u), full=True)


@app.put("/api/magazines/{mag_id}")
def update_magazine(mag_id: int, body: MagazineIn, u=Depends(current_user)):
    m = own_magazine(mag_id, u)
    title = body.title.strip() if body.title and body.title.strip() else m["title"]
    prefs = merged_prefs(body.prefs) if body.prefs is not None else merged_prefs(m["prefs"])
    ex("UPDATE magazines SET title=?, interval=?, page_limit=?, orientation=?, prefs=?, updated_at=? WHERE id=?",
       (title, body.interval or m["interval"], body.page_limit or m["page_limit"],
        body.orientation or m.get("orientation") or "portrait", json.dumps(prefs), now_iso(), mag_id))
    if body.auto_mail is not None:
        ex("UPDATE magazines SET auto_mail=? WHERE id=?", (int(body.auto_mail), mag_id))
    return magazine_public(own_magazine(mag_id, u), full=True)


@app.delete("/api/magazines/{mag_id}")
def delete_magazine(mag_id: int, u=Depends(current_user)):
    own_magazine(mag_id, u)
    ex("DELETE FROM magazines WHERE id=?", (mag_id,))
    return {"ok": True}


# -------------------------------------------------------- subscriptions ----
class SubIn(BaseModel):
    username: str


@app.post("/api/magazines/{mag_id}/subscriptions")
def add_subscription(mag_id: int, body: SubIn, u=Depends(current_user)):
    own_magazine(mag_id, u)
    try:
        username = scraper.normalise_username(body.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if q1("SELECT 1 FROM subscriptions WHERE magazine_id=? AND username=?", (mag_id, username)):
        raise HTTPException(409, f"@{username} is already in this magazine.")
    # new creators go to the bottom of the priority list; the participant drags them up
    pos = q1("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM subscriptions WHERE magazine_id=?", (mag_id,))["p"]
    ex("INSERT INTO subscriptions(magazine_id, username, position, created_at) VALUES (?,?,?,?)",
       (mag_id, username, pos, now_iso()))
    worker.enqueue(username, front=True)  # start fetching right away
    return magazine_public(own_magazine(mag_id, u), full=True)


@app.get("/api/magazines/{mag_id}/suggestions")
def suggest_creators(mag_id: int, q_: str = Query(default="", alias="q"), u=Depends(current_user)):
    """Creators to offer in the "Add a creator" field. Free: nothing is fetched.

    The study's creator list (config.STUDY_CREATORS) is offered at once, even with nothing typed. From two
    letters on, creators followed by SUGGEST_MIN_FOLLOWERS or more participants are offered too."""
    own_magazine(mag_id, u)
    term = q_.strip().lstrip("@").casefold()
    if "/" in term:
        return []
    have = {r["username"] for r in q("SELECT username FROM subscriptions WHERE magazine_id=?", (mag_id,))}
    source = "demo" if config.SCRAPER_MODE == "demo" else "instagram"
    names = {r["username"]: r["full_name"] or "" for r in q(
        f"SELECT username, full_name FROM creators WHERE source=? AND username IN ({','.join('?' * len(config.STUDY_CREATORS))})",
        [source, *config.STUDY_CREATORS])} if config.STUDY_CREATORS else {}
    pool = [{"username": c, "full_name": config.STUDY_CREATOR_NAMES.get(c) or names.get(c, ""), "post_count": 0, "followers": 0, "study": i}
            for i, c in enumerate(config.STUDY_CREATORS) if c not in have]
    if len(term) >= 2:
        listed = set(config.STUDY_CREATORS)
        pool += [r | {"study": len(listed)} for r in q(
            "SELECT c.username, c.full_name, c.post_count, COUNT(DISTINCT m.user_id) AS followers FROM creators c"
            " JOIN subscriptions s USING(username) JOIN magazines m ON m.id = s.magazine_id"
            " WHERE c.status='ready' AND c.source=? AND c.username NOT IN"
            " (SELECT username FROM subscriptions WHERE magazine_id=?)"
            " GROUP BY c.username HAVING followers >= ?", (source, mag_id, config.SUGGEST_MIN_FOLLOWERS))
            if r["username"] not in listed]
    hits = []
    for r in pool:
        name = (r["full_name"] or "").casefold()
        # best match first: the handle or the name starts with what was typed, then a later word of the
        # name does, then it appears anywhere ("k": Kim Kardashian before Smitten Kitchen before ...k...)
        if not term or r["username"].startswith(term) or name.startswith(term):
            hits.append((0, r["study"], -r["followers"], r))
        elif any(w.startswith(term) for w in name.split()) or any(w.startswith(term) for w in re.split(r"[._]", r["username"])):
            hits.append((1, r["study"], -r["followers"], r))
        elif term in r["username"] or term in name:
            hits.append((2, r["study"], -r["followers"], r))
    hits = [r for *_, r in sorted(hits, key=lambda h: (h[0], h[1], h[2], h[3]["username"]))]
    if term:
        hits = hits[:8]
    previews = latest_pictures([r["username"] for r in hits])
    return [{"username": r["username"], "full_name": r["full_name"] or "", "post_count": r["post_count"] or 0,
             "avatar_url": links.avatar_url(r["username"]), "preview_url": previews.get(r["username"])} for r in hits]


class OrderItem(BaseModel):
    id: int
    rank: int = Field(ge=1, le=5)  # level: 5 = always … 1 = rarely


class OrderIn(BaseModel):
    items: list[OrderItem]  # every creator with its level, in the order shown (top first)


@app.put("/api/magazines/{mag_id}/order")
def reorder_subscriptions(mag_id: int, body: OrderIn, u=Depends(current_user)):
    """The participant's levels (5 always … 1 rarely) and the order within each level."""
    own_magazine(mag_id, u)
    mine = {r["id"]: r["rank"] for r in q("SELECT id, rank FROM subscriptions WHERE magazine_id=? ORDER BY position, id", (mag_id,))}
    seen, order = set(), []
    for it in body.items:
        if it.id in mine and it.id not in seen:
            seen.add(it.id)
            order.append((it.id, it.rank))
    order += [(i, r) for i, r in mine.items() if i not in seen]
    with tx() as c:
        for pos, (sid, rank) in enumerate(order):
            c.execute("UPDATE subscriptions SET position=?, rank=? WHERE id=?", (pos, rank, sid))
    return magazine_public(own_magazine(mag_id, u), full=True)


class BulkSubIn(BaseModel):
    usernames: list[str] = Field(max_length=300)


@app.post("/api/magazines/{mag_id}/subscriptions/bulk")
def add_subscriptions(mag_id: int, body: BulkSubIn, u=Depends(current_user)):
    """Several creators at once, e.g. ticked in the list of accounts the participant follows."""
    own_magazine(mag_id, u)
    names = []
    for raw in body.usernames:
        try:
            names.append(scraper.normalise_username(raw))
        except ValueError:
            continue
    for username in dict.fromkeys(names):
        if q1("SELECT 1 FROM subscriptions WHERE magazine_id=? AND username=?", (mag_id, username)):
            continue
        # at the bottom of the priority list, in the order they were ticked
        pos = q1("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM subscriptions WHERE magazine_id=?", (mag_id,))["p"]
        ex("INSERT INTO subscriptions(magazine_id, username, position, created_at) VALUES (?,?,?,?)",
           (mag_id, username, pos, now_iso()))
        worker.enqueue(username)
    return magazine_public(own_magazine(mag_id, u), full=True)


class FollowingIn(BaseModel):
    username: str


_last_lookup: dict[int, float] = {}  # user id -> time of their last lookup (each one costs Apify credit)


@app.post("/api/magazines/{mag_id}/following")
def following(mag_id: int, body: FollowingIn, u=Depends(current_user)):
    """The accounts a participant's *public* profile follows, to pick creators from.
    Opt-in and data-minimising: the list goes back to the browser and is not stored; only the
    accounts the participant then adds become subscriptions."""
    own_magazine(mag_id, u)
    if not config.FOLLOWING_LOOKUP:
        raise HTTPException(404, "Loading the accounts you follow is not switched on.")
    try:
        username = scraper.normalise_username(body.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if config.SCRAPER_MODE != "demo" and time.time() - _last_lookup.get(u["id"], 0) < 60:
        raise HTTPException(429, "Please wait a minute before loading the list again.")
    _last_lookup[u["id"]] = time.time()
    try:
        accounts = scraper.following(username)
    except scraper.FollowingUnavailable as e:
        raise HTTPException(502, str(e))
    added = {r["username"] for r in q("SELECT username FROM subscriptions WHERE magazine_id=?", (mag_id,))}
    accounts.sort(key=lambda a: (a["is_private"], a["username"]))
    return {"accounts": [a | {"added": a["username"] in added} for a in accounts]}


class SubUpdate(BaseModel):
    max_posts: int | None = Field(default=None, ge=0, le=12)  # most posts per issue; 0 = no limit
    content_types: dict | None = None
    clear_content_types: bool = False
    group_id: int | None = None  # 0 = no group


def own_sub(sub_id: int, u: dict) -> dict:
    s = q1("SELECT s.* FROM subscriptions s JOIN magazines m ON m.id=s.magazine_id WHERE s.id=? AND m.user_id=?",
           (sub_id, u["id"]))
    if not s:
        raise HTTPException(404, "Subscription not found")
    return s


@app.put("/api/subscriptions/{sub_id}")
def update_subscription(sub_id: int, body: SubUpdate, u=Depends(current_user)):
    s = own_sub(sub_id, u)
    if body.max_posts is not None:
        ex("UPDATE subscriptions SET max_posts=? WHERE id=?", (body.max_posts or None, sub_id))
    if body.group_id is not None:
        if body.group_id and not q1("SELECT 1 FROM groups WHERE id=? AND magazine_id=?", (body.group_id, s["magazine_id"])):
            raise HTTPException(404, "Group not found")
        ex("UPDATE subscriptions SET group_id=? WHERE id=?", (body.group_id or None, sub_id))
    if body.clear_content_types:
        ex("UPDATE subscriptions SET content_types=NULL WHERE id=?", (sub_id,))
    elif body.content_types is not None:
        ex("UPDATE subscriptions SET content_types=? WHERE id=?", (json.dumps(body.content_types), sub_id))
    return magazine_public(own_magazine(s["magazine_id"], u), full=True)


@app.delete("/api/subscriptions/{sub_id}")
def delete_subscription(sub_id: int, u=Depends(current_user)):
    s = own_sub(sub_id, u)
    ex("DELETE FROM subscriptions WHERE id=?", (sub_id,))
    return magazine_public(own_magazine(s["magazine_id"], u), full=True)


@app.post("/api/subscriptions/{sub_id}/refresh")
def refresh_subscription(sub_id: int, u=Depends(current_user)):
    s = own_sub(sub_id, u)
    worker.enqueue(s["username"], force=True, front=True)
    return {"ok": True}


# --------------------------------------------------------------- groups ----
class GroupIn(BaseModel):
    name: str = Field(max_length=40)


def own_group(group_id: int, u: dict) -> dict:
    g = q1("SELECT g.* FROM groups g JOIN magazines m ON m.id=g.magazine_id WHERE g.id=? AND m.user_id=?",
           (group_id, u["id"]))
    if not g:
        raise HTTPException(404, "Group not found")
    return g


@app.post("/api/magazines/{mag_id}/groups")
def add_group(mag_id: int, body: GroupIn, u=Depends(current_user)):
    m = own_magazine(mag_id, u)
    ex("INSERT INTO groups(magazine_id, name) VALUES (?,?)", (mag_id, body.name.strip() or "New group"))
    return magazine_public(m, full=True)


@app.put("/api/groups/{group_id}")
def rename_group(group_id: int, body: GroupIn, u=Depends(current_user)):
    g = own_group(group_id, u)
    ex("UPDATE groups SET name=? WHERE id=?", (body.name.strip() or g["name"], group_id))
    return magazine_public(own_magazine(g["magazine_id"], u), full=True)


@app.delete("/api/groups/{group_id}")
def delete_group(group_id: int, u=Depends(current_user)):
    g = own_group(group_id, u)  # its creators stay in the magazine, without a group
    ex("DELETE FROM groups WHERE id=?", (group_id,))
    return magazine_public(own_magazine(g["magazine_id"], u), full=True)


# ------------------------------------------------------- preview/issues ----
EXPLAIN = ("shortcode", "username", "full_name", "taken_at", "caption", "image_file", "description", "components",
           "score", "final", "reason", "matched", "excluded", "selected", "relevance_source")


class PageIn(MagazineIn):
    text_size: int | None = Field(default=None, ge=70, le=180)
    font: str | None = None
    lang: str | None = Field(default=None, pattern="^(en|sv|de)$")


def _draft(mag_id: int, body: PageIn, u: dict):
    """The magazine as it would be printed now, with unsaved settings applied. Nothing is stored."""
    m = own_magazine(mag_id, u)
    d = body.model_dump(exclude_none=True)
    user = u | {k: d.pop(k) for k in ("text_size", "font", "lang") if k in d}
    prompt_pending = False
    if "prefs" in d:
        prefs = merged_prefs(d["prefs"])
        if config.LLM_ENABLED:  # don't pay for AI scoring while someone is still typing
            prompt_pending = prefs["prompt"].strip() != merged_prefs(m["prefs"])["prompt"].strip()
            prefs["prompt"] = merged_prefs(m["prefs"])["prompt"]
        d["prefs"] = prefs
    m = m | d
    r = rank_magazine(m)
    n = q1("SELECT COALESCE(MAX(number),0)+1 AS n FROM issues WHERE magazine_id=?", (mag_id,))["n"]
    return (m, user, n, pdf.fit(r["selected"], m, user), r["window_start"], r.get("window_end") or now_iso()), r, prompt_pending


def _check_printable(m: dict):
    loading = issues.loading_creators(m["id"])
    if loading:
        raise HTTPException(409, "Still loading posts from " + ", ".join("@" + x for x in loading) + ".")
    if issues.scoring_left(m):
        raise HTTPException(409, "The AI is still reading your posts.")


@app.post("/api/magazines/{mag_id}/page")
def page_preview(mag_id: int, body: PageIn, u=Depends(current_user)):
    args, r, prompt_pending = _draft(mag_id, body, u)
    return {"html": pdf.preview_html(*args), "pages": args[0]["page_limit"], "title": args[0]["title"],
            "landscape": args[0].get("orientation") == "landscape",
            "weights": r.get("weights", {}), "prompt_pending": prompt_pending,
            "posts": [_explain(p) for p in r["selected"]],
            "left_out": [_explain(p) for p in r["posts"] if not p["selected"]]}


def _explain(p: dict) -> dict:
    return {k: p.get(k) for k in EXPLAIN} | {"image_url": links.media_url(p.get("image_file")),
                                               "avatar_url": links.avatar_url(p["username"])}


@app.post("/api/magazines/{mag_id}/page.pdf")
def page_pdf(mag_id: int, body: PageIn, u=Depends(current_user)):
    """The live preview as a PDF. It doesn't become an issue."""
    _check_printable(own_magazine(mag_id, u))
    args, _, _ = _draft(mag_id, body, u)
    return Response(issues.draft_pdf(pdf.build_html(*args)), media_type="application/pdf")


@app.post("/api/magazines/{mag_id}/issues")
def create_issue(mag_id: int, u=Depends(current_user)):
    m = own_magazine(mag_id, u)
    if not q1("SELECT 1 FROM subscriptions WHERE magazine_id=?", (mag_id,)):
        raise HTTPException(409, "Add at least one creator before printing.")
    _check_printable(m)
    if not rank_magazine(m)["selected"]:  # e.g. every creator private, or nothing fits the choices
        raise HTTPException(409, "There is nothing to print yet: no post fits this magazine.")
    return issues.generate_issue(mag_id, trigger="manual")


@app.get("/api/issues")
def list_issues(u=Depends(current_user)):
    rows = q("SELECT i.* FROM issues i JOIN magazines m ON m.id=i.magazine_id WHERE m.user_id=?"
             " AND i.pdf_file IS NOT NULL AND i.hidden_at IS NULL ORDER BY i.id DESC LIMIT 60", (u["id"],))
    return [issues.issue_public(i) for i in rows]


@app.get("/api/archive")
def archive(q: str = "", u=Depends(current_user)):
    """Every printed issue, with the topics and creators it printed; q searches captions and creators."""
    return issues.archive_entries(u["id"], q[:100])


@app.delete("/api/issues/{issue_id}")
def delete_issue(issue_id: int, u=Depends(current_user)):
    """Removes an issue from the participant's list. For the study it stays in the data (export), marked as removed."""
    i = q1("SELECT i.id FROM issues i JOIN magazines m ON m.id=i.magazine_id WHERE i.id=? AND m.user_id=?", (issue_id, u["id"]))
    if not i:
        raise HTTPException(404, "Issue not found")
    ex("UPDATE issues SET hidden_at=? WHERE id=?", (now_iso(), issue_id))
    return {"ok": True}


def _issue_file(issue_id: int, x_participant: str, field: str, request: Request | None = None):
    """The participant's own issue: by X-Participant header, or by a signed link (issue_public hands those out)."""
    if request is not None and links.valid(request.url.path, request.query_params.get("e"), request.query_params.get("s")):
        i = q1("SELECT * FROM issues WHERE id=? AND pdf_file IS NOT NULL", (issue_id,))
    else:
        i = q1("SELECT i.* FROM issues i JOIN magazines m ON m.id=i.magazine_id JOIN users u ON u.id=m.user_id"
               " WHERE i.id=? AND u.code=? AND i.pdf_file IS NOT NULL", (issue_id, x_participant.strip().upper()))
    if not i:
        raise HTTPException(404, "Issue not found")
    return i, config.ISSUE_DIR / i[field]


@app.get("/api/issues/{issue_id}/pdf")
def issue_pdf(issue_id: int, request: Request, x_participant: str = Header(default="")):
    i, path = _issue_file(issue_id, x_participant, "pdf_file", request)
    mag = q1("SELECT title FROM magazines WHERE id=?", (i["magazine_id"],))
    return FileResponse(path, media_type="application/pdf", filename=mailer.pdf_filename(mag["title"], i["number"]))


@app.get("/api/issues/{issue_id}/page")
def issue_page(issue_id: int, x_participant: str = Header(default="")):
    """A printed issue as HTML, for reading in the browser."""
    _, path = _issue_file(issue_id, x_participant, "pdf_file")
    path = path.with_suffix(".html")
    if not path.exists():
        raise HTTPException(404, "Issue not found")
    text = path.read_text(encoding="utf-8")
    return {"html": pdf.for_browser(text), "pages": text.count('<section class="page">'),
            "landscape": '<body class="landscape">' in text}


@app.get("/api/issues/{issue_id}/thumb")
def issue_thumb(issue_id: int, request: Request, x_participant: str = Header(default="")):
    _, path = _issue_file(issue_id, x_participant, "thumb_file", request)
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})


# -------------------------------------------------------- mailing list ----
def _mail_on():
    if not mailer.enabled():
        raise HTTPException(404, "Email is not switched on.")


def _own_recipient(mag_id: int, rid: int, u: dict) -> dict:
    own_magazine(mag_id, u)
    r = q1("SELECT * FROM mail_recipients WHERE id=? AND magazine_id=?", (rid, mag_id))
    if not r:
        raise HTTPException(404, "Address not found")
    return r


@app.get("/api/magazines/{mag_id}/recipients")
def list_recipients(mag_id: int, u=Depends(current_user)):
    _mail_on()
    own_magazine(mag_id, u)
    return [mailer.recipient_public(r) for r in q("SELECT * FROM mail_recipients WHERE magazine_id=? ORDER BY id", (mag_id,))]


class RecipientIn(BaseModel):
    email: str = Field(max_length=254)


@app.post("/api/magazines/{mag_id}/recipients")
def add_recipient(mag_id: int, body: RecipientIn, u=Depends(current_user)):
    """Add an address and send it the invitation; it receives issues only after confirming."""
    _mail_on()
    own_magazine(mag_id, u)
    email = body.email.strip().lower()
    if not mailer.valid_email(email):
        raise HTTPException(422, "That doesn't look like an email address.")
    r = q1("SELECT * FROM mail_recipients WHERE magazine_id=? AND email=?", (mag_id, email))
    if r and r["status"] != "unsubscribed":
        raise HTTPException(409, "This address is already on the list.")
    if not r:
        n = q1("SELECT COUNT(*) n FROM mail_recipients WHERE magazine_id=?", (mag_id,))["n"]
        if n >= config.MAIL_MAX_RECIPIENTS:
            raise HTTPException(409, f"A mailing list can have at most {config.MAIL_MAX_RECIPIENTS} addresses.")
        rid = ex("INSERT INTO mail_recipients(magazine_id, email, token, created_at) VALUES (?,?,?,?)",
                 (mag_id, email, mailer.new_token(), now_iso()))
    else:  # unsubscribed before and added again: ask again, with a fresh link
        rid = r["id"]
        if not mailer.can_invite(r):
            raise HTTPException(429, "An invitation was sent less than a day ago. Please try again tomorrow.")
        ex("UPDATE mail_recipients SET status='pending', token=?, confirmed_at=NULL WHERE id=?", (mailer.new_token(), rid))
    r = q1("SELECT * FROM mail_recipients WHERE id=?", (rid,))
    try:
        mailer.invite(r)
    except Exception as e:
        logging.getLogger("api").warning("invitation to recipient %s failed: %s", rid, e)
        raise HTTPException(502, "The invitation could not be sent. Please try again later.")
    return mailer.recipient_public(q1("SELECT * FROM mail_recipients WHERE id=?", (rid,)))


@app.post("/api/magazines/{mag_id}/recipients/{rid}/invite")
def reinvite_recipient(mag_id: int, rid: int, u=Depends(current_user)):
    _mail_on()
    r = _own_recipient(mag_id, rid, u)
    if r["status"] != "pending":
        raise HTTPException(409, "This address has already answered.")
    if not mailer.can_invite(r):
        raise HTTPException(429, "An invitation was sent less than a day ago. Please try again tomorrow.")
    try:
        mailer.invite(r)
    except Exception as e:
        logging.getLogger("api").warning("invitation to recipient %s failed: %s", rid, e)
        raise HTTPException(502, "The invitation could not be sent. Please try again later.")
    return mailer.recipient_public(q1("SELECT * FROM mail_recipients WHERE id=?", (rid,)))


@app.delete("/api/magazines/{mag_id}/recipients/{rid}")
def remove_recipient(mag_id: int, rid: int, u=Depends(current_user)):
    _own_recipient(mag_id, rid, u)
    ex("DELETE FROM mail_recipients WHERE id=?", (rid,))
    return {"ok": True}


class MailIssueIn(BaseModel):
    again: bool = False


@app.post("/api/issues/{issue_id}/mail")
def mail_issue(issue_id: int, body: MailIssueIn, u=Depends(current_user)):
    """Email an issue to the magazine's confirmed addresses (again=True: also to those who already had it)."""
    _mail_on()
    i = q1("SELECT i.* FROM issues i JOIN magazines m ON m.id=i.magazine_id WHERE i.id=? AND m.user_id=?"
           " AND i.pdf_file IS NOT NULL", (issue_id, u["id"]))
    if not i:
        raise HTTPException(404, "Issue not found")
    if not mailer.counts(i["magazine_id"])["active"]:
        raise HTTPException(409, "No one on the mailing list has confirmed yet.")
    return mailer.send_issue(issue_id, only_new=not body.again)


def _mail_page(kind: str, token: str, done: bool) -> HTMLResponse:
    r, mag, lang = mailer.by_token(token)
    if not r:
        return HTMLResponse(mailer.page(lang, "The Social Times", f"<h1>{mailer.tr(lang, 'This link is no longer valid.')}</h1>"), 404)
    title = mag["title"]
    if done:
        msg = ("Done. You will receive the next issues of “{title}”." if kind == "confirm"
               else "Done. You won't receive “{title}” any more.")
        return HTMLResponse(mailer.page(lang, title, f"<h1>{html.escape(mailer.tr(lang, msg, title=title))}</h1>"))
    ask = "Receive “{title}” by email?" if kind == "confirm" else "Stop receiving “{title}”?"
    button = "Confirm" if kind == "confirm" else "Yes, stop sending it"
    # a button, not the link itself: mail scanners open links on their own
    return HTMLResponse(mailer.page(lang, title, f"<h1>{html.escape(mailer.tr(lang, ask, title=title))}</h1>"
                                    f'<form method="post"><button>{html.escape(mailer.tr(lang, button))}</button></form>'))


@app.get("/api/mail/confirm/{token}", include_in_schema=False)
def mail_confirm_page(token: str):
    return _mail_page("confirm", token, False)


@app.post("/api/mail/confirm/{token}", include_in_schema=False)
def mail_confirm(token: str):
    r, _, _ = mailer.by_token(token)
    if r and r["status"] != "unsubscribed":
        mailer.confirm(r)
    return _mail_page("confirm", token, bool(r))


@app.get("/api/mail/unsubscribe/{token}", include_in_schema=False)
def mail_unsubscribe_page(token: str):
    return _mail_page("unsubscribe", token, False)


@app.post("/api/mail/unsubscribe/{token}", include_in_schema=False)
def mail_unsubscribe(token: str):
    """Also the one-click unsubscribe of mail programs (List-Unsubscribe-Post)."""
    r, _, _ = mailer.by_token(token)
    if r:
        mailer.unsubscribe(r)
    return _mail_page("unsubscribe", token, bool(r))


# ------------------------------------------------------------- status ----
@app.get("/api/status")
def status():
    """Also the health check of the hosting platform."""
    return {"scraper_mode": config.SCRAPER_MODE, "llm_enabled": config.LLM_ENABLED, "llm_provider": config.LLM_PROVIDER,
            "llm_model": llm.ai_name(), "label_model": config.LABEL_MODEL,
            "embeddings": f"{config.EMBED_PROVIDER}:{config.EMBED_MODEL}" if embed.enabled() else None,
            "instagram_session": bool(config.IG_SESSION_USER), "following_lookup": config.FOLLOWING_LOOKUP, "worker": worker.status(),
            "mail": config.MAIL_MODE if mailer.enabled() else None}


def admin(x_admin_key: str = Header(default=""), key: str = ""):
    """ADMIN_KEY in the X-Admin-Key header (preferred: it doesn't end up in logs) or ?key=."""
    given = x_admin_key or key
    if not config.ADMIN_KEY or not hmac.compare_digest(given.encode(), config.ADMIN_KEY.encode()):
        raise HTTPException(403, "Set ADMIN_KEY in .env and send it in the X-Admin-Key header.")


@app.get("/api/admin/backup", dependencies=[Depends(admin)])
def admin_backup():
    """The newest nightly copy of the database (made now if there is none yet)."""
    files = sorted(BACKUP_DIR.glob("social_times-*.db"))
    f = files[-1] if files else make_backup()
    return FileResponse(f, media_type="application/vnd.sqlite3", filename=f.name)


@app.post("/api/admin/label", dependencies=[Depends(admin)])
def admin_label(trial: int = 0):
    """Labels the post pool with Claude (LABEL_MODEL) in one Message Batch: ?trial=30 for a sample first,
    no trial for every post this model hasn't labelled yet. Then GET this URL for progress and the labels."""
    try:
        return labelling.start(trial=max(0, trial) or None)
    except Exception as e:  # e.g. a wrong key: say so instead of a bare 500
        logging.getLogger("api").exception("labelling batch failed to start")
        raise HTTPException(502, f"Could not start the labelling batch: {e}")


@app.get("/api/admin/label", dependencies=[Depends(admin)])
def admin_label_status():
    labelling.poll()
    return labelling.status()


@app.post("/api/admin/embed", dependencies=[Depends(admin)])
def admin_embed():
    """Embeds every post that has no vector from the current embedding model yet, now."""
    return labelling.embed_all()


@app.get("/api/admin/export", dependencies=[Depends(admin)])
def admin_export():
    """Study export: every participant's preferences ("model") and issue log."""
    out = []
    for u in q("SELECT * FROM users ORDER BY code"):
        mags = []
        for m in q("SELECT * FROM magazines WHERE user_id=?", (u["id"],)):
            mm = magazine_public(m, full=True)
            mm["issues"] = [dict(i, details=jload(i["details"], {}))
                            for i in q("SELECT * FROM issues WHERE magazine_id=? ORDER BY id", (m["id"],))]
            mags.append(mm)
        log = [dict(r, prefs=jload(r["prefs"], {}), levels=jload(r["levels"], {}))
               for r in q("SELECT version, to_version, magazine_id, prefs, levels, created_at FROM study_log"
                          " WHERE user_id=? ORDER BY id", (u["id"],))]
        out.append({"code": u["code"], "created_at": u["created_at"], "text_size": u["text_size"],
                    "font": u["font"], "magazines": mags, "study_log": log})
    return out


# ------------------------------------------------------------ frontend ----
if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = config.FRONTEND_DIST / path
        if path and f.is_file() and config.FRONTEND_DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html")
