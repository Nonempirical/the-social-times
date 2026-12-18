"""Transparent ranking.

Every post gets five components in 0..1:

  creator_rank  the creator's level (5 "All posts", 3 "Average amount", 1 "Few posts"); creators in a level are equal
  engagement    percentile of (likes + 3*comments) within that creator's own posts,
                so small family accounts are not drowned out by celebrities
  recency       exp decay with the post's age (RECENCY_DAYS)
  importance    1 when the post has a topic the participant ticked (topics in topics.py)
  relevance     the AI's 0..1 match against the free-text description (0.5 = nothing in it applies)

The score is a weighted SUM of the components, each counted from its neutral value: creator level from
"Average", relevance from 0.5, importance from "nothing ticked". A control that is untouched (or belongs to
another study version) therefore adds exactly 0, so every version starts from the same magazine: the
engagement + recency order. Nothing is divided by the total weight, so a control's effect doesn't shrink
when other components are switched on.

Selection (greedy, with a diversity step so one account can't fill the issue):
  - B: every "All posts" creator is guaranteed its best post; a "Few posts" creator gets at most one post.
  - C: every ticked topic is guaranteed its best matching post; switched-off types of content are left out.
  - A: posts the description clearly excludes (relevance < 0.15) are left out.
  - a creator's own cap (max_posts, outside the study) still applies.
"""
import math
from datetime import datetime, timedelta, timezone

from . import config, llm
from .db import jload, parse_dt, q
from .topics import TOPICS, norm_topics

INTERVAL_DAYS = {"day": 1, "week": 7, "month": 30}

