"""Signed links, so <img> tags and download links work without putting the participant code in the URL.

A link carries an expiry time and an HMAC of its path and expiry. Expiries are rounded to whole days,
so the same image keeps the same URL for a while and the browser can cache it.
"""
import hashlib
import hmac
import time
from urllib.parse import quote

from . import config

DAY = 86400


def _sig(path: str, exp: int) -> str:
    return hmac.new(config.SECRET_KEY, f"{path}|{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def sign(path: str, days: int = 2) -> str:
    """`path` is the URL path, e.g. /media/anna/abc.jpg. Valid for at least `days - 1` days."""
    exp = (int(time.time()) // DAY + days) * DAY
    return f"{path}?e={exp}&s={_sig(path, exp)}"


def valid(path: str, e: str | int | None, s: str | None) -> bool:
    try:
        exp = int(e)
    except (TypeError, ValueError):
        return False
    return bool(s) and exp >= time.time() and hmac.compare_digest(_sig(path, exp), s)


def media_url(rel: str | None) -> str | None:
    """Signed URL of a file in MEDIA_DIR, e.g. anna/abc.jpg."""
    return sign("/media/" + quote(rel)) if rel else None


def avatar_url(username: str) -> str | None:
    rel = f"{username}/_avatar.jpg"
    return media_url(rel) if (config.MEDIA_DIR / rel).exists() else None
