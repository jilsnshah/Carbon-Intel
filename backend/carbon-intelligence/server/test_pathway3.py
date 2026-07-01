import pathway as pw

class TestSchema(pw.Schema):
    payload: dict

t = pw.demo.replay([{"payload": {"after": {"inserted_at": 1782840911951868}}}], schema=TestSchema)

t2 = t.select(
    inserted_at = pw.cast(str, pw.this.payload["after"]["inserted_at"])
)
pw.debug.compute_and_print(t2)
