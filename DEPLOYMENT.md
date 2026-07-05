# Deployment

Two-piece setup for zero cost:

- **Frontend** → Vercel (static, always on, free).
- **Backend** → your own machine via Docker, exposed with a **Cloudflare Tunnel** so
  the deployed frontend can reach it when you're demoing. Start it only when needed.

```
recruiter ──▶ your-app.vercel.app ──(HTTPS/WSS)──▶ Cloudflare Tunnel ──▶ localhost:5001 (Docker)
```

When your laptop + tunnel are off, the site still loads; only the live data calls fail
(graceful). Turn Docker + the tunnel on when you want a live demo.

---

## 1. Push to your own new repo

Create an **empty** repo on github.com (no README/.gitignore) under your account, then:

```bash
git remote add origin https://github.com/<you>/<repo>.git
git push -u origin main
```

History is already re-authored to `jilsnshah@gmail.com`, so every commit counts on your
contribution graph and links to your profile.

---

## 2. Run the backend locally (Docker)

```bash
cp backend/.env.example backend/.env    # add GEMINI_API_KEY + TAVILY_API_KEY
docker compose up -d --build            # brings up the whole stack incl. the Flask API
curl http://localhost:5001/health       # verify
```

The API listens on `:5001`.

---

## 3. Expose the backend with a Cloudflare Tunnel

Install `cloudflared` (`brew install cloudflared`).

### Quick tunnel (zero setup, URL changes each run)
```bash
cloudflared tunnel --url http://localhost:5001
```
Prints a `https://<random>.trycloudflare.com` URL. Good for a one-off demo — but the URL
changes every restart, so you'd re-set the Vercel env each time (Step 4).

### Named tunnel (stable URL — needs a domain on Cloudflare, recommended)
If you own/buy a cheap domain and add it to Cloudflare (free plan):
```bash
cloudflared tunnel login
cloudflared tunnel create carbon-api
# route a subdomain to the tunnel:
cloudflared tunnel route dns carbon-api api.yourdomain.com
# run it (maps the public host to your local API):
cloudflared tunnel run --url http://localhost:5001 carbon-api
```
Now `https://api.yourdomain.com` always points at your local backend when it's running.
Set the Vercel env once and never touch it again.

> No domain and want stable + free? `ngrok` gives one free static domain
> (`ngrok http --domain=<you>.ngrok-free.app 5001`) — same idea, different provider.

---

## 4. Deploy the frontend to Vercel

1. vercel.com → New Project → import your repo. Framework auto-detects **Vite**
   (build `npm run build`, output `dist` — already in `vercel.json`).
2. Add **Environment Variables** (both point at your tunnel URL from Step 3):

   | Name | Value |
   |------|-------|
   | `VITE_API_URL` | `https://api.yourdomain.com` (or the trycloudflare URL) |
   | `VITE_WS_URL`  | `https://api.yourdomain.com` |

3. Deploy. Your live URL is `https://<project>.vercel.app`.

Vite inlines these at **build time**, so after changing them (e.g. a new quick-tunnel
URL) trigger a redeploy (Vercel → Deployments → Redeploy).

---

## Demo checklist

1. `docker compose up -d` (wait ~1–2 min; first boot builds the FAISS index).
2. `cloudflared tunnel run … carbon-api` (or the quick-tunnel command).
3. Open your `*.vercel.app` link — live data flows over the tunnel.

---

## Notes on resource use (4 GB hosts)

If you ever move the backend onto a small paid VM (Hetzner CX22 4 GB, DO 4 GB droplet
via the GitHub Student Pack $200 credit, etc.), trim memory:

- lower the `carbon_pathway` memory limit in `docker-compose.yml` from 5 GB to ~2 GB
  (the 5 GB was headroom for a large one-time Kafka replay);
- set `USE_EMBED_FALLBACK=0` on `carbon_pathway` and `scrapers` to drop the ~1 GB torch
  theme-classifier (dictionary classification still runs).

That keeps steady-state around 3–3.5 GB.