DEFAULT_PREFS = {
    "content_types": {"photos": True, "text_posts": True, "shared": False, "sponsored": False},
    "importance": {k: False for k in TOPICS},
    "prompt": "",
    # engagement and recency make the starting order; the others move posts away from it
    "weights": {"creator_rank": 0.6, "engagement": 0.5, "recency": 0.4, "importance": 0.2, "relevance": 1.2},
}
NEUTRAL = {"creator_rank": 0.5, "relevance": 0.5}  # a component counts from here; the rest from 0
KINDS = {  # kind of post -> its switch, and why it's left out when that is off
    "photo": ("photos", "photos are switched off"),
    # there is no Videos box: a video is printed as its still picture, so it goes with Photos
    "video": ("photos", "photos are switched off"),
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


def creator_priority(subs: list[dict]) -> dict[str, float]:
    """The creator's level (5 always … 1 rarely) as 0..1: level 1 is 0.1, level 2 0.3 … level 5 0.9.
    Creators in the same level are equal; their order on screen doesn't count."""
    return {s["username"]: round(0.1 + 0.2 * (int(s.get("rank") or 3) - 1), 4) for s in subs}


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
        return {"window_days": days, "window_start": (now - timedelta(days=days)).isoformat(timespec="seconds"),
                "window_end": now.isoformat(timespec="seconds"), "posts": [], "selected": [], "prefs": prefs}
    sub_by_user = {s["username"]: s for s in subs}
    priority = creator_priority(subs)
    marks = ",".join("?" * len(subs))
    all_posts = q(f"SELECT p.*, l.kind, l.sponsored, l.topics, l.description, l.source AS label_source, l.label_model,"
                  f" c.full_name FROM posts p LEFT JOIN post_labels l USING(shortcode)"
                  f" LEFT JOIN creators c ON c.username = p.username"
                  f" WHERE p.username IN ({marks})", list(sub_by_user))
    if config.SCRAPER_MODE != "demo":  # never print leftover demo posts next to real ones
        all_posts = [p for p in all_posts if not p["shortcode"].startswith("demo_")]

    for p in all_posts:
        if p["topics"] is None:  # not labelled yet, or before topics existed
            p.update(llm.heuristic_label(p), description=p["description"] or "")
        else:
            p["topics"] = norm_topics(jload(p["topics"], []))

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
    imp = {k: bool(v) for k, v in prefs["importance"].items() if k in TOPICS}  # the ticked topics
    w = {k: max(0.0, float(prefs["weights"].get(k, 0))) for k in COMPONENTS}
    if not any(imp.values()):
        w["importance"] = 0.0

    ranked = []
    for p in in_window:
        sub = sub_by_user[p["username"]]
        ct = dict(ct_global)
        ct.update(jload(sub["content_types"], {}) or {})
        kind = "video" if p["is_video"] else p["kind"]
        matched = [k for k in p["topics"] if imp.get(k)]
        age_days = (now - parse_dt(p["taken_at"])).total_seconds() / 86400
        comp = {
            "creator_rank": priority[p["username"]],
            "engagement": pct(p),
            "recency": math.exp(-age_days / config.RECENCY_DAYS),  # gentle: older posts stay in the running
            "importance": 1.0 if matched else 0.0,  # engagement counts once, in its own component
            "relevance": rel[p["shortcode"]]["score"],
        }
        score = sum(w[k] * (comp[k] - NEUTRAL.get(k, 0.0)) for k in COMPONENTS)
        excluded = None
        if p["sponsored"] and not ct["sponsored"]:
            excluded = "sponsored posts are switched off"
        elif not ct.get(KINDS[kind][0], True):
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
            "relevance_source": rel[p["shortcode"]]["source"], "label_source": (f"llm:{p['label_model']}" if p["label_source"] == "llm" and p.get("label_model")
                             else p["label_source"]) or "pending",
            "excluded": excluded, "priority": priority[p["username"]],
        })

    # caps: a creator's own max_posts, and "Few posts" = at most one post per issue (while levels count)
    cap = {s["username"]: s["max_posts"] for s in subs if s.get("max_posts")}
    levels_on = w["creator_rank"] > 0
    if levels_on:
        for s in subs:
            if int(s.get("rank") or 3) <= 2:
                cap[s["username"]] = min(cap.get(s["username"], 1), 1)
    pool = [r for r in ranked if not r["excluded"]]
    selected, seen = [], {}

    def take(best, why=None):
        best["final"] = best["score"] - config.DIVERSITY_STEP * seen.get(best["username"], 0)
        if why:
            best["guaranteed"] = why
        pool.remove(best)
        seen[best["username"]] = seen.get(best["username"], 0) + 1
        selected.append(best)
        if best["username"] in cap and seen[best["username"]] >= cap[best["username"]]:
            for r in [r for r in pool if r["username"] == best["username"]]:
                pool.remove(r)
                r["excluded"] = (f"at most {cap[r['username']]} posts from this creator per issue" if cap[r["username"]] > 1
                                 else "at most 1 post from this creator per issue")

    # guaranteed places first: each "All posts" creator's best post (B), each ticked topic's best post (C)
    wants = []
    if levels_on:
        for s in subs:
            if int(s.get("rank") or 3) >= 4:
                own = [r for r in pool if r["username"] == s["username"]]
                if own:
                    wants.append((max(r["score"] for r in own), lambda r, u=s["username"]: r["username"] == u,
                                  "you want all posts from this creator"))
    if w["importance"] > 0:
        for t in [t for t, on in imp.items() if on]:
            own = [r for r in pool if t in r["matched"]]
            if own:
                wants.append((max(r["score"] for r in own), lambda r, t=t: t in r["matched"], f"you ticked {t}"))
    for _, fits, why in sorted(wants, key=lambda x: -x[0]):
        if len(selected) >= need:
            break
        own = [r for r in pool if fits(r)]
        if own and not any(fits(r) for r in selected):
            take(max(own, key=lambda r: r["score"] - config.DIVERSITY_STEP * seen.get(r["username"], 0)), why)

    # the rest by score, each further post from the same creator a step lower
    while pool and len(selected) < need:
        take(max(pool, key=lambda r: r["score"] - config.DIVERSITY_STEP * seen.get(r["username"], 0)))
    for r in ranked:
        r.setdefault("final", r["score"])
        r["selected"] = r in selected
    ranked.sort(key=lambda r: (not r["selected"], -(r["final"] if r["selected"] else r["score"])))
    # the layout fills its slots in this order: hero = best, then guaranteed posts, so a long caption
    # (two cards) can only push an unguaranteed post off the page
    selected.sort(key=lambda r: -r["final"])
    selected[1:] = sorted(selected[1:], key=lambda r: (not r.get("guaranteed"), -r["final"]))
    return {"window_days": window, "window_start": start.isoformat(timespec="seconds"),
            "window_end": now.isoformat(timespec="seconds"), "posts": ranked, "selected": selected,
            "prefs": prefs, "slots": need, "weights": w}
