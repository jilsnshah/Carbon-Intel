import pathway as pw
class TestSchema(pw.Schema):
    sentiment_score: float

t = pw.demo.replay([{"sentiment_score": 1.0}], schema=TestSchema)
t2 = t.groupby(pw.this.sentiment_score).reduce(
    avg = pw.reducers.avg(pw.this.sentiment_score)
)
pw.run()
