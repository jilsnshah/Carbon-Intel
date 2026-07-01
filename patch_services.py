import re

# 1. Patch live_news_service.py
with open("backend/services/live_news_service.py", "r") as f:
    content = f.read()

content = content.replace("news_data = self.pathway_reader.get_news(source=source, limit=limit)", "news_data = self.pathway_reader.get_enriched_news(limit=limit)")
content = content.replace("news_data = self.pathway_reader.get_news(limit=limit)", "news_data = self.pathway_reader.get_enriched_news(limit=limit)")

old_dict = """                    'date': article.get('published', ''),  # Frontend expects 'date'
                    'source': article.get('source', ''),
                    'sentiment': article.get('sentiment', 'Neutral'),
                    'time': article.get('time', 0),
                    'news_id': article.get('news_id', None),
                    'id': article.get('news_id', None) or f"news_{article.get('time', 0)}\""""

new_dict = """                    'date': article.get('published', ''),  # Frontend expects 'date'
                    'source': article.get('source', ''),
                    'sentiment': article.get('sentiment', 'Neutral'),
                    'sentiment_score': article.get('sentiment_score'),
                    'classification': article.get('classification', ''),
                    'ticker': article.get('ticker', ''),
                    'theme': article.get('theme', ''),
                    'news_id': article.get('news_id', None),
                    'id': article.get('id') or article.get('news_id') or article.get('title'),
                    'pipeline_latency_ms': article.get('pipeline_latency_ms', None)"""

content = content.replace(old_dict, new_dict)

with open("backend/services/live_news_service.py", "w") as f:
    f.write(content)

# 2. Patch watchlist_service.py
with open("backend/services/watchlist_service.py", "r") as f:
    content = f.read()

old_time = """                    'volume': company.get('volume', 0),
                    'timestamp': company.get('timestamp', 0) or company.get('time', 0),
                    'time': company.get('time', 0),
                    'description': company.get('description', ''),"""

new_time = """                    'volume': company.get('volume', 0),
                    'timestamp': company.get('timestamp', 0),
                    'description': company.get('description', ''),"""

content = content.replace(old_time, new_time)

with open("backend/services/watchlist_service.py", "w") as f:
    f.write(content)

