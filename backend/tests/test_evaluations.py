def test_recorded_scores_are_complete_tables(client):
    sections = client.get("/api/evaluations").json()["sections"]
    assert {"demo", "search", "answers"} <= {section["id"] for section in sections}
    for section in sections:
        assert section["headline"] and section["date"] and section["rows"] and section["notes"]
        assert all(len(row) == len(section["columns"]) for row in section["rows"])
