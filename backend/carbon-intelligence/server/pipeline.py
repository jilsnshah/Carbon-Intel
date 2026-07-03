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
        from sentence_transformers import SentenceTransformer
        import numpy as np
        print(f"🤖 Loading embedding model '{EMB_MODEL}' for theme classification...")
        model = SentenceTransformer(EMB_MODEL)
        _theme_embeddings = {}
        for theme, description in THEME_DESCS.items():
            _theme_embeddings[theme] = model.encode(description, normalize_embeddings=True)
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
        from sentence_transformers import SentenceTransformer
        import numpy as np
        model = SentenceTransformer(EMB_MODEL)
        query_vec = model.encode(text, normalize_embeddings=True)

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
    A_norm = agreement_ratio               [0, 1], % articles pointing to same ticker
    
    One article from one source: Confidence ≈ 0.4*0.05 + 0.3*0.2 + 0.3*1.0 = 0.38
    40 articles from 6 sources: Confidence ≈ 0.4*1.0  + 0.3*1.0 + 0.3*0.9  = 0.97
    """
    v_norm = min(1.0, article_count / 20.0)
    d_norm = min(1.0, source_count / 5.0)
    a_norm = min(1.0, max(0.0, agreement_ratio))
    return round(W_VOLUME * v_norm + W_DIVERSITY * d_norm + W_AGREEMENT * a_norm, 4)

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

    # Stage 2: ML embedding fallback
    theme, _sim = _classify_theme_embedding(text)
    return theme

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
# Kafka Config
# ---------------------------------------------------------------------------
KAFKA_SERVERS = "kafka:9092"
KAFKA_SETTINGS = {
    "bootstrap.servers": KAFKA_SERVERS,
    "group.id": "carbon_market_intelligence_v2",
    "auto.offset.reset": "earliest",
}

# ---------------------------------------------------------------------------
# Pipeline Helpers (for Pathway 0.2.0 compatibility)
# ---------------------------------------------------------------------------
def extract_after_str(payload: Any, key: str) -> str:
    if isinstance(payload, dict) and "after" in payload and isinstance(payload["after"], dict):
        val = payload["after"].get(key)
        return str(val) if val is not None else ""
    return ""

def extract_after_float(payload: Any, key: str) -> float:
    if isinstance(payload, dict) and "after" in payload and isinstance(payload["after"], dict):
        val = payload["after"].get(key)
        try:
            return float(val) if val is not None else 0.0
        except ValueError:
            return 0.0
    return 0.0

def extract_after_int(payload: Any, key: str) -> int:
    if isinstance(payload, dict) and "after" in payload and isinstance(payload["after"], dict):
        val = payload["after"].get(key)
        try:
            return int(val) if val is not None else 0
        except ValueError:
            return 0
    return 0

def has_after(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("after") is not None

class DebeziumMessageSchema(pw.Schema):
    payload: Anydict

# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------
def build_pipeline():
    print("🚀 Building Market Intelligence Pipeline...")
    print(f"   Config: alpha={ALPHA}, beta={BETA}, decay_λ={DECAY_LAMBDA:.4f}")
    print(f"   Thresholds: risk>{RISK_THRESHOLD}, confidence>{CONF_THRESHOLD}")

    # Precompute theme embeddings at startup
    _get_theme_embeddings()

    # ------------------------------------------------------------------
    # 1. READ KAFKA STREAMS (Debezium CDC)
    # ------------------------------------------------------------------
    finance_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.finance",
        format="json",
        schema=DebeziumMessageSchema,
        autocommit_duration_ms=1000,
    )
    news_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.news",
        format="json",
        schema=DebeziumMessageSchema,
        autocommit_duration_ms=1000,
    )
    verra_raw = pw.io.kafka.read(
        rdkafka_settings=KAFKA_SETTINGS,
        topic="carbon.public.verra",
        format="json",
        schema=DebeziumMessageSchema,
        autocommit_duration_ms=1000,
    )

    # ------------------------------------------------------------------
    # 2. EXTRACT FIELDS
    # ------------------------------------------------------------------
    finance = finance_raw.filter(pw.apply(has_after, pw.this.payload)).select(
        ticker         = pw.apply(extract_after_str, pw.this.payload, "ticker"),
        company_name   = pw.apply(extract_after_str, pw.this.payload, "company_name"),
        stock_price    = pw.apply(extract_after_float, pw.this.payload, "stock_price"),
        change_percent = pw.apply(extract_after_float, pw.this.payload, "change_percent"),
        market_cap     = pw.apply(extract_after_str, pw.this.payload, "market_cap"),
        industry       = pw.apply(extract_after_str, pw.this.payload, "industry"),
        timestamp      = pw.apply(extract_after_int, pw.this.payload, "timestamp"),
    )

    news = news_raw.filter(pw.apply(has_after, pw.this.payload)).select(
        news_id        = pw.apply(extract_after_str, pw.this.payload, "id"),
        title          = pw.apply(extract_after_str, pw.this.payload, "title"),
        summary        = pw.apply(extract_after_str, pw.this.payload, "summary"),
        published      = pw.apply(extract_after_str, pw.this.payload, "published"),
        source         = pw.apply(extract_after_str, pw.this.payload, "source"),
        link           = pw.apply(extract_after_str, pw.this.payload, "link"),
        classification = pw.apply(extract_after_str, pw.this.payload, "classification"),
        ticker         = pw.apply(extract_after_str, pw.this.payload, "ticker"),
        sentiment_score = pw.apply(extract_after_float, pw.this.payload, "sentiment_score"),
        inserted_at    = pw.apply(extract_after_int, pw.this.payload, "inserted_at"),
    )

    verra = verra_raw.filter(pw.apply(has_after, pw.this.payload)).select(
        project_id     = pw.apply(extract_after_str, pw.this.payload, "project_id"),
        project_name   = pw.apply(extract_after_str, pw.this.payload, "project_name"),
        country        = pw.apply(extract_after_str, pw.this.payload, "country"),
        vintage        = pw.apply(extract_after_int, pw.this.payload, "vintage"),
        price          = pw.apply(extract_after_float, pw.this.payload, "price"),
        available_credits = pw.apply(extract_after_int, pw.this.payload, "available_credits"),
        category       = pw.apply(extract_after_str, pw.this.payload, "category"),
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
    company_enriched = company_news.select(
        *pw.this,
        pipeline_latency_ms = compute_latency_ms(pw.this.inserted_at),
    )

    # 4b. Per-Ticker Rolling Aggregates (1-Hour and 24-Hour Sliding Windows)
    # 1 Hour Window: For sentiment and N1 (articles last hour)
    w_1h_company = company_enriched.windowby(
        pw.this.inserted_at,
        window=pw.temporal.sliding(duration=3600_000_000, hop=60_000_000), # microseconds
        instance=pw.this.ticker
    ).reduce(
        ticker = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N1 = pw.reducers.count(),
        rolling_sentiment = pw.reducers.avg(pw.coalesce(pw.this.sentiment_score, 0.0)),
        headline_sample = pw.reducers.latest(pw.this.title),
        pipeline_latency_ms = pw.reducers.latest(pw.coalesce(pw.this.pipeline_latency_ms, 0.0)),
    )
    # Collapse to latest active window per ticker
    latest_1h_company = w_1h_company.groupby(pw.this.ticker).reduce(
        ticker = pw.this.ticker,
        N1 = pw.reducers.argmax(pw.this.t_end, pw.this.N1),
        rolling_sentiment = pw.reducers.argmax(pw.this.t_end, pw.this.rolling_sentiment),
        headline_sample = pw.reducers.argmax(pw.this.t_end, pw.this.headline_sample),
        pipeline_latency_ms = pw.reducers.argmax(pw.this.t_end, pw.this.pipeline_latency_ms),
    )

    # 24 Hour Window: For N24 and unique source_count
    w_24h_company = company_enriched.windowby(
        pw.this.inserted_at,
        window=pw.temporal.sliding(duration=86400_000_000, hop=60_000_000), # 1 minute hop
        instance=pw.this.ticker
    ).reduce(
        ticker = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N24 = pw.reducers.count(),
        source_count = pw.reducers.count_distinct(pw.this.source),
    )
    latest_24h_company = w_24h_company.groupby(pw.this.ticker).reduce(
        ticker = pw.this.ticker,
        N24 = pw.reducers.argmax(pw.this.t_end, pw.this.N24),
        source_count = pw.reducers.argmax(pw.this.t_end, pw.this.source_count),
    )

    # Combine the 1h and 24h stats
    company_stats = latest_24h_company.join_left(
        latest_1h_company,
        pw.left.ticker == pw.right.ticker
    ).select(
        ticker = pw.left.ticker,
        N24 = pw.left.N24,
        source_count = pw.left.source_count,
        N1 = pw.coalesce(pw.right.N1, 0),
        rolling_sentiment = pw.coalesce(pw.right.rolling_sentiment, 0.0),
        headline_sample = pw.coalesce(pw.right.headline_sample, ""),
        pipeline_latency_ms = pw.coalesce(pw.right.pipeline_latency_ms, 0.0),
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
        change_percent  = pw.coalesce(pw.right.change_percent, 0.0),
        stock_price     = pw.coalesce(pw.right.stock_price, 0.0),
        company_name    = pw.coalesce(pw.right.company_name, ""),
        headline_sample = pw.left.headline_sample,
        N1              = pw.left.N1,
        N24             = pw.left.N24,
        pipeline_latency_ms = pw.left.pipeline_latency_ms,
    )

    # 4d. Media Velocity
    @pw.udf
    def compute_velocity(n1: int, n24: int) -> float:
        # Represents instantaneous media activity relative to the recent daily baseline
        return round(min(1.0, (24.0 * n1) / max(n24, 1)), 4)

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
            pw.cast(float, 1.0),   # agreement = 1.0 for company stream
        ),
    )

    # ------------------------------------------------------------------
    # 5. MACRO PIPELINE
    # ------------------------------------------------------------------

    # 5a. Theme classification (dict first, embedding fallback in UDF)
    macro_enriched = macro_news.select(
        *pw.this,
        theme               = classify_macro_theme(pw.this.title),
        pipeline_latency_ms = compute_latency_ms(pw.this.inserted_at),
    )

    # 5b. Per-Theme Rolling Aggregates (1-Hour and 24-Hour Sliding Windows)
    w_1h_macro = macro_enriched.windowby(
        pw.this.inserted_at,
        window=pw.temporal.sliding(duration=3600_000_000, hop=60_000_000), # microseconds
        instance=pw.this.theme
    ).reduce(
        theme = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N1 = pw.reducers.count(),
        rolling_sentiment = pw.reducers.avg(pw.coalesce(pw.this.sentiment_score, 0.0)),
        headline_sample = pw.reducers.latest(pw.this.title),
        pipeline_latency_ms = pw.reducers.latest(pw.coalesce(pw.this.pipeline_latency_ms, 0.0)),
    )
    latest_1h_macro = w_1h_macro.groupby(pw.this.theme).reduce(
        theme = pw.this.theme,
        N1 = pw.reducers.argmax(pw.this.t_end, pw.this.N1),
        rolling_sentiment = pw.reducers.argmax(pw.this.t_end, pw.this.rolling_sentiment),
        headline_sample = pw.reducers.argmax(pw.this.t_end, pw.this.headline_sample),
        pipeline_latency_ms = pw.reducers.argmax(pw.this.t_end, pw.this.pipeline_latency_ms),
    )

    w_24h_macro = macro_enriched.windowby(
        pw.this.inserted_at,
        window=pw.temporal.sliding(duration=86400_000_000, hop=60_000_000), # 1 minute hop
        instance=pw.this.theme
    ).reduce(
        theme = pw.this._pw_instance,
        t_end = pw.this._pw_window_end,
        N24 = pw.reducers.count(),
        source_count = pw.reducers.count_distinct(pw.this.source),
    )
    latest_24h_macro = w_24h_macro.groupby(pw.this.theme).reduce(
        theme = pw.this.theme,
        N24 = pw.reducers.argmax(pw.this.t_end, pw.this.N24),
        source_count = pw.reducers.argmax(pw.this.t_end, pw.this.source_count),
    )

    macro_stats = latest_24h_macro.join_left(
        latest_1h_macro,
        pw.left.theme == pw.right.theme
    ).select(
        theme           = pw.left.theme,
        article_count   = pw.left.N24,
        source_count    = pw.left.source_count,
        rolling_sentiment = pw.coalesce(pw.right.rolling_sentiment, 0.0),
        headline_sample = pw.coalesce(pw.right.headline_sample, ""),
        N1              = pw.coalesce(pw.right.N1, 0),
        N24             = pw.left.N24,
        pipeline_latency_ms = pw.coalesce(pw.right.pipeline_latency_ms, 0.0),
    )

    macro_risk = macro_stats.select(
        *pw.this,
        velocity = compute_velocity(pw.this.N1, pw.this.N24),
    ).select(
        *pw.this,
        confidence = compute_confidence(
            pw.this.article_count,
            pw.this.source_count,
            pw.cast(float, 0.8),   # macro articles naturally have lower entity agreement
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

    high_impact_macro = macro_risk.filter(
        pw.this.confidence >= CONF_THRESHOLD
    ).filter(
        # Macro surge: high article velocity or strongly negative sentiment
        (pw.this.velocity > 0.5) | (pw.this.rolling_sentiment < -0.3)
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
        articles_last_hour = pw.this.N1,
        articles_last_24h = pw.this.N24,
        source_count = pw.this.source_count,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity = pw.this.velocity,
        confidence = pw.this.confidence,
        risk_score = pw.this.risk_score,
        change_percent = pw.this.change_percent,
        stock_price = pw.this.stock_price,
        pipeline_latency_ms = pw.this.pipeline_latency_ms,
        processing_timestamp = get_current_timestamp_ms(pw.this.N24),
    )

    out_macro_trends = macro_risk.select(
        theme = pw.this.theme,
        headline_sample = pw.this.headline_sample,
        articles_last_hour = pw.this.N1,
        articles_last_24h = pw.this.N24,
        source_count = pw.this.source_count,
        rolling_sentiment = pw.this.rolling_sentiment,
        velocity = pw.this.velocity,
        confidence = pw.this.confidence,
        risk_score = pw.this.risk_score,
        pipeline_latency_ms = pw.this.pipeline_latency_ms,
        processing_timestamp = get_current_timestamp_ms(pw.this.N24),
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
        primary_key=[out_enriched_news.news_id]
    )
    
    pw.io.postgres.write(
        out_company_risk.filter(pw.this.ticker.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="company_risk",
        output_table_type="snapshot",
        primary_key=[out_company_risk.ticker]
    )
    
    pw.io.postgres.write(
        out_macro_trends.filter(pw.this.theme.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="macro_trends",
        output_table_type="snapshot",
        primary_key=[out_macro_trends.theme]
    )
    
    pw.io.postgres.write(
        out_high_impact_events.filter(pw.this.event_id.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="high_impact_events",
        output_table_type="snapshot",
        primary_key=[out_high_impact_events.event_id]
    )
    
    pw.io.postgres.write(
        verra.filter(pw.this.project_id.is_not_none()),
        postgres_settings=postgres_settings,
        table_name="projects",
        output_table_type="snapshot",
        primary_key=[verra.project_id]
    )

    print("✅ Market Intelligence Pipeline ready.")
    print(f"   Outputs: PostgreSQL (carbon_serving) -> enriched_news, company_risk, macro_trends, high_impact_events, projects")

    return (
        out_enriched_news, out_company_risk, out_macro_trends, out_high_impact_events, verra
    )
