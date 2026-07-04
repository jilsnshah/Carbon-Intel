"""
News Scraper - Lightweight Edge Processor
=========================================
Architecture: RSS/NewsAPI -> Normalize -> FlashText Dict Match -> VADER Sentiment -> Postgres

The scraper deliberately stays FAST and DUMB:
  - No embeddings (embeddings belong in Pathway, not ingestion)
  - No heavy ML models
  - FlashText O(N) scan for company matching
  - VADER for deterministic polarity score [-1, 1]
  - Classification: 'company' | 'macro' (theme tagging is Pathway's job)

All enrichment (theme embedding, velocity, rolling sentiment, risk) is downstream in Pathway.
"""

import hashlib
import time
import random
import os
import json
from pathlib import Path
from datetime import datetime, timedelta

import requests
import dateutil.parser
import feedparser
import psycopg2
from dotenv import load_dotenv
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
from flashtext import KeywordProcessor

# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
backend_env_path = Path(__file__).parent.parent.parent / '.env'
if backend_env_path.exists():
    load_dotenv(backend_env_path)

# ---------------------------------------------------------------------------
# Config paths — read from backend/config/ so both Docker and local runs work
# ---------------------------------------------------------------------------

# Config directory: 
#   - In Docker: mounted at /app/config (set CONFIG_DIR env var, or defaults to /app/config)
#   - Locally: ../../../config relative to this file (backend/config/)
_default_config = Path(__file__).parent.parent.parent / "config"
CONFIG_DIR = Path(os.getenv("CONFIG_DIR", str(_default_config)))


def _load_companies() -> dict:
    """Load company name -> ticker mapping from config/companies.json."""
    path = CONFIG_DIR / "companies.json"
    if not path.exists():
        print(f"⚠️  companies.json not found at {path}. No company matching will occur.")
        return {}
    with open(path) as f:
        return json.load(f)

# ---------------------------------------------------------------------------
# Initialise FlashText keyword processor
# ---------------------------------------------------------------------------
COMPANIES: dict = _load_companies()

# TWO processors, deliberately with different case sensitivity:
#   _kw_names   — real company names, case-INSENSITIVE ("Tesla" == "tesla").
#   _kw_tickers — bare/$ ticker symbols, case-SENSITIVE (UPPERCASE only).
# Why split: bare tickers collide with common lowercase English words. "SQM"
# (Sociedad Química) vs "sqm" (square metres) — case-insensitive tagged real-
# estate "1cr sqm" news as the company. Requiring an uppercase ticker (or $SQM)
# kills that whole class of false positives while still catching "$SQM"/"SQM".
_kw_names = KeywordProcessor(case_sensitive=False)
_kw_tickers = KeywordProcessor(case_sensitive=True)
for company_name, ticker in COMPANIES.items():
    # Skip name==ticker "echoes" (e.g. SQM->SQM): that's not a real name, and a
    # case-insensitive match on it would re-introduce the lowercase collision.
    if company_name.strip().upper() != ticker.strip().upper():
        _kw_names.add_keyword(company_name, ticker)
    # $TICKER is always safe; bare TICKER only if >=2 chars (a lone "D"/"O" is
    # far too collision-prone even uppercase).
    _kw_tickers.add_keyword(f"${ticker}", ticker)
    if len(ticker) >= 2:
        _kw_tickers.add_keyword(ticker, ticker)

print(f"✅ FlashText loaded {len(COMPANIES)} company entries (names case-insensitive, tickers case-sensitive).")

# ---------------------------------------------------------------------------
# VADER Sentiment Analyser (deterministic, no API calls)
# ---------------------------------------------------------------------------
_vader = SentimentIntensityAnalyzer()

def compute_sentiment(title: str, summary: str) -> float:
    """
    Return a polarity compound score in [-1.0, 1.0].
    Weights the title 2x the summary (title matters more for news).
    """
    title_score   = _vader.polarity_scores(title)["compound"]
    summary_score = _vader.polarity_scores(summary)["compound"] if summary else 0.0
    # Weighted average: title counts double
    return round((2 * title_score + summary_score) / 3, 4)

# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------
from typing import Optional, Tuple
def classify_article(title: str, summary: str) -> Tuple[str, Optional[str]]:
    """
    3-stage classifier (Stage 1 & 2 only; Stage 3 ML fallback runs in Pathway).

    Returns:
        (classification, ticker)
        classification: 'company' | 'macro'
        ticker: e.g. 'NVDA' or None

    IMPORTANT: We only scan the title and summary — NOT the source URL or link.
    Since we scrape from news.google.com, the word 'Google' appears in every
    article's URL/source, which would cause false GOOGL tags on every article.
    """
    import re
    # Strip URLs from text before matching to avoid feed-source false positives
    # e.g. news.google.com appearing in every article doesn't mean it's about Google
    clean_title   = re.sub(r'https?://\S+', '', title).strip()
    clean_summary = re.sub(r'https?://\S+', '', summary).strip()
    text = f"{clean_title} {clean_summary}"

    found_tickers = _kw_names.extract_keywords(text) + _kw_tickers.extract_keywords(text)

    if found_tickers:
        # Most frequently mentioned ticker wins
        ticker = max(set(found_tickers), key=found_tickers.count)
        return "company", ticker

    return "macro", None


# ---------------------------------------------------------------------------
# Helper: generate news body
# ---------------------------------------------------------------------------
def generate_news_body(title: str, summary: str) -> str:
    if not summary:
        return f"{title}. This article discusses recent developments in the carbon markets and sustainability sector."
    body = summary
    if len(body) < 200:
        body += (
            " This development is part of ongoing efforts to address climate change and "
            "transition to a sustainable economy. Market observers are watching closely as "
            "these initiatives could significantly impact carbon pricing and corporate "
            "climate strategies in the coming years."
        )
    return body

# ---------------------------------------------------------------------------
# RSS Feeds
# ---------------------------------------------------------------------------
import urllib.parse
FEEDS = [
    "https://news.google.com/rss/search?q=carbon+market+when:1d",
    "https://news.google.com/rss/search?q=carbon+credits+when:1d",
    "https://news.google.com/rss/search?q=carbon+offset+when:1d",
    "https://news.google.com/rss/search?q=emissions+trading+when:1d",
    "https://news.google.com/rss/search?q=ESG+investing+when:1d",
    "https://news.google.com/rss/search?q=sustainable+finance+when:1d",
    "https://news.google.com/rss/search?q=green+bonds+when:1d",
    "https://news.google.com/rss/search?q=climate+finance+when:1d",
    "https://news.google.com/rss/search?q=renewable+energy+when:1d",
    "https://news.google.com/rss/search?q=solar+energy+when:1d",
    "https://news.google.com/rss/search?q=wind+power+when:1d",
    "https://news.google.com/rss/search?q=clean+energy+when:1d",
    "https://news.google.com/rss/search?q=climate+change+when:1d",
    "https://news.google.com/rss/search?q=net+zero+when:1d",
    "https://news.google.com/rss/search?q=carbon+neutral+when:1d",
    "https://news.google.com/rss/search?q=decarbonization+when:1d",
    "https://news.google.com/rss/search?q=electric+vehicles+when:1d",
    "https://news.google.com/rss/search?q=green+technology+when:1d",
    "https://news.google.com/rss/search?q=battery+storage+when:1d",
    "https://news.google.com/rss/search?q=corporate+sustainability+when:1d",
    "https://news.google.com/rss/search?q=ESG+reporting+when:1d",
    "https://news.google.com/rss/search?q=green+hydrogen+when:1d",
    "https://news.google.com/rss/search?q=geothermal+energy+when:1d",
    "https://news.google.com/rss/search?q=sustainable+aviation+fuel+when:1d",
    "https://news.google.com/rss/search?q=carbon+capture+storage+when:1d",
]

# Dynamically add search feeds for every company in our dictionary
for company_name in COMPANIES.keys():
    # Only use base company names (e.g. skip duplicates like 'Apple Inc' if 'Apple' is present)
    # But for simplicity, we just add all keys in the dictionary.
    encoded_name = urllib.parse.quote_plus(f'"{company_name}" (ESG OR sustainability OR stock)')
    FEEDS.append(f"https://news.google.com/rss/search?q={encoded_name}+when:1d")


