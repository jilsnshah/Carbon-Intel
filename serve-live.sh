#!/bin/bash
# One-command "go live" for demos.
# Starts a Cloudflare quick tunnel to the local Docker backend, points the
# Vercel production build at it, and redeploys the frontend.
#
# Prereqs (already set up): docker compose up -d, vercel CLI logged in,
# cloudflared installed.  Usage:  ./serve-live.sh
set -e

SCOPE="jilsnshahs-projects"
BACKEND="http://localhost:5001"

echo "▶ checking backend…"
curl -sf --max-time 5 "$BACKEND/health" >/dev/null || { echo "✗ backend down — run: docker compose up -d"; exit 1; }

echo "▶ starting Cloudflare tunnel…"
pkill -f "cloudflared tunnel" 2>/dev/null || true
sleep 2
nohup cloudflared tunnel --url "$BACKEND" > /tmp/cf_tunnel.log 2>&1 &
# wait for the tunnel to register + print its URL
URL=""
for i in $(seq 1 20); do
  URL=$(grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" /tmp/cf_tunnel.log | head -1)
  [ -n "$URL" ] && grep -q "Registered tunnel connection" /tmp/cf_tunnel.log && break
  sleep 2
done
[ -n "$URL" ] || { echo "✗ tunnel failed to start (see /tmp/cf_tunnel.log)"; exit 1; }
echo "✓ tunnel: $URL"

echo "▶ updating Vercel env…"
for VAR in VITE_API_URL VITE_WS_URL; do
  vercel env rm "$VAR" production --yes --scope "$SCOPE" >/dev/null 2>&1 || true
  printf '%s' "$URL" | vercel env add "$VAR" production --scope "$SCOPE" >/dev/null
done

echo "▶ redeploying frontend…"
vercel deploy --prod --yes --scope "$SCOPE" \
  --build-env VITE_API_URL="$URL" --build-env VITE_WS_URL="$URL"

echo "✓ live — keep this terminal open so the tunnel stays up."
