"""OpenAI chat-completions client, used for OpenAI itself and for Groq (which speaks the same API).

Written with Groq's free plan in mind (December 2026: 30 requests and 8,000 tokens per minute,
200,000 tokens per day, per model), which is also gentle on a paid OpenAI key.
Text goes to CHAT_MODEL (PROMPT_MODEL), images to CHAT_VISION_MODEL; labelling names LABEL_MODEL itself.
Calls wait for short limits; a long one (a daily limit) pauses AI scoring and keywords take over.
"""
import json
import logging
import threading
import time

import requests

from . import config

log = logging.getLogger("chat")
URLS = {"openai": "https://api.openai.com/v1/chat/completions",
        "groq": "https://api.groq.com/openai/v1/chat/completions"}
NAME = {"openai": "OpenAI", "groq": "Groq"}.get(config.LLM_PROVIDER, config.LLM_PROVIDER)
_lock = threading.Lock()  # one call at a time
_paused: dict[str, float] = {}  # model -> time when it may be used again


def available(model: str | None = None) -> bool:
    return time.time() >= _paused.get(model or config.CHAT_MODEL, 0)


def pause(seconds: int = 120) -> None:
    _paused[config.CHAT_MODEL] = max(_paused.get(config.CHAT_MODEL, 0), time.time() + seconds)


def body(content, schema: dict, max_tokens: int, model: str, effort: str | None = None,
         detail: str = "low", json_schema: bool = True) -> dict:
    """One chat-completions request body; the same for a direct call and for an OpenAI Batch (labelling.py)."""
    openai = config.LLM_PROVIDER == "openai"
    b = {"model": model, "messages": [{"role": "user", "content": content}]}
    if openai:
        # reasoning models think before answering and count that against the limit; they only take the
        # default temperature. Pictures: "low" is a small fixed cost, "high" reads details (labelling).
        b["max_completion_tokens"] = max(max_tokens * 3, 6000)
        if effort or config.PROMPT_EFFORT:
            b["reasoning_effort"] = effort or config.PROMPT_EFFORT
        if isinstance(content, list):
            for part in content:
                if part.get("type") == "image_url":
                    part["image_url"]["detail"] = detail
    else:
        b |= {"max_completion_tokens": max_tokens, "temperature": 0.2}
        if "qwen" in model:
            b |= {"reasoning_effort": "none", "reasoning_format": "hidden"}
        elif "gpt-oss" in model:
            b |= {"reasoning_effort": "low", "include_reasoning": False}
    if json_schema and schema:
        b["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
    else:
        b["response_format"] = {"type": "json_object"}
    return b


def answer_of(data: dict) -> dict | None:
    """The JSON a chat-completions response carries, or None."""
    try:
        choice = data["choices"][0]
        if choice.get("finish_reason") == "length":
            log.warning("%s answer was cut off (length)", NAME)
            return None
        return json.loads(choice["message"]["content"])
    except (ValueError, KeyError, IndexError, TypeError):
        log.warning("%s sent an unreadable answer", NAME)
        return None


def call(content, schema: dict, max_tokens: int, vision: bool = False, model: str | None = None,
         effort: str | None = None, detail: str = "low") -> dict | None:
    """One JSON answer, or None (then the caller uses keywords)."""
    model = model or (config.CHAT_VISION_MODEL if vision else config.CHAT_MODEL)
    # OpenAI's current models take a strict schema with pictures too; Groq's vision model only plain JSON
    body_ = body(content, schema, max_tokens, model, effort, detail,
                 json_schema=not vision or config.LLM_PROVIDER == "openai")
    with _lock:
        for _ in range(4):
            if not available(model):
                return None
            try:
                r = requests.post(URLS[config.LLM_PROVIDER], json=body_, timeout=120,
                                  headers={"Authorization": f"Bearer {config._KEYS[config.LLM_PROVIDER]}"})
            except requests.RequestException as e:
                log.warning("%s connection error: %s", NAME, type(e).__name__)
                _paused[model] = time.time() + 60
                return None
            if r.status_code == 429:
                wait = float(r.headers.get("retry-after") or 20)
                if wait > 90:  # daily limit
                    log.warning("%s daily limit for %s; keywords take over for %d min", NAME, model, wait / 60)
                    _paused[model] = time.time() + wait
                    return None
                time.sleep(wait + 0.5)
                continue
            if r.status_code == 400 and "expected schema" in r.text:
                log.info("%s answer did not fit the schema; asking again", NAME)  # happens now and then, e.g. a number as text
                continue
            if r.status_code != 200:
                log.warning("%s error %s for %s: %s", NAME, r.status_code, model, r.text[:300])
                _paused[model] = time.time() + (600 if r.status_code in (401, 403, 404) else 60)
                return None
            try:
                return answer_of(r.json())
            except ValueError:
                log.warning("%s sent an unreadable answer", NAME)
                return None
        _paused[model] = time.time() + 60
    return None
