import pathway as pw
import json
import traceback

KAFKA_SERVERS = "localhost:29092"
KAFKA_SETTINGS = {
    "bootstrap.servers": KAFKA_SERVERS,
    "group.id": "carbon_market_intelligence_debug",
    "auto.offset.reset": "earliest",
}

class DebeziumMessageSchema(pw.Schema):
    payload: dict

print("Reading news...")
news_raw = pw.io.kafka.read(
    rdkafka_settings=KAFKA_SETTINGS,
    topic="carbon.public.news",
    format="json",
    schema=DebeziumMessageSchema,
    autocommit_duration_ms=1000,
)

news = news_raw.filter(pw.this.payload["after"].is_not_none()).select(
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

pw.debug.compute_and_print(news_raw.select(count=pw.reducers.count()))
pw.debug.compute_and_print(news.select(count=pw.reducers.count()))
