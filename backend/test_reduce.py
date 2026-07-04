import pathway as pw

t = pw.debug.table_from_markdown(
'''
    | ticker |  t |  v
1   | AAPL   |  1 |  10
2   | AAPL   |  2 |  1
3   | MSFT   |  4 |  3
''')

result = t.windowby(
    t.t, window=pw.temporal.session(predicate=lambda a, b: abs(a-b) <= 1), shard=t.ticker
).reduce(
    min_t=pw.reducers.min(pw.this.t)
)

pw.debug.compute_and_print(result, include_id=False)
