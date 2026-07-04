import pathway as pw

t = pw.debug.table_from_markdown(
'''
    | shard |  t |  v
1   | 0     |  1 |  10
2   | 0     |  2 |  1
3   | 0     |  4 |  3
''')

result = t.windowby(
    t.t, window=pw.temporal.session(predicate=lambda a, b: abs(a-b) <= 1), shard=t.shard
).reduce(
    my_shard=pw.this.shard,
    min_t=pw.reducers.min(pw.this.t)
)

pw.debug.compute_and_print(result, include_id=False)
