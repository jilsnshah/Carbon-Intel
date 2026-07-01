import pathway as pw
t1 = pw.debug.table_from_markdown("| a |\n| 1 |")
t2 = pw.debug.table_from_markdown("| a |\n| 2 |")
t1 = t1.promise_universes_are_disjoint(t2)
t3 = pw.Table.concat(t1, t2)
pw.debug.compute_and_print(t3)
