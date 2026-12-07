"""Groq (OpenAI-compatible) with its free-plan limits in mind.

Free plan, December 2026: 30 requests and 8,000 tokens per minute, 200,000 tokens per day, per model.
Text goes to GROQ_MODEL, images (2,048 tokens each) only to GROQ_VISION_MODEL.
Calls wait for short limits; a long one (the daily limit) pauses AI scoring and keywords take over.
"""
import json
import logging
import threading
import time

import requests

from . import config

log = logging.getLogger("groq")
URL = "https://api.groq.com/openai/v1/chat/completions"
_lock = threading.Lock()  # one call at a time
_paused: dict[str, float] = {}  # model -> time when it may be used again


def available(model: str | None = None) -> bool:
    return time.time() >= _paused.get(model or config.GROQ_MODEL, 0)


def pause(seconds: int = 120) -> None:
    _paused[config.GROQ_MODEL] = max(_paused.get(config.GROQ_MODEL, 0), time.time() + seconds)


def call(content, schema: dict, max_tokens: int, vision: bool = False) -> dict | None:
    """One JSON answer, or None (then the caller uses keywords)."""
    model = config.GROQ_VISION_MODEL if vision else config.GROQ_MODEL
    body = {"model": model, "max_completion_tokens": max_tokens, "temperature": 0.2,
            "messages": [{"role": "user", "content": content}]}
    if "qwen" in model:
        body |= {"reasoning_effort": "none", "reasoning_format": "hidden"}
    elif "gpt-oss" in model:
        body |= {"reasoning_effort": "low", "include_reasoning": False}
    if vision:
        body["response_format"] = {"type": "json_object"}
    else:
        body["response_format"] = {"type": "json_schema",
                                   "json_schema": {"name": "answer", "strict": True, "schema": schema}}
    with _lock:
        for _ in range(4):
            if not available(model):
                return None
            try:
                r = requests.post(URL, json=body, timeout=90,
                                  headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"})
            except requests.RequestException as e:
                log.warning("Groq connection error: %s", type(e).__name__)
                _paused[model] = time.time() + 60
                return None
            if r.status_code == 429:
                wait = float(r.headers.get("retry-after") or 20)
                if wait > 90:  # daily limit
                    log.warning("Groq daily limit for %s; keywords take over for %d min", model, wait / 60)
                    _paused[model] = time.time() + wait
                    return None
                time.sleep(wait + 0.5)
                continue
            if r.status_code != 200:
                log.warning("Groq error %s for %s: %s", r.status_code, model, r.text[:300])
                _paused[model] = time.time() + (600 if r.status_code in (401, 403, 404) else 60)
                return None
            try:
                return json.loads(r.json()["choices"][0]["message"]["content"])
            except (ValueError, KeyError, IndexError, TypeError):
                log.warning("Groq sent an unreadable answer")
                return None
        _paused[model] = time.time() + 60
    return None
