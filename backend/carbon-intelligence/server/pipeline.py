from typing import Optional

"""
Pathway Market Intelligence Pipeline
=====================================
This is the core stream processing engine.

Architecture:
  Kafka (Debezium CDC) -> Pathway -> Split Pipeline:
    - Company Pipeline: Rolling Sentiment, Media Velocity, Temporal Stock Join, Risk Score
    - Macro Pipeline:   Theme Dictionary Match -> ML Embedding Fallback, Macro Trend Analytics
  -> Enriched News JSONL + High-Impact Events JSONL + Finance JSONL

All stream aggregates (velocity, confidence, risk) are computed here, never stored in Postgres.
Raw immutable facts are preserved; this pipeline only ENRICHES events.

Formula:
  Risk = (1 - S_norm) * (1 + alpha * V) * (1 + beta * P_minus)
  Confidence = 0.4 * V_norm + 0.3 * D_norm + 0.3 * A_norm
"""

import os
import json
import math
import time
import hashlib
from pathlib import Path
from datetime import datetime
from typing import Any

import yaml
import pathway as pw

# ---------------------------------------------------------------------------
# Config Loading
# ---------------------------------------------------------------------------
CONFIG_DIR = Path(__file__).parent.parent.parent / "config"

def _load_json(name: str) -> dict:
    path = CONFIG_DIR / name
    if not path.exists():
        print(f"⚠️  Config not found: {path}")
        return {}
    with open(path) as f:
        return json.load(f)

def _load_yaml(name: str) -> dict:
    path = CONFIG_DIR / name
    if not path.exists():
        print(f"⚠️  Config not found: {path}")
        return {}
    with open(path) as f:
        return yaml.safe_load(f)

COMPANIES: dict       = _load_json("companies.json")
THEMES: dict          = _load_json("themes.json")
THEME_DESCS: dict     = _load_json("theme_descriptions.json")
RISK_CONFIG: dict     = _load_yaml("risk.yaml")

ALPHA           = RISK_CONFIG.get("risk", {}).get("alpha", 0.5)
BETA            = RISK_CONFIG.get("risk", {}).get("beta", 2.0)
W_VOLUME        = RISK_CONFIG.get("confidence", {}).get("w_volume", 0.4)
W_DIVERSITY     = RISK_CONFIG.get("confidence", {}).get("w_diversity", 0.3)
W_AGREEMENT     = RISK_CONFIG.get("confidence", {}).get("w_agreement", 0.3)
RISK_THRESHOLD  = RISK_CONFIG.get("thresholds", {}).get("risk_min", 0.7)
CONF_THRESHOLD  = RISK_CONFIG.get("thresholds", {}).get("confidence_min", 0.6)
DECAY_HALFLIFE  = RISK_CONFIG.get("window", {}).get("decay_halflife_hours", 6)
SIM_THRESHOLD   = RISK_CONFIG.get("embedding", {}).get("similarity_threshold", 0.45)
EMB_MODEL       = RISK_CONFIG.get("embedding", {}).get("model", "all-MiniLM-L6-v2")

DECAY_LAMBDA = math.log(2) / DECAY_HALFLIFE   # λ = ln(2) / t_half

# ---------------------------------------------------------------------------
# Theme Embeddings — Generated ONCE at pipeline startup using verbose descriptions
# ---------------------------------------------------------------------------
_theme_embeddings: Optional[dict] = None
_embed_model = None   # cached SentenceTransformer — loaded ONCE, reused every article

# Embedding theme-fallback is OFF by default. It loads sentence-transformers +
# torch (~1GB) and runs an encode per dictionary-miss macro article; during a
# full Kafka backlog replay that blew the container past the Docker VM memory
# ceiling and the engine was SIGKILLed (exit 137) in a restart loop. Dictionary
# classification handles the common case; misses fall back to "General".
# Set USE_EMBED_FALLBACK=1 (with adequate memory) to re-enable ML classification.
_EMBED_ENABLED = os.environ.get("USE_EMBED_FALLBACK", "0") == "1"

def _get_embed_model():
    """
    Load the sentence-transformers model exactly once and cache it globally.
    Reloading per-article caused huggingface.co HEAD lookups on every call,
    which stalled the Pathway engine and crashed it under offline conditions.
    """
    global _embed_model
    if _embed_model is not None:
        return _embed_model
    from sentence_transformers import SentenceTransformer
    print(f"🤖 Loading embedding model '{EMB_MODEL}' for theme classification...")
    _embed_model = SentenceTransformer(EMB_MODEL)
    return _embed_model

def _get_theme_embeddings() -> dict:
    """
    Lazily compute theme embeddings from theme_descriptions.json at startup.
    Uses sentence-transformers (all-MiniLM-L6-v2) — fast, small, production-grade.
    Returns {theme_name: np.ndarray} mapping.
    """
    global _theme_embeddings
    if _theme_embeddings is not None:
        return _theme_embeddings

    try:
        model = _get_embed_model()
        _theme_embeddings = {}
        for theme, description in THEME_DESCS.items():
            _theme_embeddings[theme] = model.encode(description, normalize_embeddings=True, show_progress_bar=False)
        print(f"✅ Theme embeddings ready for {len(_theme_embeddings)} themes.")
        return _theme_embeddings
    except ImportError:
        print("⚠️  sentence-transformers not installed. Embedding fallback disabled.")
        _theme_embeddings = {}
        return _theme_embeddings
    except Exception as e:
        print(f"⚠️  Failed to generate theme embeddings: {e}")
        _theme_embeddings = {}
        return _theme_embeddings

# ---------------------------------------------------------------------------
# Theme Dictionary Classification (fast, O(keywords) per article)
# ---------------------------------------------------------------------------
def _classify_theme_dictionary(text: str) -> Optional[str]:
    """
    Stage 2 of the 3-stage macro classifier.
    Returns theme name if any keyword matches, else None.
    """
    text_lower = text.lower()
    for theme, keywords in THEMES.items():
        if any(kw in text_lower for kw in keywords):
            return theme
    return None

