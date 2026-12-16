FROM node:22-alpine AS web-builder
WORKDIR /app/apps/web
COPY apps/web/package*.json ./
RUN npm ci
COPY apps/web ./
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/backend \
    VOICEOPS_CLOUD_DEMO=1 \
    PORT=10000

WORKDIR /app
COPY requirements-render.txt ./
RUN pip install --no-cache-dir -r requirements-render.txt

COPY backend ./backend
COPY knowledge ./knowledge
COPY demo_manuals ./demo_manuals
COPY scripts/setup_rag_database.py ./scripts/setup_rag_database.py
COPY --from=web-builder /app/apps/web/dist ./apps/web/dist

RUN python scripts/setup_rag_database.py --cloud-only

EXPOSE 10000
CMD ["sh", "-c", "uvicorn voiceops.server:app --host 0.0.0.0 --port ${PORT:-10000}"]
