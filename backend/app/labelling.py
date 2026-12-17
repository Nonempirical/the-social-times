"""Labelling the whole post pool once (LABEL_MODEL), through OpenAI's Batch API or Claude's Message Batches
API, both at half price.

  start(trial=30)  a sample first: up to 30 posts spread over the creators, to check the labels
  start()          every post in the pool that LABEL_MODEL hasn't labelled yet
  poll()           called by the worker every minute: imports a finished batch, then embeds those posts again

Each post is one request with its picture (a carousel's first picture, the one stored) and caption, the
same request as live labelling (llm.label_request). Most batches finish within an hour (at most 24).
The batch id is kept in label_jobs, so a restart of the server loses nothing.
"""
import json
import logging
import threading

from . import config, embed, llm
from .db import ex, now_iso, q, q1

log = logging.getLogger("labelling")
_lock = threading.Lock()


def pool() -> list[dict]:
    """The posts issues choose from: each followed or study creator's KEEP_PER_CREATOR newest (no demo posts)."""
    users = {r["username"] for r in q("SELECT DISTINCT username FROM subscriptions")} | set(config.STUDY_CREATORS)
    rows = q("SELECT p.*, l.label_model FROM posts p LEFT JOIN post_labels l USING(shortcode)"
             " WHERE p.shortcode NOT LIKE 'demo\\_%' ESCAPE '\\' ORDER BY p.taken_at DESC")
    per, out = {}, []
    for r in rows:
        if r["username"] in users:
            per[r["username"]] = per.get(r["username"], 0) + 1
            if per[r["username"]] <= config.KEEP_PER_CREATOR:
                out.append(r)
    return out


def _todo(trial: int | None) -> list[dict]:
    todo = [p for p in pool() if p["label_model"] != config.LABEL_MODEL]
    if not trial:
        return todo
    by_creator: dict[str, list[dict]] = {}
    for p in todo:
        by_creator.setdefault(p["username"], []).append(p)
    picked, i = [], 0
    while len(picked) < trial and any(len(v) > i for v in by_creator.values()):  # round robin over creators
        picked += [v[i] for v in by_creator.values() if len(v) > i][:trial - len(picked)]
        i += 1
    return picked


def _provider(model: str) -> str:
    return "anthropic" if model.startswith("claude") else "openai"


def start(trial: int | None = None) -> dict:
    """Sends the batch. Returns the job (or why nothing was sent)."""
    if config.LLM_PROVIDER not in ("openai", "anthropic") or not config.LLM_ENABLED:
        return {"error": "set OPENAI_API_KEY (or ANTHROPIC_API_KEY) to label in a batch"}
    with _lock:
        running = q1("SELECT id FROM label_jobs WHERE status='running'")
        if running:
            return {"error": f"labelling job {running['id']} is still running", **status(running["id"])}
        posts = _todo(trial)
        if not posts:
            return {"error": f"every post in the pool is already labelled by {config.LABEL_MODEL}"}
        if config.LLM_PROVIDER == "openai":
            lines = "\n".join(json.dumps({"custom_id": p["shortcode"], "method": "POST", "url": "/v1/chat/completions",
                                          "body": llm.label_request(p)}) for p in posts)
            c = embed.openai_client()
            f = c.files.create(file=("labels.jsonl", lines.encode()), purpose="batch")
            batch_id = c.batches.create(input_file_id=f.id, endpoint="/v1/chat/completions", completion_window="24h",
                                        metadata={"job": "social-times labels"}).id
        else:
            from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
            from anthropic.types.messages.batch_create_params import Request

            reqs = [Request(custom_id=p["shortcode"], params=MessageCreateParamsNonStreaming(**llm.label_request(p)))
                    for p in posts]
            batch_id = llm.client().messages.batches.create(requests=reqs).id
        jid = ex("INSERT INTO label_jobs(batch_id, model, trial, shortcodes, status, created_at) VALUES (?,?,?,?,?,?)",
                 (batch_id, config.LABEL_MODEL, int(bool(trial)), json.dumps([p["shortcode"] for p in posts]),
                  "running", now_iso()))
        log.info("labelling batch %s sent: %d posts with %s", batch_id, len(posts), config.LABEL_MODEL)
    return status(jid)


def poll() -> None:
    """Imports finished batches (worker tick, and every status request)."""
    for job in q("SELECT * FROM label_jobs WHERE status='running'"):
        with _lock:
            try:
                if _provider(job["model"]) == "openai":
                    _poll_openai(job)
                elif config.ANTHROPIC_API_KEY:
                    _poll_anthropic(job)
            except Exception as e:  # e.g. network: try again next minute
                log.warning("labelling job %s: %s", job["id"], e)


def _finish(job: dict, results: dict, errors: dict, counts: dict) -> None:
    for i in range(0, len(results), 50):  # stored (and embedded) in parts
        llm.store_labels(dict(list(results.items())[i:i + 50]), job["model"])
    counts |= {"imported": len(results), "failed": len(errors)}
    ex("UPDATE label_jobs SET status='imported', counts=?, error=?, ended_at=? WHERE id=?",
       (json.dumps(counts), json.dumps(errors) if errors else None, now_iso(), job["id"]))
    log.info("labelling batch %s imported: %d labelled, %d failed", job["batch_id"], len(results), len(errors))


