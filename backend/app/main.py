import json
import logging
import re
import shutil
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, issues, pdf, scraper
from .db import ex, init_db, jload, now_iso, q, q1
from .ranking import DEFAULT_PREFS, merged_prefs, rank_magazine, slots_for
from .worker import worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    worker.start()
    yield
    worker.stop()


app = FastAPI(title="The Social Times", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])
app.mount("/media", StaticFiles(directory=config.MEDIA_DIR), name="media")

CODE_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")


# ---------------------------------------------------------------- auth ----
def current_user(x_participant: str = Header(default="")) -> dict:
    u = q1("SELECT * FROM users WHERE code=?", (x_participant.strip().upper(),))
    if not u:
        raise HTTPException(401, "Please log in with your participant code.")
    return u


class LoginIn(BaseModel):
    code: str


@app.post("/api/login")
def login(body: LoginIn):
    code = body.code.strip().upper()
    if not CODE_RE.match(code):
        raise HTTPException(400, "Participant codes are 2-20 letters or digits, e.g. P07.")
    if config.PARTICIPANT_CODES and code not in config.PARTICIPANT_CODES and code not in config.TEST_CODES:
        raise HTTPException(403, "Unknown participant code.")
    u = q1("SELECT * FROM users WHERE code=?", (code,))
    if u and code in config.TEST_CODES:  # every test starts from scratch
        _wipe_user(u)
        u = None
    return user_public(u or _new_user(code))


def _new_user(code: str) -> dict:
    uid = ex("INSERT INTO users(code, name, created_at) VALUES (?,?,?)", (code, "", now_iso()))
    ex("INSERT INTO magazines(user_id, title, interval, page_limit, prefs, created_at, updated_at)"
       " VALUES (?,?,?,?,?,?,?)", (uid, "The Family Times", "week", 2, json.dumps(DEFAULT_PREFS),
                                    now_iso(), now_iso()))
    return q1("SELECT * FROM users WHERE id=?", (uid,))


def _wipe_user(u: dict):
    """Everything of one participant: profile, magazines, creators chosen, groups, issues and their files.
    Scraped posts stay in the shared cache, so the next test doesn't wait for Instagram again."""
    shutil.rmtree(config.ISSUE_DIR / f"user{u['id']}", ignore_errors=True)
    ex("DELETE FROM users WHERE id=?", (u["id"],))  # magazines, subscriptions, groups, issues cascade


def user_public(u: dict) -> dict:
    return {k: u[k] for k in ("code", "name", "email", "text_size", "font", "lang")} | {"test": u["code"] in config.TEST_CODES}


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


@app.put("/api/me")
def update_me(body: MeIn, u=Depends(current_user)):
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        ex(f"UPDATE users SET {k}=? WHERE id=?", (v, u["id"]))
    return user_public(q1("SELECT * FROM users WHERE id=?", (u["id"],)))


# ----------------------------------------------------------- magazines ----
def own_magazine(mag_id: int, u: dict) -> dict:
    m = q1("SELECT * FROM magazines WHERE id=? AND user_id=?", (mag_id, u["id"]))
    if not m:
        raise HTTPException(404, "Magazine not found")
    return m


def magazine_public(m: dict, full: bool = False) -> dict:
    last = q1("SELECT * FROM issues WHERE magazine_id=? ORDER BY id DESC LIMIT 1", (m["id"],))
    out = {
        "id": m["id"], "title": m["title"], "interval": m["interval"], "page_limit": m["page_limit"],
        "orientation": m.get("orientation") or "portrait",
        "last_published": last["created_at"] if last else None,
        "next_issue_at": issues.next_issue_at(m).isoformat(timespec="seconds"),
        "slots": slots_for(m["page_limit"]),
    }
    if full:
        out["prefs"] = merged_prefs(m["prefs"])
        subs = q("SELECT s.*, c.full_name, c.status, c.error, c.post_count, c.last_fetched_at, c.source FROM subscriptions s"
                 " LEFT JOIN creators c USING(username) WHERE s.magazine_id=? ORDER BY s.rank DESC, s.username",
                 (m["id"],))
        for s in subs:
            if s["status"] == "ready" and not issues.creator_loaded(s):
                s["status"], s["post_count"] = "queued", 0
        out["loading"] = issues.loading_creators(m["id"])
        out["scoring"] = issues.scoring_left(m)
        out["following_lookup"] = config.FOLLOWING_LOOKUP
        out["groups"] = q("SELECT id, name FROM groups WHERE magazine_id=? ORDER BY id", (m["id"],))
        out["subscriptions"] = [{
            "id": s["id"], "username": s["username"], "full_name": s["full_name"] or "", "rank": s["rank"],
            "group_id": s["group_id"], "content_types": jload(s["content_types"], None), "status": s["status"] or "queued",
            "error": s["error"] or "", "post_count": s["post_count"] or 0, "last_fetched_at": s["last_fetched_at"],
        } for s in subs]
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


@app.post("/api/magazines")
def create_magazine(body: MagazineIn, u=Depends(current_user)):
    mid = ex("INSERT INTO magazines(user_id, title, interval, page_limit, orientation, prefs, created_at, updated_at)"
             " VALUES (?,?,?,?,?,?,?,?)",
             (u["id"], body.title or "New magazine", body.interval or "week", body.page_limit or 2,
              body.orientation or "portrait",
              json.dumps(merged_prefs(body.prefs)), now_iso(), now_iso()))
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
    return magazine_public(own_magazine(mag_id, u), full=True)


