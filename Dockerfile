# --- build the React frontend ---
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npx vite build

# --- Python backend + Chromium for PDF rendering ---
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data FRONTEND_DIST=/app/frontend/dist PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# libatomic1: needed by the Node.js that Playwright's installer runs
RUN apt-get update && apt-get install -y --no-install-recommends \
      libatomic1 fonts-ebgaramond fonts-roboto fonts-liberation fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app
WORKDIR /app/backend
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && python -m playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright
# the embedding model for version A goes into the image, so it uses no room on the data volume
ENV EMBED_CACHE_DIR=/app/models
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/app/models')" \
    && chmod -R a+rwX /app/models
COPY backend/app ./app
COPY --from=web /web/dist /app/frontend/dist
COPY docker-entrypoint.sh /usr/local/bin/
RUN chmod +x /usr/local/bin/docker-entrypoint.sh
# No VOLUME line: Railway refuses it. Mount /data as a Railway volume, or with docker compose (./data).
EXPOSE 8000
# Starts as root only to hand the data volume to the "app" user, then runs the server as "app".
ENTRYPOINT ["docker-entrypoint.sh"]
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
