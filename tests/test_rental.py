from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient

from app import create_app
from rental.accounts import token_digest
from rental.store import connect, write


def submit(client, headers, catalog_id=1):
    response = client.post("/requests", json={"catalog_id": catalog_id}, headers=headers)
    assert response.status_code == 201
    assert response.json()["status"] == "submitted"
    return response.json()["id"]


def approve(client, headers, request_id):
    response = client.post(f"/requests/{request_id}/decision", json={"decision": "approve"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "approved"


def issue(client, headers, request_id, inventory_id=1):
    return client.post(f"/requests/{request_id}/issue", json={"inventory_id": inventory_id}, headers=headers)


def test_customer_reads_only_owned_requests(client, authenticate, identities):
    alice, bob, staff = [authenticate(name) for name in ("alice", "bob", "staff")]
    alice_id = submit(client, alice)
    bob_id = submit(client, bob)
    assert client.get("/requests").status_code == 401
    assert {row["id"] for row in client.get("/requests", headers=alice).json()} == {alice_id}
    assert {row["id"] for row in client.get("/requests", headers=staff).json()} == {alice_id, bob_id}
    assert client.get(f"/requests/{alice_id}", headers=alice).json()["customer_id"] == identities["alice"][0]
    foreign = client.get(f"/requests/{bob_id}", headers=alice)
    missing = client.get("/requests/999999", headers=alice)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json() == missing.json()


def test_customer_cannot_perform_staff_operations(client, authenticate):
    customer = authenticate("alice")
    worker = authenticate("staff")
    request_id = submit(client, customer)
    assert client.get("/inventory", headers=customer).status_code == 403
    assert client.post(f"/requests/{request_id}/decision", json={"decision": "approve"}, headers=customer).status_code == 403
    approve(client, worker, request_id)
    assert issue(client, customer, request_id).status_code == 403
    assert issue(client, worker, request_id).status_code == 200
    assert client.post(f"/requests/{request_id}/return", headers=customer).status_code == 403
    assert client.get(f"/requests/{request_id}", headers=worker).json()["status"] == "issued"


def test_creation_uses_server_assigned_fields(client, authenticate, identities):
    alice = authenticate("alice")
    for extra in ({"customer_id": identities["bob"][0]}, {"status": "approved"}):
        response = client.post("/requests", json={"catalog_id": 1, **extra}, headers=alice)
        assert response.status_code == 422
    assert client.get("/requests", headers=alice).json() == []
    request_id = submit(client, alice)
    row = client.get(f"/requests/{request_id}", headers=alice).json()
    assert row["customer_id"] == identities["alice"][0]
    assert row["status"] == "submitted"


def test_session_expiry_revocation_and_account_status(client, authenticate, database, identities):
    alice = authenticate("alice")
    assert client.get("/requests", headers=alice).status_code == 200
    digest = token_digest(alice["Authorization"].split()[1])
    with connect(database) as db:
        db.execute("UPDATE sessions SET expires_at = 0 WHERE digest = ?", (digest,))
    assert client.get("/requests", headers=alice).status_code == 401
    alice = authenticate("alice")
    assert client.delete("/sessions/current", headers=alice).status_code == 204
    assert client.get("/requests", headers=alice).status_code == 401
    alice = authenticate("alice")
    with connect(database) as db:
        db.execute("UPDATE accounts SET active = 0 WHERE id = ?", (identities["alice"][0],))
    assert client.get("/requests", headers=alice).status_code == 401


def test_secrets_are_hashed_and_validation_response_is_redacted(client, database, identities, caplog):
    account_id, password = identities["alice"]
    login = client.post("/sessions", json={"username": "alice", "password": password})
    token = login.json()["access_token"]
    assert token not in client.get("/requests", headers={"Authorization": f"Bearer {token}"}).text
    response = client.post("/sessions", json={"username": "", "password": password})
    assert response.status_code == 422
    assert password not in response.text and token not in caplog.text and password not in caplog.text
    with connect(database) as db:
        encoded = db.execute("SELECT password_hash FROM accounts WHERE id = ?", (account_id,)).fetchone()[0]
        digest = db.execute("SELECT digest FROM sessions WHERE account_id = ?", (account_id,)).fetchone()[0]
    assert encoded.startswith("$argon2id$") and password not in encoded
    assert digest == token_digest(token) and digest != token


def test_lifecycle_and_saved_state_after_restart(client, authenticate, database):
    customer, staff = [authenticate(name) for name in ("alice", "staff")]
    request_id = submit(client, customer)
    assert client.post(f"/requests/{request_id}/return", headers=staff).status_code == 409
    approve(client, staff, request_id)
    issued = issue(client, staff, request_id)
    assert issued.status_code == 200 and issued.json()["status"] == "issued"
    assert issued.json()["issued_at"] and issued.json()["returned_at"] is None
    assert client.get("/inventory", headers=staff).json()[0]["available"] is False
    returned = client.post(f"/requests/{request_id}/return", headers=staff)
    assert returned.status_code == 200 and returned.json()["returned_at"]
    assert client.get("/inventory", headers=staff).json()[0]["available"] is True
    assert client.post(f"/requests/{request_id}/return", headers=staff).status_code == 409
    with TestClient(create_app(database)) as restarted:
        saved = restarted.get(f"/requests/{request_id}", headers=customer)
        assert saved.status_code == 200
        assert saved.json() == returned.json()


def test_invalid_transitions_leave_state_unchanged(client, authenticate):
    customer, staff = [authenticate(name) for name in ("alice", "staff")]
    rejected_id = submit(client, customer)
    assert client.post(f"/requests/{rejected_id}/decision", json={"decision": "reject"}, headers=staff).status_code == 200
    assert issue(client, staff, rejected_id).status_code == 409
    assert client.get(f"/requests/{rejected_id}", headers=customer).json()["status"] == "rejected"
    approved_id = submit(client, customer)
    approve(client, staff, approved_id)
    assert issue(client, staff, approved_id, inventory_id=3).status_code == 409
    row = client.get(f"/requests/{approved_id}", headers=customer).json()
    assert row["status"] == "approved" and row["inventory_id"] is None


def test_parallel_issue_one_wins_then_return_releases_copy(client, authenticate, database):
    staff = authenticate("staff")
    request_ids = [submit(client, authenticate(person)) for person in ("alice", "bob")]
    for request_id in request_ids:
        approve(client, staff, request_id)
    gate = Barrier(2, timeout=5)

    def issue_at_once(request_id):
        gate.wait()
        return issue(client, staff, request_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(issue_at_once, request_ids))

    assert sorted(result.status_code for result in results) == [200, 409]
    winner = results[0].json()["id"] if results[0].status_code == 200 else results[1].json()["id"]
    waiting = next(request_id for request_id in request_ids if request_id != winner)
    with connect(database) as db:
        assert db.execute("SELECT count(*) FROM loans WHERE returned_at IS NULL").fetchone()[0] == 1
        assert db.execute("SELECT status FROM rental_requests WHERE id = ?", (waiting,)).fetchone()[0] == "approved"

    assert client.post(f"/requests/{winner}/return", headers=staff).status_code == 200
    assert issue(client, staff, waiting).status_code == 200
    with connect(database) as db:
        assert db.execute("SELECT count(*) FROM loans").fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM loans WHERE returned_at IS NULL").fetchone()[0] == 1


def test_issue_rolls_back_after_storage_error(client, authenticate, database):
    staff = authenticate("staff")
    request_id = submit(client, authenticate("alice"))
    approve(client, staff, request_id)
    with connect(database) as db:
        db.executescript("""
            CREATE TRIGGER simulate_storage_error BEFORE UPDATE OF status ON rental_requests
            WHEN NEW.status = 'issued'
            BEGIN SELECT RAISE(ABORT, 'fixture write failure'); END;
        """)
    assert issue(client, staff, request_id).status_code == 500
    with connect(database) as db:
        assert db.execute("SELECT count(*) FROM loans").fetchone()[0] == 0
        assert db.execute("SELECT status FROM rental_requests WHERE id = ?", (request_id,)).fetchone()[0] == "approved"
        db.execute("DROP TRIGGER simulate_storage_error")
    assert issue(client, staff, request_id).status_code == 200


def test_exhausted_lock_timeout_returns_503_without_mutation(client, authenticate, database):
    staff = authenticate("staff")
    request_id = submit(client, authenticate("alice"))
    approve(client, staff, request_id)
    with connect(database) as db, write(db):
        assert issue(client, staff, request_id).status_code == 503
        assert db.execute("SELECT count(*) FROM loans").fetchone()[0] == 0
    assert issue(client, staff, request_id).status_code == 200
