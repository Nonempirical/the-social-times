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
# "apify" = Apify's hosted Instagram scraper (paid, reliable), "instaloader" = straight from this
# server (free, quickly rate-limited), "demo" = generated sample posts (offline)
SCRAPER_MODE = os.getenv("SCRAPER_MODE", "demo").strip().lower()
IG_SESSION_USER = os.getenv("IG_SESSION_USER", "").strip()  # optional throwaway account
IG_SESSION_FILE = os.getenv("IG_SESSION_FILE", "").strip()  # path written by `instaloader --login`
FETCH_DELAY_MIN = _float("FETCH_DELAY_MIN", 20)  # seconds between two profiles
FETCH_DELAY_MAX = _float("FETCH_DELAY_MAX", 45)
RATE_LIMIT_PAUSE_MIN = _float("RATE_LIMIT_PAUSE_MIN", 30)  # pause the queue after a 429/401
POSTS_PER_CREATOR = int(_float("POSTS_PER_CREATOR", 4))  # newest posts kept per creator (Apify: billed per post)
MAX_POST_AGE_DAYS = int(_float("MAX_POST_AGE_DAYS", 40))
REFRESH_HOURS = _float("REFRESH_HOURS", 24 if SCRAPER_MODE == "apify" else 12)

# Apify (SCRAPER_MODE=apify). Token: https://console.apify.com/settings/integrations
APIFY_TOKEN = os.getenv("APIFY_TOKEN", "").strip()
APIFY_ACTOR = os.getenv("APIFY_ACTOR", "apify/instagram-scraper").strip()
# "posts": Apify bills one result per post. "details": one result per profile, which includes its
# latest ~12 posts and the profile picture (far cheaper if the Actor bills it that way; check the console).
APIFY_RESULTS_TYPE = os.getenv("APIFY_RESULTS_TYPE", "posts").strip().lower()
APIFY_BATCH = max(1, int(_float("APIFY_BATCH", 10)))  # profiles per Apify run
# Spending guard: billed results per calendar month, counted by the app. 0 = no limit.
APIFY_MONTHLY_POST_LIMIT = int(_float("APIFY_MONTHLY_POST_LIMIT", 2500))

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
ADMIN_KEY = os.getenv("ADMIN_KEY", "").strip()  # enables /api/admin/export and /api/admin/backup
# With real Instagram data the server refuses to start without PARTICIPANT_CODES, unless this is true.
ALLOW_OPEN_LOGIN = _bool("ALLOW_OPEN_LOGIN", False)
BACKUP_KEEP = int(_float("BACKUP_KEEP", 7))
# "Add a creator" suggests creators already loaded for other participants, but only those followed
# by at least this many participants, so one person's family accounts aren't shown to others.
SUGGEST_MIN_FOLLOWERS = max(1, int(_float("SUGGEST_MIN_FOLLOWERS", 2)))  # nightly database copies kept in DATA_DIR/backups


def _secret() -> bytes:
    """Signs download and image links. Set SECRET_KEY, or one is generated once and kept in DATA_DIR."""
    env = os.getenv("SECRET_KEY", "").strip()
    if env:
        return env.encode()
    f = DATA_DIR / "secret.key"
    if not f.exists():
        f.write_text(os.urandom(32).hex())
        f.chmod(0o600)
    return f.read_text().strip().encode()


SECRET_KEY = _secret()
