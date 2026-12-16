"""Local text embeddings for version A's free-text description (no API, no rate limit).

Each post's caption and picture description is turned into a vector once and kept in post_vectors.
A description then only needs its own few themes embedded, and the cosine similarity is instant.
The model is multilingual (Swedish, German, English) and runs on the CPU with ONNX (fastembed).
It is part of the Docker image (EMBED_CACHE_DIR, so it takes no room on the data volume); run locally it
is downloaded once into DATA_DIR/models (about 220 MB). It loads in the background at start; until it is
ready, keywords are used instead. Vectors are stored as float16 (768 bytes a post).
"""
import logging
import threading

from . import config
from .db import ex, q, tx

log = logging.getLogger("embed")
_model = None
_state = "off"  # off | loading | ready | failed
_lock = threading.Lock()


def start() -> None:
    """Load the model in the background (first start: download)."""
    global _state
    if not config.EMBEDDINGS or _state != "off":
        return
    _state = "loading"

    def run():
        global _model, _state
        try:
            from fastembed import TextEmbedding
            _model = TextEmbedding(config.EMBED_MODEL, cache_dir=config.EMBED_CACHE_DIR, threads=2)
            _state = "ready"
            log.info("embedding model %s ready", config.EMBED_MODEL)
        except Exception:
            log.exception("embedding model could not be loaded; keywords are used instead")
            _state = "failed"

    threading.Thread(target=run, name="embed-load", daemon=True).start()


def ready() -> bool:
    return _state == "ready"


def _vectors(texts: list[str]):
    import numpy as np
    with _lock:
        v = np.array(list(_model.embed(texts)), dtype="float32")
    return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-9)


def post_text(p: dict) -> str:
    return f"{(p.get('caption') or '')[:600]}\n{p.get('description') or ''}".strip() or p["username"]


def for_posts(posts: list[dict]) -> dict:
    """{shortcode: unit vector}, computing and storing the ones not made yet."""
    import numpy as np
    if not ready() or not posts:
        return {}
    marks = ",".join("?" * len(posts))
    rows = q(f"SELECT shortcode, vec FROM post_vectors WHERE model=? AND shortcode IN ({marks})",
             [config.EMBED_MODEL, *(p["shortcode"] for p in posts)])
    out = {r["shortcode"]: np.frombuffer(r["vec"], dtype="float16").astype("float32") for r in rows}
    missing = [p for p in posts if p["shortcode"] not in out]
    if missing:
        vecs = _vectors([post_text(p) for p in missing])
        with tx() as c:
            for p, v in zip(missing, vecs):
                c.execute("INSERT OR REPLACE INTO post_vectors(shortcode, model, vec) VALUES (?,?,?)",
                          (p["shortcode"], config.EMBED_MODEL, v.astype("float16").tobytes()))
                out[p["shortcode"]] = v
    return out


def themes(texts: list[str]):
    """Unit vectors for a few short phrases (a description's themes), or None."""
    if not ready() or not texts:
        return None
    return _vectors(texts)


def forget(shortcodes: list[str]) -> None:
    if shortcodes:
        ex(f"DELETE FROM post_vectors WHERE shortcode IN ({','.join('?' * len(shortcodes))})", shortcodes)
