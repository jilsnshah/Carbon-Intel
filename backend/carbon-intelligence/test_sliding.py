import pathway as pw

t = pw.debug.table_from_markdown("""
    | ticker | t   | val
 1  | A      | 1   | 10
 2  | A      | 80  | 20
""")

windowed = t.windowby(
    pw.this.t,
    window=pw.temporal.sliding(duration=60, hop=10),
    instance=pw.this.ticker
).reduce(
    pw.this.ticker,
    t_end=pw.this._pw_window_end,
    count=pw.reducers.count(),
)

latest_per_ticker = windowed.groupby(pw.this.ticker).reduce(
    pw.this.ticker,
    latest_count=pw.reducers.argmax(pw.this.t_end, pw.this.count),
    latest_end=pw.reducers.max(pw.this.t_end)
)

pw.debug.compute_and_print(latest_per_ticker)
