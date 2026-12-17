def test_catalog_is_public_and_contains_distinct_positions(client):
    response = client.get("/catalog")
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    items = response.json()
    assert len(items) == 3
    assert len({item["id"] for item in items}) == len(items)
    for item in items:
        assert item.keys() == {"id", "name", "description"}
        assert item["name"] and item["description"]
