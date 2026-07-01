import pathway as pw

class TestSchema(pw.Schema):
    payload: dict

# Simulate the Debezium Payload
data = [
    {
        "payload": {
            "after": {
                "id": "1",
                "ticker": None,
                "sentiment_score": 0.0
            }
        }
    },
    {
        "payload": {
            "after": {
                "id": "2",
                "ticker": "AAPL",
                "sentiment_score": 0.5
            }
        }
    }
]

t = pw.demo.replay(data, schema=TestSchema)

t2 = t.select(
    id = pw.this.payload["after"]["id"].as_str(),
    ticker = pw.this.payload["after"]["ticker"].as_str(),
    sentiment_score = pw.this.payload["after"]["sentiment_score"].as_float()
)

pw.debug.compute_and_print(t2)
