import asyncio
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from contextlib import asynccontextmanager
from langgraph.checkpoint.memory import InMemorySaver
from app import storage, main
from app.providers import normalize, parameters, simulated_search

A, B = [f"/trips/{uuid4()}/messages" for _ in range(2)]
flight = dict(type="search_flights", origin="MEL", destination="NRT", adults=2,
              departure="2027-04-10", return_date="2027-04-13", currency="AUD")
hotel = dict(type="search_hotels", destination="Tokyo", adults=2, rooms=1,
             check_in="2027-04-10", check_out="2027-04-13", currency="AUD")
places = dict(type="search_attractions", destination="Tokyo", query="museums")
ask = dict(type="ask_user", question="Dates?")
done = dict(type="finish", reply="Ready", itinerary=None)


@pytest.fixture(autouse=True)
def memory_store(monkeypatch):
    @asynccontextmanager
    async def lifespan(app):
        yield

    saver = InMemorySaver()
    lock = asyncio.Lock()

    @asynccontextmanager
    async def turn(*args):
        async def save(reply):
            pass
        async with lock:
            yield saver, save

    monkeypatch.setattr(storage, "lifespan", lifespan)
    monkeypatch.setattr(storage, "turn", turn)


def create_app(*args):
    app = main.create_app(*args)
    app.dependency_overrides[storage.current_user] = lambda: {"id": "test"}
    return app


class Run:
    def __init__(self, *actions, results=None):
        self.states, self.calls = [], []
        sequence = iter(actions)

        async def infer(state):
            self.states.append(state)
            action = next(sequence)
            if isinstance(action, Exception):
                raise action
            return {"action": action}

        async def lookup(query):
            self.calls.append(query)
            if isinstance(results, Exception):
                raise results
            return [{"id": len(self.calls)}] if results is None else results

        self.client = TestClient(create_app(infer, lookup))

    def send(self, text="Tokyo", path=A, status=200):
        response = self.client.post(path, json={"text": text})
        assert response.status_code == status, response.text
        return response.json()


def test_resume_and_isolation():
    run = Run(ask, done, flight, done)
    first = run.send()
    assert first["status"] == "needs_input" and first["text"] == "Dates?"
    assert len(run.states) == 1 and not run.calls
    run.send("Paris", B)
    assert run.states[1]["goal"] == "Paris"
    assert len(run.states[1]["messages"]) == 1 and not run.states[1]["observations"]
    assert run.send("April")["status"] == "complete"
    assert [m["content"] for m in run.states[2]["messages"]] == ["Tokyo", "Dates?", "April"]
    assert len(run.states) == 4 and run.calls == [flight]


def test_complete_and_revise():
    may = dict(flight, departure="2027-05-10", return_date="2027-05-13")
    run = Run(flight, hotel, places, done, may, done)
    assert run.send()["text"] == "Ready"
    assert run.calls == [flight, hotel, places] and len(run.states) == 4
    for i in range(1, 4):
        assert run.states[i]["observations"][-1]["results"] == [{"id": i}]
    run.send("May instead")
    state = run.states[4]
    assert state["goal"] == "Tokyo" and state["messages"][-1]["content"] == "May instead"
    assert not state["observations"] and state["attempts"] == 0
    assert run.calls[-1] == may


@pytest.mark.parametrize("bad", [
    {"type": "book"}, {"type": "search_hotels"}, dict(flight, url="bad"),
    dict(flight, adults=-1), dict(hotel, check_out="2027-04-09"),
    dict(flight, return_date="2027-04-01"),
])
def test_validation(bad):
    run = Run(bad, done, bad, bad)
    run.send()
    assert run.states[1]["correction"]
    run.send(status=503)
    assert len(run.states) == 4 and not run.calls


def test_repeat():
    run = Run(flight, flight, hotel, done)
    run.send()
    assert run.calls == [flight, hotel]
    assert run.states[2]["observations"][-1]["status"] == "duplicate"


@pytest.mark.parametrize("result,status", [
    (TimeoutError(), "timeout"), (ValueError("secret"), "unavailable"), ([], "empty")
])
def test_lookup_failure(result, status):
    run = Run(hotel, done, results=result)
    response = run.send()
    assert run.states[1]["observations"][0]["status"] == status
    assert "secret" not in str((run.states, response))


def test_bounds():
    run = Run(*(dict(places, query=str(i)) for i in range(8)), done)
    run.send(status=503)
    assert len(run.states) == 8 and len(run.calls) == 7
    run.send()


def test_bad_requests_and_outage():
    run = Run(RuntimeError("secret"))
    run.send(" ", status=422)
    run.send("a" * 4001, status=422)
    run.send(path="/trips/bad/messages", status=422)
    assert not run.states
    assert "secret" not in str(run.send(status=503))


