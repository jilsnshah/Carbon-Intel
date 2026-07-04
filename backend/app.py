"""
Flask Backend Application - Pathway Streaming

Main Flask application with REST API and WebSocket support.
Uses Pathway JSONL outputs for real-time data streaming.
"""

import os
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Patch for WebSocket support with eventlet
# Disable Eventlet's buggy greendns which causes "Lookup timed out" errors
os.environ['EVENTLET_NO_GREENDNS'] = 'yes'
os.environ['EVENTLET_HUB'] = 'poll'
import eventlet
eventlet.monkey_patch()

from flask import Flask, request, jsonify, Response, stream_with_context
from flask_cors import CORS
from flask_socketio import SocketIO, emit
from datetime import datetime
import threading
import time
import logging

from database_client import DatabaseClient
from services.live_news_service import LiveNewsService
from services.watchlist_service import WatchlistService
from services.projects_service import ProjectsService
from services.analytics_service import AnalyticsService
from services.company_service import CompanyService
from services.project_report_service import ProjectReportService
from aibot import aibot_bp, set_pathway_reader, set_company_service, set_project_service, set_projects_service, set_live_news_service
import frontend_actions

# Import RAG services for vector store initialization
try:
    from services.news_rag_service import get_news_rag_service
    from services.projects_rag_service import get_projects_rag_service
    RAG_AVAILABLE = True
except ImportError as e:
    RAG_AVAILABLE = False
    print(f"⚠️ RAG services not available: {e}")

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)

# CORS configuration
cors_origins = os.getenv('CORS_ORIGINS', '*').split(',') if ',' in os.getenv('CORS_ORIGINS', '*') else '*'
CORS(app, resources={r"/*": {"origins": cors_origins}})

# Register blueprints
app.register_blueprint(aibot_bp)

# Initialize SocketIO with error suppression
socketio = SocketIO(
    app, 
    cors_allowed_origins="*", 
    logger=False,  # Suppress socketio logs
    engineio_logger=False,  # Suppress engine.io logs
    ping_timeout=60,  # Increase timeout for slower connections
    ping_interval=25,  # Send ping every 25 seconds
    max_http_buffer_size=1e8  # Handle larger payloads
)

# Set socketio for frontend actions (enables AI chatbot to control frontend)
frontend_actions.set_socketio(socketio)

# Initialize PostgreSQL Database Client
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
set_pathway_reader(db_client)

# Connect services to aibot for comprehensive tool access
set_company_service(company_service)
set_project_service(project_report_service)
set_projects_service(projects_service)
set_live_news_service(live_news_service)

# Initialize RAG services at startup
if RAG_AVAILABLE:
    logger.info("📚 Initializing RAG services...")
    print("\n" + "="*70)
    print("📚 INITIALIZING RAG VECTOR STORES")
    print("="*70)
    
    # Initialize News RAG
    logger.info("📰 Initializing News RAG Service...")
    news_rag = get_news_rag_service()
    if news_rag:
        logger.info("✅ News RAG Service initialized")
    else:
        logger.warning("⚠️ News RAG Service failed to initialize")
    
    # Initialize Projects RAG
    logger.info("🌍 Initializing Projects RAG Service...")
    projects_rag = get_projects_rag_service()
    if projects_rag:
        logger.info("✅ Projects RAG Service initialized")
    else:
        logger.warning("⚠️ Projects RAG Service failed to initialize")
    
    print("="*70)
    print("✅ RAG SERVICES READY")
    print("="*70 + "\n")
else:
    logger.warning("⚠️ RAG Services not available - install langchain-community, faiss-cpu, sentence-transformers")

logger.info("✅ All services initialized!")

# ============================================================================
# WEBSOCKET EVENTS
# ============================================================================

@socketio.on('connect')
def handle_connect():
    """Handle WebSocket connection"""
    logger.info(f'📡 Client connected: {request.sid}')
    emit('connection_response', {
        'status': 'connected',
        'message': 'Connected to Carbon Intelligence Backend'
    })

@socketio.on('disconnect')
def handle_disconnect():
    """Handle WebSocket disconnection"""
    logger.info(f'📡 Client disconnected: {request.sid}')