def _classify_theme_embedding(text: str) -> tuple[str, float]:
    """
    Stage 3: ML fallback using cosine similarity against theme embeddings.
    Returns (theme_or_General, similarity_score).
    """
    embeddings = _get_theme_embeddings()
    if not embeddings:
        return "General", 0.0

    try:
        import numpy as np
        model = _get_embed_model()   # reuse the cached model — no per-call reload
        query_vec = model.encode(text, normalize_embeddings=True, show_progress_bar=False)

        best_theme, best_sim = "General", 0.0
        for theme, theme_vec in embeddings.items():
            sim = float(np.dot(query_vec, theme_vec))
            if sim > best_sim:
                best_sim = sim
                best_theme = theme

        if best_sim >= SIM_THRESHOLD:
            return best_theme, round(best_sim, 4)
        return "General", round(best_sim, 4)
    except Exception as e:
        print(f"⚠️  Embedding classification error: {e}")
        return "General", 0.0

# ---------------------------------------------------------------------------
# Risk & Confidence UDFs (Pathway User-Defined Functions)
# ---------------------------------------------------------------------------
@pw.udf
def compute_risk(
    rolling_sentiment: float,
    velocity: float,
    price_change_pct: float,
) -> float:
    """
    Multiplicative Risk Formula:
        Risk = (1 - S_norm) * (1 + alpha * V) * (1 + beta * P_minus)
    
    S_norm  = (sentiment + 1) / 2          maps [-1, 1] -> [0, 1]
    V       = velocity (already normalized, clipped to [0, 1])
    P_minus = max(0, -price_change_pct/100) only price DROPS increase risk
    
    Price drops CONFIRM risk. Price rises dampen it.
    If sentiment = -1.0 (most negative), stock drops -5%, velocity = 3x:
        Risk ≈ (1-0.0) * (1 + 0.5*1.0) * (1 + 2.0*0.05) = 1.0 * 1.5 * 1.1 = 1.65 (capped at 1.0)
    """
    s_norm  = (rolling_sentiment + 1.0) / 2.0
    v_clipped = min(1.0, max(0.0, velocity))
    p_minus = max(0.0, -price_change_pct / 100.0)

    raw = (1.0 - s_norm) * (1.0 + ALPHA * v_clipped) * (1.0 + BETA * p_minus)
    # Normalize to [0, 1] — theoretical max when S=-1, V=1, P=-100% is (2.0)*(1.5)*(3.0)=9.0
    return round(min(1.0, raw / 3.0), 4)

@pw.udf
def compute_confidence(
    article_count: int,
    source_count: int,
    agreement_ratio: float,
) -> float:
    """
    Confidence = 0.4 * V_norm + 0.3 * D_norm + 0.3 * A_norm
    
    V_norm = min(1, article_count / 20)    saturates at 20+ articles
    D_norm = min(1, source_count / 5)      saturates at 5+ unique sources
    A_norm = |mean sentiment sign|         [0, 1], directional agreement of the
                                           window's articles (all bullish or all
                                           bearish -> 1; evenly split -> 0)

    `agreement_ratio` is now the REAL mean of per-article sentiment signs over the
    24h window (was a hard-coded constant). abs() so a strongly one-sided negative
    story counts as high agreement just like a one-sided positive one.

    One article from one source: Confidence ≈ 0.4*0.05 + 0.3*0.2 + 0.3*1.0 = 0.38
    40 articles from 6 sources: Confidence ≈ 0.4*1.0  + 0.3*1.0 + 0.3*0.9  = 0.97
    """
    v_norm = min(1.0, article_count / 20.0)
    d_norm = min(1.0, source_count / 5.0)
    a_norm = min(1.0, abs(agreement_ratio))
    return round(W_VOLUME * v_norm + W_DIVERSITY * d_norm + W_AGREEMENT * a_norm, 4)

@pw.udf
def sent_sign_udf(s: float) -> float:
    """Per-article sentiment DIRECTION: +1 bullish / -1 bearish / 0 neutral.
    Averaged over the 24h window this is the real 'agreement' feeding confidence.
    A plain UDF (not pw.if_else) so the per-row branch is unambiguous."""
    if s is None:
        return 0.0
    if s > 0.05:
        return 1.0
    if s < -0.05:
        return -1.0
    return 0.0

@pw.udf
def classify_macro_theme(title: str) -> str:
    """
    3-stage macro theme classifier running inside the Pathway stream:
    Stage 1: Dictionary keyword match (fast, deterministic)
    Stage 2: ML embedding fallback (only when dictionary fails)
    Stage 3: Default to 'General'
    """
    text = title

    # Stage 1: Dictionary
    theme = _classify_theme_dictionary(text)
    if theme:
        return theme

    # Stage 2: ML embedding fallback (only if explicitly enabled — see _EMBED_ENABLED)
    if _EMBED_ENABLED:
        theme, _sim = _classify_theme_embedding(text)
        return theme

    # Stage 3: default
    return "General"

@pw.udf
def compute_latency_ms(inserted_at_val: int) -> float:
    """
    Compute end-to-end pipeline latency in milliseconds.
    inserted_at is the Postgres timestamp when the scraper wrote the row.
    """
    try:
        # If it's microseconds since epoch
        inserted_at = datetime.fromtimestamp(inserted_at_val / 1000000.0)
        now = datetime.now(inserted_at.tzinfo)
        delta_ms = (now - inserted_at).total_seconds() * 1000
        return round(max(0.0, delta_ms), 1)
    except Exception:
        return -1.0

@pw.udf
def generate_event_id(ticker: str, theme: str, ts: str) -> str:
    key = f"{ticker or theme or 'unknown'}:{ts}"
    return hashlib.md5(key.encode()).hexdigest()[:16]

@pw.udf
def get_current_timestamp_ms(dummy: int) -> int:
    import time
    return int(time.time() * 1000)

# ---------------------------------------------------------------------------
# News → Price-Reaction helpers (market-hours aware)
# ---------------------------------------------------------------------------
import os as _os
IMPACT_WINDOW_MIN = int(_os.environ.get("IMPACT_WINDOW_MIN", "5"))   # trading minutes after the news to measure the move

