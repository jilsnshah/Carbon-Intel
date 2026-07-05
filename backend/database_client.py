import os
import json
import logging
import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2 import pool

logger = logging.getLogger(__name__)

# Ticker -> display name fallback, inverted from the config/companies.json name
# dictionary. Used to fill company_name when the finance scraper didn't supply
# one (so rows never fall back to showing a bare ticker). Prefer the shortest
# human name per ticker as the clean brand (e.g. "Microsoft" over "Microsoft Corp").
_TICKER_NAMES = {}
try:
    _cfg = os.path.join(os.path.dirname(__file__), "config", "companies.json")
    with open(_cfg) as _f:
        for _nm, _tk in json.load(_f).items():
            if _nm.strip().upper() == _tk.strip().upper():
                continue  # skip ticker-echo "names" (e.g. SQM->SQM)
            if _tk not in _TICKER_NAMES or len(_nm) < len(_TICKER_NAMES[_tk]):
                _TICKER_NAMES[_tk] = _nm
except Exception as _e:  # pragma: no cover
    logger.warning(f"companies.json name map unavailable: {_e}")

def _fill_name(row):
    # Fill when finance gave nothing OR just echoed the ticker back as the name.
    tk = row.get("ticker")
    cn = row.get("company_name")
    if (not cn or cn == tk) and tk in _TICKER_NAMES:
        row["company_name"] = _TICKER_NAMES[tk]
    elif not cn:
        row["company_name"] = tk
    return row

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "5432"),
    "dbname": "carbon_serving",
    "user": "carbon",
    "password": "carbonpw"
}