@socketio.on('request_data')
def handle_data_request(data):
    """Handle data requests from frontend - using modular services"""
    data_type = data.get('type', 'analytics')
    try:
        if data_type == 'projects':
            result = projects_service.get_all_projects(limit=100)
            emit('projects_update', result)
        elif data_type == 'finance':
            companies = watchlist_service.get_all_companies()
            emit('finance_update', {'success': True, 'data': companies})
        elif data_type == 'news':
            result = live_news_service.get_live_news(limit=50)
            emit('news_update', result)
        elif data_type == 'analytics':
            result = analytics_service.get_dashboard_analytics()
            emit('analytics_update', result)
    except Exception as e:
        logger.error(f"Error handling data request: {e}")
        emit('error', {'error': str(e)})

@socketio.on('watchlist_update')
def handle_watchlist_update(data):
    """Receive watchlist updates from frontend"""
    try:
        watchlist = data.get('watchlist', [])
        frontend_actions.update_watchlist_state(watchlist)
        logger.info(f"📋 Received watchlist update: {len(watchlist)} companies")
    except Exception as e:
        logger.error(f"Error handling watchlist update: {e}")

import json

def serialize_for_socket(data):
    class DateTimeEncoder(json.JSONEncoder):
        def default(self, obj):
            if isinstance(obj, datetime):
                return obj.isoformat()
            return super().default(obj)
    return json.loads(json.dumps(data, cls=DateTimeEncoder))

# Background data pusher - listens to statement-level PostgreSQL NOTIFY events,
# queries the full table state once, and broadcasts to Socket.IO only when data changed.
def background_data_pusher():
    """Listen to PostgreSQL for statement-level table-change events.
    
    Architecture:
      Pathway write → FOR EACH STATEMENT trigger → ONE pg_notify per batch
      Flask receives notification → queries full table state → hash comparison
      Only emits ONE Socket.IO event if data actually changed.
    """
    import select
    import json
    import hashlib
    import psycopg2
    
    # Map channel name → fetcher and the corresponding Socket.IO event name
    TABLE_FETCHERS = {
        'enriched_news_updated':     (lambda: db_client.get_enriched_news(limit=50),       'enriched_news_updated'),
        'company_risk_updated':      (lambda: db_client.get_company_risk(limit=50),         'company_risk_updated'),
        'macro_trends_updated':      (lambda: db_client.get_macro_trends(limit=30),         'macro_trends_updated'),
        'high_impact_events_updated':(lambda: db_client.get_high_impact_events(limit=20),   'high_impact_events_updated'),
        'projects_updated':          (lambda: db_client.get_projects(limit=6000),           'projects_updated'),
        'news_impact_updated':       (lambda: db_client.get_news_impact(limit=50),          'news_impact_updated'),
        'carbon_index_updated':      (lambda: db_client.get_carbon_index(limit=50),         'carbon_index_updated'),
    }
    
    # Last-broadcast hash per channel — used to suppress unchanged broadcasts
    last_hash = {ch: None for ch in TABLE_FETCHERS}
    
    # Wait for DB to be available
    while True:
        try:
            conn = db_client.get_connection()
            conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
            curs = conn.cursor()
            for channel in TABLE_FETCHERS:
                curs.execute(f"LISTEN {channel};")
            logger.info("👂 Background pusher listening on statement-level channels: " + ", ".join(TABLE_FETCHERS.keys()))
            break
        except Exception as e:
            logger.error(f"Waiting for DB... {e}")
            time.sleep(2)
            
    while True:
        try:
            if select.select([conn], [], [], 1.0) == ([], [], []):
                continue  # timeout — nothing to do
            
            conn.poll()
            # Deduplicate: collect unique channels that fired in this poll cycle
            fired_channels = set()
            while conn.notifies:
                notify = conn.notifies.pop(0)
                fired_channels.add(notify.channel)
            
            for channel in fired_channels:
                if channel not in TABLE_FETCHERS:
                    continue
                fetcher, event_name = TABLE_FETCHERS[channel]
                try:
                    # persist measured price-reactions before serving them (Pathway
                    # owns/recreates news_impact, so the durable copy lives here)
                    if channel == 'news_impact_updated':
                        db_client.sync_news_impact_history()
                    rows = fetcher()
                    # Stable serialisation for hash comparison
                    serialized = json.dumps(rows, sort_keys=True, default=str)
                    new_hash = hashlib.md5(serialized.encode()).hexdigest()
                    
                    if new_hash == last_hash[channel]:
                        logger.debug(f"⏭️  {channel}: data unchanged, skipping broadcast")
                        continue
                    
                    last_hash[channel] = new_hash
                    payload = {'rows': rows, 'count': len(rows), 'table': channel.replace('_updated', '')}
                    socketio.emit(event_name, serialize_for_socket(payload))
                    logger.info(f"📡 {event_name}: broadcast {len(rows)} rows")
                except Exception as fetch_err:
                    logger.error(f"Error fetching data for {channel}: {fetch_err}")
                    
        except Exception as e:
            logger.error(f"Error in background pusher: {e}")
            time.sleep(2)
            # Reconnect
            try:
                conn = db_client.get_connection()
                conn.set_isolation_level(psycopg2.extensions.ISOLATION_LEVEL_AUTOCOMMIT)
                curs = conn.cursor()
                for channel in TABLE_FETCHERS:
                    curs.execute(f"LISTEN {channel};")
                last_hash = {ch: None for ch in TABLE_FETCHERS}  # reset hashes after reconnect
                logger.info("👂 Background pusher reconnected")
            except Exception:
                pass

