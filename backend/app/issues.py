import json
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, links, llm, mailer, pdf
from .db import ex, now_iso, parse_dt, q, q1, tx
from .ranking import INTERVAL_DAYS, rank_magazine
from .topics import norm_topics

_render_lock = threading.Lock()  # one Chromium at a time keeps a small server happy


def next_issue_at(mag: dict) -> datetime:
    last = q1("SELECT created_at FROM issues WHERE magazine_id=? ORDER BY id DESC LIMIT 1", (mag["id"],))
    base = parse_dt(last["created_at"]) if last else parse_dt(mag["created_at"])
    return base + timedelta(days=INTERVAL_DAYS.get(mag["interval"], 7))


def creator_loaded(c: dict) -> bool:
    """Has posts from the current source (leftover demo posts don't count once real fetching is on)."""
    return bool(c["last_fetched_at"]) and (c["source"] == "demo") == (config.SCRAPER_MODE == "demo")


def loading_creators(mag_id: int) -> list[str]:
    """Creators still waiting for their first posts. Failed or private profiles don't block an issue."""
    rows = q("SELECT s.username, c.status, c.source, c.last_fetched_at FROM subscriptions s"
             " LEFT JOIN creators c USING(username) WHERE s.magazine_id=? ORDER BY s.username", (mag_id,))
    return [r["username"] for r in rows
            if not creator_loaded(r) and r["status"] not in ("error", "private", "not_found", "paused")]


def scoring_left(mag: dict) -> int:
    """Posts the AI still has to read (OpenAI and Groq work in the background). Looking also starts it."""
    if not config.USE_CHAT_API:
        return 0
    prefs = rank_magazine(mag)["prefs"]
    return llm.scoring_left(prefs["prompt"])


def draft_pdf(html_text: str) -> bytes:
    with tempfile.TemporaryDirectory() as d, _render_lock:
        return pdf.render(html_text, Path(d), "draft")[0].read_bytes()


def generate_issue(mag_id: int, trigger: str = "manual") -> dict:
    mag = q1("SELECT * FROM magazines WHERE id=?", (mag_id,))
    user = q1("SELECT * FROM users WHERE id=?", (mag["user_id"],))
    result = rank_magazine(mag)
    selected = pdf.fit(result["selected"], mag, user)  # long posts take two cards: what is actually printed
    # reserve the number first, so two issues printed at the same moment can't share it
    with tx() as c:
        number = c.execute("SELECT COALESCE(MAX(number),0)+1 FROM issues WHERE magazine_id=?", (mag_id,)).fetchone()[0]
        issue_id = c.execute("INSERT INTO issues(magazine_id, number, created_at, trigger) VALUES (?,?,?,?)",
                             (mag_id, number, now_iso(), trigger)).lastrowid
    try:
        html_text = pdf.build_html(mag, user, number, selected, result["window_start"], result["window_end"])
        stem = f"mag{mag_id}_no{number}_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
        with _render_lock:
            pdf_path, thumb_path = pdf.render(html_text, config.ISSUE_DIR / f"user{user['id']}", stem)
    except BaseException:
        ex("DELETE FROM issues WHERE id=?", (issue_id,))
        raise
    details = {
        "prefs": result["prefs"],
        "window_days": result["window_days"],
        "posts": [{k: r.get(k) for k in ("shortcode", "username", "score", "final", "components", "reason", "kind",
                                         "relevance_source", "label_source", "guaranteed")}
                  for r in selected],
        "candidates": len(result["posts"]),
        "llm": config.LLM_ENABLED,
        "ai": {"provider": config.LLM_PROVIDER if config.LLM_ENABLED else None, "prompt_model": llm.ai_name(),
               "label_model": config.LABEL_MODEL, "embeddings": f"{config.EMBED_PROVIDER}:{config.EMBED_MODEL}"},
    }
    ex("UPDATE issues SET created_at=?, window_start=?, window_end=?, pdf_file=?, thumb_file=?, n_posts=?, details=?"
       " WHERE id=?",
       (now_iso(), result["window_start"], result["window_end"], pdf_path.relative_to(config.ISSUE_DIR).as_posix(),
        thumb_path.relative_to(config.ISSUE_DIR).as_posix(), len(selected), json.dumps(details), issue_id))
    mail_new_issue(mag_id, issue_id)
    return issue_public(q1("SELECT * FROM issues WHERE id=?", (issue_id,)), mag)


def mail_new_issue(mag_id: int, issue_id: int) -> bool:
    """A newly printed issue goes to the magazine's mailing list when it is set to do so (in the background)."""
    mag = q1("SELECT auto_mail FROM magazines WHERE id=?", (mag_id,))
    if not (mag and mag["auto_mail"] and mailer.enabled()):
        return False
    mailer.send_issue_later(issue_id)
    return True