def test_itinerary():
    plan = [{"date": "2027-04-10", "activities": ["Museum"]}]
    run = Run(dict(done, itinerary=plan), ask, done)
    assert run.send()["itinerary"] == plan
    assert run.send("Revise")["itinerary"] == plan
    assert run.states[1]["itinerary"] == plan and len(run.states) == 2
    assert run.send("Just explain the costs")["itinerary"] is None
    assert run.states[2]["itinerary"] == plan


def test_provider_contract(monkeypatch):
    assert parameters(flight) == dict(engine="google_flights", departure_id="MEL",
        arrival_id="NRT", type=1, outbound_date="2027-04-10", return_date="2027-04-13",
        currency="AUD", adults=2)
    one_way = parameters(dict(flight, return_date=None))
    assert one_way["type"] == 2 and "return_date" not in one_way
    assert parameters(hotel) == dict(engine="google_hotels", q="Tokyo", adults=2,
        currency="AUD", check_in_date="2027-04-10", check_out_date="2027-04-13")
    assert parameters(places)["q"] == "Tokyo museums"
    with pytest.raises(ValueError):
        parameters(dict(hotel, rooms=2))
    with pytest.raises(ValueError):
        normalize("google", {"error": "failure"})
    assert normalize("google", {"organic_results": []}) == []
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    async def infer(state):
        return {"action": done}
    data = TestClient(create_app(infer)).post(A, json={"text": "test"}).json()
    assert data["simulated"] and "Simulated" in data["text"]
    assert asyncio.run(simulated_search(flight))[0]["simulated"]


def test_serialized():
    sizes = []

    async def infer(state):
        sizes.append(len(state["messages"]))
        await asyncio.sleep(0.05)
        return {"action": done}

    with TestClient(create_app(infer, simulated_search)) as client, ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda n: client.post(A, json={"text": str(n)}), range(2)))
    assert all(r.status_code == 200 for r in responses)
    assert sizes == [1, 3]


def test_openai_validation_retry(monkeypatch):
    from app.providers import openai_inference

    calls = []

    async def parse(**kwargs):
        from types import SimpleNamespace
        calls.append(kwargs)
        action = dict(flight, adults=0) if len(calls) == 1 else done
        return SimpleNamespace(output_parsed=kwargs["text_format"](action=action))

    from types import SimpleNamespace
    monkeypatch.setattr("openai.AsyncOpenAI", lambda **kw: SimpleNamespace(
        responses=SimpleNamespace(parse=parse)))
    infer = openai_inference("example", "example", True)
    client = TestClient(create_app(infer, simulated_search))
    assert client.post(A, json={"text": "Tokyo"}).status_code == 200
    assert len(calls) == 2 and "adults" in calls[1]["input"]


@pytest.mark.parametrize("payload", [None, {"result": {"organic_results": [{"title": "Museum"}]}},
                                     {"result": '{"organic_results":[{"title":"Museum"}]}' }])
def test_mcp_adapter(monkeypatch, payload):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from app.providers import serp_search

    async def call_tool(name, args):
        assert name == "search" and args == {"params": parameters(places)}
        return SimpleNamespace(isError=False, structuredContent=payload, content=[
            SimpleNamespace(text='{"organic_results":[{"title":"Museum","unused":1}]}')])

    @asynccontextmanager
    async def session(self, name):
        assert name == "serp"
        yield SimpleNamespace(call_tool=call_tool)

    monkeypatch.setattr(MultiServerMCPClient, "session", session)
    assert asyncio.run(serp_search("example")(places)) == [{"title": "Museum"}]


def test_evaluation_checks_routes_and_dates():
    from evaluate import check

    result = {
        "observations": [{"query": q, "status": "ok"} for q in (flight, hotel, places)],
        "decision": dict(done, itinerary=[{"date": f"2027-04-{d}"} for d in range(10, 14)]),
    }
    assert check("M3", 0, result) == []
    assert check("M4", 1, result) == ["flight route or dates", "stay", "itinerary coverage"]
    assert "categories" in check("M7", 0, result)
    result["observations"][0]["status"] = "empty"
    result["observations"][1]["status"] = "timeout"
    assert check("M6", 0, result) == []
    assert check("M8", 0, {"observations": [], "__interrupt__": ["Dates?"]}) == []


@pytest.mark.parametrize("past", [
    dict(flight, departure="2020-07-04", return_date="2020-07-11"),
    dict(hotel, check_in="2020-07-04", check_out="2020-07-11"),
])
def test_past_date_rejected_before_lookup(past):
    run = Run(past, ask)
    assert run.send("July 2020")["status"] == "needs_input"
    assert not run.calls
    assert "past" in run.states[1]["correction"].lower()


