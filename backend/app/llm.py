"""AI post understanding (OpenAI, Groq or Claude), with keyword heuristics as a fallback.

1. label_posts(): once per post, shared by every participant (cached in
   post_labels). Looks at image + caption and returns the content kind
   (photo / shared), a life-event and a holiday score, and a one-line
   description of the image.
2. relevance(): per magazine prompt (cached by prompt hash). Text-only call
   that scores each post 0..1 against the participant's own words.

Without OPENAI_API_KEY, GROQ_API_KEY or ANTHROPIC_API_KEY every function falls back to the heuristics below,
so the prototype keeps working (just less cleverly).
"""
import base64
import hashlib
import io
import json
import logging
import re
import threading

from PIL import Image

from . import chat, config
from .db import now_iso, q, tx
from .topics import SHARED, SPONSORED, TOPICS, topics_in

log = logging.getLogger("llm")
_client = None


def client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def _call(content: list, schema: dict, max_tokens: int = 8000) -> dict | None:
    """One structured-output request. Returns parsed JSON or None on failure."""
    import anthropic

    kwargs = dict(
        model=config.LLM_MODEL,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
    )
    try:
        if config.LLM_FALLBACKS:
            try:
                resp = client().beta.messages.create(
                    betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
                )
            except anthropic.BadRequestError as e:
                log.info("fallbacks not accepted (%s); retrying without", e)
                resp = client().messages.create(**kwargs)
        else:
            resp = client().messages.create(**kwargs)
    except anthropic.RateLimitError as e:
        log.warning("Claude rate limit: %s", e)
        return None
    except anthropic.APIStatusError as e:
        log.warning("Claude API error %s: %s", e.status_code, e)
        return None
    except anthropic.APIConnectionError as e:
        log.warning("Claude connection error: %s", e)
        return None
    if resp.stop_reason == "refusal":
        log.warning("Claude declined the request; using heuristics")
        return None
    text = next((b.text for b in resp.content if b.type == "text"), None)
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


# --------------------------------------------------------------------------
# Heuristics (fallback, also used for demo without a key)
# --------------------------------------------------------------------------
NEG_MARKERS = (r"(?:no|not|don't|dont|do not|without|except|never|less|hate|inga|ingen|inget|inte|utan|aldrig|"
               r"kein|keine|keinen|keiner|nicht|ohne|nie|niemals|außer|hasse)")
STOP = set("i me my we our the a an and or of to in on for with about want like love see more most "
           "important photos photo posts post things stuff info infos news is are be it that this from "
           "but please only all any some "
           # Swedish and German filler words
           "jag vill ha och det som med för från till den att är mina min mitt mest viktigaste bilder bild foton inlägg se "
           "ich will möchte und der die das den dem ein eine einen mit von für auf aus mir mich mein meine meiner meinen "
           "ist sind wichtigsten wichtigste bilder fotos beiträge sehen nur bitte alle mehr".split())


def heuristic_label(post: dict) -> dict:
    cap = (post.get("caption") or "").lower()
    alt = (post.get("accessibility") or "").lower()  # Instagram's own description of the picture
    if SHARED.search(cap) or re.search(r"be an? (?:\w+ )?(?:meme|screenshot)", alt):
        kind = "shared"
    else:
        kind = "text" if re.search(r"be an? [\w ]+ of text\b", alt) else "photo"
    return {"kind": kind, "sponsored": bool(SPONSORED.search(cap)), "topics": topics_in(cap),
            "description": post.get("accessibility") or ""}


def _terms(prompt: str) -> tuple[set, set]:
    p = re.sub(r"['’]", "", prompt.lower())  # don't -> dont
    neg, pos = set(), set()
    for clause in re.split(r"[.,;!?\n]| but | men | aber | sondern ", p):
        words = re.findall(r"[a-zåäöé]+", clause)
        is_neg = False
        for w in words:
            if re.fullmatch(NEG_MARKERS, w):
                is_neg = True
                continue
            if w in STOP or len(w) < 3:
                continue
            (neg if is_neg else pos).add(w.rstrip("s"))
    return pos, neg


def heuristic_relevance(prompt: str, post: dict, label: dict) -> tuple[float, str]:
    pos, neg = _terms(prompt)
    text = ((post.get("caption") or "") + " " + (label.get("description") or "")).lower()
    hits_p = [w for w in pos if w in text]
    hits_n = [w for w in neg if w in text]
    score = 0.5 + 0.2 * len(hits_p) - 0.45 * len(hits_n)
    if "famil" in prompt.lower() and "life_events" in label.get("topics", []):
        score += 0.2
    score = max(0.0, min(1.0, score))
    reason = []
    if hits_p:
        reason.append("mentions " + ", ".join(sorted(hits_p)))
    if hits_n:
        reason.append("you excluded " + ", ".join(sorted(hits_n)))
    return score, "; ".join(reason) or "no keyword match"


