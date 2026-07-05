import os
import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

_DB_HOST = os.getenv("DB_HOST", "localhost")
_DB_PORT = int(os.getenv("DB_PORT", "5432"))

DB_CONFIG_ADMIN = {
    "host": _DB_HOST,
    "port": _DB_PORT,
    "user": "carbon",
    "password": "carbonpw",
    "dbname": "postgres"
}

DB_CONFIG_SERVING = {
    "host": _DB_HOST,
    "port": _DB_PORT,
    "user": "carbon",
    "password": "carbonpw",
    "dbname": "carbon_serving"
}

def create_database():
    print("Creating database carbon_serving...")
    try:
        conn = psycopg2.connect(**DB_CONFIG_ADMIN)
        conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM pg_catalog.pg_database WHERE datname = 'carbon_serving'")
        exists = cur.fetchone()
        if not exists:
            cur.execute("CREATE DATABASE carbon_serving")
            print("Database created.")
        else:
            print("Database already exists.")
        cur.close()
        conn.close()
    except Exception as e:
        print(f"Error creating database: {e}")

def create_schema_and_triggers():
    print("Creating schema and triggers in carbon_serving...")
    try:
        conn = psycopg2.connect(**DB_CONFIG_SERVING)
        cur = conn.cursor()

        # 1. Create tables with strictly defined primary keys for UPSERT

        # enriched_news
        cur.execute("""
        CREATE TABLE IF NOT EXISTS enriched_news (
            news_id TEXT PRIMARY KEY,
            title TEXT,
            summary TEXT,
            published TEXT,
            source TEXT,
            link TEXT,
            classification TEXT,
            ticker TEXT,
            theme TEXT,
            sentiment_score FLOAT,
            inserted_at BIGINT,
            pipeline_latency_ms FLOAT,
            processing_timestamp BIGINT
        );
        """)

        # company_risk
        cur.execute("""
        CREATE TABLE IF NOT EXISTS company_risk (
            ticker TEXT PRIMARY KEY,
            company_name TEXT,
            headline_sample TEXT,
            article_count INT,
            articles_last_hour INT,
            articles_last_24h INT,
            source_count INT,
            rolling_sentiment FLOAT,
            sentiment_24h FLOAT,
            velocity FLOAT,
            confidence FLOAT,
            risk_score FLOAT,
            change_percent FLOAT,
            stock_price FLOAT,
            processing_timestamp BIGINT
        );
        """)
        cur.execute("ALTER TABLE company_risk ADD COLUMN IF NOT EXISTS sentiment_24h FLOAT;")

        # macro_trends
        cur.execute("""
        CREATE TABLE IF NOT EXISTS macro_trends (
            theme TEXT PRIMARY KEY,
            headline_sample TEXT,
            article_count INT,
            articles_last_hour INT,
            articles_last_24h INT,
            source_count INT,
            rolling_sentiment FLOAT,
            velocity FLOAT,
            confidence FLOAT,
            processing_timestamp BIGINT
        );
        """)

        # high_impact_events
        cur.execute("""
        CREATE TABLE IF NOT EXISTS high_impact_events (
            event_id TEXT PRIMARY KEY,
            event_type TEXT,
            classification TEXT,
            ticker TEXT,
            theme TEXT,
            headline_sample TEXT,
            rolling_sentiment FLOAT,
            velocity FLOAT,
            confidence FLOAT,
            risk_score FLOAT,
            article_count INT,
            source_count INT,
            change_percent FLOAT,
            processing_timestamp BIGINT
        );
        """)

        # projects — Verra registry metadata ⨝ Carbonmark live market price.
        # Schema must match Pathway's projects_enriched output columns exactly
        # (Pathway upserts into this table; it does not create it).
        # Idempotent: CREATE IF NOT EXISTS so a container restart never wipes the
        # snapshot Pathway populated (Verra only re-scrapes hourly, so a drop
        # would leave the projects list empty for a long time).
        cur.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            project_id TEXT PRIMARY KEY,
            project_name TEXT,
            country TEXT,
            region TEXT,
            proponent TEXT,
            category TEXT,
            methodology TEXT,
            registry_status TEXT,
            est_annual_reductions BIGINT,
            buy_link TEXT,
            best_price DOUBLE PRECISION,      -- real Carbonmark best-ask $/tCO2e (0 = not traded)
            avg_price DOUBLE PRECISION,
            supply DOUBLE PRECISION,
            listing_count BIGINT,
            vintage BIGINT,
            processing_timestamp BIGINT
        );
        """)

        # carbon_index — live per-category benchmark (the Carbon Credit Index).
        cur.execute("""
        CREATE TABLE IF NOT EXISTS carbon_index (
            category TEXT PRIMARY KEY,
            avg_price DOUBLE PRECISION,        -- mean best-ask across traded projects
            floor_price DOUBLE PRECISION,      -- cheapest best-ask in the category
            max_price DOUBLE PRECISION,
            total_supply DOUBLE PRECISION,     -- Σ listed supply
            market_value DOUBLE PRECISION,     -- Σ best_price · supply
            total_listings BIGINT,             -- market depth
            project_count BIGINT,              -- traded projects in category
            processing_timestamp BIGINT
        );
        """)

        # news_impact — per-article price reaction (news → price-reaction temporal join)
        cur.execute("""
        CREATE TABLE IF NOT EXISTS news_impact (
            news_id TEXT PRIMARY KEY,
            ticker TEXT,
            title TEXT,
            source TEXT,
            sentiment_score FLOAT,
            published_at BIGINT,
            measured_at BIGINT,
            market_session TEXT,
            price_before FLOAT,
            price_after FLOAT,
            reaction_pct FLOAT,
            status TEXT,
            processing_timestamp BIGINT
        );
        """)

        # 2. Statement-level NOTIFY trigger — fires ONCE per DML batch, not once per row.
        # This prevents flooding when Pathway writes snapshots (5000+ rows at once).
        cur.execute("""
        CREATE OR REPLACE FUNCTION notify_table_change() RETURNS trigger AS $$
        BEGIN
            PERFORM pg_notify(TG_TABLE_NAME || '_updated', json_build_object(
                'table', TG_TABLE_NAME,
                'action', TG_OP
            )::text);
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """)

        # Attach statement-level trigger to all tables
        tables = ['enriched_news', 'company_risk', 'macro_trends', 'projects', 'high_impact_events', 'news_impact', 'carbon_index']
        for table in tables:
            cur.execute(f"DROP TRIGGER IF EXISTS trigger_notify_{table} ON {table};")
            cur.execute(f"""
            CREATE TRIGGER trigger_notify_{table}
            AFTER INSERT OR UPDATE OR DELETE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION notify_table_change();
            """)

        # 3. enriched_news retention: NONE. The table grows naturally so the
        #    frontend can page back through full history (Load More). Drop any
        #    legacy 50-row cap trigger if it exists from an earlier schema.
        cur.execute("DROP TRIGGER IF EXISTS trigger_limit_enriched_news ON enriched_news;")
        cur.execute("DROP FUNCTION IF EXISTS limit_enriched_news();")

        # 3b. Persistent price-reaction history. Pathway OWNS/recreates the
        #     news_impact table (a BEFORE trigger on it makes Pathway drop it), so
        #     the durable copy lives in a separate table that Pathway never touches;
        #     Flask upserts measured reactions into it (DatabaseClient.sync_news_impact_history).
        cur.execute("""
        CREATE TABLE IF NOT EXISTS news_impact_history (
            news_id TEXT PRIMARY KEY, ticker TEXT, title TEXT, source TEXT,
            sentiment_score FLOAT, published_at BIGINT, measured_at BIGINT,
            market_session TEXT, price_before FLOAT, price_after FLOAT,
            reaction_pct FLOAT, status TEXT, processing_timestamp BIGINT
        );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_nih_measured ON news_impact_history (measured_at DESC);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_news_impact_pub ON news_impact (published_at DESC);")

        # Index to keep pagination (ORDER BY inserted_at DESC + cursor) fast.
        cur.execute("CREATE INDEX IF NOT EXISTS idx_enriched_news_inserted_at ON enriched_news (inserted_at DESC);")

        conn.commit()
        cur.close()
        conn.close()
        print("Schema and triggers created successfully.")
    except Exception as e:
        print(f"Error creating schema: {e}")

if __name__ == "__main__":
    create_database()
    create_schema_and_triggers()
