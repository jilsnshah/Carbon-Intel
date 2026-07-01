import pathway as pw

t = pw.debug.table_from_markdown("""
    | ticker | t   | val
 1  | A      | 10  | 10
 2  | A      | 80  | 20
""")

grouped = t.windowby(
    pw.this.t,
    window=pw.temporal.sliding(duration=20, hop=10),
    instance=pw.this.ticker
)
print("KEYS:", grouped._joinable_to_group.keys())
