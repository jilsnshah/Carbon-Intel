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

    def get_enriched_news(self, limit=50):
        return self._fetch_all("SELECT * FROM enriched_news ORDER BY inserted_at DESC LIMIT %s", (limit,))

    def get_companies(self, limit=100):
        return self._fetch_all("SELECT * FROM company_risk ORDER BY risk_score DESC NULLS LAST LIMIT %s", (limit,))

    def get_macro_trends(self, limit=30):
        return self._fetch_all("SELECT * FROM macro_trends ORDER BY article_count DESC NULLS LAST LIMIT %s", (limit,))

    def get_projects(self, limit=5000):
        return self._fetch_all("SELECT * FROM projects LIMIT %s", (limit,))

    def get_high_impact_events(self, limit=50):
        return self._fetch_all("SELECT * FROM high_impact_events ORDER BY risk_score DESC NULLS LAST LIMIT %s", (limit,))
    
    # ---------------------------------------------------------
    # LEGACY / BACKWARD COMPATIBILITY
    # ---------------------------------------------------------
    
    # Kept for some legacy analytics if required, maps directly to enriched_news
    def get_news(self, limit=50):
        return self.get_enriched_news(limit)

    def get_finance(self):
        return self.get_companies(100)

    def get_company_risk(self, limit=50):
        return self.get_companies(limit)

    def get_analytics(self):
        # A simple fallback for initial dashboard load
        companies = self.get_companies(1000)
        news = self.get_enriched_news(1000)
        projects = self.get_projects(5000)
        
        # Recalculate simple counts
        positive_news = len([n for n in news if n.get('sentiment') == 'Positive'])
        negative_news = len([n for n in news if n.get('sentiment') == 'Negative'])
        neutral_news = len([n for n in news if n.get('sentiment') == 'Neutral'])
        
        valid_projects = [p for p in projects if p.get('price')]
        total_supply = sum([p.get('available_credits', 0) for p in projects])
        avg_price = sum([p.get('price', 0) for p in valid_projects]) / len(valid_projects) if valid_projects else 0
        
        return {
            'analytics': {},
            'projects': {'total': len(projects), 'total_supply': total_supply, 'avg_price': avg_price},
            'finance': {'total_tickers': len(companies)},
            'news': {'total': len(news), 'by_sentiment': {'positive': positive_news, 'negative': negative_news, 'neutral': neutral_news}}
        }
