import pathway as pw

t = pw.debug.table_from_markdown("""
    | ticker | t   | val
 1  | A      | 10  | 10
 2  | A      | 80  | 20
""")

windowed = t.windowby(
    pw.this.t,
    window=pw.temporal.sliding(duration=20, hop=10),
    instance=pw.this.ticker
).reduce(
    pw.this.instance,
    ticker=pw.this.instance,
    t_end=pw.this._pw_window_end,
    count=pw.reducers.count(),
)

pw.debug.compute_and_print(windowed)