@app.delete("/api/magazines/{mag_id}")
def delete_magazine(mag_id: int, u=Depends(current_user)):
    own_magazine(mag_id, u)
    ex("DELETE FROM magazines WHERE id=?", (mag_id,))
    return {"ok": True}


# -------------------------------------------------------- subscriptions ----
class SubIn(BaseModel):
    username: str
    rank: int = Field(default=3, ge=1, le=5)


@app.post("/api/magazines/{mag_id}/subscriptions")
def add_subscription(mag_id: int, body: SubIn, u=Depends(current_user)):
    own_magazine(mag_id, u)
    try:
        username = scraper.normalise_username(body.username)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if q1("SELECT 1 FROM subscriptions WHERE magazine_id=? AND username=?", (mag_id, username)):
        raise HTTPException(409, f"@{username} is already in this magazine.")
    ex("INSERT INTO subscriptions(magazine_id, username, rank, created_at) VALUES (?,?,?,?)",
       (mag_id, username, body.rank, now_iso()))
    worker.enqueue(username, front=True)  # start fetching right away
    return magazine_public(own_magazine(mag_id, u), full=True)


class BulkSubIn(BaseModel):
    usernames: list[str] = Field(max_length=300)
    rank: int = Field(default=3, ge=1, le=5)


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
        ex("INSERT INTO subscriptions(magazine_id, username, rank, created_at) VALUES (?,?,?,?)",
           (mag_id, username, body.rank, now_iso()))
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
    rank: int | None = Field(default=None, ge=1, le=5)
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
    if body.rank is not None:
        ex("UPDATE subscriptions SET rank=? WHERE id=?", (body.rank, sub_id))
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
    return (m, user, n, r["selected"], r["window_start"], r.get("window_end") or now_iso()), r, prompt_pending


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
            "posts": [{k: p.get(k) for k in EXPLAIN} for p in r["selected"]],
            "left_out": [{k: p.get(k) for k in EXPLAIN} for p in r["posts"] if not p["selected"]]}


@app.post("/api/magazines/{mag_id}/page.pdf")
def page_pdf(mag_id: int, body: PageIn, u=Depends(current_user)):
    """The live preview as a PDF. It doesn't become an issue."""
    _check_printable(own_magazine(mag_id, u))
    args, _, _ = _draft(mag_id, body, u)
    return Response(issues.draft_pdf(pdf.build_html(*args)), media_type="application/pdf")


@app.post("/api/magazines/{mag_id}/issues")
def create_issue(mag_id: int, u=Depends(current_user)):
    _check_printable(own_magazine(mag_id, u))
    return issues.generate_issue(mag_id, trigger="manual")


@app.get("/api/issues")
def list_issues(u=Depends(current_user)):
    rows = q("SELECT i.* FROM issues i JOIN magazines m ON m.id=i.magazine_id WHERE m.user_id=?"
             " ORDER BY i.id DESC LIMIT 60", (u["id"],))
    return [issues.issue_public(i) for i in rows]


def _issue_file(issue_id: int, x_participant: str, field: str):
    code = x_participant.strip().upper()
    i = q1("SELECT i.* FROM issues i JOIN magazines m ON m.id=i.magazine_id JOIN users u ON u.id=m.user_id"
           " WHERE i.id=? AND u.code=?", (issue_id, code))
    if not i:
        raise HTTPException(404, "Issue not found")
    return i, config.ISSUE_DIR / i[field]


@app.get("/api/issues/{issue_id}/pdf")
def issue_pdf(issue_id: int, p: str = "", x_participant: str = Header(default="")):
    # ?p=CODE lets a plain <a href> download work without custom headers
    i, path = _issue_file(issue_id, x_participant or p, "pdf_file")
    mag = q1("SELECT title FROM magazines WHERE id=?", (i["magazine_id"],))
    name = re.sub(r"[^A-Za-z0-9]+", "_", mag["title"]).strip("_") + f"_No{i['number']}.pdf"
    return FileResponse(path, media_type="application/pdf", filename=name)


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
def issue_thumb(issue_id: int, p: str = "", x_participant: str = Header(default="")):
    _, path = _issue_file(issue_id, x_participant or p, "thumb_file")
    return FileResponse(path, media_type="image/png")


# ------------------------------------------------------------- status ----
@app.get("/api/status")
def status():
    return {"scraper_mode": config.SCRAPER_MODE, "llm_enabled": config.LLM_ENABLED, "llm_provider": config.LLM_PROVIDER,
            "llm_model": config.CHAT_MODEL if config.USE_CHAT_API else config.LLM_MODEL,
            "instagram_session": bool(config.IG_SESSION_USER), "following_lookup": config.FOLLOWING_LOOKUP, "worker": worker.status()}


@app.get("/api/admin/export")
def admin_export(key: str = ""):
    """Study export: every participant's preferences ("model") and issue log."""
    if not config.ADMIN_KEY or key != config.ADMIN_KEY:
        raise HTTPException(403, "Set ADMIN_KEY in .env and pass ?key=...")
    out = []
    for u in q("SELECT * FROM users ORDER BY code"):
        mags = []
        for m in q("SELECT * FROM magazines WHERE user_id=?", (u["id"],)):
            mm = magazine_public(m, full=True)
            mm["issues"] = [dict(i, details=jload(i["details"], {}))
                            for i in q("SELECT * FROM issues WHERE magazine_id=? ORDER BY id", (m["id"],))]
            mags.append(mm)
        out.append({"code": u["code"], "created_at": u["created_at"], "text_size": u["text_size"],
                    "font": u["font"], "magazines": mags})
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
