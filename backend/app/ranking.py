"""Transparent weighted ranking.

Every post gets five components in 0..1, combined as a weighted mean using the
participant's weights (their personal "model", stored as JSON in magazines.prefs):

  creator_rank  the creator's level 1-5 (rarely … always), nudged by its place within the level
  engagement    percentile of (likes + 3*comments) within that creator's own posts,
                so small family accounts are not drowned out by celebrities
  recency       exp decay with the post's age (RECENCY_DAYS)
  importance    max of the importance filters the participant ticked
                (high engagement, or one of the topics in topics.py)
  relevance     Claude's 0..1 match against the free-text description

Hard filters: types of content that are switched off, and posts the description
clearly excludes (relevance < 0.15) are left out. A diversity penalty lowers
each further post from the same creator so one account can't fill the issue, and a
participant can cap a creator at a number of posts per issue (max_posts).
"""
import math
from datetime import datetime, timedelta, timezone

from . import config, llm
from .db import jload, parse_dt, q
from .topics import TOPICS

INTERVAL_DAYS = {"day": 1, "week": 7, "month": 30}

DEFAULT_PREFS = {
    "content_types": {"photos": True, "videos": True, "text_posts": True, "shared": False, "sponsored": False},
    "importance": {"high_engagement": True} | {k: k == "life_events" for k in TOPICS},
    "prompt": "",
    "weights": {"creator_rank": 1.0, "engagement": 0.5, "recency": 0.4, "importance": 0.8, "relevance": 1.2},
}
KINDS = {  # kind of post -> its switch, and why it's left out when that is off
    "photo": ("photos", "photos are switched off"),
    "video": ("videos", "videos are switched off"),
    "text": ("text_posts", "text-only posts are switched off"),
    "shared": ("shared", "shared images are switched off"),
}
COMPONENTS = list(DEFAULT_PREFS["weights"].keys())