def issue_public(i: dict, mag: dict | None = None) -> dict:
    mag = mag or q1("SELECT * FROM magazines WHERE id=?", (i["magazine_id"],))
    return {
        "id": i["id"], "magazine_id": i["magazine_id"], "magazine_title": mag["title"], "number": i["number"],
        "created_at": i["created_at"], "window_start": i["window_start"], "window_end": i["window_end"],
        "n_posts": i["n_posts"], "trigger": i["trigger"],
        # signed, so a plain <img>/<a href> works without the participant code in the URL
        "pdf_url": links.sign(f"/api/issues/{i['id']}/pdf"), "thumb_url": links.sign(f"/api/issues/{i['id']}/thumb"),
        # confirmed addresses on the magazine's mailing list, and how many of them already have this issue
        "mail_active": mailer.counts(i["magazine_id"])["active"] if mailer.enabled() else 0,
        "mailed": q1("SELECT COUNT(DISTINCT recipient_id) n FROM issue_mails WHERE issue_id=? AND error IS NULL",
                     (i["id"],))["n"] if mailer.enabled() else 0,
    }


def _printed(i: dict) -> list[dict]:
    try:
        return json.loads(i["details"] or "{}").get("posts", []) or []
    except (TypeError, ValueError):
        return []


def archive_entries(user_id: int, text: str = "") -> list[dict]:
    """Every printed issue the participant has not deleted, newest first, with the topics and creators of the
    posts it printed. With text: only issues where a printed post has it in its caption or creator name
    ("@name": only in the creator name)."""
    rows = q("SELECT i.* FROM issues i JOIN magazines m ON m.id=i.magazine_id WHERE m.user_id=?"
             " AND i.pdf_file IS NOT NULL AND i.hidden_at IS NULL ORDER BY i.created_at DESC, i.id DESC", (user_id,))
    printed = {i["id"]: [p["shortcode"] for p in _printed(i) if p.get("shortcode")] for i in rows}
    codes = sorted({sc for scs in printed.values() for sc in scs})
    topics, users, match = {}, {}, None
    for k in range(0, len(codes), 500):  # SQLite caps the number of ? in one query
        part = codes[k:k + 500]
        marks = ",".join("?" * len(part))
        for r in q(f"SELECT shortcode, topics FROM post_labels WHERE shortcode IN ({marks})", part):
            try:
                topics[r["shortcode"]] = norm_topics(json.loads(r["topics"] or "[]"))
            except (TypeError, ValueError):
                pass
        for r in q(f"SELECT shortcode, username FROM posts WHERE shortcode IN ({marks})", part):
            users[r["shortcode"]] = r["username"]
    text = text.strip()
    only_creators = text.startswith("@")  # "@anna" looks for the creator, not every caption with "anna"
    text = text.lstrip("@").strip()
    if text:
        like = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        match = set()
        for k in range(0, len(codes), 500):
            part = codes[k:k + 500]
            marks = ",".join("?" * len(part))
            match |= {r["shortcode"] for r in q(
                f"SELECT shortcode FROM posts WHERE shortcode IN ({marks})"
                " AND (username LIKE ? ESCAPE '\\' OR (? = 0 AND caption LIKE ? ESCAPE '\\'))",
                (*part, like, int(only_creators), like))}
    mags = {}
    out = []
    for i in rows:
        scs = printed[i["id"]]
        if match is not None and not match.intersection(scs):
            continue
        counts = {}
        for sc in scs:
            for t in topics.get(sc, []):
                counts[t] = counts.get(t, 0) + 1
        creators = []
        for p in _printed(i):
            u = users.get(p.get("shortcode")) or p.get("username")
            if u and u not in creators:
                creators.append(u)
        if i["magazine_id"] not in mags:
            mags[i["magazine_id"]] = q1("SELECT * FROM magazines WHERE id=?", (i["magazine_id"],))
        e = issue_public(i, mags[i["magazine_id"]])
        e["tags"] = [{"key": k, "n": n} for k, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
        e["creators"] = creators
        out.append(e)
    return out


def due_magazines() -> list[int]:
    """Magazines whose next issue is due, fully loaded, and with something to print."""
    now = datetime.now(timezone.utc)
    out = []
    for m in q("SELECT m.* FROM magazines m WHERE EXISTS (SELECT 1 FROM subscriptions s WHERE s.magazine_id=m.id)"):
        if next_issue_at(m) > now or loading_creators(m["id"]) or scoring_left(m):
            continue
        if rank_magazine(m)["selected"]:  # e.g. every creator private or not found: don't print empty pages
            out.append(m["id"])
    return out