def test_why_after_interruption_keeps_search_evidence():
    explain = {"type": "respond", "reply": "The provider timed out."}
    run = Run(flight, ask, explain, explain, results=TimeoutError("secret"))
    run.send()
    assert run.send("Why?")["text"] == explain["reply"]
    assert run.send("What happened?")["status"] == "complete"
    for state in run.states[2:]:
        assert not state["observations"]
        assert state["search_history"][-1]["query"] == flight
        assert state["search_history"][-1]["status"] == "timeout"
        assert "secret" not in str(state)
    assert run.calls == [flight]


def test_preferences_and_goal_across_turns():
    updates = iter([
        {"goal": "Plan Paris", "preferences": [
            {"key": "currency", "value": "JPY", "source": "assumed"},
            {"key": "flexible_dates", "value": "yes", "source": "confirmed"}]},
        {"goal": "Plan Paris by rail", "preferences": [
            {"key": "currency", "value": "EUR", "source": "confirmed"}]},
        {"preferences": [{"key": "currency", "value": "JPY", "source": "assumed"}]},
        {},
    ])
    states = []

    async def infer(state):
        states.append(state)
        return {"state_update": next(updates), "action": done}

    with TestClient(create_app(infer, simulated_search)) as client:
        for text in ("Paris anytime", "Rail in EUR instead", "More", "Continue"):
            assert client.post(A, json={"text": text}).status_code == 200
    assert states[1]["preferences"]["currency"]["source"] == "assumed"
    assert states[3]["goal"] == "Plan Paris by rail"
    assert states[3]["preferences"]["currency"]["value"] == "EUR"
    assert states[3]["preferences"]["flexible_dates"]["value"] == "yes"


def test_timeout_blocks_same_category_but_empty_allows_alternative():
    alternate = dict(flight, destination="HND")
    run = Run(flight, alternate, hotel, done, results=TimeoutError())
    run.send()
    assert run.calls == [flight, hotel]
    assert run.states[2]["observations"][-1]["status"] == "skipped"
    run = Run(flight, alternate, done, results=[])
    run.send()
    assert run.calls == [flight, alternate]


def test_history_excludes_stale_quotes():
    run = Run(flight, done, done, results=[{"price": 123456}])
    run.send()
    run.send("Why?")
    assert run.states[-1]["search_history"] == [{"query": flight, "status": "ok"}]
    assert run.states[-1]["observations"] == []


def test_standalone_why_can_only_respond(monkeypatch):
    from types import SimpleNamespace
    from app.providers import openai_inference
    from app.schema import Decision, Explanation

    formats = []

    async def parse(**options):
        model = options["text_format"]
        formats.append(model)
        return SimpleNamespace(output_parsed=model(action={"type": "respond", "reply": "Explanation"}))

    monkeypatch.setattr("openai.AsyncOpenAI", lambda **kw: SimpleNamespace(
        responses=SimpleNamespace(parse=parse)))
    with TestClient(create_app(openai_inference("unused", "test", False), simulated_search)) as client:
        for text in ("Paris", " Why?! ", "Why? Try another airport"):
            assert client.post(A, json={"text": text}).status_code == 200
    assert formats == [Decision, Explanation, Decision]


def test_resume_pre_history_thread():
    from app.agent import build_graph, prior_searches
    from langgraph.types import Command

    async def exercise():
        actions = iter([flight, ask, ask, {"type": "respond", "reply": "The lookup timed out."}])

        async def infer(state):
            return {"action": next(actions)}

        async def lookup(query):
            raise TimeoutError

        config = {"configurable": {"thread_id": str(uuid4())}}
        graph = build_graph(infer, lookup)
        await graph.ainvoke({"messages": [], "observations": [], "attempts": 0, "error": None}, config)
        result = await graph.ainvoke(Command(resume="Anytime"), config)
        old = {k: v for k, v in result.items() if k != "search_history"}
        history = await prior_searches(graph, config, old)
        assert history[0]["status"] == "timeout"
        result = await graph.ainvoke(Command(resume={"text": "Why?", "history": history}), config)
        assert result["search_history"] == history
        assert result["messages"][-2]["content"] == "Why?"

    asyncio.run(exercise())


def test_flexible_retry_moves_both_dates_equally():
    run = Run(flight, dict(flight, departure="2027-04-09", return_date="2027-04-14"),
              done, results=[])
    run.send("Nearby dates are fine")
    assert run.calls[1]["return_date"] == "2027-04-12"
    assert run.states[2]["observations"][-1]["query"] == run.calls[1]


def test_direct_answer_cannot_add_another_question():
    from app.schema import Explanation
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Explanation(action={"type": "respond", "reply": "The request timed out. Try again?"})
