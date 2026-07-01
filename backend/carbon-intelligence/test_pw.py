import pathway as pw
t1 = pw.debug.table_from_markdown("| a |\n| 1 |")
t2 = pw.debug.table_from_markdown("| a |\n| 2 |")
try:
    print(dir(t1.promise_universes_are_disjoint))
except Exception as e:
    print(e)
