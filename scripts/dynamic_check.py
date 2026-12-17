"""Exercise ordinary requests against the ephemeral stand inside its container."""

import argparse
import http.client
import json
import secrets

from rental.accounts import create_account
from rental.store import connect, database_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", action="store_true", help="send requests via the isolated ZAP container")
    args = parser.parse_args()
    checks = []

    def request(method, path, status, role=None, body=None, label=None):
        host = "rental-zap" if args.proxy else "127.0.0.1"
        port = 8090 if args.proxy else 8000
        target = f"http://rental-app:8000{path}" if args.proxy else path
        headers = {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if role:
            headers["Authorization"] = f"Bearer {tokens[role]}"
        connection = http.client.HTTPConnection(host, port, timeout=12)
        try:
            connection.request(method, target, json.dumps(body) if body is not None else None, headers)
            response = connection.getresponse()
            raw = response.read()
            assert response.status == status, (method, label or path, response.status, status)
            assert response.getheader("X-Content-Type-Options") == "nosniff"
            assert response.getheader("Cache-Control") == "no-store"
        finally:
            connection.close()
        checks.append({"method": method, "path": label or path, "role": role or "anonymous", "status": status})
        return json.loads(raw) if raw else None

    fixture = secrets.token_hex(5)
    users = {}
    tokens = {}
    with connect(database_path()) as db:
        for name, role in (("customer", "customer"), ("other_customer", "customer"), ("staff", "staff")):
            username = f"{name}-{fixture}"
            password = secrets.token_urlsafe(24)
            create_account(db, username, password, role)
            users[name] = {"username": username, "password": password}

    assert len(request("GET", "/catalog", 200)) == 3
    request("GET", "/requests", 401)
    for name, credentials in users.items():
        session = request("POST", "/sessions", 200, body=credentials)
        tokens[name] = session["access_token"]
        checks[-1]["fixture_role"] = name
    submission = request("POST", "/requests", 201, "customer", {"catalog_id": 1})
    assert submission["status"] == "submitted"
    path = f"/requests/{submission['id']}"
    assert request("GET", path, 200, "customer", label="/requests/{id}")["status"] == "submitted"
    request("GET", path, 404, "other_customer", label="/requests/{id}")
    inventory = request("GET", "/inventory", 200, "staff")
    instance = next(item["id"] for item in inventory if item["catalog_id"] == 1 and item["available"])
    request("POST", path + "/decision", 403, "customer", {"decision": "approve"}, "/requests/{id}/decision")
    reviewed = request("POST", path + "/decision", 200, "staff", {"decision": "approve"}, "/requests/{id}/decision")
    assert reviewed["status"] == "approved"
    issued = request("POST", path + "/issue", 200, "staff", {"inventory_id": instance}, "/requests/{id}/issue")
    assert issued["status"] == "issued" and issued["inventory_id"] == instance
    returned = request("POST", path + "/return", 200, "staff", label="/requests/{id}/return")
    assert returned["status"] == "returned" and returned["returned_at"] is not None
    request("POST", path + "/return", 409, "staff", label="/requests/{id}/return")
    request("DELETE", "/sessions/current", 204, "customer")
    request("GET", "/requests", 401, "customer")
    print(json.dumps({"transport": "zap-passive-proxy" if args.proxy else "direct", "checks": checks}, indent=2))


if __name__ == "__main__":
    main()
