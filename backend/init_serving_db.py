import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

DB_CONFIG_ADMIN = {
    "host": "localhost",
    "port": 5432,
    "user": "carbon",
    "password": "carbonpw",
    "dbname": "postgres"
}

DB_CONFIG_SERVING = {
    "host": "localhost",
    "port": 5432,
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
            source_count INT,
            rolling_sentiment FLOAT,
            velocity FLOAT,
            confidence FLOAT,
            risk_score FLOAT,
            change_percent FLOAT,
            stock_price FLOAT,
            processing_timestamp BIGINT
        );
        """)

        # macro_trends
        cur.execute("""
        CREATE TABLE IF NOT EXISTS macro_trends (
            theme TEXT PRIMARY KEY,
            headline_sample TEXT,
            article_count INT,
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

        # projects
        cur.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            project_id TEXT PRIMARY KEY,
            project_name TEXT,
            country TEXT,
            vintage INT,
            price FLOAT,
            available_credits INT,
            category TEXT
        );
        """)

        # 2. Create generic NOTIFY trigger function for individual channels
        cur.execute("""
        CREATE OR REPLACE FUNCTION notify_table_update() RETURNS trigger AS $$
        DECLARE
            payload JSON;
            channel_name TEXT;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                payload = row_to_json(OLD);
            ELSE
                payload = row_to_json(NEW);
            END IF;
            
            -- Channel name corresponds directly to table_name_updated (e.g. enriched_news_updated)
            channel_name := TG_TABLE_NAME || '_updated';
            
            PERFORM pg_notify(channel_name, json_build_object(
                'table', TG_TABLE_NAME,
                'action', TG_OP,
                'data', payload
            )::text);
            
            IF TG_OP = 'DELETE' THEN
                RETURN OLD;
            ELSE
                RETURN NEW;
            END IF;
        END;
        $$ LANGUAGE plpgsql;
        """)

        # Attach generic trigger to all tables
        tables = ['enriched_news', 'company_risk', 'macro_trends', 'projects', 'high_impact_events']
        for table in tables:
            cur.execute(f"DROP TRIGGER IF EXISTS trigger_notify_{table} ON {table};")
            cur.execute(f"""
            CREATE TRIGGER trigger_notify_{table}
            AFTER INSERT OR UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION notify_table_update();
            """)

        # 3. Create limit trigger for enriched_news
        # Deletes oldest rows when count exceeds 50
        cur.execute("""
        CREATE OR REPLACE FUNCTION limit_enriched_news()
        RETURNS trigger AS $$
        BEGIN
            DELETE FROM enriched_news 
            WHERE news_id NOT IN (
                SELECT news_id FROM enriched_news 
                ORDER BY inserted_at DESC 
                LIMIT 50
            );
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql;
        """)

        cur.execute("DROP TRIGGER IF EXISTS trigger_limit_enriched_news ON enriched_news;")
        # We use an AFTER INSERT statement-level trigger
        cur.execute("""
        CREATE TRIGGER trigger_limit_enriched_news
        AFTER INSERT ON enriched_news
        FOR EACH STATEMENT EXECUTE FUNCTION limit_enriched_news();
        """)

        conn.commit()
        cur.close()
        conn.close()
        print("Schema and triggers created successfully.")
    except Exception as e:
        print(f"Error creating schema: {e}")

if __name__ == "__main__":
    create_database()
    create_schema_and_triggers()