pusher_thread = socketio.start_background_task(background_data_pusher)

# ============================================================================
# REST API ENDPOINTS
# ============================================================================

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        'status': 'healthy',
        'services': {
            'live_news': 'operational',
            'watchlist': 'operational',
            'projects': 'operational',
            'analytics': 'operational',
            'company': 'operational'
        },
        'timestamp': datetime.now().isoformat()
    })

# ============================================================================
# ANALYTICS ENDPOINTS (Dashboard Overview)
# ============================================================================

@app.route('/api/analytics', methods=['GET'])
def get_analytics():
    """Get analytics dashboard - calls AnalyticsService"""
    return jsonify(analytics_service.get_dashboard_analytics())

@app.route('/api/analytics/esg', methods=['POST'])
def analyze_esg():
    """Analyze ESG scores - calls AnalyticsService"""
    data = request.json or {}
    tickers = data.get('tickers', None)
    result = analytics_service.get_esg_analysis(tickers=tickers)
    return jsonify(result)

@app.route('/api/analytics/carbon-trends', methods=['GET'])
def analyze_carbon_trends():
    """Analyze carbon trends - calls AnalyticsService"""
    result = analytics_service.get_carbon_trends()
    return jsonify(result)

@app.route('/api/analytics/news-sentiment', methods=['GET'])
def analyze_news_sentiment():
    """Analyze news sentiment - calls AnalyticsService"""
    result = analytics_service.get_news_sentiment_analysis()
    return jsonify(result)

@app.route('/api/analytics/market-summary', methods=['GET'])
def get_market_summary():
    """Get market summary - calls AnalyticsService"""
    result = analytics_service.get_market_summary()
    return jsonify(result)

# ============================================================================
# PROJECTS ENDPOINTS (Carbon Marketplace)
# ============================================================================

@app.route('/api/projects', methods=['GET'])
def get_projects():
    """Get all projects - calls ProjectsService"""
    limit = request.args.get('limit', 1000, type=int)
    country = request.args.get('country', None)
    category = request.args.get('category', None)
    result = projects_service.get_all_projects(limit=limit, country=country, category=category)
    return jsonify(result)

@app.route('/api/project/<project_id>', methods=['GET'])
def get_project_details(project_id):
    """Section 1: Get project details - calls ProjectReportService"""
    result = project_report_service.get_project_details(project_id)
    return jsonify(result)

@app.route('/api/project/<project_id>/report', methods=['GET'])
def get_project_report(project_id):
    """Section 2: Generate project report - calls ProjectReportService"""
    result = project_report_service.generate_project_report(project_id)
    return jsonify(result)

def _run_report_live(gen, stream_id):
    # Push each agent step over Socket.IO as it happens. socketio.sleep(0) yields
    # the eventlet hub after every emit so the frame flushes to the browser
    # immediately (instead of buffering until the whole report is done). Returns
    # the final HTML.
    final_html = ''
    for ev in gen:
        if ev.get('type') == 'final_html':
            final_html = ev['html']
        else:
            socketio.emit('report_step', {'stream_id': stream_id, **ev})
            socketio.sleep(0)
    return final_html

@app.route('/api/project/<project_id>/report-live', methods=['POST'])
def project_report_live(project_id):
    """Generate project report, streaming agent steps over Socket.IO."""
    sid = (request.json or {}).get('stream_id', '')
    html = _run_report_live(project_report_service.stream_report(project_id), sid)
    return jsonify({'success': True, 'html': html})

@app.route('/api/company/<ticker>/report-live', methods=['POST'])
def company_report_live(ticker):
    """Generate company insights/future-impact, streaming agent steps over Socket.IO."""
    data = request.json or {}
    sid = data.get('stream_id', '')
    kind = data.get('kind', 'insights')
    html = _run_report_live(company_service.stream_report(kind, ticker), sid)
    return jsonify({'success': True, 'html': html})

