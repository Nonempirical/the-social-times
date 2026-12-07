"""All settings come from environment variables (or a .env file), so the same
code runs on a laptop and on the team server with only config changes."""
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR.parent / ".env")
load_dotenv(BACKEND_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


DATA_DIR = Path(os.getenv("DATA_DIR", BACKEND_DIR / "data")).resolve()
DB_PATH = DATA_DIR / "social_times.db"
MEDIA_DIR = DATA_DIR / "media"
ISSUE_DIR = DATA_DIR / "issues"
for d in (DATA_DIR, MEDIA_DIR, ISSUE_DIR):
    d.mkdir(parents=True, exist_ok=True)

FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST", BACKEND_DIR.parent / "frontend" / "dist")).resolve()
CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",") if o.strip()]

# --- Scraping -------------------------------------------------------------
# "instaloader" = real public Instagram profiles, "demo" = generated sample posts (offline)
SCRAPER_MODE = os.getenv("SCRAPER_MODE", "instaloader").strip().lower()
IG_SESSION_USER = os.getenv("IG_SESSION_USER", "").strip()  # optional throwaway account
IG_SESSION_FILE = os.getenv("IG_SESSION_FILE", "").strip()  # path written by `instaloader --login`
FETCH_DELAY_MIN = _float("FETCH_DELAY_MIN", 20)  # seconds between two profiles
FETCH_DELAY_MAX = _float("FETCH_DELAY_MAX", 45)
RATE_LIMIT_PAUSE_MIN = _float("RATE_LIMIT_PAUSE_MIN", 30)  # pause the queue after a 429/401
POSTS_PER_CREATOR = int(_float("POSTS_PER_CREATOR", 24))
MAX_POST_AGE_DAYS = int(_float("MAX_POST_AGE_DAYS", 40))
REFRESH_HOURS = _float("REFRESH_HOURS", 12)

# --- LLM ------------------------------------------------------------------
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b").strip()
# "groq" or "anthropic"; empty = whichever has a key (Groq first)
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "").strip().lower() or ("groq" if GROQ_API_KEY else "anthropic")
LLM_ENABLED = _bool("LLM_ENABLED", True) and bool(GROQ_API_KEY if LLM_PROVIDER == "groq" else ANTHROPIC_API_KEY)
USE_GROQ = LLM_ENABLED and LLM_PROVIDER == "groq"
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5").strip()
LLM_FALLBACKS = _bool("LLM_FALLBACKS", True)  # server-side refusal fallback (Claude API only)

# --- Issues / PDF ---------------------------------------------------------
CHROMIUM_EXECUTABLE = os.getenv("CHROMIUM_EXECUTABLE", "").strip() or None
AUTO_ISSUE = _bool("AUTO_ISSUE", True)  # generate issues automatically when due
MAX_PER_CREATOR_PENALTY = _float("DIVERSITY_PENALTY", 0.8)  # score x0.8 per extra post from the same creator

# --- Study ----------------------------------------------------------------
# Comma separated list (e.g. P01,P02,...). Empty = any code is accepted.
PARTICIPANT_CODES = {c.strip().upper() for c in os.getenv("PARTICIPANT_CODES", "").split(",") if c.strip()}
ADMIN_KEY = os.getenv("ADMIN_KEY", "").strip()  # enables /api/admin/export
