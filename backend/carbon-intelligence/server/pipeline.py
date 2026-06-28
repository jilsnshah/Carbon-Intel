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
_theme_embeddings: dict | None = None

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
def _classify_theme_dictionary(text: str) -> str | None:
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
def classify_macro_theme(title: str, summary: str) -> str:
    """
    3-stage macro theme classifier running inside the Pathway stream:
    Stage 1: Dictionary keyword match (fast, deterministic)
    Stage 2: ML embedding fallback (only when dictionary fails)
    Stage 3: Default to 'General'
    """
    text = f"{title} {summary}"

    # Stage 1: Dictionary
    theme = _classify_theme_dictionary(text)
    if theme:
        return theme

    # Stage 2: ML embedding fallback
    theme, _sim = _classify_theme_embedding(text)
    return theme

@pw.udf
def compute_latency_ms(inserted_at_str: str) -> float:
    """
    Compute end-to-end pipeline latency in milliseconds.
    inserted_at is the Postgres timestamp when the scraper wrote the row.
    """
    try:
        inserted_at = datetime.fromisoformat(inserted_at_str.replace("Z", "+00:00"))
        now = datetime.now(inserted_at.tzinfo)
        delta_ms = (now - inserted_at).total_seconds() * 1000
        return round(max(0.0, delta_ms), 1)
    except Exception:
        return -1.0

@pw.udf
def generate_event_id(ticker: str, theme: str, ts: str) -> str:
    key = f"{ticker or theme or 'unknown'}:{ts}"
    return hashlib.md5(key.encode()).hexdigest()[:16]

# ---------------------------------------------------------------------------
# Kafka Config
# ---------------------------------------------------------------------------
KAFKA_SERVERS = "kafka:9092"
KAFKA_SETTINGS = {
    "bootstrap.servers": KAFKA_SERVERS,
    "group.id": "carbon_market_intelligence_v1",
    "auto.offset.reset": "earliest",
}

