import secrets

import pytest
from fastapi.testclient import TestClient

from app import create_app
from rental.accounts import create_account
from rental.store import connect


@pytest.fixture
def database(tmp_path):
    return tmp_path / "rental.sqlite3"


@pytest.fixture
def client(database):
    with TestClient(create_app(database), raise_server_exceptions=False) as instance:
        yield instance


@pytest.fixture
def identities(client, database):
    people = {}
    with connect(database) as db:
        for name, role in (("alice", "customer"), ("bob", "customer"), ("staff", "staff")):
            password = secrets.token_urlsafe(24)
            account_id = create_account(db, name, password, role)
            people[name] = (account_id, password)
    return people


@pytest.fixture
def authenticate(client, identities):
    def as_user(name):
        _, password = identities[name]
        result = client.post("/sessions", json={"username": name, "password": password})
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
        return {"Authorization": f"Bearer {result.json()['access_token']}"}

    return as_user
