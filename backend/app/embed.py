"""Text embeddings for version A's free-text description: OpenAI (text-embedding-3-large, OPENAI_API_KEY)
or Google's Gemini API (gemini-embedding-001, GEMINI_API_KEY), see EMBED_PROVIDER.

Each post's caption, picture description and topics are turned into a vector once (when the post is
labelled, or by the background backfill) and kept in post_vectors as float16 (EMBED_DIM numbers, 1.5 KB a
post at 768). A description then only needs its own few themes embedded (cached in theme_vectors), and the
cosine similarity is instant. Vectors are stored per model ("model/dimensions"), so after a switch every
post is embedded again by the backfill and old vectors are simply not used. Without a key, or while the
provider errors or rate-limits, nothing is embedded and version A uses its word lists and labels alone.
"""
import hashlib
import logging
import threading
import time

import numpy as np
import requests

from . import config
from .db import ex, q, tx

log = logging.getLogger("embed")
URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:batchEmbedContents"
OPENAI_BATCH = 256  # texts per OpenAI request
BATCH = 80  # texts per Gemini request, and posts per backfill round. The free tier counts every text and allows 100 a minute: the backfill
            # sends one batch a minute (worker tick), which leaves room for descriptions' themes
_paused_until = 0.0
_lock = threading.Lock()


_openai = None


def enabled() -> bool:
    return config.EMBED_PROVIDER == "openai" and bool(config.OPENAI_API_KEY) or \
        config.EMBED_PROVIDER == "gemini" and bool(config.GEMINI_API_KEY)


def available() -> bool:
    return enabled() and time.time() >= _paused_until


def _pause(seconds: float, why: str) -> None:
    global _paused_until
    _paused_until = time.time() + seconds
    log.warning("%s embeddings paused for %ds: %s", config.EMBED_PROVIDER, seconds, why)


def _openai_client():
    global _openai
    if _openai is None:
        from openai import OpenAI

        _openai = OpenAI(api_key=config.OPENAI_API_KEY, timeout=30, max_retries=2)
    return _openai


def _embed_openai(texts: list[str], tries: int) -> list | None:
    import openai

    out = []
    c = _openai_client() if tries > 1 else _openai_client().with_options(max_retries=0)
    for i in range(0, len(texts), OPENAI_BATCH):
        try:
            r = c.embeddings.create(model=config.EMBED_MODEL, input=[t[:6000] for t in texts[i:i + OPENAI_BATCH]],
                                    dimensions=config.EMBED_DIM)
        except openai.RateLimitError as e:
            _pause(60, f"rate limit ({e.status_code})")
            return None
        except openai.APIStatusError as e:
            _pause(600 if e.status_code in (400, 401, 403, 404) else 60, f"HTTP {e.status_code}: {str(e)[:200]}")
            return None
        except openai.APIConnectionError as e:
            _pause(60, f"connection error ({e.__class__.__name__})")
            return None
        out.extend(d.embedding for d in sorted(r.data, key=lambda d: d.index))
    return out


def _retry_delay(resp) -> float:
    """The wait Gemini asks for in a 429 answer ("retryDelay": "17s"), or a minute."""
    try:
        for d in resp.json()["error"].get("details", []):
            if "retryDelay" in d:
                return float(str(d["retryDelay"]).rstrip("s")) + 1
    except Exception:
        pass
    return 60.0


def _embed(texts: list[str], task: str, tries: int = 3) -> np.ndarray | None:
    """Unit vectors (float32, one row per text), or None if Gemini is unavailable or fails.
    tries=1 for a participant waiting on the preview: no waiting for a rate limit then."""
    if not texts or not available():
        return None
    out = []
    with _lock:
        if config.EMBED_PROVIDER == "openai":
            out = _embed_openai(texts, tries)
            if out is None:
                return None
        for i in range(0, len(texts), BATCH) if config.EMBED_PROVIDER == "gemini" else ():
            body = {"requests": [{"model": f"models/{config.EMBED_MODEL}", "taskType": task,
                                  "outputDimensionality": config.EMBED_DIM,
                                  "content": {"parts": [{"text": t[:6000]}]}} for t in texts[i:i + BATCH]]}
            for attempt in range(tries):
                try:
                    r = requests.post(URL.format(model=config.EMBED_MODEL), json=body, timeout=30,
                                      headers={"x-goog-api-key": config.GEMINI_API_KEY})
                except requests.RequestException as e:
                    if attempt == tries - 1:
                        _pause(60, f"network error ({e.__class__.__name__})")
                        return None
                    time.sleep(2 ** attempt)
                    continue
                if r.status_code == 429 or r.status_code >= 500:
                    wait = _retry_delay(r) if r.status_code == 429 else 2 ** attempt
                    if attempt == tries - 1 or wait > 20:
                        _pause(max(wait, 30), f"HTTP {r.status_code}")
                        return None
                    time.sleep(wait)
                    continue
                if r.status_code != 200:
                    _pause(600, f"HTTP {r.status_code}: {r.text[:200]}")
                    return None
                out.extend(e["values"] for e in r.json()["embeddings"])
                break
    v = np.array(out, dtype="float32")
    # a shortened vector is not unit length: normalise it
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def _model_tag() -> str:
    return f"{config.EMBED_MODEL}/{config.EMBED_DIM}"