class DebeziumMessageSchema(pw.Schema):
    payload: pw.Json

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
    finance = finance_raw.filter(pw.this.payload["after"].is_not_none()).select(
        ticker         = pw.this.payload["after"]["ticker"].as_str(),
        company_name   = pw.this.payload["after"]["company_name"].as_str(),
        stock_price    = pw.this.payload["after"]["stock_price"].as_float(),
        change_percent = pw.this.payload["after"]["change_percent"].as_float(),
        market_cap     = pw.this.payload["after"]["market_cap"].as_str(),
        industry       = pw.this.payload["after"]["industry"].as_str(),
        timestamp      = pw.this.payload["after"]["timestamp"].as_int(),
    )

    news = news_raw.filter(pw.this.payload["after"].is_not_none()).select(
        news_id        = pw.this.payload["after"]["id"].as_str(),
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
        inserted_at    = pw.this.payload["after"]["inserted_at"].as_str(),
    )

    verra = verra_raw.filter(pw.this.payload["after"].is_not_none()).select(
        project_id     = pw.this.payload["after"]["project_id"].as_str(),
        project_name   = pw.this.payload["after"]["project_name"].as_str(),
        country        = pw.this.payload["after"]["country"].as_str(),
        vintage        = pw.this.payload["after"]["vintage"].as_int(),
        price          = pw.this.payload["after"]["price"].as_float(),
        available_credits = pw.this.payload["after"]["available_credits"].as_int(),
        category       = pw.this.payload["after"]["category"].as_str(),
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

    # 4b. Per-Ticker Rolling Aggregates (groupby ticker)
    company_stats = company_enriched.groupby(pw.this.ticker).reduce(
        ticker          = pw.this.ticker,
        article_count   = pw.reducers.count(),
        source_count    = pw.reducers.count(),        # approximation; true dedup needs Set reducer
        avg_sentiment   = pw.reducers.avg(pw.this.sentiment_score),
        headline_sample = pw.reducers.latest(pw.this.title),
    )

    # 4c. Join with live stock price for market confirmation
    company_with_price = company_stats.join_left(
        finance,
        pw.left.ticker == pw.right.ticker,
    ).select(
        ticker          = pw.left.ticker,
        article_count   = pw.left.article_count,
        source_count    = pw.left.source_count,
        rolling_sentiment = pw.coalesce(pw.left.avg_sentiment, 0.0),
        change_percent  = pw.coalesce(pw.right.change_percent, 0.0),
        stock_price     = pw.coalesce(pw.right.stock_price, 0.0),
        company_name    = pw.coalesce(pw.right.company_name, ""),
        headline_sample = pw.left.headline_sample,
    )

    # 4d. Media Velocity (normalized article count surge proxy)
    # In a full production system this would use pw.temporal.sliding_window.
    # Here we use a deterministic formula: velocity = article_count / expected_baseline
    # where baseline = 2 articles/window (configurable)
    @pw.udf
    def compute_velocity(article_count: int) -> float:
        baseline = 2.0
        raw_velocity = article_count / baseline
        return round(min(3.0, raw_velocity) / 3.0, 4)   # normalize to [0, 1]

    company_risk = company_with_price.select(
        *pw.this,
        velocity = compute_velocity(pw.this.article_count),
    ).select(
        *pw.this,
        risk_score = compute_risk(
            pw.this.rolling_sentiment,
            pw.this.velocity,
            pw.this.change_percent,
        ),
        confidence = compute_confidence(
            pw.this.article_count,
            pw.this.source_count,
            pw.cast(float, 1.0),   # agreement = 1.0 for company stream (ticker is known)
        ),
    )

    # ------------------------------------------------------------------
    # 5. MACRO PIPELINE
    # ------------------------------------------------------------------

    # 5a. Theme classification (dict first, embedding fallback in UDF)
    macro_enriched = macro_news.select(
        *pw.this,
        theme               = classify_macro_theme(pw.this.title, pw.this.summary),
        pipeline_latency_ms = compute_latency_ms(pw.this.inserted_at),
    )

    # 5b. Per-Theme Rolling Aggregates
    macro_stats = macro_enriched.groupby(pw.this.theme).reduce(
        theme           = pw.this.theme,
        article_count   = pw.reducers.count(),
        source_count    = pw.reducers.count(),
        avg_sentiment   = pw.reducers.avg(pw.this.sentiment_score),
        headline_sample = pw.reducers.latest(pw.this.title),
    )

    macro_risk = macro_stats.select(
        *pw.this,
        velocity    = compute_velocity(pw.this.article_count),
        rolling_sentiment = pw.this.avg_sentiment,
    ).select(
        *pw.this,
        confidence  = compute_confidence(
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
        (pw.this.velocity > 0.5) | (pw.this.avg_sentiment < -0.3)
    ).select(
        event_type        = pw.cast(str, "MACRO_SURGE"),
        ticker            = pw.cast(str, ""),
        theme             = pw.this.theme,
        classification    = pw.cast(str, "macro"),
        risk_score        = pw.cast(float, 0.0),   # no price confirmation for macro
        confidence        = pw.this.confidence,
        rolling_sentiment = pw.this.avg_sentiment,
        velocity          = pw.this.velocity,
        article_count     = pw.this.article_count,
        source_count      = pw.this.source_count,
        headline_sample   = pw.this.headline_sample,
        change_percent    = pw.cast(float, 0.0),
    )

    # ------------------------------------------------------------------
    # 7. OUTPUTS
    # ------------------------------------------------------------------

    # Standard pass-through streams (news and finance for existing RAG + UI)
    pw.io.jsonlines.write(news,    "./output/news.jsonl")
    pw.io.jsonlines.write(finance, "./output/finance.jsonl")
    pw.io.jsonlines.write(verra,   "./output/projects.jsonl")

    # Enriched intelligence streams
    pw.io.jsonlines.write(company_enriched,  "./output/enriched_news.jsonl")
    pw.io.jsonlines.write(company_risk,      "./output/company_risk.jsonl")
    pw.io.jsonlines.write(macro_risk,        "./output/macro_trends.jsonl")
    pw.io.jsonlines.write(high_impact_company, "./output/high_impact_events.jsonl")
    pw.io.jsonlines.write(high_impact_macro,   "./output/high_impact_events.jsonl")

    print("✅ Market Intelligence Pipeline ready.")
    print(f"   Outputs: news.jsonl, finance.jsonl, enriched_news.jsonl,")
    print(f"            company_risk.jsonl, macro_trends.jsonl, high_impact_events.jsonl")

    return (
        news, finance, verra,
        company_risk, macro_risk,
        high_impact_company, high_impact_macro,
    )