def merged_prefs(raw: str | dict | None) -> dict:
    p = raw if isinstance(raw, dict) else jload(raw, {})
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULT_PREFS.items()}
    for k, v in (p or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


LEVEL_SPREAD = 0.08  # how much the place within a level counts (each level is 0.2 wide)


def creator_priority(subs: list[dict]) -> dict[str, float]:
    """The creator's level (5 always … 1 rarely) as 0..1, nudged by its place within that level.

    Level 1 is centred on 0.1, level 2 on 0.3 … level 5 on 0.9. The first creator in a level gets
    +0.08, the last -0.08, so the order within a level breaks ties but never beats a higher level."""
    out = {}
    for level in range(1, 6):
        lane = sorted((s for s in subs if int(s.get("rank") or 3) == level),
                      key=lambda s: (s.get("position") is None, s.get("position") or 0, s["id"]))
        n = len(lane)
        for i, s in enumerate(lane):
            nudge = 0.0 if n == 1 else LEVEL_SPREAD * (1 - 2 * i / (n - 1))
            out[s["username"]] = round(0.1 + 0.2 * (level - 1) + nudge, 4)
    return out


def slots_for(page_limit: int) -> int:
    from .pdf import FIRST_PAGE_SLOTS, OTHER_PAGE_SLOTS

    return FIRST_PAGE_SLOTS + OTHER_PAGE_SLOTS * max(page_limit - 1, 0)


def rank_magazine(mag: dict, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    from . import study  # here, as study imports this module
    prefs = study.apply(merged_prefs(mag["prefs"]), study.version_of_user(mag["user_id"]))
    days = INTERVAL_DAYS.get(mag["interval"], 7)
    subs = q("SELECT * FROM subscriptions WHERE magazine_id=?", (mag["id"],))
    if not subs:
        return {"window_days": days, "window_start": (now - timedelta(days=days)).isoformat(), "posts": [],
                "selected": [], "prefs": prefs}
    sub_by_user = {s["username"]: s for s in subs}
    priority = creator_priority(subs)
    marks = ",".join("?" * len(subs))
    all_posts = q(f"SELECT p.*, l.kind, l.sponsored, l.topics, l.description, l.source AS label_source,"
                  f" c.full_name FROM posts p LEFT JOIN post_labels l USING(shortcode)"
                  f" LEFT JOIN creators c ON c.username = p.username"
                  f" WHERE p.username IN ({marks})", list(sub_by_user))
    if config.SCRAPER_MODE != "demo":  # never print leftover demo posts next to real ones
        all_posts = [p for p in all_posts if not p["shortcode"].startswith("demo_")]

    for p in all_posts:
        if p["topics"] is None:  # not labelled yet, or before topics existed
            p.update(llm.heuristic_label(p), description=p["description"] or "")
        else:
            p["topics"] = jload(p["topics"], [])

    # engagement percentile per creator (over everything cached for that creator)
    by_creator: dict[str, list[float]] = {}
    for p in all_posts:
        by_creator.setdefault(p["username"], []).append(p["likes"] + 3 * p["comments"])
    for v in by_creator.values():
        v.sort()

    def pct(p):
        vals = by_creator[p["username"]]
        e = p["likes"] + 3 * p["comments"]
        if len(vals) == 1:
            return 0.5
        below = sum(1 for x in vals if x < e)
        equal = sum(1 for x in vals if x == e)
        return (below + 0.5 * (equal - 1)) / (len(vals) - 1)

    # the pool: each creator's KEEP_PER_CREATOR newest posts, however old, and not the "Issued" interval,
    # so every participant and version chooses from the same posts (User Study II)
    need = slots_for(mag["page_limit"])
    per: dict[str, int] = {}
    in_window = []
    for p in sorted(all_posts, key=lambda p: p["taken_at"], reverse=True):
        per[p["username"]] = per.get(p["username"], 0) + 1
        if per[p["username"]] <= config.KEEP_PER_CREATOR:
            in_window.append(p)
    start = min((parse_dt(p["taken_at"]) for p in in_window), default=now - timedelta(days=days))
    window = max(1, (now - start).days)

    rel = llm.relevance(prefs["prompt"], in_window, owner=mag["id"])

    ct_global = prefs["content_types"]
    imp = prefs["importance"]
    w = {k: max(0.0, float(prefs["weights"].get(k, 0))) for k in COMPONENTS}
    has_imp = any(imp.values())
    if not has_imp:
        w["importance"] = 0.0
    wsum = sum(w.values()) or 1.0

    ranked = []
    for p in in_window:
        sub = sub_by_user[p["username"]]
        ct = dict(ct_global)
        ct.update(jload(sub["content_types"], {}) or {})
        kind = "video" if p["is_video"] else p["kind"]
        matched = [k for k in p["topics"] if imp.get(k)]
        age_days = (now - parse_dt(p["taken_at"])).total_seconds() / 86400
        eng = pct(p)
        comp = {
            "creator_rank": priority[p["username"]],
            "engagement": eng,
            "recency": math.exp(-age_days / config.RECENCY_DAYS),  # gentle: older posts stay in the running
            "importance": max([eng if imp.get("high_engagement") else 0,
                               1 if matched else 0]),
            "relevance": rel[p["shortcode"]]["score"],
        }
        score = sum(w[k] * comp[k] for k in COMPONENTS) / wsum
        excluded = None
        if p["sponsored"] and not ct["sponsored"]:
            excluded = "sponsored posts are switched off"
        elif not ct[KINDS[kind][0]]:
            excluded = KINDS[kind][1]
        elif rel[p["shortcode"]]["excluded"]:
            excluded = rel[p["shortcode"]]["excluded"]
        elif prefs["prompt"].strip() and comp["relevance"] < 0.15:
            excluded = "your description excludes this"
        ranked.append({
            "shortcode": p["shortcode"], "username": p["username"], "full_name": p["full_name"] or p["username"],
            "taken_at": p["taken_at"], "caption": p["caption"], "likes": p["likes"], "comments": p["comments"],
            "image_file": p["image_file"], "url": p["url"], "kind": kind, "description": p["description"] or "",
            "topics": p["topics"], "matched": matched,
            "components": comp, "score": score, "reason": rel[p["shortcode"]]["reason"],
            "relevance_source": rel[p["shortcode"]]["source"], "label_source": p["label_source"] or "pending",
            "excluded": excluded, "priority": priority[p["username"]],
        })

    # greedy selection with diversity penalty, and each creator's own cap (max_posts)
    cap = {s["username"]: s["max_posts"] for s in subs if s.get("max_posts")}
    pool = [r for r in ranked if not r["excluded"]]
    selected, seen = [], {}
    while pool and len(selected) < need:
        for r in pool:
            r["final"] = r["score"] * (config.MAX_PER_CREATOR_PENALTY ** seen.get(r["username"], 0))
        best = max(pool, key=lambda r: r["final"])
        pool.remove(best)
        seen[best["username"]] = seen.get(best["username"], 0) + 1
        selected.append(best)
        if best["username"] in cap and seen[best["username"]] >= cap[best["username"]]:
            for r in [r for r in pool if r["username"] == best["username"]]:
                pool.remove(r)
                r["excluded"] = f"at most {cap[r['username']]} posts from this creator per issue"
    for r in ranked:
        r.setdefault("final", r["score"])
        r["selected"] = r in selected
    ranked.sort(key=lambda r: (not r["selected"], -(r["final"] if r["selected"] else r["score"])))
    if selected:
        # final selection is ordered by score for the layout (hero = best)
        selected.sort(key=lambda r: -r["final"])
    return {"window_days": window, "window_start": start.isoformat(timespec="seconds"),
            "window_end": now.isoformat(timespec="seconds"), "posts": ranked, "selected": selected,
            "prefs": prefs, "slots": need, "weights": w}
