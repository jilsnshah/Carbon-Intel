with open("backend/carbon-intelligence/server/pipeline.py", "r") as f:
    text = f.read()

text = text.replace(
    "avg_sentiment   = pw.reducers.avg(pw.cast(float, pw.coalesce(pw.this.sentiment_score, pw.cast(float, 0.0))))",
    "avg_sentiment   = pw.reducers.avg(pw.this.sentiment_score.fillna(0.0))"
)

with open("backend/carbon-intelligence/server/pipeline.py", "w") as f:
    f.write(text)