class DatabaseClient:
    def __init__(self):
        try:
            self.pool = psycopg2.pool.SimpleConnectionPool(1, 10, **DB_CONFIG)
            logger.info("✅ Database client initialized")
            self._init_triggers()
        except Exception as e:
            logger.error(f"❌ Failed to initialize database client: {e}")
            self.pool = None

    def get_connection(self):
        if self.pool:
            return self.pool.getconn()
        return psycopg2.connect(**DB_CONFIG)
        
    def release_connection(self, conn):
        if self.pool:
            self.pool.putconn(conn)
        else:
            conn.close()

    def _init_triggers(self):
        # Triggers are now initialized exclusively by init_serving_db.py
        pass

    # ---------------------------------------------------------
    # READ METHODS (For Initial Load REST API)
    # ---------------------------------------------------------

    def _fetch_all(self, query, params=None):
        conn = self.get_connection()
        try:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(query, params)
                return [dict(row) for row in cur.fetchall()]
        except Exception as e:
            logger.error(f"Database fetch error: {e}")
            return []
        finally:
            self.release_connection(conn)

    def get_enriched_news(self, limit=50, before=None):
        # `before` is an inserted_at cursor (microseconds) for keyset pagination:
        # returns the next `limit` articles OLDER than the cursor, newest-first.
        # Stable against new inserts (unlike OFFSET). None -> newest page.
        if before:
            return self._fetch_all(
                "SELECT * FROM enriched_news WHERE inserted_at < %s ORDER BY inserted_at DESC LIMIT %s",
                (before, limit),
            )
        return self._fetch_all("SELECT * FROM enriched_news ORDER BY inserted_at DESC LIMIT %s", (limit,))

    def get_companies(self, limit=100):
        rows = self._fetch_all("SELECT * FROM company_risk ORDER BY risk_score DESC NULLS LAST LIMIT %s", (limit,))
        # Real 24h sentiment per ticker computed straight from the news (AVG of the
        # VADER scores of that company's articles in the last 24h). Deterministic;
        # fills the mostly-zero 1h rolling_sentiment with a meaningful figure.
        import time as _t
        cutoff = int((_t.time() - 24 * 3600) * 1_000_000)
        agg = self._fetch_all(
            "SELECT ticker, AVG(sentiment_score) s24, COUNT(*) n24 FROM enriched_news "
            "WHERE classification='company' AND ticker IS NOT NULL AND inserted_at > %s GROUP BY ticker",
            (cutoff,),
        )
        m = {a['ticker']: a for a in agg}
        for r in rows:
            a = m.get(r.get('ticker'))
            r['sentiment_24h'] = round(float(a['s24']), 4) if a and a['s24'] is not None else 0.0
            r['news_24h'] = int(a['n24']) if a else 0
            _fill_name(r)
        return rows

    def get_company_news(self, ticker, limit=200):
        # Last-24h news classified to this company, newest first. De-duplicated:
        # the same source re-publishing an identical headline (Google News does
        # this constantly) collapses to one row — DISTINCT ON (source, title)
        # keeps the newest, then we re-sort by time.
        import time as _t
        cutoff = int((_t.time() - 24 * 3600) * 1_000_000)
        return self._fetch_all(
            "SELECT * FROM ("
            "  SELECT DISTINCT ON (source, lower(title)) *"
            "  FROM enriched_news"
            "  WHERE classification='company' AND ticker=%s AND inserted_at > %s"
            "  ORDER BY source, lower(title), inserted_at DESC"
            ") t ORDER BY inserted_at DESC LIMIT %s",
            (ticker, cutoff, limit),
        )

    def get_macro_news(self, theme, limit=200):
        # Last-24h news classified to this macro theme, newest first, same
        # (source, title) de-duplication as the company feed.
        import time as _t
        cutoff = int((_t.time() - 24 * 3600) * 1_000_000)
        return self._fetch_all(
            "SELECT * FROM ("
            "  SELECT DISTINCT ON (source, lower(title)) *"
            "  FROM enriched_news"
            "  WHERE classification='macro' AND theme=%s AND inserted_at > %s"
            "  ORDER BY source, lower(title), inserted_at DESC"
            ") t ORDER BY inserted_at DESC LIMIT %s",
            (theme, cutoff, limit),
        )

    def get_macro_trends(self, limit=30):
        # macro_trends has no risk_score — sort by article_count (coverage = importance)
        return self._fetch_all("SELECT * FROM macro_trends ORDER BY article_count DESC NULLS LAST LIMIT %s", (limit,))

    def get_projects(self, limit=5000, country=None):
        # limit stays first so positional callers (get_analytics) keep working.
        # Traded projects (real Carbonmark best_price > 0) first, then by market
        # depth (listing_count) so the most liquid credits surface at the top.
        order = "ORDER BY (best_price > 0) DESC, listing_count DESC NULLS LAST, best_price DESC NULLS LAST"
        if country:
            return self._fetch_all(
                f"SELECT * FROM projects WHERE country = %s {order} LIMIT %s",
                (country, limit),
            )
        return self._fetch_all(f"SELECT * FROM projects {order} LIMIT %s", (limit,))

    def get_carbon_index(self, limit=50):
        # Live Carbon Credit Index: per-category benchmark, largest market first.
        return self._fetch_all(
            "SELECT * FROM carbon_index ORDER BY market_value DESC NULLS LAST, avg_price DESC NULLS LAST LIMIT %s",
            (limit,),
        )

    def get_high_impact_events(self, limit=50):
        return self._fetch_all("SELECT * FROM high_impact_events ORDER BY risk_score DESC NULLS LAST LIMIT %s", (limit,))

    def get_news_impact(self, limit=50):
        # read the PERSISTED history (survives Pathway restarts). Newest headline
        # first so the panel tracks live news: the latest articles show as PENDING
        # (reaction measured a few minutes later), older ones show their reaction.
        return self._fetch_all(
            "SELECT * FROM news_impact_history ORDER BY published_at DESC NULLS LAST LIMIT %s",
            (limit,),
        )

    def sync_news_impact_history(self):
        # Persist + MEASURE price reactions into news_impact_history (Pathway owns
        # news_impact so we can't trigger on it). Pathway supplies price_before
        # (as-of price at the news time). The "after" side is measured HERE once
        # the scheduled measurement time has passed, using the live company_risk
        # price — Pathway's future-time as-of doesn't re-emit reliably. Upgrade-
        # only + frozen once MEASURED, so restarts/replays never lose a reaction.
        import time as _t
        now_us = int(_t.time() * 1_000_000)
        conn = self.get_connection()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                INSERT INTO news_impact_history AS h (news_id, ticker, title, source, sentiment_score,
                    published_at, measured_at, market_session, price_before, price_after,
                    reaction_pct, status, processing_timestamp)
                SELECT ni.news_id, ni.ticker, ni.title, ni.source, ni.sentiment_score,
                    ni.published_at, ni.measured_at, ni.market_session, ni.price_before,
                    CASE WHEN %(now)s >= ni.measured_at THEN COALESCE(NULLIF(cr.stock_price,0), ni.price_before)
                         ELSE ni.price_before END,
                    CASE WHEN %(now)s >= ni.measured_at AND ni.price_before > 0
                         THEN round((( COALESCE(NULLIF(cr.stock_price,0), ni.price_before) - ni.price_before)
                                     / ni.price_before * 100)::numeric, 4)
                         ELSE 0 END,
                    CASE WHEN %(now)s >= ni.measured_at THEN 'MEASURED' ELSE 'PENDING' END,
                    ni.processing_timestamp
                FROM news_impact ni
                LEFT JOIN company_risk cr ON cr.ticker = ni.ticker
                WHERE ni.price_before > 0
                ON CONFLICT (news_id) DO UPDATE SET
                    ticker=EXCLUDED.ticker, title=EXCLUDED.title, source=EXCLUDED.source,
                    sentiment_score=EXCLUDED.sentiment_score, published_at=EXCLUDED.published_at,
                    measured_at=EXCLUDED.measured_at, market_session=EXCLUDED.market_session,
                    price_before=CASE WHEN EXCLUDED.price_before>0 THEN EXCLUDED.price_before ELSE h.price_before END,
                    -- freeze the reaction once measured
                    price_after=CASE WHEN h.status='MEASURED' THEN h.price_after ELSE EXCLUDED.price_after END,
                    reaction_pct=CASE WHEN h.status='MEASURED' THEN h.reaction_pct ELSE EXCLUDED.reaction_pct END,
                    status=CASE WHEN h.status='MEASURED' THEN 'MEASURED' ELSE EXCLUDED.status END,
                    processing_timestamp=EXCLUDED.processing_timestamp;
                """, {"now": now_us})
                conn.commit()
        except Exception as e:
            logger.error(f"sync_news_impact_history error: {e}")
            conn.rollback()
        finally:
            self.release_connection(conn)
    
    # ---------------------------------------------------------
    # LEGACY / BACKWARD COMPATIBILITY
    # ---------------------------------------------------------
    
    # Kept for some legacy analytics if required, maps directly to enriched_news
    def get_news(self, limit=50):
        return self.get_enriched_news(limit)

    def get_finance(self, ticker=None):
        # Serving DB has no dedicated finance table; company_risk is the source of
        # truth for per-ticker market state. `ticker` accepted for interface
        # compatibility with the watchlist/company services.
        if ticker:
            return [_fill_name(r) for r in self._fetch_all("SELECT * FROM company_risk WHERE ticker = %s", (ticker,))]
        return self.get_companies(1000)

    def get_company_risk(self, limit=50):
        return self.get_companies(limit)

    def get_analytics(self):
        # A simple fallback for initial dashboard load
        companies = self.get_companies(1000)
        news = self.get_enriched_news(1000)
        projects = self.get_projects(5000)
        
        # Derive sentiment buckets from the numeric VADER score (enriched_news has
        # sentiment_score, not a 'sentiment' label).
        def _bucket(n):
            s = n.get('sentiment_score')
            if s is None:
                return 'neutral'
            return 'positive' if s > 0.05 else ('negative' if s < -0.05 else 'neutral')
        positive_news = sum(1 for n in news if _bucket(n) == 'positive')
        negative_news = sum(1 for n in news if _bucket(n) == 'negative')
        neutral_news  = sum(1 for n in news if _bucket(n) == 'neutral')
        
        return {
            'analytics': {},
            'projects': {'total': len(projects)},
            'finance': {'total_tickers': len(companies)},
            'news': {'total': len(news), 'by_sentiment': {'positive': positive_news, 'negative': negative_news, 'neutral': neutral_news}}
        }