def post_text(p: dict) -> str:
    topics = p.get("topics") or []
    return "\n".join(x for x in (
        (p.get("caption") or "")[:1500],
        f"Picture: {p['description']}" if p.get("description") else "",
        f"Topics: {', '.join(topics)}" if topics else "",
    ) if x).strip() or f"Instagram post by @{p.get('username', '')}"


def embed_posts(posts: list[dict]) -> int:
    """Embed and store the posts that have no vector yet. Returns how many were stored."""
    if not posts or not available():
        return 0
    marks = ",".join("?" * len(posts))
    have = {r["shortcode"] for r in q(f"SELECT shortcode FROM post_vectors WHERE model=? AND shortcode IN ({marks})",
                                      [_model_tag(), *(p["shortcode"] for p in posts)])}
    todo = [p for p in posts if p["shortcode"] not in have]
    done = 0
    for i in range(0, len(todo), BATCH):  # stored batch by batch, so a rate limit loses nothing
        part = todo[i:i + BATCH]
        vecs = _embed([post_text(p) for p in part], "RETRIEVAL_DOCUMENT")
        if vecs is None:
            break
        with tx() as c:
            for p, v in zip(part, vecs):
                c.execute("INSERT OR REPLACE INTO post_vectors(shortcode, model, vec) VALUES (?,?,?)",
                          (p["shortcode"], _model_tag(), v.astype("float16").tobytes()))
        done += len(part)
    return done


def _with_labels(where: str, params: list) -> list[dict]:
    import json
    rows = q("SELECT p.shortcode, p.username, p.caption, l.description, l.topics FROM posts p"
             f" LEFT JOIN post_labels l USING(shortcode) WHERE {where}", params)
    for r in rows:
        r["topics"] = json.loads(r["topics"]) if r.get("topics") else []
    return rows


def embed_shortcodes(shortcodes: list[str]) -> int:
    if not shortcodes:
        return 0
    return embed_posts(_with_labels(f"p.shortcode IN ({','.join('?' * len(shortcodes))})", list(shortcodes)))


def model_tag() -> str:
    return _model_tag()


def backfill(limit: int = BATCH) -> int:  # one batch: called once a minute
    """Embed posts that have none yet (after the key is added, or after a pause)."""
    if not available():
        return 0
    rows = _with_labels("p.shortcode NOT IN (SELECT shortcode FROM post_vectors WHERE model=?)"
                        " ORDER BY p.taken_at DESC LIMIT ?", [_model_tag(), limit])
    n = embed_posts(rows)
    if n:
        log.info("embedded %d posts", n)
    return n


def for_posts(posts: list[dict]) -> dict:
    """{shortcode: unit vector} for the posts that have one (never calls the API)."""
    if not posts or not enabled():
        return {}
    marks = ",".join("?" * len(posts))
    rows = q(f"SELECT shortcode, vec FROM post_vectors WHERE model=? AND shortcode IN ({marks})",
             [_model_tag(), *(p["shortcode"] for p in posts)])
    return {r["shortcode"]: np.frombuffer(r["vec"], dtype="float16").astype("float32") for r in rows}


def themes(texts: list[str]) -> np.ndarray | None:
    """Unit vectors for a description's themes (short phrases), cached; None if not all can be had."""
    if not texts or not enabled():
        return None
    texts = [f"Posts about {t.strip()}" for t in texts]  # matched posts best in tests (EN and SV)
    keys = [hashlib.sha1(f"{_model_tag()}|{t.lower()}".encode()).hexdigest()[:16] for t in texts]
    marks = ",".join("?" * len(keys))
    got = {r["key"]: np.frombuffer(r["vec"], dtype="float16").astype("float32")
           for r in q(f"SELECT key, vec FROM theme_vectors WHERE key IN ({marks})", keys)}
    missing = [(k, t) for k, t in zip(keys, texts) if k not in got]
    if missing:
        vecs = _embed([t for _, t in missing], "RETRIEVAL_QUERY", tries=1)
        if vecs is None:
            return None
        with tx() as c:
            for (k, _), v in zip(missing, vecs):
                c.execute("INSERT OR REPLACE INTO theme_vectors(key, vec) VALUES (?,?)", (k, v.astype("float16").tobytes()))
                got[k] = v
    return np.stack([got[k] for k in keys])


def forget(shortcodes: list[str]) -> None:
    if shortcodes:
        ex(f"DELETE FROM post_vectors WHERE shortcode IN ({','.join('?' * len(shortcodes))})", shortcodes)
