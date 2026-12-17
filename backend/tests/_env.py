"""One test environment for every test module (config is read once, at the first import of app):
a throwaway database, real-data mode, and fake keys. No test calls a real API: the clients are mocked."""
import os
import tempfile

os.environ.update(DATA_DIR=tempfile.mkdtemp(), SCRAPER_MODE="apify", APIFY_TOKEN="x", PARTICIPANT_CODES="",
                  ALLOW_OPEN_LOGIN="false", ANTHROPIC_API_KEY="test-anthropic", OPENAI_API_KEY="test-openai",
                  GROQ_API_KEY="", GEMINI_API_KEY="", LLM_PROVIDER="", EMBED_PROVIDER="", EMBED_MODEL="", EMBED_DIM="",
                  LABEL_MODEL="", PROMPT_MODEL="", AUTO_ISSUE="false")
for k in ("LABEL_MODEL", "PROMPT_MODEL", "EMBED_MODEL", "EMBED_DIM", "LLM_PROVIDER", "EMBED_PROVIDER"):
    os.environ.pop(k)  # the defaults, not whatever the local .env says
