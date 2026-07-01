import pathway as pw

t = pw.debug.table_from_markdown("""
| sentiment_score
| 1.0
| 2.0
| 0.0
""")

# simulate optional by doing an operation
t_opt = t.select(sentiment_score=pw.coalesce(pw.this.sentiment_score, pw.cast(float, pw.this.sentiment_score)))

t2 = t.groupby().reduce(
    avg = pw.reducers.avg(pw.coalesce(pw.this.sentiment_score, 0.0))
)
pw.debug.compute_and_print(t2)
