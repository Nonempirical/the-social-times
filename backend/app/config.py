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
POSTS_PER_CREATOR = int(_float("POSTS_PER_CREATOR", 30))  # newest posts loaded the first time (Apify: billed per post)
POSTS_PER_REFRESH = int(_float("POSTS_PER_REFRESH", 4))  # at most this many new posts per creator in a daily refresh
MAX_POST_AGE_DAYS = int(_float("MAX_POST_AGE_DAYS", 365))  # older posts are not loaded at all
# Posts an issue chooses from: each creator's KEEP_PER_CREATOR newest, however old, whatever "Issued"
# (daily, weekly, monthly) says, so every participant and version draws from the same pool. Older posts
# are deleted (the data volume is small), except those a printed issue shows.
KEEP_PER_CREATOR = int(_float("KEEP_PER_CREATOR", 30))
RECENCY_DAYS = _float("RECENCY_DAYS", 60)  # "how recent" counts 1 for today, 0.6 after a month, 0.2 after three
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

# "Pick from the accounts you follow" (uses APIFY_TOKEN too).
# Any Actor that lists the accounts a public profile follows. Its input is APIFY_FOLLOWING_INPUT
# with {username} replaced; check the Actor's input tab when you switch to another one.
APIFY_FOLLOWING_ACTOR = os.getenv("APIFY_FOLLOWING_ACTOR", "").strip()
APIFY_FOLLOWING_INPUT = os.getenv("APIFY_FOLLOWING_INPUT", '{"usernames": ["{username}"], "maxItems": 2000}').strip()
# Offer the lookup in the creator picker (demo mode makes up a list, so it can be tried offline)
FOLLOWING_LOOKUP = SCRAPER_MODE == "demo" or bool(APIFY_TOKEN and APIFY_FOLLOWING_ACTOR)

# --- LLM ------------------------------------------------------------------
# One AI provider labels the posts and reads the descriptions in version A: OpenAI (OPENAI_API_KEY) or Claude
# (ANTHROPIC_API_KEY); Groq's free plan without either. OpenAI also makes the embeddings (or Gemini).
# Without any key, keywords take over.
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
# "openai", "anthropic" or "groq"; empty = OpenAI if its key is set, then Claude, then Groq
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "").strip().lower() or (
    "openai" if OPENAI_API_KEY else "anthropic" if ANTHROPIC_API_KEY else "groq" if GROQ_API_KEY else "openai")
_KEYS = {"openai": OPENAI_API_KEY, "groq": GROQ_API_KEY, "anthropic": ANTHROPIC_API_KEY}
LLM_ENABLED = _bool("LLM_ENABLED", True) and bool(_KEYS.get(LLM_PROVIDER))
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
GROQ_VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b").strip()
_LABEL = {"openai": "gpt-6.2-sol", "anthropic": "claude-opus-5-5", "groq": GROQ_VISION_MODEL}
_PROMPT = {"openai": "gpt-6-luna", "anthropic": "claude-haiku-5-5", "groq": GROQ_MODEL}
# Labelling: picture (always; a carousel's first, the one stored) + caption of every post, once; the pool
# in one batch at half price (POST /api/admin/label). OpenAI: gpt-6.2-sol; Claude: claude-opus-5-5.
LABEL_MODEL = os.getenv("LABEL_MODEL", "").strip() or _LABEL.get(LLM_PROVIDER, "")
LABEL_EFFORT = os.getenv("LABEL_EFFORT", "medium").strip()  # reasoning effort: low, medium, high
LABEL_IMAGE_PX = int(_float("LABEL_IMAGE_PX", 1024))  # longest side of the picture sent for labelling
# New posts from the daily refresh are labelled at once when there are at most this many; more (a first
# fetch) get keywords until the pool is labelled in a batch (POST /api/admin/label)
LABEL_LIVE_MAX = int(_float("LABEL_LIVE_MAX", 12))
# Version A: reading a description, then its best RERANK_TOP posts. OpenAI: gpt-6-luna (or gpt-5.4-mini);
# Claude: claude-haiku-5-5
PROMPT_MODEL = os.getenv("PROMPT_MODEL", "").strip() or _PROMPT.get(LLM_PROVIDER, "")
PROMPT_EFFORT = os.getenv("PROMPT_EFFORT", "low").strip()
LLM_FALLBACKS = _bool("LLM_FALLBACKS", True)  # server-side refusal fallback (Claude API, models that have it)
# OpenAI and Groq share one client (both speak the OpenAI chat API), see chat.py
USE_CHAT_API = LLM_ENABLED and LLM_PROVIDER in ("openai", "groq")
CHAT_MODEL = PROMPT_MODEL
CHAT_VISION_MODEL = PROMPT_MODEL if LLM_PROVIDER == "openai" else GROQ_VISION_MODEL
# Embeddings for version A: "openai" (text-embedding-3-large) or "gemini"; empty = whichever has a key
EMBED_PROVIDER = os.getenv("EMBED_PROVIDER", "").strip().lower() or (
    "openai" if OPENAI_API_KEY else "gemini" if GEMINI_API_KEY else "")
