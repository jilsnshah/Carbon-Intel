#!/bin/sh
set -e

# Wait for Postgres to accept connections before touching the DB.
echo "⏳ Waiting for Postgres at ${DB_HOST}:${DB_PORT}…"
until python -c "import socket,sys; s=socket.socket(); s.settimeout(2); \
  sys.exit(0) if not s.connect_ex((\"${DB_HOST}\", int(\"${DB_PORT}\"))) else sys.exit(1)" 2>/dev/null; do
  sleep 2
done
echo "✅ Postgres reachable."

# Create the serving schema + triggers (idempotent — safe on every restart).
echo "🗄️  Initialising serving schema…"
python init_serving_db.py || echo "⚠️  init_serving_db returned non-zero (continuing)"

# Start the API.
echo "🚀 Starting Flask + Socket.IO API on :${PORT}"
exec python app.py