# --------------------------------------------------------------------------
# Labelling (per post, shared cache)
# --------------------------------------------------------------------------
LABEL_SCHEMA = {
    "type": "object",
    "properties": {
        "posts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "kind": {"type": "string", "enum": ["photo", "text", "shared"]},
                    "sponsored": {"type": "boolean"},
                    "topics": {"type": "array", "items": {"type": "string", "enum": list(TOPICS)}},
                    "description": {"type": "string"},
                },
                "required": ["id", "kind", "sponsored", "topics", "description"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["posts"],
    "additionalProperties": False,
}

LABEL_INSTRUCTIONS = """You label Instagram posts for a printed newsletter. Its readers follow friends, family, creators and news channels.
For every post above (identified by its id) return:
- kind: "shared" for memes, screenshots, quotes or other content made by someone else,
  "text" if the image is mainly text or a text graphic made by the creator, otherwise "photo".
- sponsored: true if it is an ad, a paid partnership or mainly sells something.
- topics: every topic that clearly applies, or an empty list:
""" + "\n".join(f"  {k}: {d}" for k, (d, _) in TOPICS.items()) + """
- description: one short neutral sentence describing the image, max 20 words.
Return one entry per post id."""


def _img_block(path) -> dict | None:
    try:
        img = Image.open(path).convert("RGB")
        img.thumbnail((512, 512))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=80)
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(buf.getvalue()).decode()}}
    except Exception:
        return None


def _chat_labels(posts: list[dict]) -> dict[str, tuple[dict, str]]:
    """Captions in batches; the picture itself only when there is hardly any caption (images use up the free limit)."""
    out = {}
    ids = {p["shortcode"] for p in posts}
    wordy = [p for p in posts if len(p["caption"] or "") >= 40 or not p["image_file"]]
    bare = [p for p in posts if p not in wordy]
    for i in range(0, len(wordy), 12):
        text = "\n".join(json.dumps({"id": p["shortcode"], "creator": p["username"], "caption": (p["caption"] or "")[:500],
                                     "image": (p["accessibility"] or "")[:200]}, ensure_ascii=False) for p in wordy[i:i + 12])
        data = chat.call(text + "\n\n" + LABEL_INSTRUCTIONS, LABEL_SCHEMA, 2500)
        for x in (data or {}).get("posts", []):
            if x["id"] in ids:
                out[x["id"]] = (x, "llm")
    for p in bare:
        blk = _img_block(config.MEDIA_DIR / p["image_file"])
        if not blk or not chat.available(config.CHAT_VISION_MODEL):
            continue
        data = chat.call([
            {"type": "text", "text": f"Instagram post by @{p['username']}. Caption: {p['caption'] or '(none)'}\n\n" + LABEL_INSTRUCTIONS
             + '\nAnswer as JSON for this one post: {"kind": "...", "sponsored": true or false, "topics": ["..."], "description": "..."}'},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + blk["source"]["data"]}},
        ], {}, 300, vision=True)
        try:
            out[p["shortcode"]] = ({"kind": data["kind"] if data["kind"] in ("text", "shared") else "photo",
                                    "sponsored": data["sponsored"] is True, "topics": [x for x in data["topics"] if x in TOPICS],
                                    "description": str(data["description"])[:200]}, "llm")
        except (TypeError, KeyError, ValueError):
            continue
    return out


def label_posts(shortcodes: list[str]):
    if not shortcodes:
        return
    marks = ",".join("?" * len(shortcodes))
    posts = q(f"SELECT * FROM posts WHERE shortcode IN ({marks})", shortcodes)
    results: dict[str, tuple[dict, str]] = {}
    if config.USE_CHAT_API:
        results = _chat_labels(posts)
    elif config.LLM_ENABLED:
        for i in range(0, len(posts), 8):
            batch = posts[i:i + 8]
            content = []
            for p in batch:
                content.append({"type": "text", "text": f"--- Post id: {p['shortcode']} (by @{p['username']})\n"
                                                        f"Caption: {p['caption'] or '(no caption)'}"})
                if p["image_file"]:
                    blk = _img_block(config.MEDIA_DIR / p["image_file"])
                    if blk:
                        content.append(blk)
            content.append({"type": "text", "text": LABEL_INSTRUCTIONS})
            data = _call(content, LABEL_SCHEMA)
            for item in (data or {}).get("posts", []):
                results[item["id"]] = (item, "llm")
    for p in posts:
        if p["shortcode"] not in results:
            results[p["shortcode"]] = (heuristic_label(p), "heuristic")
    with tx() as c:
        for sc, (lab, src) in results.items():
            c.execute(
                "INSERT OR REPLACE INTO post_labels(shortcode, kind, sponsored, topics, description, source,"
                " labelled_at) VALUES (?,?,?,?,?,?,?)",
                (sc, lab["kind"], int(lab["sponsored"]), json.dumps(lab["topics"]), lab.get("description", ""), src, now_iso()),
            )


# --------------------------------------------------------------------------
# Relevance to the participant's free-text prompt
# --------------------------------------------------------------------------
REL_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "score": {"type": "number"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "score", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scores"],
    "additionalProperties": False,
}


