import json
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, llm, pdf
from .db import ex, now_iso, parse_dt, q, q1
from .ranking import INTERVAL_DAYS, rank_magazine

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
            if not creator_loaded(r) and r["status"] not in ("error", "private", "not_found")]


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
    selected = result["selected"]
    number = (q1("SELECT COALESCE(MAX(number),0) AS n FROM issues WHERE magazine_id=?", (mag_id,))["n"]) + 1
    html_text = pdf.build_html(mag, user, number, selected, result["window_start"], result["window_end"])
    stem = f"mag{mag_id}_no{number}_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    with _render_lock:
        pdf_path, thumb_path = pdf.render(html_text, config.ISSUE_DIR / f"user{user['id']}", stem)
    details = {
        "prefs": result["prefs"],
        "window_days": result["window_days"],
        "posts": [{k: r[k] for k in ("shortcode", "username", "score", "final", "components", "reason", "kind")}
                  for r in selected],
        "candidates": len(result["posts"]),
        "llm": config.LLM_ENABLED,
    }
    issue_id = ex(
        "INSERT INTO issues(magazine_id, number, created_at, window_start, window_end, pdf_file, thumb_file,"
        " n_posts, trigger, details) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (mag_id, number, now_iso(), result["window_start"], result["window_end"],
         pdf_path.relative_to(config.ISSUE_DIR).as_posix(), thumb_path.relative_to(config.ISSUE_DIR).as_posix(),
         len(selected), trigger, json.dumps(details)),
    )
    return issue_public(q1("SELECT * FROM issues WHERE id=?", (issue_id,)), mag)


def issue_public(i: dict, mag: dict | None = None) -> dict:
    mag = mag or q1("SELECT * FROM magazines WHERE id=?", (i["magazine_id"],))
    return {
        "id": i["id"], "magazine_id": i["magazine_id"], "magazine_title": mag["title"], "number": i["number"],
        "created_at": i["created_at"], "window_start": i["window_start"], "window_end": i["window_end"],
        "n_posts": i["n_posts"], "trigger": i["trigger"],
        "pdf_url": f"/api/issues/{i['id']}/pdf", "thumb_url": f"/api/issues/{i['id']}/thumb",
    }


def due_magazines() -> list[int]:
    now = datetime.now(timezone.utc)
    out = []
    for m in q("SELECT m.* FROM magazines m WHERE EXISTS (SELECT 1 FROM subscriptions s WHERE s.magazine_id=m.id)"):
        if next_issue_at(m) <= now and not loading_creators(m["id"]) and not scoring_left(m):
            out.append(m["id"])
    return out
