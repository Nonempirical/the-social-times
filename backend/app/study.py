"""User Study II: three personalisation versions, one after another, in an order set by the participant code.

  A  Prompt      only the free-text "In your own words" field
  B  Ranking     only the creators' priority levels
  C  Checkboxes  only "Type of content" and "Most important to me"

Participant n (from a code like P07-ABC123) gets sequence ((n - 1) mod 6) + 1; test accounts and other
codes get A, B, C. Every version opens with the starting state (no prompt, all creators "Average", only Photos
ticked) and keeps its own settings when the participant moves on and comes back: while a version is on, the
ranking ignores the controls of the other two, so nothing has to be cleared. Each move is logged (study_log).
"""
import json
import re

from .db import ex, now_iso, q
from .ranking import DEFAULT_PREFS
from .topics import TOPICS

SEQUENCES = ["ABC", "ACB", "BAC", "BCA", "CAB", "CBA"]
NAMES = {"A": "Prompt", "B": "Ranking", "C": "Checkboxes"}
_NUM = re.compile(r"^P(\d+)")

# starting state: only "Photos" ticked, no topics, the prompt empty. Versions A and B print
# with these too (their checkboxes are hidden), so all three versions start from the same magazine.
START_PREFS = {
    "content_types": dict(DEFAULT_PREFS["content_types"]) | {"photos": True, "text_posts": False, "shared": False, "sponsored": False},
    "importance": {k: False for k in TOPICS},
    "prompt": "",
    "weights": dict(DEFAULT_PREFS["weights"]),
}


def order_for(code: str) -> str:
    m = _NUM.match((code or "").upper())
    if not m or int(m.group(1)) < 1:
        return SEQUENCES[0]
    return SEQUENCES[(int(m.group(1)) - 1) % 6]


def state(u: dict) -> dict:
    order = order_for(u["code"])
    step = min(max(int(u.get("study_step") or 0), 0), 2)
    return {"order": list(order), "step": step, "version": order[step], "name": NAMES[order[step]]}


def version_of_user(user_id: int) -> str:
    rows = q("SELECT code, study_step FROM users WHERE id=?", (user_id,))
    return state(rows[0])["version"] if rows else "A"


def apply(prefs: dict, version: str) -> dict:
    """The preferences the ranking may use in this version; the other versions' controls count for nothing."""
    p = {k: (dict(v) if isinstance(v, dict) else v) for k, v in prefs.items()}
    p["weights"] = w = dict(DEFAULT_PREFS["weights"])  # participants can't change the weights; old saved ones don't count
    if version != "A":
        p["prompt"] = ""
        w["relevance"] = 0.0
    if version != "B":
        w["creator_rank"] = 0.0
    if version != "C":
        p["importance"] = dict(START_PREFS["importance"])
        p["content_types"] = dict(START_PREFS["content_types"])
    return p


def log_settings(u: dict, to_step: int) -> None:
    """Saves what the current version's ranking uses, per magazine, before the participant moves on."""
    from .ranking import merged_prefs
    st = state(u)
    to_version = order_for(u["code"])[min(max(to_step, 0), 2)]
    for m in q("SELECT id, prefs FROM magazines WHERE user_id=?", (u["id"],)):
        levels = {s["username"]: int(s["rank"] or 3) for s in q("SELECT username, rank FROM subscriptions WHERE magazine_id=?", (m["id"],))}
        ex("INSERT INTO study_log(user_id, code, version, to_version, magazine_id, prefs, levels, created_at)"
           " VALUES (?,?,?,?,?,?,?,?)", (u["id"], u["code"], st["version"], to_version, m["id"],
                                         json.dumps(apply(merged_prefs(m["prefs"]), st["version"])), json.dumps(levels), now_iso()))


def reset(user_id: int) -> None:
    """Back to the starting state in every magazine of the participant: same creators, no preferences."""
    mags = q("SELECT id FROM magazines WHERE user_id=?", (user_id,))
    for m in mags:
        ex("UPDATE magazines SET prefs=?, updated_at=? WHERE id=?", (json.dumps(START_PREFS), now_iso(), m["id"]))
        ex("UPDATE subscriptions SET rank=3, max_posts=NULL, content_types=NULL WHERE magazine_id=?", (m["id"],))