def prompt_hash(prompt: str) -> str:
    return hashlib.sha1(f"{config.LLM_ENABLED and config.LLM_PROVIDER}|3|{prompt.strip()}".encode()).hexdigest()[:16]


def _rel_prompt(prompt: str, batch: list[dict], labels: dict[str, dict], max_caption: int | None = None) -> str:
    lines = []
    for p in batch:
        lab = labels.get(p["shortcode"], {})
        lines.append(json.dumps({
            "id": p["shortcode"], "creator": p["username"], "date": p["taken_at"][:10],
            "kind": lab.get("kind"), "image": lab.get("description", ""), "caption": (p["caption"] or "")[:max_caption],
        }, ensure_ascii=False))
    return (
        "A reader receives a short printed magazine with social media posts from people they follow. "
        "In their own words they described what matters to them:\n"
        f"<reader_description>\n{prompt}\n</reader_description>\n\n"
        "Score how much the reader would want each post below in print, from 0 (they asked not to see "
        "this kind of content) through 0.5 (neutral, nothing in the description applies) to 1 (exactly "
        "what they asked for). Interpret the reader's own words semantically, including specific interests "
        "that do not match any predefined topic label; those labels are not a limit on what can be relevant. "
        "Posts may be in another language than the description. Give a reason of at most "
        "12 words, addressed to the reader, in the language of their description "
        "(e.g. \"family news you asked for\").\n\nPosts (JSON lines):\n" + "\n".join(lines)
    )


def _scores(data: dict | None, batch: list[dict]) -> dict[str, dict]:
    ids = {p["shortcode"] for p in batch}
    return {x["id"]: {"score": max(0.0, min(1.0, float(x["score"]))), "reason": x["reason"], "source": "llm"}
            for x in (data or {}).get("scores", []) if x["id"] in ids}


# OpenAI and Groq score in the background and fill the cache (Groq's free limit makes it take minutes).
_bg: dict[str, int] = {}  # prompt hash -> posts still to score
_bg_lock = threading.Lock()


def scoring_left(prompt: str) -> int:
    return _bg.get(prompt_hash((prompt or "").strip()), 0)


def _score_in_background(h: str, prompt: str, posts: list[dict], labels: dict[str, dict]):
    with _bg_lock:
        if h in _bg or not chat.available():
            return
        _bg[h] = len(posts)

    def run():
        try:
            for i in range(0, len(posts), 12):
                batch = posts[i:i + 12]
                got = _scores(chat.call(_rel_prompt(prompt, batch, labels, 400), REL_SCHEMA, 2500), batch)
                if not got:
                    chat.pause()  # don't start over at once; keywords are used meanwhile
                    return
                with tx() as c:
                    for sc, v in got.items():
                        c.execute("INSERT OR REPLACE INTO relevance VALUES (?,?,?,?,?)",
                                  (sc, h, v["score"], v["reason"], v["source"]))
                _bg[h] = max(0, _bg[h] - len(batch))
        except Exception:
            log.exception("background scoring failed")
            chat.pause()
        finally:
            _bg.pop(h, None)

    threading.Thread(target=run, name="scorer", daemon=True).start()


def relevance(prompt: str, posts: list[dict], labels: dict[str, dict]) -> dict[str, dict]:
    """Returns {shortcode: {score, reason, source}}; uses and fills the cache."""
    prompt = (prompt or "").strip()
    if not prompt:
        return {p["shortcode"]: {"score": 0.5, "reason": "no description given", "source": "none"} for p in posts}
    h = prompt_hash(prompt)
    out = {}
    if posts:
        marks = ",".join("?" * len(posts))
        for r in q(f"SELECT * FROM relevance WHERE prompt_hash=? AND shortcode IN ({marks})",
                   [h] + [p["shortcode"] for p in posts]):
            out[r["shortcode"]] = {"score": r["score"], "reason": r["reason"], "source": r["source"]}
    missing = [p for p in posts if p["shortcode"] not in out]
    fresh: dict[str, dict] = {}
    if missing and config.USE_CHAT_API:
        _score_in_background(h, prompt, missing, labels)
    elif missing and config.LLM_ENABLED:
        for i in range(0, len(missing), 40):
            batch = missing[i:i + 40]
            fresh |= _scores(_call([{"type": "text", "text": _rel_prompt(prompt, batch, labels)}], REL_SCHEMA), batch)
    for p in missing:
        if p["shortcode"] not in fresh:
            s, r = heuristic_relevance(prompt, p, labels.get(p["shortcode"], {}))
            fresh[p["shortcode"]] = {"score": s, "reason": r, "source": "heuristic"}
    if fresh:
        with tx() as c:
            for sc, v in fresh.items():
                # heuristic results are not cached when an LLM is configured, so they get retried later
                if v["source"] == "heuristic" and config.LLM_ENABLED:
                    continue
                c.execute("INSERT OR REPLACE INTO relevance VALUES (?,?,?,?,?)",
                          (sc, h, v["score"], v["reason"], v["source"]))
    out.update(fresh)
    return out
