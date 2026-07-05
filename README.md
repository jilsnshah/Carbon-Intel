# Carbon Market Intelligence Platform

A real-time **"Bloomberg terminal for carbon credits"** — a streaming data platform that turns the live Verra registry, the Carbonmark marketplace, equity quotes and global climate news into a single, always-on intelligence terminal for the voluntary carbon market (VCM).

Everything is **real data** and **computed live**: no mock rows, no batch jobs, no page reloads. A change in the source shows up on screen within seconds over WebSockets.

---

## What it does

- **Carbon Credit Index** — a live VCM benchmark by category (Forestry, Renewable Energy, …), built by joining the **Verra VCS registry** (project metadata) with **Carbonmark** marketplace best-asks. Real spot prices, floor/avg/max, supply and market value per category.
- **5,000+ carbon projects** — the full Verra VCS registry, enriched with live Carbonmark prices where a project is actively traded, each with an AI research report.
- **Company risk** — carbon-exposed equities scored live on a composite risk model from news sentiment, media velocity and price confirmation.
- **Macro themes** — climate/policy narratives clustered from the news stream, each clickable for its stats, related projects (RAG) and 24h news.
- **High-impact events** — automatic detection of genuine risk spikes and macro coverage surges.
- **News → price reaction** — every company headline is temporally as-of-joined to the price stream to measure the actual market reaction (Δ%) after publication.
- **AI layer** — a floating multi-tool agent (web search + news RAG + projects RAG) plus per-company / per-project multi-agent research reports that stream their reasoning trace live.

---

## Architecture

```
 RSS + REST APIs                 Change Data Capture            Stream analytics
┌─────────────────┐   raw    ┌───────────────┐  Debezium  ┌──────────┐   ┌────────────────┐
│ Scrapers        │─────────▶│ PostgreSQL    │───────────▶│  Kafka   │──▶│    Pathway     │
│ Verra·Carbonmark│  upserts │ (carbon_intel)│    CDC      └──────────┘   │ (ALL analytics)│
│ Yahoo·GoogleNews│          └───────────────┘                            └───────┬────────┘
└─────────────────┘                                                               │ snapshot upserts
                                                                                  ▼
   React (Vite)          Socket.IO + REST            Flask + Socket.IO    ┌────────────────┐
┌─────────────────┐  live  ┌──────────────────┐  NOTIFY  ┌────────────┐  │ PostgreSQL     │
│ Terminal UI     │◀───────│ pusher (LISTEN)  │◀─────────│  serving   │◀─│ (carbon_serving)│
│ router · charts │  WS    │ REST + AI agents │ triggers │  layer     │  └────────────────┘
└─────────────────┘        └──────────────────┘          └────────────┘
```

- **Pathway owns 100% of the analytics.** Sliding windows, temporal as-of joins, groupby/reduce — risk, velocity, confidence, sentiment, the Carbon Index and news→price reaction are all computed in the stream, not in the app.
- **Debezium CDC → Kafka** decouples ingestion from analytics; the scrapers only ever write raw facts.
- **Postgres `LISTEN/NOTIFY` triggers** drive a background pusher that broadcasts only changed rows to the browser over Socket.IO.
- **FAISS-on-disk RAG** (news + projects), fed from the live serving DB, powers the AI agents; vectors persist across restarts.

---

## Analytics (all live in Pathway, from real data only)

**Composite risk** (multiplicative — factors must align):
```
risk = (1 − S_norm) · (1 + α·V) · (1 + β·P⁻) / 3
S_norm = (sentiment+1)/2 · V = media velocity · P⁻ = downside price move
```

**Media velocity** (last-hour rate vs 24h baseline, volume-damped so a 2-article theme can't fake a surge):
```
velocity = 1 − 2^(−ratio),  ratio = (24·N₁/N₂₄) · min(1, N₂₄/10)
```

**Confidence** (volume · source diversity · real directional agreement of article sentiment):
```
confidence = 0.4·min(1, N₂₄/20) + 0.3·min(1, sources/5) + 0.3·|mean sentiment sign|
```

---

## Tech stack

| Layer | Tech |
|---|---|
| Stream processing | **Pathway** (sliding windows, temporal as-of joins) |
| CDC / messaging | **Debezium**, **Kafka**, Zookeeper |
| Storage | **PostgreSQL** ×2 (raw + serving), Redis |
| API | **Flask**, **Flask-SocketIO** (eventlet) |
| AI | **LangGraph** ReAct agents, **Gemini 2.5 Flash**, **Tavily** web search, **FAISS** + sentence-transformers RAG |
| Frontend | **React 18**, **Vite**, react-router, Socket.IO client |
| Infra | **Docker Compose** (one command brings up the whole stack) |
| Data sources | Verra VCS registry, Carbonmark API, Yahoo/Finnhub quotes, Google News RSS |

---

## Quick start

```bash
# 1. Backend + full streaming stack (Postgres, Kafka, Debezium, Pathway,
#    scrapers, Flask API) — one command:
cp backend/.env.example backend/.env      # add GEMINI_API_KEY + TAVILY_API_KEY
docker compose up -d --build

# 2. Frontend
npm install
npm run dev                                # http://localhost:5173
```

The API comes up on `:5001`, the Pathway pipeline replays any Kafka backlog then runs live, and the scrapers begin populating the raw DB immediately.

### Environment

`backend/.env` needs:
```
GEMINI_API_KEY=...      # AI reports + assistant (Google AI Studio, free tier)
TAVILY_API_KEY=...      # agent web search (free tier)
```

---

## Scraper cadence (tuned to how fast each source actually moves)

| Source | Interval | Why |
|---|---|---|
| Finance (Yahoo, **batched**) | 5s | Fast signal; one crumbed `/v7/quote` call for all tickers |
| News (Google News RSS, threaded) | 120s | RSS refreshes in minutes; deduped on (source, title) |
| Verra registry | 1h | Near-static; API is newest-first so new projects are still caught |
| Carbonmark | daily | VCM spot is illiquid; best-asks barely move day to day |

---

## Project structure

```
backend/
  app.py                       Flask + Socket.IO API, background pusher
  database_client.py           serving-DB reads
  aibot.py                     LangGraph assistant (web + RAG tools)
  services/                    company/project multi-agent reports, RAG
  carbon-intelligence/
    scrapers/                  Verra, Carbonmark, finance, news scrapers
    server/pipeline.py         the entire Pathway analytics pipeline
    db/ · debezium/            raw schema + CDC connector config
  Dockerfile · docker-entrypoint.sh
src/
  pages/                       Dashboard, Index, Projects, Companies, Macro, News + detail pages
  components/ · DataContext.jsx  live Socket.IO state
docker-compose.yml             the full stack
```
