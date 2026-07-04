import psycopg2

try:
    conn = psycopg2.connect("dbname=carbon_serving user=postgres password=postgres host=localhost port=5432")
    cur = conn.cursor()
    for table in ['company_risk', 'macro_trends', 'high_impact_events', 'projects', 'enriched_news']:
        try:
            cur.execute(f"SELECT COUNT(*) FROM {table};")
            count = cur.fetchone()[0]
            print(f"{table}: {count}")
        except Exception as e:
            conn.rollback()
            print(f"{table}: ERROR ({e})")
except Exception as e:
    print(f"Connection error: {e}")