EMBED_MODEL = os.getenv("EMBED_MODEL", "").strip() or (
    "text-embedding-3-large" if EMBED_PROVIDER == "openai" else "gemini-embedding-001")
EMBED_DIM = int(_float("EMBED_DIM", 1024 if EMBED_PROVIDER == "openai" else 768))  # stored as float16

# --- Issues / PDF ---------------------------------------------------------
CHROMIUM_EXECUTABLE = os.getenv("CHROMIUM_EXECUTABLE", "").strip() or None
AUTO_ISSUE = _bool("AUTO_ISSUE", True)  # generate issues automatically when due
DIVERSITY_STEP = _float("DIVERSITY_STEP", 0.15)  # each further post from the same creator scores this much lower

# --- Study ----------------------------------------------------------------
# Comma separated list (e.g. P01,P02,...). Empty = any code is accepted.
PARTICIPANT_CODES = {c.strip().upper() for c in os.getenv("PARTICIPANT_CODES", "").split(",") if c.strip()}
ADMIN_KEY = os.getenv("ADMIN_KEY", "").strip()  # enables /api/admin/export and /api/admin/backup
# The User Study II participants (P01-P24, four per version order): they can always log in, also when
# PARTICIPANT_CODES lists other codes. Their order comes from the number (study.py).
STUDY_CODES = {c.strip().upper() for c in os.getenv("STUDY_CODES", ",".join(f"P{i:02d}" for i in range(1, 25))).split(",")
               if c.strip()}
# With real Instagram data only PARTICIPANT_CODES, STUDY_CODES and TEST_CODES can log in, unless this is true.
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

# --- Email: mailing lists per magazine (mailer.py) --------------------------
# empty = off (hidden in the app); log = written to DATA_DIR/outbox as .eml files; smtp; resend (HTTPS API)
MAIL_MODE = os.getenv("MAIL_MODE", "").strip().lower()
MAIL_FROM = os.getenv("MAIL_FROM", "The Social Times <magazine@localhost>").strip()
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")  # the site's address, for links in emails
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(_float("SMTP_PORT", 587))
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "").strip()
SMTP_SSL = _bool("SMTP_SSL", False)  # false: STARTTLS on SMTP_PORT; true: TLS from the start (port 465)
RESEND_API_KEY = os.getenv("RESEND_API_KEY", "").strip()
MAIL_MAX_RECIPIENTS = int(_float("MAIL_MAX_RECIPIENTS", 10))  # per magazine
MAIL_MAX_ATTACH_MB = _float("MAIL_MAX_ATTACH_MB", 10)  # bigger PDFs are sent as a download link
OUTBOX_DIR = DATA_DIR / "outbox"

# Test accounts start empty at every login and can be cleared from Settings, so testers can run
# the study flow several times in a row. Empty = no test accounts.
TEST_CODES = {c.strip().upper() for c in os.getenv("TEST_CODES", ",".join(f"TEST{i}" for i in range(1, 11))).split(",") if c.strip()}

# Creators offered as soon as the "Add a creator" field is focused (User Study II, Appendix C).
STUDY_CREATORS = [c.strip().lstrip("@").lower() for c in os.getenv("STUDY_CREATORS", ",".join([
    "smittenkitchen", "nasa", "ottolenghi", "natgeo", "nprmusic", "reuters", "olympics", "fotografiska.stockholm",
    "nationalmuseumswe", "naturhistoriska", "skansen", "svt", "goteborgsposten", "swewnt", "kimkardashian",
    "oliviarodrigo"])).split(",") if c.strip()]
# Names shown for them in the list (Appendix C)
STUDY_CREATOR_NAMES = {
    "smittenkitchen": "Smitten Kitchen", "nasa": "NASA", "ottolenghi": "Yotam Ottolenghi", "natgeo": "National Geographic",
    "nprmusic": "NPR Music", "reuters": "Reuters", "olympics": "Olympics", "fotografiska.stockholm": "Fotografiska Stockholm",
    "nationalmuseumswe": "Nationalmuseum", "naturhistoriska": "Naturhistoriska riksmuseet", "skansen": "Skansen",
    "svt": "SVT", "goteborgsposten": "Göteborgs-Posten", "swewnt": "Damlandslaget", "kimkardashian": "Kim Kardashian",
    "oliviarodrigo": "Olivia Rodrigo",
}

RERANK_TOP = int(_float("RERANK_TOP", 20))  # best posts the AI then reads itself (with the picture if there is little text)
