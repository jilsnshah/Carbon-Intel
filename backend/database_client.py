import os
import json
import logging
import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2 import pool

logger = logging.getLogger(__name__)

DB_CONFIG = {
    "host": "localhost",
    "port": "5432",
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
        return self._fetch_all("SELECT * FROM company_risk ORDER BY risk_score DESC NULLS LAST LIMIT %s", (limit,))

    def get_macro_trends(self, limit=30):
        # macro_trends has no risk_score — sort by article_count (coverage = importance)
        return self._fetch_all("SELECT * FROM macro_trends ORDER BY article_count DESC NULLS LAST LIMIT %s", (limit,))

    def get_projects(self, limit=5000, country=None):
        # limit stays first so positional callers (get_analytics) keep working;
        # `country` accepted (keyword) for interface compatibility with services.
        # projects has no updated_at — sort by price DESC as a stable business ordering.
        if country:
            return self._fetch_all(
                "SELECT * FROM projects WHERE country = %s ORDER BY price DESC NULLS LAST LIMIT %s",
                (country, limit),
            )
        return self._fetch_all("SELECT * FROM projects ORDER BY price DESC NULLS LAST LIMIT %s", (limit,))

    def get_high_impact_events(self, limit=50):
        return self._fetch_all("SELECT * FROM high_impact_events ORDER BY risk_score DESC NULLS LAST LIMIT %s", (limit,))
    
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
            return self._fetch_all("SELECT * FROM company_risk WHERE ticker = %s", (ticker,))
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