def _poll_openai(job: dict) -> None:
    from . import chat

    if not config.OPENAI_API_KEY:
        return
    c = embed.openai_client()
    b = c.batches.retrieve(job["batch_id"])
    rc = b.request_counts
    counts = {"status": b.status, "total": getattr(rc, "total", None), "completed": getattr(rc, "completed", None),
              "failed": getattr(rc, "failed", None)}
    if b.status in ("validating", "in_progress", "finalizing", "cancelling"):
        ex("UPDATE label_jobs SET counts=? WHERE id=?", (json.dumps(counts), job["id"]))
        return
    results, errors = {}, {}
    if b.output_file_id:  # also after "expired": the finished part
        for line in c.files.content(b.output_file_id).text.splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            resp = r.get("response") or {}
            data = chat.answer_of(resp.get("body") or {}) if resp.get("status_code") == 200 else None
            if data:
                results[r["custom_id"]] = (llm.clean_label(data), "llm")
            else:
                errors[r["custom_id"]] = (r.get("error") or {}).get("code") or f"HTTP {resp.get('status_code')}"
    if b.error_file_id:
        for line in c.files.content(b.error_file_id).text.splitlines():
            if line.strip():
                r = json.loads(line)
                errors[r["custom_id"]] = ((r.get("error") or {}).get("code")
                                          or ((r.get("response") or {}).get("body") or {}).get("error", {}).get("message", "error"))
    if b.status != "completed" and not results:
        errors["batch"] = f"{b.status}: {getattr(b, 'errors', None)}"
    _finish(job, results, errors, counts)


def _poll_anthropic(job: dict) -> None:
    c = llm.client()
    b = c.messages.batches.retrieve(job["batch_id"])
    counts = b.request_counts.model_dump() if hasattr(b.request_counts, "model_dump") else dict(b.request_counts)
    if b.processing_status != "ended":
        ex("UPDATE label_jobs SET counts=? WHERE id=?", (json.dumps(counts), job["id"]))
        return
    results, errors = {}, {}
    for r in c.messages.batches.results(job["batch_id"]):  # in any order: keyed by custom_id
        if r.result.type == "succeeded":
            data = llm.parse_answer(r.result.message)
            if data:
                results[r.custom_id] = (llm.clean_label(data), "llm")
            else:
                errors[r.custom_id] = r.result.message.stop_reason
        elif r.result.type == "errored":
            errors[r.custom_id] = r.result.error.error.type
        else:
            errors[r.custom_id] = r.result.type  # canceled, expired: a new start() sends them again
    _finish(job, results, errors, counts)


def status(job_id: int | None = None) -> dict:
    """The newest job (or one job), with the labels it produced so they can be checked."""
    job = q1("SELECT * FROM label_jobs WHERE id=?", (job_id,)) if job_id else \
        q1("SELECT * FROM label_jobs ORDER BY id DESC LIMIT 1")
    left = len(_todo(None))
    out = {"label_model": config.LABEL_MODEL, "embed_model": f"{config.EMBED_PROVIDER}:{embed.model_tag()}",
           "pool_posts": len(pool()), "not_yet_labelled_by_model": left}
    if not job:
        return out | {"job": None}
    scs = json.loads(job["shortcodes"])
    marks = ",".join("?" * len(scs))
    vectors = q1(f"SELECT count(*) n FROM post_vectors WHERE model=? AND shortcode IN ({marks})", [embed.model_tag(), *scs])["n"]
    out["job"] = {k: job[k] for k in ("id", "batch_id", "model", "status", "created_at", "ended_at")} | {
        "trial": bool(job["trial"]), "posts": len(scs), "counts": json.loads(job["counts"] or "{}"),
        "failed": json.loads(job["error"] or "{}"), "embedded": vectors}
    if job["status"] == "imported":
        rows = q(f"SELECT p.shortcode, p.username, p.caption, l.kind, l.sponsored, l.topics, l.description, l.label_model"
                 f" FROM posts p JOIN post_labels l USING(shortcode) WHERE p.shortcode IN ({marks}) ORDER BY p.username", scs)
        out["labels"] = [{"post": r["shortcode"], "creator": r["username"], "caption": (r["caption"] or "")[:120],
                          "kind": r["kind"], "sponsored": bool(r["sponsored"]), "topics": json.loads(r["topics"] or "[]"),
                          "description": r["description"], "model": r["label_model"]} for r in rows[:100]]
    return out


def embed_all() -> dict:
    """Embeds every post that has no vector from the current model yet (in one go, not one batch a minute)."""
    if not embed.available():
        return {"error": f"embeddings are off or paused (provider {config.EMBED_PROVIDER or 'none'})"}
    total = 0
    while got := embed.backfill(200):
        total += got
    return {"embedded": total, "model": embed.model_tag(),
            "missing": q1("SELECT count(*) n FROM posts WHERE shortcode NOT IN (SELECT shortcode FROM post_vectors WHERE model=?)",
                          (embed.model_tag(),))["n"]}