def _session_hours_utc(ticker: str):
    # (open_h, open_m, close_h, close_m) in UTC. Approx (ignores DST/holidays).
    if ticker.endswith(".NS"):   # NSE India 09:15–15:30 IST → 03:45–10:00 UTC
        return (3, 45, 10, 0)
    return (13, 30, 20, 0)        # US 09:30–16:00 ET (EDT) → 13:30–20:00 UTC

def _classify_session(dt, ticker: str) -> str:
    from datetime import timedelta
    oh, om, ch, cm = _session_hours_utc(ticker)
    o = dt.replace(hour=oh, minute=om, second=0, microsecond=0)
    c = dt.replace(hour=ch, minute=cm, second=0, microsecond=0)
    if dt.weekday() >= 5:
        return "WEEKEND"
    if dt < o:
        return "PRE_MARKET"
    if dt > c:
        return "AFTER_HOURS"
    return "REGULAR"

@pw.udf
def market_session(inserted_at: int, ticker: str) -> str:
    from datetime import datetime, timezone
    try:
        return _classify_session(datetime.fromtimestamp(inserted_at / 1e6, tz=timezone.utc), ticker)
    except Exception:
        return "UNKNOWN"

@pw.udf
def measure_time_us(inserted_at: int, ticker: str) -> int:
    """When to snapshot price_after (micros). Regular session → +N minutes
    (capped at close). Otherwise → next session open + N minutes (defer the
    measurement until the market can actually react)."""
    from datetime import datetime, timezone, timedelta
    try:
        dt = datetime.fromtimestamp(inserted_at / 1e6, tz=timezone.utc)
    except Exception:
        return inserted_at
    oh, om, ch, cm = _session_hours_utc(ticker)
    o = dt.replace(hour=oh, minute=om, second=0, microsecond=0)
    c = dt.replace(hour=ch, minute=cm, second=0, microsecond=0)
    N = timedelta(minutes=IMPACT_WINDOW_MIN)
    def _next_open(d):
        nd = d
        for _ in range(8):
            nd = (nd + timedelta(days=1)).replace(hour=oh, minute=om, second=0, microsecond=0)
            if nd.weekday() < 5:
                return nd
        return d
    if dt.weekday() < 5 and o <= dt <= c:
        m = min(dt + N, c)                 # in session → +N, capped at close
    elif dt.weekday() < 5 and dt < o:
        m = o + N                          # pre-market → open + N
    else:
        m = _next_open(dt) + N             # after-hours / weekend → next open + N
    return int(m.timestamp() * 1e6)

@pw.udf
def compute_reaction(price_before: float, price_after: float) -> float:
    if not price_before or price_before <= 0 or price_after is None:
        return 0.0
    return round((price_after - price_before) / price_before * 100.0, 4)

@pw.udf
def impact_status(measure_at_us: int, now_ms: int) -> str:
    # MEASURED once wall-clock has passed the measurement time, else PENDING.
    return "MEASURED" if (now_ms * 1000) >= measure_at_us else "PENDING"

# ---------------------------------------------------------------------------
# Kafka Config
# ---------------------------------------------------------------------------
KAFKA_SERVERS = "kafka:9092"
# Ephemeral consumer group per process start: with no durable Pathway state,
# every start must replay Kafka from the beginning to rebuild the full window /
# snapshot state (24h aggregates, 5008 projects). A fresh group.id has no
# committed offset, so auto.offset.reset=earliest replays everything and the
# serving tables are always correct after a restart. (Trade-off: slower cold
# start while it reprocesses the backlog.)
KAFKA_SETTINGS = {
    "bootstrap.servers": KAFKA_SERVERS,
    "group.id": f"carbon_market_intelligence_{int(time.time())}",
    "auto.offset.reset": "earliest",
}

class DebeziumMessageSchema(pw.Schema):
    payload: pw.Json


def _latest_per_key(tbl, key, ts):
    """Collapse an append-only CDC stream to the latest row per `key`.

    Debezium messages arrive as appends, so an updated row appears multiple times
    (old + new). Keep only the row whose `ts` (event time, µs) is the max for its
    key — i.e. the current state of that project/quote.
    """
    maxes = tbl.groupby(tbl[key]).reduce(
        **{key: tbl[key], "_maxts": pw.reducers.max(tbl[ts])}
    )
    return tbl.join(
        maxes, tbl[key] == maxes[key], tbl[ts] == maxes._maxts
    ).select(*pw.left)

# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------
def build_pipeline():
    print("🚀 Building Market Intelligence Pipeline...")
    print(f"   Config: alpha={ALPHA}, beta={BETA}, decay_λ={DECAY_LAMBDA:.4f}")
    print(f"   Thresholds: risk>{RISK_THRESHOLD}, confidence>{CONF_THRESHOLD}")

    # Precompute theme embeddings at startup (only if the ML fallback is enabled;
    # otherwise we never touch torch/sentence-transformers → far lower memory).
    if _EMBED_ENABLED:
        _get_theme_embeddings()
    else:
        print("ℹ️  Embedding theme-fallback disabled (dictionary-only). Set USE_EMBED_FALLBACK=1 to enable.")

    # ------------------------------------------------------------------
    # 1. READ KAFKA STREAMS (Debezium CDC)
    # ------------------------------------------------------------------
    finance_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.finance",
        format="json",
        schema=DebeziumMessageSchema,
        autocommit_duration_ms=1000,
        name="kafka_finance",          # stable persistence id
    )
    news_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.news",
        format="json",
        schema=DebeziumMessageSchema,
        autocommit_duration_ms=1000,
        name="kafka_news",             # stable persistence id
    )
    verra_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.verra",
        format="json",
        schema=DebeziumMessageSchema,
        name="kafka_verra",            # stable persistence id
        autocommit_duration_ms=1000,
    )
    carbonmark_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.carbonmark",
        format="json",
        schema=DebeziumMessageSchema,
        name="kafka_carbonmark",       # stable persistence id
        autocommit_duration_ms=1000,
    )

    # ------------------------------------------------------------------
    # 2. EXTRACT FIELDS
    # ------------------------------------------------------------------
    finance = finance_raw.filter(pw.this.payload["after"].is_not_none()).select(
        ticker         = pw.coalesce(pw.this.payload["after"]["ticker"].as_str(), ""),
        company_name   = pw.this.payload["after"]["company_name"].as_str(),
        stock_price    = pw.this.payload["after"]["stock_price"].as_float(),
        change_percent = pw.this.payload["after"]["change_percent"].as_float(),
        market_cap     = pw.this.payload["after"]["market_cap"].as_str(),
        industry       = pw.this.payload["after"]["industry"].as_str(),
        timestamp      = pw.this.payload["after"]["timestamp"].as_int(),
        # event time of this price tick (Debezium micros) — used for the
        # news→price-reaction as-of join.
        updated_at     = pw.coalesce(pw.this.payload["after"]["updated_at"].as_int(), 0),
    )

    news = news_raw.filter(pw.this.payload["after"].is_not_none()).select(
        news_id        = pw.coalesce(pw.this.payload["after"]["id"].as_str(), ""),
        title          = pw.this.payload["after"]["title"].as_str(),
        summary        = pw.this.payload["after"]["summary"].as_str(),
        published      = pw.this.payload["after"]["published"].as_str(),
        source         = pw.this.payload["after"]["source"].as_str(),
        link           = pw.this.payload["after"]["link"].as_str(),
        classification = pw.this.payload["after"]["classification"].as_str(),
        ticker         = pw.coalesce(
                             pw.this.payload["after"]["ticker"].as_str(), ""
                         ),
        sentiment_score = pw.this.payload["after"]["sentiment_score"].as_float(),
        inserted_at    = pw.coalesce(pw.this.payload["after"]["inserted_at"].as_int(), 0),
    )

    # Verra registry metadata (REAL fields only; no price/vintage here).
    # Debezium messages are APPEND events, so a project that is re-scraped/updated
    # yields multiple rows for the same project_id. `ver_ts` (row updated_at, µs)
    # lets us keep only the latest row per project before the join.
    verra_all = verra_raw.filter(pw.this.payload["after"].is_not_none()).select(
        project_id     = pw.coalesce(pw.this.payload["after"]["project_id"].as_str(), ""),
        project_name   = pw.this.payload["after"]["project_name"].as_str(),
        country        = pw.this.payload["after"]["country"].as_str(),
        region         = pw.this.payload["after"]["region"].as_str(),
        proponent      = pw.this.payload["after"]["proponent"].as_str(),
        category       = pw.coalesce(pw.this.payload["after"]["category"].as_str(), "Other"),
        methodology    = pw.this.payload["after"]["methodology"].as_str(),
        registry_status = pw.this.payload["after"]["registry_status"].as_str(),
        est_annual_reductions = pw.coalesce(pw.this.payload["after"]["est_annual_reductions"].as_int(), 0),
        buy_link       = pw.this.payload["after"]["buy_link"].as_str(),
        ver_ts         = pw.coalesce(pw.this.payload["after"]["updated_at"].as_int(), 0),
    )
    verra = _latest_per_key(verra_all, "project_id", "ver_ts")

    # Carbonmark marketplace spot aggregates (REAL prices), keyed by project_id
    # in the same "VCS-<id>" space as Verra. Deduped to the latest row per project
    # so live price changes replace (not duplicate) the previous quote.
    carbonmark_all = carbonmark_raw.filter(pw.this.payload["after"].is_not_none()).select(
        project_id     = pw.coalesce(pw.this.payload["after"]["project_id"].as_str(), ""),
        best_price     = pw.coalesce(pw.this.payload["after"]["best_price"].as_float(), 0.0),
        avg_price      = pw.coalesce(pw.this.payload["after"]["avg_price"].as_float(), 0.0),
        cm_supply      = pw.coalesce(pw.this.payload["after"]["supply"].as_float(), 0.0),
        listing_count  = pw.coalesce(pw.this.payload["after"]["listing_count"].as_int(), 0),
        cm_vintage     = pw.coalesce(pw.this.payload["after"]["vintage"].as_int(), 0),
        cm_ts          = pw.coalesce(pw.this.payload["after"]["updated_at"].as_int(), 0),
    )
    carbonmark = _latest_per_key(carbonmark_all, "project_id", "cm_ts")

    # ------------------------------------------------------------------
    # 2b. CARBON CREDIT INDEX — Verra registry ⨝ Carbonmark market prices
    # ------------------------------------------------------------------
    # Left join every registry project with its live marketplace spot (where it
    # trades on Carbonmark; listing_count>0). Registry-only projects keep 0 price.
    projects_enriched = verra.join_left(
        carbonmark, pw.left.project_id == pw.right.project_id
    ).select(
        project_id      = pw.left.project_id,
        project_name    = pw.left.project_name,
        country         = pw.left.country,
        region          = pw.coalesce(pw.left.region, ""),
        proponent       = pw.coalesce(pw.left.proponent, ""),
        category        = pw.left.category,
        methodology     = pw.coalesce(pw.left.methodology, ""),
        registry_status = pw.coalesce(pw.left.registry_status, ""),
        est_annual_reductions = pw.left.est_annual_reductions,
        buy_link        = pw.coalesce(pw.left.buy_link, ""),
        best_price      = pw.coalesce(pw.right.best_price, 0.0),
        avg_price       = pw.coalesce(pw.right.avg_price, 0.0),
        supply          = pw.coalesce(pw.right.cm_supply, 0.0),
        listing_count   = pw.coalesce(pw.right.listing_count, 0),
        vintage         = pw.coalesce(pw.right.cm_vintage, 0),
    )
    projects_enriched = projects_enriched.select(
        *pw.this,
        processing_timestamp = get_current_timestamp_ms(pw.this.listing_count),
    )

    # Traded subset (real spot price) drives the per-category price index.
    traded = projects_enriched.filter(pw.this.best_price > 0.0)
    carbon_index = traded.groupby(pw.this.category).reduce(
        category      = pw.this.category,
        avg_price     = pw.reducers.avg(pw.this.best_price),
        floor_price   = pw.reducers.min(pw.this.best_price),
        max_price     = pw.reducers.max(pw.this.best_price),
        total_supply  = pw.reducers.sum(pw.this.supply),
        market_value  = pw.reducers.sum(pw.this.best_price * pw.this.supply),
        total_listings = pw.reducers.sum(pw.this.listing_count),
        project_count = pw.reducers.count(),
    )
    carbon_index = carbon_index.select(
        *pw.this,
        processing_timestamp = get_current_timestamp_ms(pw.this.project_count),
    )

    # ------------------------------------------------------------------
    # 3. SPLIT PIPELINE: Company vs Macro
    # ------------------------------------------------------------------
    company_news = news.filter(pw.this.classification == "company")
    macro_news   = news.filter(pw.this.classification == "macro")

    # ------------------------------------------------------------------
    # 4. COMPANY PIPELINE
    # ------------------------------------------------------------------

    # 4a. Pipeline Latency Tracking
    # sent_sign: per-article sentiment direction (+1 bullish / -1 bearish / 0
    # neutral). Averaged over the 24h window it becomes the REAL agreement signal
    # feeding confidence (replaces the old hard-coded constant).
    company_enriched = company_news.select(
        *pw.this,
        pipeline_latency_ms = compute_latency_ms(pw.this.inserted_at),
        sent_sign = sent_sign_udf(pw.this.sentiment_score),
    )


    # 4b. Per-Ticker Rolling Aggregates via Pathway SLIDING WINDOWS.
    #
    # A sliding window assigns an event at time T to every window ending in
    # (T, T+duration]. To read the *trailing* count at the present moment we
    # select, per ticker, the window whose end FIRST reaches "now"
    # (min window_end > now_t); that window spans [now_t-duration, now_t] and
    # therefore holds exactly the last `duration` of articles.
    # (The previous code used argmax(window_end), which selected the
    # forward-most window [T_last, T_last+duration] — it contains only the
    # single newest article, so every count collapsed to ~1 and velocity was
    # permanently 1.0.)
    _HOUR_US = 3600_000_000
    _DAY_US  = 86400_000_000
    # Sliding-window HOP sizes. A sliding window assigns each article to
    # (duration / hop) windows, so a 60s hop over a 24h window = 1440 windows
    # PER article — at a few thousand articles that is millions of window rows
    # and the engine OOMs. Coarser hops keep the same trailing-count semantics
    # (boundary accurate to one hop) while staying within memory.
    _HOP_1H  = 300_000_000    # 5-minute hop for the 1-hour window
    _HOP_24H = 3600_000_000   # 1-hour hop for the 24-hour window

    # Stream's latest event time (single-row table, broadcast on constant key _k)
    company_now = company_enriched.select(
        _k = pw.cast(int, 1), inserted_at = pw.this.inserted_at
    ).groupby(pw.this._k).reduce(
        _k = pw.this._k,
        now_t = pw.reducers.max(pw.this.inserted_at),
    )

    def _current_company_window(windowed):
        """Per ticker, keep only the current window (min window_end > now_t)."""
        joined = windowed.select(*pw.this, _k = pw.cast(int, 1)).join(
            company_now, pw.left._k == pw.right._k
        ).select(*pw.left, now_t = pw.right.now_t).filter(pw.this.t_end > pw.this.now_t)
        mins = joined.groupby(pw.this.ticker).reduce(
            ticker = pw.this.ticker,
            min_end = pw.reducers.min(pw.this.t_end),
        )
        return joined.join(
            mins,
            pw.left.ticker == pw.right.ticker,
            pw.left.t_end == pw.right.min_end,
        )

    # 1-Hour sliding window: sentiment + N1 + headline
    w_1h_company = company_enriched.windowby(
        pw.this.inserted_at,
        window = pw.temporal.sliding(duration=_HOUR_US, hop=_HOP_1H),
        instance = pw.this.ticker,
    ).reduce(
        ticker = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N1 = pw.reducers.count(),
        rolling_sentiment = pw.reducers.avg(pw.coalesce(pw.this.sentiment_score, 0.0)),
        headline_sample = pw.reducers.latest(pw.this.title),
    )
    latest_1h_company = _current_company_window(w_1h_company).select(
        ticker = pw.left.ticker,
        N1 = pw.left.N1,
        rolling_sentiment = pw.left.rolling_sentiment,
        headline_sample = pw.left.headline_sample,
    )

    # 24-Hour sliding window: N24 + unique source count
    w_24h_company = company_enriched.windowby(
        pw.this.inserted_at,
        window = pw.temporal.sliding(duration=_DAY_US, hop=_HOP_24H),
        instance = pw.this.ticker,
    ).reduce(
        ticker = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N24 = pw.reducers.count(),
        source_count = pw.reducers.count_distinct(pw.this.source),
        sentiment_24h = pw.reducers.avg(pw.coalesce(pw.this.sentiment_score, 0.0)),
        agreement = pw.reducers.avg(pw.this.sent_sign),
    )
    latest_24h_company = _current_company_window(w_24h_company).select(
        ticker = pw.left.ticker,
        N24 = pw.left.N24,
        source_count = pw.left.source_count,
        sentiment_24h = pw.left.sentiment_24h,
        agreement = pw.left.agreement,
    )

    # Combine the 1h and 24h stats
    company_stats = latest_24h_company.join_left(
        latest_1h_company,
        pw.left.ticker == pw.right.ticker
    ).select(
        ticker = pw.left.ticker,
        N24 = pw.left.N24,
        source_count = pw.left.source_count,
        sentiment_24h = pw.left.sentiment_24h,
        agreement = pw.left.agreement,
        N1 = pw.coalesce(pw.right.N1, 0),
        rolling_sentiment = pw.coalesce(pw.right.rolling_sentiment, 0.0),
        headline_sample = pw.coalesce(pw.right.headline_sample, ""),
    )

    # 4c. Join with live stock price for market confirmation
    company_with_price = company_stats.join_left(
        finance,
        pw.left.ticker == pw.right.ticker,
    ).select(
        ticker          = pw.left.ticker,
        article_count   = pw.left.N24,  # Used by High Impact layer as 24h count
        source_count    = pw.left.source_count,
        rolling_sentiment = pw.left.rolling_sentiment,
        sentiment_24h   = pw.left.sentiment_24h,
        agreement       = pw.left.agreement,
        change_percent  = pw.coalesce(pw.right.change_percent, 0.0),
        stock_price     = pw.coalesce(pw.right.stock_price, 0.0),
        company_name    = pw.coalesce(pw.right.company_name, ""),
        headline_sample = pw.left.headline_sample,
        N1              = pw.left.N1,
        N24             = pw.left.N24,
    )

    # 4d. Media Velocity — how hot the last hour is vs the 24h average hourly rate.
    #   ratio = last-hour rate / average hourly rate  (uniform coverage -> ratio 1).
    # The old min(1, 24*N1/N24) SATURATED at 1 for merely-normal activity (ratio>=1)
    # and gave 0 otherwise, so it was effectively bimodal. Use a smooth curve that
    # grades: 0 articles -> 0, average rate -> 0.5, 2x -> 0.75, 3x -> 0.875, →1 for
    # strong surges. Still in [0,1] for the risk / high-impact layers.
    @pw.udf
    def compute_velocity(n1: int, n24: int) -> float:
        # Rate ratio = last-hour rate vs 24h average hourly rate. Then DAMPEN by
        # absolute volume: min(1, n24/10). Without this, a thread with N24=2 and
        # one recent article gives ratio 12 -> velocity pegs at 1.0 ("surge" on 2
        # articles). The volume factor makes a real surge require real coverage;
        # anything with >=10 articles/24h is unaffected.
        ratio = (24.0 * n1) / max(n24, 1)
        ratio *= min(1.0, n24 / 10.0)
        return round(1.0 - 2.0 ** (-ratio), 4)

    company_risk = company_with_price.select(
        *pw.this,
        velocity = compute_velocity(pw.this.N1, pw.this.N24),
    ).select(
        *pw.this,
        risk_score = compute_risk(
            pw.this.rolling_sentiment,
            pw.this.velocity,
            pw.this.change_percent,
        ),
        confidence = compute_confidence(
            pw.this.article_count, # 24 hour article count
            pw.this.source_count,  # 24 hour unique source count
            pw.this.agreement,     # REAL directional agreement (mean sentiment sign)
        ),
    )

    # ------------------------------------------------------------------
    # 4e. NEWS → PRICE REACTION  (temporal as-of join of news vs price stream)
    #     For each company article: price just BEFORE the news, and the price a
    #     measurement window later — deferred to the next market open when the
    #     news lands outside trading hours. Pathway's as-of join waits for the
    #     price stream to reach the (possibly future) measurement time.
    # ------------------------------------------------------------------
    prices = finance.filter(pw.this.updated_at > 0).select(
        ticker = pw.this.ticker,
        p_ts   = pw.this.updated_at,
        price  = pw.this.stock_price,
    )

    impact_src = company_enriched.filter(pw.this.ticker != "").select(
        news_id   = pw.this.news_id,
        ticker    = pw.this.ticker,
        title     = pw.this.title,
        source    = pw.this.source,
        sentiment_score = pw.this.sentiment_score,
        t_news    = pw.this.inserted_at,
        t_measure = measure_time_us(pw.this.inserted_at, pw.this.ticker),
        session   = market_session(pw.this.inserted_at, pw.this.ticker),
    )

    # price BEFORE the news (latest tick at/just before t_news)
    imp_before = impact_src.asof_join(
        prices,
        impact_src.t_news, prices.p_ts,
        impact_src.ticker == prices.ticker,
        how = pw.JoinMode.LEFT,
        direction = pw.temporal.Direction.BACKWARD,
    ).select(
        news_id = pw.left.news_id,
        ticker = pw.left.ticker,
        title = pw.left.title,
        source = pw.left.source,
        sentiment_score = pw.left.sentiment_score,
        t_news = pw.left.t_news,
        t_measure = pw.left.t_measure,
        session = pw.left.session,
        price_before = pw.coalesce(pw.right.price, 0.0),
    )

    # price AFTER (latest tick at/just before t_measure — deferred if in the future)
    imp_after = imp_before.asof_join(
        prices,
        imp_before.t_measure, prices.p_ts,
        imp_before.ticker == prices.ticker,
        how = pw.JoinMode.LEFT,
        direction = pw.temporal.Direction.BACKWARD,
    ).select(
        news_id = pw.left.news_id,
        ticker = pw.left.ticker,
        title = pw.left.title,
        source = pw.left.source,
        sentiment_score = pw.left.sentiment_score,
        published_at = pw.left.t_news,
        measured_at = pw.left.t_measure,
        market_session = pw.left.session,
        price_before = pw.left.price_before,
        price_after = pw.coalesce(pw.right.price, 0.0),
    )

    news_impact = imp_after.select(
        *pw.this,
        reaction_pct = compute_reaction(pw.this.price_before, pw.this.price_after),
        status = impact_status(pw.this.measured_at, get_current_timestamp_ms(pw.this.published_at)),
        processing_timestamp = get_current_timestamp_ms(pw.this.published_at),
    )

    # ------------------------------------------------------------------
    # 5. MACRO PIPELINE
    # ------------------------------------------------------------------

    # 5a. Theme classification (dict first, embedding fallback in UDF)
    macro_enriched = macro_news.select(
        *pw.this,
        theme               = classify_macro_theme(pw.this.title),
        pipeline_latency_ms = compute_latency_ms(pw.this.inserted_at),
        sent_sign = sent_sign_udf(pw.this.sentiment_score),
    )

    # 5b. Per-Theme Trailing Counts (last 1h and last 24h) — same correct,
    # filter-based approach as the company pipeline (see 4b for why sliding +
    # argmax(window_end) was wrong).
    # Stream's latest event time for the macro stream (broadcast on _k)
    macro_now = macro_enriched.select(
        _k = pw.cast(int, 1), inserted_at = pw.this.inserted_at
    ).groupby(pw.this._k).reduce(
        _k = pw.this._k,
        now_t = pw.reducers.max(pw.this.inserted_at),
    )

    def _current_macro_window(windowed):
        """Per theme, keep only the current window (min window_end > now_t)."""
        joined = windowed.select(*pw.this, _k = pw.cast(int, 1)).join(
            macro_now, pw.left._k == pw.right._k
        ).select(*pw.left, now_t = pw.right.now_t).filter(pw.this.t_end > pw.this.now_t)
        mins = joined.groupby(pw.this.theme).reduce(
            theme = pw.this.theme,
            min_end = pw.reducers.min(pw.this.t_end),
        )
        return joined.join(
            mins,
            pw.left.theme == pw.right.theme,
            pw.left.t_end == pw.right.min_end,
        )

    # 1-Hour sliding window
    w_1h_macro = macro_enriched.windowby(
        pw.this.inserted_at,
        window = pw.temporal.sliding(duration=_HOUR_US, hop=_HOP_1H),
        instance = pw.this.theme,
    ).reduce(
        theme = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N1 = pw.reducers.count(),
        rolling_sentiment = pw.reducers.avg(pw.coalesce(pw.this.sentiment_score, 0.0)),
        headline_sample = pw.reducers.latest(pw.this.title),
    )
    latest_1h_macro = _current_macro_window(w_1h_macro).select(
        theme = pw.left.theme,
        N1 = pw.left.N1,
        rolling_sentiment = pw.left.rolling_sentiment,
        headline_sample = pw.left.headline_sample,
    )

    # 24-Hour sliding window
    w_24h_macro = macro_enriched.windowby(
        pw.this.inserted_at,
        window = pw.temporal.sliding(duration=_DAY_US, hop=_HOP_24H),
        instance = pw.this.theme,
    ).reduce(
        theme = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N24 = pw.reducers.count(),
        source_count = pw.reducers.count_distinct(pw.this.source),
        agreement = pw.reducers.avg(pw.this.sent_sign),
    )
    latest_24h_macro = _current_macro_window(w_24h_macro).select(
        theme = pw.left.theme,
        N24 = pw.left.N24,
        source_count = pw.left.source_count,
        agreement = pw.left.agreement,
    )

    macro_stats = latest_24h_macro.join_left(
        latest_1h_macro,
        pw.left.theme == pw.right.theme
    ).select(
        theme = pw.left.theme,
        article_count = pw.left.N24,
        source_count = pw.left.source_count,
        agreement = pw.left.agreement,
        rolling_sentiment = pw.coalesce(pw.right.rolling_sentiment, 0.0),
        headline_sample = pw.coalesce(pw.right.headline_sample, ""),
        N1 = pw.coalesce(pw.right.N1, 0),
        N24 = pw.left.N24,
    )

    macro_risk = macro_stats.select(
        *pw.this,
        velocity = compute_velocity(pw.this.N1, pw.this.N24),
    ).select(
        *pw.this,
        confidence = compute_confidence(
            pw.this.article_count,
            pw.this.source_count,
            pw.this.agreement,     # REAL directional agreement (mean sentiment sign)
        ),
    )

    # ------------------------------------------------------------------
    # 6. HIGH-IMPACT EVENT DETECTION
    # ------------------------------------------------------------------
    high_impact_company = company_risk.filter(
        (pw.this.risk_score   >= RISK_THRESHOLD) &
        (pw.this.confidence   >= CONF_THRESHOLD)
    ).select(
        event_type        = pw.cast(str, "HIGH_IMPACT"),
        ticker            = pw.this.ticker,
        theme             = pw.cast(str, ""),
        classification    = pw.cast(str, "company"),
        risk_score        = pw.this.risk_score,
        confidence        = pw.this.confidence,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity          = pw.this.velocity,
        article_count     = pw.this.article_count,
        source_count      = pw.this.source_count,
        headline_sample   = pw.this.headline_sample,
        change_percent    = pw.this.change_percent,
    )

    # A MACRO_SURGE must be a genuine outlier, not just an active theme. Every
    # theme clears confidence≥0.6 (they all have >20 articles / >5 sources) and
    # most sit above velocity 0.5, so the old filter flagged ~all of them. Require
    # real volume AND either a strong coverage surge (velocity>0.85 ≈ 2.7x the 24h
    # baseline rate) or a strongly bearish tone.
    high_impact_macro = macro_risk.filter(
        (pw.this.article_count >= 10) &
        ((pw.this.velocity > 0.85) | (pw.this.rolling_sentiment < -0.3))
    ).select(
        event_type        = pw.cast(str, "MACRO_SURGE"),
        ticker            = pw.cast(str, ""),
        theme             = pw.this.theme,
        classification    = pw.cast(str, "macro"),
        risk_score        = pw.cast(float, 0.0),   # no price confirmation for macro
        confidence        = pw.this.confidence,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity          = pw.this.velocity,
        article_count     = pw.this.article_count,
        source_count      = pw.this.source_count,
        headline_sample   = pw.this.headline_sample,
        change_percent    = pw.cast(float, 0.0),
    )

    # ------------------------------------------------------------------
    # 7. OUTPUTS
    # ------------------------------------------------------------------

    # Layer 1 - Individual Articles (enriched_news.jsonl)
    out_company_enriched = company_enriched.select(
        news_id = pw.this.news_id,
        title = pw.this.title,
        summary = pw.this.summary,
        published = pw.this.published,
        source = pw.this.source,
        link = pw.this.link,
        classification = pw.this.classification,
        ticker = pw.this.ticker,
        theme = pw.cast(str, ""),
        sentiment_score = pw.this.sentiment_score,
        inserted_at = pw.this.inserted_at,
        pipeline_latency_ms = pw.this.pipeline_latency_ms,
        processing_timestamp = get_current_timestamp_ms(pw.this.inserted_at),
    )

    out_macro_enriched = macro_enriched.select(
        news_id = pw.this.news_id,
        title = pw.this.title,
        summary = pw.this.summary,
        published = pw.this.published,
        source = pw.this.source,
        link = pw.this.link,
        classification = pw.this.classification,
        ticker = pw.cast(str, ""),
        theme = pw.this.theme,
        sentiment_score = pw.this.sentiment_score,
        inserted_at = pw.this.inserted_at,
        pipeline_latency_ms = pw.this.pipeline_latency_ms,
        processing_timestamp = get_current_timestamp_ms(pw.this.inserted_at),
    )

    out_enriched_news = pw.Table.concat(
        out_company_enriched.promise_universes_are_disjoint(out_macro_enriched),
        out_macro_enriched
    )

    # Layer 2 - Aggregated Analytics (company_risk.jsonl, macro_trends.jsonl)
    out_company_risk = company_risk.select(
        ticker = pw.this.ticker,
        company_name = pw.this.company_name,
        headline_sample = pw.this.headline_sample,
        article_count = pw.this.article_count,
        articles_last_hour = pw.this.N1,
        articles_last_24h = pw.this.N24,
        source_count = pw.this.source_count,
        rolling_sentiment = pw.this.rolling_sentiment,
        sentiment_24h = pw.this.sentiment_24h,
        velocity = pw.this.velocity,
        confidence = pw.this.confidence,
        risk_score = pw.this.risk_score,
        change_percent = pw.this.change_percent,
        stock_price = pw.this.stock_price,
        processing_timestamp = get_current_timestamp_ms(pw.this.article_count),
    )

    out_macro_trends = macro_risk.select(
        theme = pw.this.theme,
        headline_sample = pw.this.headline_sample,
        article_count = pw.this.article_count,
        articles_last_hour = pw.this.N1,
        articles_last_24h = pw.this.N24,
        source_count = pw.this.source_count,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity = pw.this.velocity,
        confidence = pw.this.confidence,
        processing_timestamp = get_current_timestamp_ms(pw.this.article_count),
    )

    # Layer 3 - High Impact Events (high_impact_events.jsonl)
    out_high_impact_company = high_impact_company.select(
        event_id = pw.cast(str, pw.this.classification) + "_" + pw.this.ticker + "_" + pw.cast(str, ""),
        event_type = pw.this.event_type,
        classification = pw.this.classification,
        ticker = pw.this.ticker,
        theme = pw.cast(str, ""),
        headline_sample = pw.this.headline_sample,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity = pw.this.velocity,
        confidence = pw.this.confidence,
        risk_score = pw.this.risk_score,
        article_count = pw.this.article_count,
        source_count = pw.this.source_count,
        change_percent = pw.this.change_percent,
        processing_timestamp = get_current_timestamp_ms(pw.this.article_count),
    )

    out_high_impact_macro = high_impact_macro.select(
        event_id = pw.cast(str, pw.this.classification) + "_" + pw.cast(str, "") + "_" + pw.this.theme,
        event_type = pw.this.event_type,
        classification = pw.this.classification,
        ticker = pw.cast(str, ""),
        theme = pw.this.theme,
        headline_sample = pw.this.headline_sample,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity = pw.this.velocity,
        confidence = pw.this.confidence,
        risk_score = pw.this.risk_score,
        article_count = pw.this.article_count,
        source_count = pw.this.source_count,
        change_percent = pw.this.change_percent,
        processing_timestamp = get_current_timestamp_ms(pw.this.article_count),
    )

    out_high_impact_events = pw.Table.concat(
        out_high_impact_company.promise_universes_are_disjoint(out_high_impact_macro),
        out_high_impact_macro
    )

    # Writers
    postgres_settings = {
        "host": "postgres",
        "port": "5432",
        "user": "carbon",
        "password": "carbonpw",
        "dbname": "carbon_serving"
    }

    pw.io.postgres.write(
        out_enriched_news.filter(pw.this.news_id.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="enriched_news",
        output_table_type="snapshot",
        primary_key=[out_enriched_news.news_id],
        name="pg_enriched_news",
    )

    pw.io.postgres.write(
        out_company_risk.filter(pw.this.ticker.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="company_risk",
        output_table_type="snapshot",
        primary_key=[out_company_risk.ticker],
        name="pg_company_risk",
    )

    pw.io.postgres.write(
        out_macro_trends.filter(pw.this.theme.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="macro_trends",
        output_table_type="snapshot",
        primary_key=[out_macro_trends.theme],
        name="pg_macro_trends",
    )

    pw.io.postgres.write(
        out_high_impact_events.filter(pw.this.event_id.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="high_impact_events",
        output_table_type="snapshot",
        primary_key=[out_high_impact_events.event_id],
        name="pg_high_impact_events",
    )

    pw.io.postgres.write(
        projects_enriched.filter(pw.this.project_id.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="projects",
        output_table_type="snapshot",
        primary_key=[projects_enriched.project_id],
        name="pg_projects",
    )

    # Carbon Credit Index — live per-category benchmark (real registry ⨝ market).
    pw.io.postgres.write(
        carbon_index.filter(pw.this.category.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="carbon_index",
        output_table_type="snapshot",
        primary_key=[carbon_index.category],
        name="pg_carbon_index",
    )

    # News → price-reaction (one row per company article, persisted so it survives
    # a Pathway restart even though the price history is compacted out of Kafka).
    pw.io.postgres.write(
        # only real reactions: a price tick must exist at/before the news. Replayed
        # historical articles have no price in the compacted stream -> price_before=0
        # -> skipped (the persisted history table keeps previously-measured ones).
        news_impact.filter((pw.this.news_id.is_not_none()) & (pw.this.price_before > 0.0)),
        postgres_settings=postgres_settings,
        table_name="news_impact",
        output_table_type="snapshot",
        primary_key=[news_impact.news_id],
        name="pg_news_impact",
    )

    print("✅ Market Intelligence Pipeline ready.")
    print(f"   Outputs: PostgreSQL (carbon_serving) -> enriched_news, company_risk, macro_trends, high_impact_events, projects, carbon_index")

    return (
        out_enriched_news, out_company_risk, out_macro_trends, out_high_impact_events,
        projects_enriched, carbon_index,
    )


if __name__ == "__main__":
    build_pipeline()
    print("🚀 Starting Pathway Engine...")
    # Stream continuously. State is rebuilt from Kafka on each start via the
    # ephemeral consumer group (see KAFKA_SETTINGS) — this keeps analytics
    # correct after a restart without Pathway filesystem persistence, which in
    # this version replayed its snapshot and then exited, causing a restart loop.
    pw.run()
