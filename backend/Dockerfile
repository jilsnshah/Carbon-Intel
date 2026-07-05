# Flask + Socket.IO API (serving layer + AI agents + RAG).
FROM python:3.11-slim

WORKDIR /app

# Build tools for psycopg2 / faiss / sentence-transformers wheels.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl && rm -rf /var/lib/apt/lists/*

# Install deps first for layer caching.
COPY requirements.txt .
# CPU-only torch FIRST so sentence-transformers doesn't drag in ~2GB of unused
# NVIDIA CUDA wheels (this is a CPU inference box).
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt

# App code.
COPY . .

ENV PYTHONUNBUFFERED=1 \
    PORT=5000 \
    DB_HOST=postgres \
    DB_PORT=5432

EXPOSE 5000

# Wait for Postgres, create the serving schema (idempotent), then run the API.
ENTRYPOINT ["./docker-entrypoint.sh"]
