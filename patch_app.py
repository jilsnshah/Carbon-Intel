import re

with open("backend/app.py", "r") as f:
    content = f.read()

# 1. Imports
content = content.replace("from pathway_reader import PathwayDataReader", "from database_client import DatabaseClient")

# 2. Init
old_init = """# Initialize pathway reader
logger.info("🚀 Initializing Pathway Data Reader...")
pathway_output_dir = os.getenv('PATHWAY_OUTPUT_DIR', './carbon-intelligence/server/output')
pathway_reader = PathwayDataReader(pathway_output_dir=pathway_output_dir)

# Initialize modular services - each service corresponds to a frontend feature
logger.info("📦 Initializing Modular Services...")
live_news_service = LiveNewsService(pathway_reader)
watchlist_service = WatchlistService(pathway_reader)
projects_service = ProjectsService(pathway_reader)
analytics_service = AnalyticsService(pathway_reader)
company_service = CompanyService(pathway_reader)
project_report_service = ProjectReportService(pathway_reader)

# Connect pathway_reader to aibot for company name resolution
set_pathway_reader(pathway_reader)"""

new_init = """# Initialize PostgreSQL Database Client
logger.info("🚀 Initializing PostgreSQL Database Client...")
db_client = DatabaseClient()

# Initialize modular services - each service corresponds to a frontend feature
logger.info("📦 Initializing Modular Services...")
live_news_service = LiveNewsService(db_client)
watchlist_service = WatchlistService(db_client)
projects_service = ProjectsService(db_client)
analytics_service = AnalyticsService(db_client)
company_service = CompanyService(db_client)
project_report_service = ProjectReportService(db_client)

# Connect db_client to aibot for company name resolution
set_pathway_reader(db_client)"""

content = content.replace(old_init, new_init)

# 3. Background Pusher
# Use regex to find the background_data_pusher function
pusher_pattern = re.compile(r'def background_data_pusher\(\):.*?pusher_thread = socketio.start_background_task\(background_data_pusher\)', re.DOTALL)
new_pusher = """def background_data_pusher():
    \"\"\"Listen to PostgreSQL for row-level events and broadcast immediately\"\"\"
    import select
    import json
    import psycopg2
    
    # Wait for DB to be available
    while True:
        try:
            conn = db_client.get_connection()
            conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            curs = conn.cursor()
            curs.execute("LISTEN table_update;")
            logger.info("👂 Background pusher listening on table_update")
            break
        except Exception as e:
            logger.error(f"Waiting for DB... {e}")
            time.sleep(2)
            
    while True:
        try:
            if select.select([conn], [], [], 1) == ([], [], []):
                pass
            else:
                conn.poll()
                while conn.notifies:
                    notify = conn.notifies.pop(0)
                    payload = json.loads(notify.payload)
                    
                    event_name = payload.get('event')
                    data = payload.get('data')
                    
                    if event_name and data:
                        socketio.emit(event_name, serialize_for_socket(data))
        except Exception as e:
            logger.error(f"Error in background pusher: {e}")
            time.sleep(2)
            try:
                conn = db_client.get_connection()
                conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
                curs = conn.cursor()
                curs.execute("LISTEN table_update;")
                logger.info("👂 Background pusher reconnected")
            except:
                pass

pusher_thread = socketio.start_background_task(background_data_pusher)"""

content = pusher_pattern.sub(new_pusher, content)

# 4. Intelligence endpoints
endpoints = """
@app.route('/api/intelligence/high-impact', methods=['GET'])
def get_high_impact_events():
    limit = request.args.get('limit', 20, type=int)
    events = db_client.get_high_impact_events(limit=limit)
    return jsonify({'events': events, 'count': len(events)})

@app.route('/api/intelligence/company-risk', methods=['GET'])
def get_company_risk():
    limit = request.args.get('limit', 50, type=int)
    risks = db_client.get_company_risk(limit=limit)
    return jsonify({'companies': risks, 'count': len(risks)})

@app.route('/api/intelligence/macro-trends', methods=['GET'])
def get_macro_trends():
    limit = request.args.get('limit', 30, type=int)
    trends = db_client.get_macro_trends(limit=limit)
    return jsonify({'themes': trends, 'count': len(trends)})

@app.route('/api/news/enriched', methods=['GET'])
def get_enriched_news():
    limit = request.args.get('limit', 100, type=int)
    news = db_client.get_enriched_news(limit=limit)
    return jsonify({'articles': news, 'count': len(news)})

# ============================================================================
"""
content = content.replace("# ============================================================================\n# CHATBOT ENDPOINTS\n# ============================================================================", endpoints + "# CHATBOT ENDPOINTS\n# ============================================================================")

# Replace db_client in news_rag init if it exists
content = content.replace("news_rag = get_news_rag_service()", "news_rag = get_news_rag_service(db_client=db_client)")
content = content.replace("projects_rag = get_projects_rag_service()", "projects_rag = get_projects_rag_service(db_client=db_client)")


with open("backend/app.py", "w") as f:
    f.write(content)

