import pathway as pw
import pandas as pd
import json

class TestSchema(pw.Schema):
    payload: dict

payload_json = {
  "id": "news_da1803d8",
  "title": "Trade liberalisation",
  "summary": "summary",
  "body": "body",
  "author": "Sarah Chen",
  "date": "2026-06-30T07:50:41+00:00",
  "source": "Mongabay India",
  "classification": "macro",
  "ticker": None,
  "sentiment_score": 0.0,
  "image_url": "https://...",
  "guid": "da1803d88623717020531f03849659a4",
  "link": "https://news.google.com/rss/articles/...",
  "published": "2026-06-30T07:50:41+00:00",
  "inserted_at": 1782840911951868
}

df = pd.DataFrame([
    {
        "payload": json.dumps({"after": payload_json})
    }
])
df["payload"] = df["payload"].apply(json.loads)

t = pw.debug.table_from_pandas(df, schema=TestSchema)

# Here is the exact news table select
news = t.filter(pw.this.payload["after"].is_not_none()).select(
    news_id        = pw.this.payload["after"]["id"].as_str(),
    title          = pw.this.payload["after"]["title"].as_str(),
    summary        = pw.this.payload["after"]["summary"].as_str(),
    published      = pw.this.payload["after"]["published"].as_str(),
    source         = pw.this.payload["after"]["source"].as_str(),
    link           = pw.this.payload["after"]["link"].as_str(),
    classification = pw.this.payload["after"]["classification"].as_str(),
    ticker         = pw.coalesce(
                         pw.this.payload["after"]["ticker"].as_str(), ""
                     ),
    sentiment_score = pw.this.payload["after"]["sentiment_score"].as_float(),
    inserted_at    = pw.this.payload["after"]["inserted_at"].as_int(),
)

print("--- Output from news table ---")
pw.debug.compute_and_print(news)
