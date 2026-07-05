"""
Postgres data source for the RAG vector stores.

The Pathway pipeline writes live data to carbon_serving (not the old JSONL
files), so the FAISS-on-disk RAG indexes are fed from here. FAISS still persists
to disk; only the *source* of documents moved from stale files to live Postgres.
"""

import os
import logging
import psycopg2
from psycopg2.extras import RealDictCursor

logger = logging.getLogger(__name__)

_DB = {
    "host": os.getenv("DB_HOST", "localhost"), "port": os.getenv("DB_PORT", "5432"),
    "dbname": "carbon_serving", "user": "carbon", "password": "carbonpw",
}


def _rows(query):
    try:
        conn = psycopg2.connect(**_DB)
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query)
                return [dict(r) for r in cur.fetchall()]
        finally:
            conn.close()
    except Exception as e:
        logger.error(f"pg_source query failed: {e}")
        return []


def load_news():
    """enriched_news -> dicts shaped for NewsRAGService._create_documents."""
    out = []
    for r in _rows("SELECT news_id, title, summary, source, published, link, sentiment_score "
                   "FROM enriched_news ORDER BY inserted_at DESC LIMIT 20000"):
        s = r.get("sentiment_score")
        sentiment = "Neutral"
        if s is not None:
            sentiment = "Positive" if s > 0.05 else ("Negative" if s < -0.05 else "Neutral")
        out.append({
            "title": r.get("title") or "",
            "summary": r.get("summary") or "",
            "source": r.get("source") or "Unknown",
            "published": r.get("published") or "",
            "link": r.get("link") or "",
            "sentiment": sentiment,
            "news_id": r.get("news_id") or "",
        })
    return out


def load_projects():
    """projects (Verra registry ⨝ Carbonmark) -> dicts for ProjectsRAGService."""
    out = []
    for r in _rows("SELECT project_id, project_name, country, region, proponent, category, "
                   "methodology, registry_status, est_annual_reductions, buy_link, best_price, "
                   "listing_count FROM projects ORDER BY (best_price>0) DESC, listing_count DESC NULLS LAST LIMIT 20000"):
        best = r.get("best_price") or 0
        spot = f"${best:.2f}/tCO2e (live Carbonmark spot)" if best and best > 0 else "not traded on Carbonmark (registry only)"
        desc = (f"{r.get('project_name','')} is a {r.get('category','')} carbon project by "
                f"{r.get('proponent') or 'n/a'} in {r.get('country','')} ({r.get('region') or 'n/a'}). "
                f"Methodology {r.get('methodology') or 'n/a'}, registry status {r.get('registry_status') or 'n/a'}, "
                f"estimated annual reductions {r.get('est_annual_reductions') or 'n/a'} tCO2e. Market: {spot}.")
        out.append({
            "project_id": r.get("project_id") or "",
            "id": r.get("project_id") or "",
            "project_name": r.get("project_name") or "",
            "name": r.get("project_name") or "",
            "description": desc,
            "registry": "Verra VCS",
            "type": r.get("category") or "",
            "country": r.get("country") or "",
            "methodology": r.get("methodology") or "",
            "status": r.get("registry_status") or "",
            "registry_link": r.get("buy_link") or "",
        })
    return out