@app.route('/api/project/<project_id>/custom-query', methods=['POST'])
def project_custom_query(project_id):
    """Section 3: Answer questions about project - calls ProjectReportService"""
    data = request.json or {}
    query = data.get('query', '')
    if not query:
        return jsonify({'success': False, 'error': 'Query is required'}), 400
    result = project_report_service.custom_query(project_id, query)
    return jsonify(result)

@app.route('/api/projects/search', methods=['POST'])
def search_projects():
    """Search projects - calls ProjectsService"""
    data = request.json
    query = data.get('query', '')
    limit = data.get('limit', 100)
    if not query:
        return jsonify({'success': False, 'error': 'Query required'}), 400
    result = projects_service.search_projects(query, limit=limit)
    return jsonify(result)

# ============================================================================
# WATCHLIST/COMPANY ENDPOINTS (Dashboard Watchlist)
# ============================================================================

@app.route('/api/finance', methods=['GET'])
def get_finance():
    """Get finance data - calls WatchlistService"""
    ticker = request.args.get('ticker', None)
    if ticker:
        result = watchlist_service.get_company_by_ticker(ticker)
        return jsonify(result)
    else:
        companies = watchlist_service.get_all_companies()
        return jsonify({'success': True, 'count': len(companies), 'data': companies})

@app.route('/api/finance/<ticker>', methods=['GET'])
def get_finance_by_ticker(ticker):
    """Get finance by ticker - calls WatchlistService"""
    result = watchlist_service.get_company_by_ticker(ticker)
    return jsonify(result)

@app.route('/api/watchlist/search', methods=['POST'])
def search_watchlist():
    """Search companies for watchlist - calls WatchlistService"""
    data = request.json
    query = data.get('query', '')
    if not query:
        return jsonify({'success': False, 'error': 'Query required'}), 400
    results = watchlist_service.search_companies(query)
    return jsonify({'success': True, 'count': len(results), 'data': results})

@app.route('/api/watchlist/summary', methods=['POST'])
def get_watchlist_summary():
    """Get watchlist summary - calls WatchlistService"""
    data = request.json
    ticker_list = data.get('tickers', [])
    result = watchlist_service.get_watchlist_summary(ticker_list)
    return jsonify(result)

# ============================================================================
# NEWS ENDPOINTS (Dashboard News Feed)
# ============================================================================

@app.route('/api/news', methods=['GET'])
def get_news():
    """Get news articles - calls LiveNewsService"""
    limit = request.args.get('limit', 200, type=int)
    source = request.args.get('source', None)
    result = live_news_service.get_live_news(limit=limit, source=source)
    return jsonify(result)

@app.route('/api/news/sentiment/<sentiment>', methods=['GET'])
def get_news_by_sentiment(sentiment):
    """Get news by sentiment - calls LiveNewsService"""
    limit = request.args.get('limit', 20, type=int)
    result = live_news_service.get_news_by_sentiment(sentiment=sentiment, limit=limit)
    return jsonify(result)

# ============================================================================
# INTELLIGENCE ENDPOINTS
# ============================================================================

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

@app.route('/api/news/impact', methods=['GET'])
def get_news_impact():
    """News → price-reaction scores (temporal as-of join output)."""
    limit = request.args.get('limit', 50, type=int)
    rows = db_client.get_news_impact(limit=limit)
    return jsonify({'impacts': rows, 'count': len(rows)})

@app.route('/api/carbon/index', methods=['GET'])
def get_carbon_index():
    """Live Carbon Credit Index — per-category benchmark (Verra registry ⨝ Carbonmark)."""
    limit = request.args.get('limit', 50, type=int)
    rows = db_client.get_carbon_index(limit=limit)
    return jsonify({'index': rows, 'count': len(rows)})

@app.route('/api/news/enriched', methods=['GET'])
def get_enriched_news():
    limit = request.args.get('limit', 100, type=int)
    before = request.args.get('before', None, type=int)  # inserted_at cursor for Load More
    news = db_client.get_enriched_news(limit=limit, before=before)
    return jsonify({'articles': news, 'count': len(news)})

# ============================================================================
# COMPANY DETAIL ENDPOINTS (Report Page)
# ============================================================================

@app.route('/api/company/<ticker>', methods=['GET'])
def get_company_details(ticker):
    """Get company details - calls CompanyService"""
    result = company_service.get_company_details(ticker)
    return jsonify(result)

