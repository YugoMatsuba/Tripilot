"""Run against a test database with TRIPILOT_TEST_DB=1. Each run uses its own schema."""
import json
import os
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.providers import events, simulated_search

pytestmark = pytest.mark.skipif(os.getenv("TRIPILOT_TEST_DB") != "1", reason="Postgres integration")


@pytest.fixture
def database(monkeypatch):
    schema = "tripilot_test_" + uuid4().hex
    with psycopg.connect(os.getenv("DATABASE_URL", ""), autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        monkeypatch.setenv("PGOPTIONS", f"-c search_path={schema}")
        try:
            yield
        finally:
            db.execute(f"DROP SCHEMA {schema} CASCADE")


def test_account_and_resume(database):
    path = f"/trips/{uuid4()}/messages"
    credentials = {"email": "traveller@example.org", "password": "A test password 123"}
    actions = iter([
        {"type": "ask_user", "question": "Where?"},
        {"type": "search_hotels", "destination": "Tokyo", "check_in": "2027-04-10",
         "check_out": "2027-04-13", "adults": 2, "rooms": 1, "currency": "AUD"},
        {"type": "finish", "reply": "Hotel options", "scope": "accommodation"},
    ])
    states = []

    async def infer(state):
        states.append(state)
        action = next(actions)
        if action["type"] == "finish":
            events.get().put_nowait({"preview": "Hote"})
        return {"action": action}

    with TestClient(create_app(infer, simulated_search)) as client:
        assert client.get("/trips").status_code == 401
        assert client.post(path, json={"text": "Trip"}).status_code == 401
        response = client.post("/auth/register", json=credentials)
        assert response.status_code == 200 and "HttpOnly" in response.headers["set-cookie"]
        assert client.post("/auth/register", json=credentials).status_code == 409
        assert client.post(path, json={"text": "Trip"}).json()["status"] == "needs_input"
        cookie = client.cookies.get("tripilot_session")

    with TestClient(create_app(infer, simulated_search)) as client:
        client.cookies.set("tripilot_session", cookie, domain="testserver.local", path="/")
        assert client.get("/auth/me").json()["email"] == credentials["email"]
        assert client.get("/trips").json()[0]["messages"][1]["text"] == "Where?"
        response = client.post(path, json={"text": "Tokyo"}, headers={"Accept": "application/x-ndjson"})
        items = [json.loads(line) for line in response.iter_lines()]
        assert items[1]["progress"].startswith("Checking")
        assert items[2]["preview"] == "Hote"
        assert "Example Lodge" in items[-1]["result"]["text"]
        assert [m["content"] for m in states[1]["messages"]] == ["Trip", "Where?", "Tokyo"]
        assert client.post(path, json={"text": "Failure"}).status_code == 503
        failed = client.post(path, json={"text": "Retry"}, headers={"Accept": "application/x-ndjson"})
        assert json.loads(list(failed.iter_lines())[-1]) == {"error": "Model unavailable"}
        assert "Failure" not in str(states[-1]["messages"])
        history = client.get("/trips").json()
        assert len(history[0]["messages"]) == 4
        assert history[0]["messages"][-1]["comparison"] == items[-1]["result"]["comparison"]
        assert items[-1]["result"]["comparison"]["hotels"][0]["price"] == 360
        assert client.post("/auth/logout", json={}).status_code == 200
        assert client.get("/trips", headers={"Cookie": f"tripilot_session={cookie}"}).status_code == 401
        other = dict(credentials, email="other@example.org")
        assert client.post("/auth/register", json=other).status_code == 200
        assert client.get("/trips").json() == []
        assert client.post(path, json={"text": "Read"}).status_code == 404
        assert client.post("/auth/login", json=dict(credentials, password="wrong password")).status_code == 401
        assert client.post("/auth/login", json=credentials).status_code == 200
        assert client.get("/trips").json() == history


def test_budget_interrupt_survives_restart(database):
    path = f"/trips/{uuid4()}/messages"
    headers = {"Accept": "application/x-ndjson"}
    query = dict(type="search_flights", origin="HND", destination="CDG", departure="2027-07-04",
                 return_date="2027-07-11", adults=2, currency="JPY")

    async def infer(state):
        if not state["observations"]:
            return {"action": query}
        amount = 200000 if len(state["messages"]) == 3 else 360000
        return {"action": dict(type="finish", scope="flight", reply="Options",
                               budget=dict(currency="JPY", basis="total", amount=amount))}

    async def lookup(q):
        return [{"price": 358620, "legs": [{"origin": "HND", "destination": "CDG"}]}]

    with TestClient(create_app(infer, lookup)) as client:
        client.post("/auth/register", json=dict(email="budget@example.org", password="example test 123"))
        response = client.post(path, headers=headers, json={"text": "Flights under ¥200,000 total"})
        question = json.loads(list(response.iter_lines())[-1])["result"]
        assert question["status"] == "needs_input" and "one way" in question["text"]
        response = client.post(path, headers=headers, json={"text": "Round trip"})
        reply = json.loads(list(response.iter_lines())[-1])["result"]
        assert reply["status"] == "needs_input" and reply["comparison"] is None
        assert "¥200,000" in reply["text"] and "?" in reply["text"]
        cookie = client.cookies.get("tripilot_session")
    with TestClient(create_app(infer, lookup)) as client:
        client.cookies.set("tripilot_session", cookie, domain="testserver.local", path="/")
        assert client.get("/trips").json()[0]["messages"][-1]["text"] == reply["text"]
        response = client.post(path, headers=headers, json={"text": "Raise the total to ¥360,000"})
        final = json.loads(list(response.iter_lines())[-1])["result"]
        assert final["status"] == "complete" and final["comparison"]["cheapest"] == 358620


def test_delete_owner_only_and_clear_checkpoints(database):
    tid = uuid4()
    path = f"/trips/{tid}"
    other = f"/trips/{uuid4()}"
    owner = {"email": "owner@example.org", "password": "example passphrase"}

    async def infer(state):
        return {"action": {"type": "ask_user", "question": "Which dates?"}}

    with TestClient(create_app(infer, simulated_search)) as client:
        assert client.delete(path).status_code == 401
        assert client.post("/auth/register", json=owner).status_code == 200
        for trip in (path, other):
            assert client.post(trip + "/messages", json={"text": "Paris"}).json()["status"] == "needs_input"
        client.post("/auth/register", json=dict(owner, email="guest@example.org"))
        assert client.delete(path).status_code == 404
        client.post("/auth/login", json=owner)
        assert len(client.get("/trips").json()) == 2
        assert client.delete(path).status_code == 204
        assert client.delete(path).status_code == 404
        assert [t["id"] for t in client.get("/trips").json()] == [other.split("/")[-1]]
        with psycopg.connect(os.getenv("DATABASE_URL", "")) as db:
            assert not db.execute("SELECT 1 FROM turns WHERE trip_id=%s", (tid,)).fetchone()
            for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes"):
                assert not db.execute(f"SELECT 1 FROM {table} WHERE thread_id=%s", (str(tid),)).fetchone()
        assert client.delete(other).status_code == 204
        assert client.get("/trips").json() == []
