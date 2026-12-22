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
        {"type": "search_attractions", "destination": "Tokyo", "query": "art"},
        {"type": "finish", "reply": "Museum", "itinerary": [
            {"date": "2027-04-10", "activities": ["Art"]}]},
    ])
    states = []

    async def infer(state):
        states.append(state)
        action = next(actions)
        if action["type"] == "finish":
            events.get().put_nowait({"preview": "Muse"})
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
        assert items[1]["progress"].startswith("Finding")
        assert items[2]["preview"] == "Muse"
        assert items[-1]["result"]["text"] == "Museum"
        assert [m["content"] for m in states[1]["messages"]] == ["Trip", "Where?", "Tokyo"]
        assert client.post(path, json={"text": "Failure"}).status_code == 503
        failed = client.post(path, json={"text": "Retry"}, headers={"Accept": "application/x-ndjson"})
        assert json.loads(list(failed.iter_lines())[-1]) == {"error": "Model unavailable"}
        assert "Failure" not in str(states[-1]["messages"])
        history = client.get("/trips").json()
        assert len(history[0]["messages"]) == 4
        assert history[0]["messages"][-1]["itinerary"][0]["activities"] == ["Art"]
        assert client.post("/auth/logout", json={}).status_code == 200
        assert client.get("/trips", headers={"Cookie": f"tripilot_session={cookie}"}).status_code == 401
        other = dict(credentials, email="other@example.org")
        assert client.post("/auth/register", json=other).status_code == 200
        assert client.get("/trips").json() == []
        assert client.post(path, json={"text": "Read"}).status_code == 404
        assert client.post("/auth/login", json=dict(credentials, password="wrong password")).status_code == 401
        assert client.post("/auth/login", json=credentials).status_code == 200
        assert client.get("/trips").json() == history
