"""AI post understanding (OpenAI or Claude; Groq's free plan without either), with keyword heuristics as a
fallback. Labelling uses LABEL_MODEL (the whole pool at once in a batch: labelling.py), version A uses
PROMPT_MODEL.

1. label_posts(): once per post, shared by every participant (cached in
   post_labels). Looks at image + caption and returns the content kind
   (photo / shared), a life-event and a holiday score, and a one-line
   description of the image.
2. relevance(): version A. One call turns the participant's own words into preferences (topics to boost
   or drop, ads and kinds to leave out, themes with the words that point to them in English, Swedish and
   German); posts are scored at once from their labels and those words, and the best few are read by the
   AI in the background (with the picture when there is little caption).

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
from .db import ex, now_iso, q, tx
from .topics import SHARED, SPONSORED, TOPICS, topics_in

log = logging.getLogger("llm")
_client = None


def client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def has_fallbacks(model: str) -> bool:
    """Server-side refusal fallbacks exist for the large current models, not for Haiku."""
    return model.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-fable-5", "claude-mythos-5"))


def _params(content: list, schema: dict, max_tokens: int, model: str, effort: str) -> dict:
    """One structured-output request; the same for a direct call and for a Message Batch."""
    return dict(model=model, max_tokens=max_tokens, messages=[{"role": "user", "content": content}],
                output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}})


def parse_answer(msg) -> dict | None:
    """The JSON of a Claude answer, or None (refused, cut off or unreadable)."""
    if msg.stop_reason == "refusal":
        log.warning("Claude declined the request; using heuristics")
        return None
    if msg.stop_reason == "max_tokens":
        log.warning("Claude's answer was cut off (max_tokens)")
        return None
    text = next((b.text for b in msg.content if b.type == "text"), None)
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _call(content: list, schema: dict, max_tokens: int = 8000, model: str | None = None,
          effort: str | None = None) -> dict | None:
    """One structured-output request to Claude. Returns parsed JSON or None on failure."""
    model = model or config.PROMPT_MODEL
    return _send(_params(content, schema, max_tokens, model, effort or config.PROMPT_EFFORT))


def _send(kwargs: dict) -> dict | None:
    import anthropic

    model = kwargs["model"]
    try:
        if config.LLM_FALLBACKS and has_fallbacks(model):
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
    return parse_answer(resp)


def ai_name() -> str:
    """Which model reads descriptions and posts in version A, for the logs (relevance_source)."""
    return config.PROMPT_MODEL


# --------------------------------------------------------------------------
# Heuristics (fallback, also used for demo without a key)
# --------------------------------------------------------------------------
NEG_MARKERS = (r"(?:no|not|don't|dont|do not|without|except|never|less|hate|inga|ingen|inget|inte|utan|aldrig|"
               r"kein|keine|keinen|keiner|nicht|ohne|nie|niemals|außer|hasse)")
STOP = set("i me my we our the a an and or of to in on for with about want like love see more most "
           "important photos photo posts post things stuff info infos is are be it that this from "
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
    # "family news" means updates from people, not the News topic
    p = re.sub(r"\b(famil\w*|friends?|personal|life|my peoples?|familje\w*|vänners?|familien\w*|freunde\w*)\s+(?:news|nyheter|nachrichten)\b", r"\1 updates", p)
    # phrases that mean "not" -> "no"
    p = re.sub(r"\b(?:leave out|leave off|skip|avoid|exclude|hide|get rid of|rather not|no more|stop showing|"
               r"slipp(?:a)?|hoppa över|undvik|ta bort|lass(?:t)? weg|überspring\w*|vermeide\w*|ohne)\b", " no ", p)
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
            (neg if is_neg else pos).add(w if w == "news" else w.rstrip("s"))  # "news" is not a plural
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


LABEL_ONE_SCHEMA = LABEL_SCHEMA["properties"]["posts"]["items"]


def _img_block(path, px: int = 512) -> dict | None:
    try:
        img = Image.open(path).convert("RGB")
        img.thumbnail((px, px))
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


def _label_content(p: dict, openai: bool) -> list:
    """One post: its picture (always sent when there is one; a carousel's first picture, which is the one
    stored) and its caption, then the instructions."""
    content = [{"type": "text", "text": f"--- Post id: {p['shortcode']} (by @{p['username']})\n"
                                        f"Caption: {(p['caption'] or '(no caption)')[:2000]}"}]
    blk = _img_block(config.MEDIA_DIR / p["image_file"], config.LABEL_IMAGE_PX) if p.get("image_file") else None
    if blk and openai:
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + blk["source"]["data"]}})
    elif blk:
        content.append(blk)
    else:
        content.append({"type": "text", "text": "(The picture could not be loaded; label from the caption"
                                                + (f" and this description: {p['accessibility']}" if p.get("accessibility") else "") + ".)"})
    content.append({"type": "text", "text": LABEL_INSTRUCTIONS.replace("For every post above (identified by its id) return:",
                                                                       "For the post above return:").replace(
        "\nReturn one entry per post id.", "\nid: the post id.")})
    return content


def label_request(p: dict) -> dict:
    """The labelling request for one post, for LABEL_MODEL: a chat-completions body (OpenAI) or Messages
    params (Claude). Used directly and in the batch (labelling.py)."""
    if config.LLM_PROVIDER == "openai":
        return chat.body(_label_content(p, True), LABEL_ONE_SCHEMA, 2000, config.LABEL_MODEL, config.LABEL_EFFORT, "high")
    return _params(_label_content(p, False), LABEL_ONE_SCHEMA, 6000, config.LABEL_MODEL, config.LABEL_EFFORT)


def clean_label(x: dict) -> dict:
    return {"kind": x["kind"] if x.get("kind") in ("text", "shared") else "photo", "sponsored": x.get("sponsored") is True,
            "topics": [t for t in x.get("topics") or [] if t in TOPICS], "description": str(x.get("description") or "")[:200]}


def store_labels(results: dict[str, tuple[dict, str]], model: str | None = None) -> None:
    """Saves labels; vectors and description scores made from the old label are dropped and made again."""
    with tx() as c:
        for sc, (lab, src) in results.items():
            c.execute(
                "INSERT OR REPLACE INTO post_labels(shortcode, kind, sponsored, topics, description, source,"
                " labelled_at, label_model) VALUES (?,?,?,?,?,?,?,?)",
                (sc, lab["kind"], int(lab["sponsored"]), json.dumps(lab["topics"]), lab.get("description", ""), src,
                 now_iso(), model if src == "llm" else None),
            )
            c.execute("DELETE FROM post_vectors WHERE shortcode=?", (sc,))  # made again from the new description
            c.execute("DELETE FROM relevance WHERE shortcode=?", (sc,))
    from . import embed
    embed.embed_shortcodes(list(results))


def label_posts(shortcodes: list[str]):
    if not shortcodes:
        return
    marks = ",".join("?" * len(shortcodes))
    posts = q(f"SELECT * FROM posts WHERE shortcode IN ({marks})", shortcodes)
    results: dict[str, tuple[dict, str]] = {}
    if config.LLM_PROVIDER == "groq" and config.LLM_ENABLED:  # free plan: captions in batches, few pictures
        results = _chat_labels(posts)
    elif config.LLM_ENABLED and len(posts) > config.LABEL_LIVE_MAX:
        # a whole new creator, or a first fetch: keywords for now, the batch (labelling.py) at half price later
        log.info("%d posts to label: keywords for now; label them with POST /api/admin/label", len(posts))
    elif config.LLM_ENABLED:  # OpenAI or Claude: a few new posts, one per request, with the picture
        for p in posts:
            if config.LLM_PROVIDER == "openai":
                data = chat.call(_label_content(p, True), LABEL_ONE_SCHEMA, 2000, vision=True,
                                 model=config.LABEL_MODEL, effort=config.LABEL_EFFORT, detail="high")
            else:
                data = _send(label_request(p))
            if data:
                results[p["shortcode"]] = (clean_label(data), "llm")
    for p in posts:
        if p["shortcode"] not in results:
            results[p["shortcode"]] = (heuristic_label(p), "heuristic")
    store_labels(results, config.LABEL_MODEL)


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
    # a new provider or model reads every description again
    return hashlib.sha1(f"{config.LLM_ENABLED and config.LLM_PROVIDER}|{ai_name()}|4|{prompt.strip()}".encode()).hexdigest()[:16]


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
        "what they asked for). Posts may be in another language than the description. Give a reason of at most "
        "12 words, addressed to the reader, in the language of their description "
        "(e.g. \"family news you asked for\").\n\nPosts (JSON lines):\n" + "\n".join(lines)
    )


def _scores(data: dict | None, batch: list[dict]) -> dict[str, dict]:
    ids = {p["shortcode"] for p in batch}
    return {x["id"]: {"score": max(0.0, min(1.0, float(x["score"]))), "reason": x["reason"], "source": "llm:" + ai_name()}
            for x in (data or {}).get("scores", []) if x["id"] in ids}


# --------------------------------------------------------------------------
# Version A: what a description asks for (one call per description), then a fast score per post
# from the cached labels and the description's own words; the AI reads only the best few posts itself.
# --------------------------------------------------------------------------
KINDS = ["photo", "video", "text", "shared"]
INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "boost_topics": {"type": "array", "items": {"type": "string", "enum": list(TOPICS)}},
        "drop_topics": {"type": "array", "items": {"type": "string", "enum": list(TOPICS)}},
        "exclude_sponsored": {"type": "boolean"},
        "exclude_kinds": {"type": "array", "items": {"type": "string", "enum": KINDS}},
        "themes": {"type": "array", "items": {"type": "string"}},
        "avoid_themes": {"type": "array", "items": {"type": "string"}},
        "keywords": {"type": "array", "items": {"type": "string"}},
        "avoid_keywords": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["boost_topics", "drop_topics", "exclude_sponsored", "exclude_kinds", "themes", "avoid_themes",
                 "keywords", "avoid_keywords"],
    "additionalProperties": False,
}
EMPTY_INTENT = {"boost_topics": [], "drop_topics": [], "exclude_sponsored": False, "exclude_kinds": [],
                "themes": [], "avoid_themes": [], "keywords": [], "avoid_keywords": []}


def _intent_prompt(prompt: str) -> str:
    return (
        "A reader gets a short printed magazine with Instagram posts from accounts they follow. In their own words "
        "they described what they want to see and what not:\n"
        f"<reader_description>\n{prompt}\n</reader_description>\n\n"
        "Turn this into preferences. Only include what the description actually says; leave lists empty otherwise.\n"
        "- boost_topics / drop_topics: topics they want more of / want left out, from:\n"
        + "\n".join(f"    {k}: {d}" for k, (d, _) in TOPICS.items()) + "\n"
        "- exclude_sponsored: true if they don't want ads, sponsored posts or posts selling something.\n"
        "- exclude_kinds: kinds of post to leave out: photo, video, text (text graphics, quotes), "
        "shared (memes, reposts, screenshots).\n"
        "- themes / avoid_themes: every specific subject they mention wanting / not wanting, also when a topic "
        "above covers it, as short phrases of 1 to 5 words (e.g. \"weddings\", \"space exploration\", \"celebrity gossip\"). "
        "One subject per phrase, in English; if the description is in another language, add the same subject in "
        "that language as a separate phrase.\n"
        "- keywords / avoid_keywords: for those themes, 10 to 40 lowercase words or word beginnings a caption about "
        "them would contain, in English, Swedish and German (e.g. for baking: \"bak\", \"cake\", \"kaka\", \"kuchen\", "
        "\"bun\", \"bulle\", \"bread\", \"bröd\", \"brot\", \"recipe\", \"recept\", \"rezept\"). Avoid words "
        "so common they match almost everything."
    )


_AD_WORDS = re.compile(r"^(?:ad|advert|advertisement|advertising|sponsor|sponsored|commercial|promo|reklam|annons|werbung|anzeige|marketing)")
_KIND_WORDS = {"shared": r"^(?:meme|repost|screenshot|regram)", "video": r"^(?:video|reel|film)", "text": r"^(?:quote|citat|zitat|text)"}


def heuristic_intent(prompt: str) -> dict:
    pos, neg = _terms(prompt)
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in EMPTY_INTENT.items()}
    out["drop_topics"] = topics_in(" ".join(sorted(neg)))  # what they said no to wins over a mention elsewhere
    out["boost_topics"] = [k for k in topics_in(" ".join(sorted(pos))) if k not in out["drop_topics"]]
    out["exclude_sponsored"] = any(_AD_WORDS.match(w) for w in neg)
    out["exclude_kinds"] = [k for k, r in _KIND_WORDS.items() if any(re.match(r, w) for w in neg)]
    used = lambda w: _AD_WORDS.match(w) or any(re.match(r, w) for r in _KIND_WORDS.values())
    out["themes"] = out["keywords"] = sorted(w for w in pos if not used(w))
    out["avoid_themes"] = out["avoid_keywords"] = sorted(w for w in neg if not used(w))
    return out


def prompt_intent(prompt: str) -> tuple[dict, str]:
    """What the description asks for, and whether the AI ("llm") or keywords ("heuristic") read it. Cached."""
    h = prompt_hash(prompt)
    row = q("SELECT intent, source FROM prompt_intents WHERE prompt_hash=?", (h,))
    if row:
        return json.loads(row[0]["intent"]), row[0]["source"]
    data = None
    if config.USE_CHAT_API:
        data = chat.call(_intent_prompt(prompt), INTENT_SCHEMA, 800)
    elif config.LLM_ENABLED:
        data = _call([{"type": "text", "text": _intent_prompt(prompt)}], INTENT_SCHEMA, 6000)
    if data:
        intent = EMPTY_INTENT | {k: data.get(k, v) for k, v in EMPTY_INTENT.items()}
        intent["boost_topics"] = [t for t in intent["boost_topics"] if t in TOPICS]
        intent["drop_topics"] = [t for t in intent["drop_topics"] if t in TOPICS and t not in intent["boost_topics"]]
        intent["exclude_kinds"] = [k for k in intent["exclude_kinds"] if k in KINDS]
        intent["themes"] = [str(x)[:60] for x in intent["themes"]][:12]
        intent["avoid_themes"] = [str(x)[:60] for x in intent["avoid_themes"]][:12]
        for k in ("keywords", "avoid_keywords"):
            intent[k] = sorted({str(x).strip().lower()[:30] for x in intent[k] if len(str(x).strip()) >= 3})[:60]
        src = "llm:" + ai_name()
    else:
        intent, src = heuristic_intent(prompt), "heuristic"
    if src.startswith("llm") or not config.LLM_ENABLED:  # keyword readings are retried once the AI is back
        ex("INSERT OR REPLACE INTO prompt_intents(prompt_hash, intent, source) VALUES (?,?,?)", (h, json.dumps(intent), src))
    return intent, src


def _hits(words: list[str], text: str) -> list[str]:
    """Words of the description found at the start of a word in the post."""
    return [w for w in words if re.search(r"(?<!\w)" + re.escape(w.rstrip("s")), text)]


def _closeness(vecs: dict, theme_vecs, posts: list[dict]) -> dict[str, tuple[float, int]]:
    """{shortcode: (0..1, index of the closest theme)} from the cosine similarity of post and themes.
    Gemini's similarities sit in a narrow band (unrelated about 0.50-0.58, on topic about 0.61-0.72) and
    each theme has its own baseline, so they are read against the pool's median post for that theme:
    0.02 above it counts 0, 0.08 above it counts 1."""
    if theme_vecs is None or not vecs:
        return {}
    scs = [p["shortcode"] for p in posts if p["shortcode"] in vecs]
    if len(scs) < 10:
        return {}
    import numpy as np
    sims = np.stack([vecs[sc] for sc in scs]) @ theme_vecs.T  # posts x themes
    if config.EMBED_PROVIDER == "gemini":
        adj = np.clip((sims - np.median(sims, axis=0) - 0.02) / 0.06, 0, 1)
    else:
        # other models spread their similarities differently: the same rule in units of the pool's spread
        # (with Gemini, 0.02 and 0.08 above the median were about 1.1 and 4.3 standard deviations)
        sd = np.maximum(sims.std(axis=0), 1e-6)
        adj = np.clip((sims - np.median(sims, axis=0) - 1.1 * sd) / (3.2 * sd), 0, 1)
    best, idx = adj.max(axis=1), adj.argmax(axis=1)
    return {sc: (float(b), int(i)) for sc, b, i in zip(scs, best, idx)}


def _fast_scores(prompt: str, posts: list[dict]) -> dict[str, dict]:
    from . import embed
    intent, src = prompt_intent(prompt)
    boost, drop = set(intent["boost_topics"]), set(intent["drop_topics"])
    want = intent.get("keywords") or intent["themes"]
    avoid = intent.get("avoid_keywords") or intent["avoid_themes"]
    vecs = embed.for_posts(posts)
    close_want = _closeness(vecs, embed.themes(intent["themes"]) if vecs else None, posts)
    close_avoid = _closeness(vecs, embed.themes(intent["avoid_themes"]) if vecs else None, posts)
    out = {}
    for p in posts:
        text = ((p.get("caption") or "") + " " + (p.get("description") or "")).lower()
        topics = set(p.get("topics") or [])
        hp, hn = _hits(want, text), _hits(avoid, text)
        cw, wi = close_want.get(p["shortcode"], (0.0, -1))
        ca, ai = close_avoid.get(p["shortcode"], (0.0, -1))
        if cw > 0 and not hp:
            hp = [intent["themes"][wi]]
        if ca > 0 and not hn:
            hn = [intent["avoid_themes"][ai]]
        # words and labels are precise; the vectors also find posts about a theme in other words
        pos = max(0.8 if topics & boost else 0.0, min(1.0, 0.45 * len(_hits(want, text))), 0.9 * cw)
        neg = max(0.9 if topics & drop else 0.0, min(1.0, 0.6 * len(_hits(avoid, text))), 0.9 * ca)
        score = max(0.0, min(1.0, 0.5 + 0.5 * pos - 0.5 * neg))
        excluded = None
        if intent["exclude_sponsored"] and p.get("sponsored"):
            excluded = "you asked to leave out ads"
        elif ("video" if p.get("is_video") else p.get("kind")) in intent["exclude_kinds"]:
            excluded = "your description leaves out this kind of post"
        if neg >= pos and neg > 0:
            reason = "you'd rather not see " + ", ".join(hn[:3] or sorted(topics & drop))
        elif pos > 0:
            reason = "mentions " + ", ".join(hp[:3] or sorted(topics & boost))
        else:
            reason = "nothing in your description applies"
        out[p["shortcode"]] = {"score": score, "reason": reason, "excluded": excluded,
                               "source": f"fast-{src}" + (f"+vec:{config.EMBED_MODEL}" if p["shortcode"] in close_want or p["shortcode"] in close_avoid else "")}
    return out


def _rerank_batch(prompt: str, batch: list[dict]) -> dict[str, dict]:
    """The AI reads a few posts itself; the picture goes along when there is hardly any caption."""
    labels = {p["shortcode"]: p for p in batch}
    bare = [p for p in batch if len(p.get("caption") or "") < 40 and p.get("image_file")]
    if config.USE_CHAT_API:
        got = {}
        wordy = [p for p in batch if p not in bare]
        if wordy:
            got |= _scores(chat.call(_rel_prompt(prompt, wordy, labels, 400), REL_SCHEMA, 1500), wordy)
        for p in bare:
            blk = _img_block(config.MEDIA_DIR / p["image_file"])
            if not blk or not chat.available(config.CHAT_VISION_MODEL):
                continue
            data = chat.call([
                {"type": "text", "text": _rel_prompt(prompt, [p], labels, 400)
                 + '\nThe picture of this post is attached. Answer as JSON: {"scores": [{"id": "...", "score": 0.0, "reason": "..."}]}'},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + blk["source"]["data"]}},
            ], {}, 300, vision=True)
            try:
                got |= _scores(data, [p])
            except (TypeError, KeyError, ValueError):
                continue
        return got
    content = [{"type": "text", "text": _rel_prompt(prompt, batch, labels)}]
    for p in bare:
        blk = _img_block(config.MEDIA_DIR / p["image_file"])
        if blk:
            content += [{"type": "text", "text": f"Picture of post {p['shortcode']}:"}, blk]
    return _scores(_call(content, REL_SCHEMA, 12000), batch)


# The rerank runs in the background and fills the cache; the preview shows the fast scores meanwhile.
_bg: dict[str, int] = {}  # prompt hash -> posts still to read
_wanted: dict = {}  # magazine -> prompt hash it currently needs; runs for older descriptions stop
_bg_lock = threading.Lock()


def scoring_left(prompt: str) -> int:
    return _bg.get(prompt_hash((prompt or "").strip()), 0)


def _rerank_in_background(owner, h: str, prompt: str, posts: list[dict]):
    with _bg_lock:
        _wanted[owner] = h
        if h in _bg or (config.USE_CHAT_API and not chat.available()):
            return
        _bg[h] = len(posts)

    def run():
        try:
            step = 6 if config.USE_CHAT_API else 20
            for i in range(0, len(posts), step):
                if h not in _wanted.values():  # the participant changed the description: stop
                    log.info("rerank for an old description stopped")
                    return
                batch = posts[i:i + step]
                got = _rerank_batch(prompt, batch)
                if not got:
                    if config.USE_CHAT_API:
                        chat.pause()
                    return
                with tx() as c:
                    for sc, v in got.items():
                        c.execute("INSERT OR REPLACE INTO relevance VALUES (?,?,?,?,?)", (sc, h, v["score"], v["reason"], v["source"]))
                _bg[h] = max(0, _bg[h] - len(batch))
        except Exception:
            log.exception("background rerank failed")
        finally:
            _bg.pop(h, None)

    threading.Thread(target=run, name="rerank", daemon=True).start()


def relevance(prompt: str, posts: list[dict], owner=None) -> dict[str, dict]:
    """{shortcode: {score, reason, source, excluded}} for version A. Fast, from the description's intent;
    the best RERANK_TOP posts get the AI's own reading once it is there (blended in)."""
    prompt = (prompt or "").strip()
    if not prompt:
        return {p["shortcode"]: {"score": 0.5, "reason": "no description given", "source": "none", "excluded": None} for p in posts}
    out = _fast_scores(prompt, posts)
    if not config.LLM_ENABLED or config.RERANK_TOP <= 0:
        return out
    h = prompt_hash(prompt)
    top = sorted((p for p in posts if not out[p["shortcode"]]["excluded"]),
                 key=lambda p: -out[p["shortcode"]]["score"])[:config.RERANK_TOP]
    if not top:
        return out
    marks = ",".join("?" * len(top))
    cached = {r["shortcode"]: r for r in q(f"SELECT * FROM relevance WHERE prompt_hash=? AND shortcode IN ({marks})",
                                           [h, *(p["shortcode"] for p in top)])}
    for sc, r in cached.items():
        o = out[sc]
        o["score"] = 0.4 * o["score"] + 0.6 * r["score"]
        o["reason"], o["source"] = r["reason"] or o["reason"], r["source"] or "llm"
    missing = [p for p in top if p["shortcode"] not in cached]
    if missing:
        _rerank_in_background(owner, h, prompt, missing)
    return out
