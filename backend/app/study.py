"""User Study II: three personalisation versions, one after another, in an order set by the participant code.

  A  Prompt      only the free-text "In your own words" field
  B  Ranking     only the creators' priority levels
  C  Checkboxes  only "Type of content" and "Most important to me"

Participant n (from a code like P07-ABC123) gets sequence ((n - 1) mod 6) + 1; test accounts and other
codes get A, B, C. Between versions the magazine goes back to the starting state: same creators, no
preferences. While a version is on, the ranking ignores the controls of the other two.
"""
import json
import re

from .db import ex, now_iso, q
from .ranking import DEFAULT_PREFS
from .topics import TOPICS

SEQUENCES = ["ABC", "ACB", "BAC", "BCA", "CAB", "CBA"]
NAMES = {"A": "Prompt", "B": "Ranking", "C": "Checkboxes"}
_NUM = re.compile(r"^P(\d+)")

# starting state: only "Photos" and "High engagement" ticked, the prompt empty. Versions A and B print
# with these too (their checkboxes are hidden), so all three versions start from the same magazine.
START_PREFS = {
    "content_types": dict(DEFAULT_PREFS["content_types"]) | {"photos": True, "text_posts": False, "shared": False, "sponsored": False},
    "importance": {"high_engagement": True} | {k: False for k in TOPICS},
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
    w = p["weights"]
    if version != "A":
        p["prompt"] = ""
        w["relevance"] = 0.0
    if version != "B":
        w["creator_rank"] = 0.0
    if version != "C":
        p["importance"] = dict(START_PREFS["importance"])
        p["content_types"] = dict(START_PREFS["content_types"])
    return p


def reset(user_id: int) -> None:
    """Back to the starting state in every magazine of the participant: same creators, no preferences."""
    mags = q("SELECT id FROM magazines WHERE user_id=?", (user_id,))
    for m in mags:
        ex("UPDATE magazines SET prefs=?, updated_at=? WHERE id=?", (json.dumps(START_PREFS), now_iso(), m["id"]))
        ex("UPDATE subscriptions SET rank=3, max_posts=NULL, content_types=NULL WHERE magazine_id=?", (m["id"],))