def fetch_rss_feed(url: str) -> list:
    try:
        feed = feedparser.parse(url)
        return feed.entries
    except Exception as e:
        print(f"❌ Error fetching {url[:60]}: {e}")
        return []

def fetch_from_newsapi(api_key: str) -> list:
    if not api_key or api_key == 'your_newsapi_key_here':
        return []

    articles = []
    keywords = [
        'carbon market', 'ESG investing', 'climate change',
        'renewable energy', 'sustainability', 'net zero', 'carbon credits'
    ]
    from_date = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')

    for keyword in keywords:
        try:
            params = {
                'q': keyword, 'apiKey': api_key, 'language': 'en',
                'sortBy': 'publishedAt', 'from': from_date, 'pageSize': 20
            }
            resp = requests.get("https://newsapi.org/v2/everything", params=params, timeout=10)
            if resp.status_code == 200:
                data = resp.json()
                if data.get('status') == 'ok':
                    articles.extend(data.get('articles', []))
            elif resp.status_code == 426:
                break
        except Exception as e:
            print(f"❌ NewsAPI error for '{keyword}': {e}")
        time.sleep(0.5)

    return articles

# ---------------------------------------------------------------------------
# Main Scraper
# ---------------------------------------------------------------------------
def run_news_scraper(keywords=None, companies=None, conn=None):
    """
    Lightweight ingestion edge:
    1. Fetch RSS + NewsAPI in parallel
    2. Classify (company/macro) using FlashText dictionary
    3. Compute VADER sentiment score [-1, 1]
    4. Batch insert raw facts into Postgres

    All derived metrics (theme, velocity, rolling sentiment, risk) are
    computed downstream in Pathway. This function never touches embeddings.
    """
    from psycopg2.extras import execute_values
    from concurrent.futures import ThreadPoolExecutor, as_completed

    own_conn = False
    if conn is None:
        db_host     = os.getenv('DB_HOST', 'postgres')
        db_port     = os.getenv('DB_PORT', '5432')
        db_name     = os.getenv('DB_NAME', 'carbon_intel')
        db_user     = os.getenv('DB_USER', 'carbon')
        db_password = os.getenv('DB_PASSWORD', 'carbonpw')

        try:
            conn = psycopg2.connect(
                dbname=db_name, user=db_user, password=db_password,
                host=db_host, port=db_port,
            )
            print(f"✅ Connected to database at {db_host}:{db_port}")
        except Exception as e:
            print(f"❌ Failed to connect to database: {e}")
            raise
        own_conn = True

    cur = conn.cursor()

    # ------------------------------------------------------------------
    # STEP 1: Parallel RSS fetch
    # ------------------------------------------------------------------
    print(f"📰 Fetching news from {len(FEEDS)} RSS feeds in PARALLEL...")
    all_rss_entries = []
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = {executor.submit(fetch_rss_feed, url): url for url in FEEDS}
        for future in as_completed(futures):
            all_rss_entries.extend(future.result())

    print(f"✅ Fetched {len(all_rss_entries)} raw RSS entries.")

    # ------------------------------------------------------------------
    # STEP 2: NewsAPI (optional)
    # ------------------------------------------------------------------
    news_api_key = os.getenv('NEWS_API_KEY')
    newsapi_articles = []
    if news_api_key:
        print("🌐 Fetching from NewsAPI...")
        newsapi_articles = fetch_from_newsapi(news_api_key)

    # ------------------------------------------------------------------
    # STEP 3: Normalize & deduplicate in memory
    # ------------------------------------------------------------------
    normalized: dict = {}

    for article in newsapi_articles:
        try:
            guid     = hashlib.md5(article['url'].encode()).hexdigest()
            news_id  = f"news_{guid[:8]}"
            title    = article.get('title', 'Untitled')
            raw_pub  = article.get('publishedAt', datetime.now().isoformat())
            published = dateutil.parser.parse(raw_pub).isoformat()
            source   = article.get('source', {}).get('name', 'NewsAPI')
            summary  = article.get('description', title)[:300]
            body     = article.get('content', generate_news_body(title, summary))
            author   = article.get('author') or random.choice([
                "Sarah Chen", "David Martinez", "Elena Rodriguez", "James Thompson"
            ])
            image_url = article.get('urlToImage', '')
            normalized[news_id] = {
                'id': news_id, 'title': title, 'summary': summary,
                'body': body[:2000], 'author': author, 'published': published,
                'source': source, 'guid': guid, 'link': article['url'],
                'image_url': image_url
            }
        except Exception:
            pass

    for entry in all_rss_entries:
        try:
            guid     = hashlib.md5(entry.link.encode()).hexdigest()
            news_id  = f"news_{guid[:8]}"
            title    = entry.title
            raw_pub  = entry.get("published", time.strftime("%Y-%m-%dT%H:%M:%SZ"))
            published = dateutil.parser.parse(raw_pub).isoformat()
            source   = entry.get("source", {}).get("title", "Unknown")
            summary  = entry.get("summary", title)[:300]
            body     = generate_news_body(title, entry.get("summary", ""))
            author   = entry.get("author") or random.choice([
                "Sarah Chen", "David Martinez", "Elena Rodriguez", "James Thompson"
            ])
            normalized[news_id] = {
                'id': news_id, 'title': title, 'summary': summary,
                'body': body[:2000], 'author': author, 'published': published,
                'source': source, 'guid': guid, 'link': entry.link, 'image_url': ''
            }
        except Exception:
            pass

    if not normalized:
        print("⚠️  No articles found after normalization.")
        if own_conn:
            conn.close()
        return

    # ------------------------------------------------------------------
    # STEP 4: Find already-existing articles (single batch query)
    # ------------------------------------------------------------------
    article_ids = tuple(normalized.keys())
    if len(article_ids) == 1:
        cur.execute(f"SELECT id FROM news WHERE id = %s", (article_ids[0],))
    else:
        cur.execute("SELECT id FROM news WHERE id = ANY(%s)", (list(article_ids),))
    existing_ids = {row[0] for row in cur.fetchall()}

    new_articles = [art for nid, art in normalized.items() if nid not in existing_ids]
    print(f"📊 Total fetched: {len(normalized)} | In DB: {len(existing_ids)} | New: {len(new_articles)}")

    if not new_articles:
        if own_conn:
            conn.close()
        return

    # ------------------------------------------------------------------
    # STEP 5: Classify + Sentiment (fast, no ML, no network calls)
    # ------------------------------------------------------------------
    records_to_insert = []
    for art in new_articles:
        classification, ticker = classify_article(art['title'], art['summary'])
        sentiment_score = compute_sentiment(art['title'], art['summary'])

        # Placeholder image
        if not art['image_url']:
            color_map = {True: "4CAF50", False: "FF5722"}
            color = color_map[sentiment_score >= 0]
            art['image_url'] = f"https://via.placeholder.com/800x450/{color}/FFFFFF?text=Market+Intelligence"

        records_to_insert.append((
            art['id'], art['title'], art['summary'], art['body'], art['author'],
            art['published'], art['source'], art['image_url'],
            art['guid'], art['link'], art['published'],
            classification, ticker, sentiment_score
        ))

    # ------------------------------------------------------------------
    # STEP 6: Bulk insert
    # ------------------------------------------------------------------
    insert_query = """
        INSERT INTO news (
            id, title, summary, body, author,
            date, source, image_url,
            guid, link, published,
            classification, ticker, sentiment_score
        ) VALUES %s
        ON CONFLICT (id) DO NOTHING;
    """
    try:
        execute_values(cur, insert_query, records_to_insert, page_size=100)
        conn.commit()
        print(f"✅ Inserted {len(records_to_insert)} new articles "
              f"({sum(1 for r in records_to_insert if r[11] == 'company')} company, "
              f"{sum(1 for r in records_to_insert if r[11] == 'macro')} macro).")
    except Exception as e:
        conn.rollback()
        print(f"❌ Batch insert failed: {e}")
        import traceback; traceback.print_exc()

    cur.close()
    if own_conn:
        conn.close()


if __name__ == "__main__":
    print("🚀 Starting News Scraper (Market Intelligence Edition)...")
    try:
        run_news_scraper(keywords=[], companies=[])
    except Exception as e:
        print(f"❌ Fatal error: {e}")
        import traceback
        traceback.print_exc()