@app.route('/api/company/<ticker>/news', methods=['GET'])
def get_company_news(ticker):
    """Last-24h news classified to this company."""
    limit = request.args.get('limit', 200, type=int)
    rows = db_client.get_company_news(ticker, limit=limit)
    return jsonify({'articles': rows, 'count': len(rows)})

@app.route('/api/macro/<theme>', methods=['GET'])
def get_macro_theme(theme):
    """Stats for one macro theme (from macro_trends)."""
    rows = db_client.get_macro_trends(200)
    row = next((r for r in rows if r.get('theme') == theme), None)
    if not row:
        return jsonify({'success': False, 'error': f'Theme {theme} not found'}), 404
    return jsonify({'success': True, 'data': row})

@app.route('/api/macro/<theme>/news', methods=['GET'])
def get_macro_news(theme):
    """Last-24h news classified to this macro theme."""
    limit = request.args.get('limit', 200, type=int)
    rows = db_client.get_macro_news(theme, limit=limit)
    return jsonify({'articles': rows, 'count': len(rows)})

@app.route('/api/company/<ticker>/insights', methods=['GET'])
def get_company_insights(ticker):
    """Get general company insights - calls CompanyService"""
    result = company_service.get_company_insights(ticker)
    return jsonify(result)

@app.route('/api/company/<ticker>/future-impact', methods=['GET'])
def get_future_impact_analysis(ticker):
    """Get sustainability and future impact analysis - calls CompanyService"""
    result = company_service.get_future_impact_analysis(ticker)
    return jsonify(result)

@app.route('/api/company/<ticker>/custom-query', methods=['POST'])
def custom_query(ticker):
    """Answer custom questions about the company - calls CompanyService"""
    data = request.json or {}
    query = data.get('query', '')
    if not query:
        return jsonify({'success': False, 'error': 'Query is required'}), 400
    result = company_service.custom_query(ticker, query)
    return jsonify(result)

# ============================================================================
# FRONTEND ACTION ENDPOINTS (for testing and direct API calls)
# ============================================================================

@app.route('/api/frontend/change_theme', methods=['POST'])
def api_change_theme():
    """Change frontend theme via API"""
    success = frontend_actions.change_theme()
    return jsonify({'success': success, 'message': 'Theme changed' if success else 'Failed to change theme'})

@app.route('/api/frontend/add_to_watchlist', methods=['POST'])
def api_add_to_watchlist():
    """Add company to watchlist via API"""
    data = request.get_json() or {}
    company_name = data.get('company_name', 'Unknown')
    ticker = data.get('ticker', company_name)
    success = frontend_actions.add_company_to_watchlist(company_name, ticker)
    return jsonify({'success': success, 'message': f'Added {company_name} to watchlist' if success else 'Failed'})

@app.route('/api/frontend/remove_from_watchlist', methods=['POST'])
def api_remove_from_watchlist():
    """Remove company from watchlist via API"""
    data = request.get_json() or {}
    company_name = data.get('company_name', 'Unknown')
    success = frontend_actions.remove_company_from_watchlist(company_name)
    return jsonify({'success': success, 'message': f'Removed {company_name} from watchlist' if success else 'Failed'})

@app.route('/api/frontend/navigate', methods=['POST'])
def api_navigate():
    """Navigate to a page via API"""
    data = request.get_json() or {}
    page = data.get('page', 'company')
    company_name = data.get('company_name')
    ticker = data.get('ticker')
    
    if page == 'projects':
        success = frontend_actions.go_to_projects_page()
    else:
        success = frontend_actions.go_to_company_page(company_name or 'Unknown', ticker)
    
    return jsonify({'success': success, 'message': f'Navigating to {page}' if success else 'Failed'})

@app.errorhandler(404)
def not_found(error):
    return jsonify({'success': False, 'error': 'Endpoint not found'}), 404

@app.errorhandler(500)
def internal_error(error):
    return jsonify({'success': False, 'error': 'Internal server error'}), 500

if __name__ == '__main__':
    port = int(os.getenv('PORT', 5001))
    debug = os.getenv('FLASK_DEBUG', 'False').lower() == 'true'
    
    logger.info(f"🚀 Starting Carbon Intelligence Backend on port {port}")
    logger.info(f"📊 Debug mode: {debug}")
    logger.info(f"🌐 WebSocket support: Enabled")
    logger.info(f"📡 Real-time updates: On data changes")
    
    socketio.run(
        app, 
        host='0.0.0.0', 
        port=port, 
        debug=debug, 
        use_reloader=False,
        allow_unsafe_werkzeug=True,
        log_output=debug  # Only show werkzeug logs in debug mode
    )
