from fastapi.testclient import TestClient

from app import app


def test_catalog_is_public_and_contains_distinct_positions() -> None:
    with TestClient(app) as client:
        response = client.get("/catalog")

    assert response.status_code == 200
    items = response.json()
    assert len(items) >= 2
    assert len({item["id"] for item in items}) == len(items)
    for item in items:
        assert item.keys() == {"id", "name", "description"}
        assert item["name"]
        assert item["description"]
