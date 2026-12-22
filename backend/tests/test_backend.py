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
alternative = dict(flight, destination="HND")
ask = dict(type="ask_user", question="Dates?")
done = dict(type="finish", reply="Ready")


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
            if results is not None:
                return results
            return [dict(row, id=len(self.calls)) for row in await simulated_search(query)]

        self.client = TestClient(create_app(infer, lookup))

    def send(self, text="Tokyo", path=A, status=200):
        response = self.client.post(path, json={"text": text})
        assert response.status_code == status, response.text
        return response.json()


def test_resume_and_isolation():
    run = Run(ask, done, flight, dict(done, scope="flight"))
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
    run = Run(flight, hotel, alternative, done, may, done)
    assert run.send()["comparison"] is not None
    assert run.calls == [flight, hotel, alternative] and len(run.states) == 4
    for i in range(1, 4):
        assert run.states[i]["observations"][-1]["results"][0]["id"] == i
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
    assert response["status"] == "needs_input" and response["comparison"] is None
    assert "?" in response["text"]
    assert run.states[1]["observations"][0]["status"] == status
    assert "secret" not in str((run.states, response))


def test_bounds():
    run = Run(*(dict(alternative, adults=i+1) for i in range(8)), done)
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


def test_only_flight_and_hotel_search_actions():
    run = Run(dict(type="search_attractions", destination="Tokyo", query="museums"), done)
    run.send()
    assert run.states[1]["correction"] and not run.calls


def test_provider_contract(monkeypatch):
    assert parameters(flight) == dict(engine="google_flights", departure_id="MEL",
        arrival_id="NRT", type=1, outbound_date="2027-04-10", return_date="2027-04-13",
        currency="AUD", adults=2)
    one_way = parameters(dict(flight, return_date=None))
    assert one_way["type"] == 2 and "return_date" not in one_way
    assert parameters(hotel) == dict(engine="google_hotels", q="Tokyo", adults=2,
        currency="AUD", check_in_date="2027-04-10", check_out_date="2027-04-13")
    assert parameters(alternative)["arrival_id"] == "HND"
    with pytest.raises(ValueError):
        parameters(dict(hotel, rooms=2))
    with pytest.raises(ValueError):
        normalize("google", {"error": "failure"})
    assert normalize("google_hotels", {"properties": []}) == []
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


@pytest.mark.parametrize("payload", [None, {"result": {"properties": [{"name": "Inn"}]}},
                                     {"result": '{"properties":[{"name":"Inn"}]}' }])
def test_mcp_adapter(monkeypatch, payload):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from langchain_mcp_adapters.client import MultiServerMCPClient
    from app.providers import serp_search

    async def call_tool(name, args):
        assert name == "search" and args == {"params": parameters(hotel)}
        return SimpleNamespace(isError=False, structuredContent=payload, content=[
            SimpleNamespace(text='{"properties":[{"name":"Inn","unused":1}]}')])

    @asynccontextmanager
    async def session(self, name):
        assert name == "serp"
        yield SimpleNamespace(call_tool=call_tool)

    monkeypatch.setattr(MultiServerMCPClient, "session", session)
    assert asyncio.run(serp_search("example")(hotel))[0]["name"] == "Inn"


def test_evaluation_checks_routes_and_dates():
    from evaluate import check

    result = {
        "observations": [{"query": q, "status": "ok"} for q in (flight, hotel, alternative)],
        "decision": done,
    }
    assert check("M3", 0, result) == []
    assert check("M4", 1, result) == ["flight route or dates", "stay", "flight route or dates"]
    assert "categories" in check("M7", 0, result)
    result["observations"][0]["status"] = "empty"
    result["observations"][1]["status"] = "timeout"
    result["observations"][2]["status"] = "empty"
    assert "expected clarification" in check("M6", 0, result)
    result["__interrupt__"] = ["Retry?"]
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


@pytest.mark.parametrize("text,wrong,correct,scope", [
    ("Find flights under this budget", hotel, flight, "flight"),
    ("Find accommodation in Tokyo", flight, hotel, "accommodation"),
    ("Hotels under AUD 600", dict(ask, question="Which airport?"), hotel, "accommodation"),
    ("Flights to Tokyo", dict(ask, question="How many hotel rooms?"), flight, "flight"),
])
def test_only_requested_product(text, wrong, correct, scope):
    run = Run(wrong, correct, done)
    reply = run.send(text)
    assert run.calls == [correct]
    assert reply["comparison"]["scope"] == scope
    assert reply["status"] == "complete"


def test_product_scope_survives_pause_and_can_switch():
    run = Run(ask, flight, done, hotel, done, flight, hotel, done)
    assert run.send("Find flights")["status"] == "needs_input"
    assert run.send("10–13 April")["comparison"]["scope"] == "flight"
    assert run.send("Now find accommodation")["comparison"]["scope"] == "accommodation"
    assert run.send("Compare both flights and hotels")["comparison"]["scope"] == "both"


def test_reuse_exact_budget_on_narrower_followup():
    budget = dict(amount=500000, currency="JPY", basis="per_person")
    run = Run(dict(flight, currency="JPY"), dict(done, budget=budget),
              dict(hotel, currency="JPY"), dict(done, budget=dict(budget, basis="total")))
    run.send("Round-trip flights to Tokyo for two adults, ¥500,000 per person")
    reply = run.send("Find accommodation under this budget")
    assert reply["comparison"]["budget"] == budget
    assert reply["comparison"]["scope"] == "accommodation"


def test_over_budget_then_raise_limit():
    quote = [{"price": 358620, "legs": [{"origin": "HND", "destination": "CDG"}]}]
    query = dict(flight, currency="JPY", origin="HND", destination="CDG")
    cap = dict(amount=200000, basis="total", currency="JPY")
    run = Run(query, dict(done, budget=cap), query, dict(done, budget=dict(cap, amount=360000)),
              results=quote)
    first = run.send("Return flights to Paris, ¥200,000 total")
    assert first["comparison"] is None and first["status"] == "needs_input"
    assert "¥358,620 total" in first["text"] and "¥200,000 total" in first["text"]
    assert "?" in first["text"] and "hotel" not in first["text"]
    next_reply = run.send("Raise it to ¥360,000 total")
    assert run.states[2]["last_budget"] == cap
    assert run.states[2]["messages"][-2]["content"] == first["text"]
    assert next_reply["status"] == "complete"
    assert next_reply["comparison"]["scope"] == "flight"
    assert next_reply["comparison"]["cheapest"] == 358620


def test_combination_must_fit_and_exact_cap_is_allowed():
    cap = dict(amount=900, basis="per_person", currency="AUD")
    run = Run(flight, hotel, dict(done, budget=cap), flight, hotel,
              dict(done, budget=dict(cap, amount=980)))
    first = run.send("Flights and hotels for two, AUD 900 each")
    assert first["status"] == "needs_input" and first["comparison"] is None
    assert "AUD 980 per person" in first["text"] and "AUD 900 per person" in first["text"]
    assert run.send("AUD 980 each")["comparison"]["pairs"][0]["total"] == 1960


def test_no_price_or_incompatible_dates_asks_before_finishing():
    for run, msg in [(Run(hotel, done, results=[{"name": "Unpriced"}]), "Hotels in Tokyo"),
                     (Run(flight, dict(hotel, check_in="2027-04-11"), done), "Flights and hotels")]:
        reply = run.send(msg)
        assert reply["status"] == "needs_input" and reply["comparison"] is None
        assert reply["text"].endswith("?")


def test_date_retry_keeps_budget_even_when_model_drops_it():
    cap = dict(amount=100, basis="total", currency="AUD")
    run = Run(flight, dict(done, budget=cap),
              dict(flight, departure="2027-04-11", return_date="2027-04-14"), done)
    assert run.send("Round-trip flights under AUD 100 total")["status"] == "needs_input"
    reply = run.send("Yes, try nearby dates")
    assert reply["status"] == "needs_input" and reply["comparison"] is None
    assert "AUD 100 total" in reply["text"]


ROME = "Tokyo to Rome, flight 4–11 July, two adults,around 200000 yen budget"
rome_flight = dict(flight, origin="HND", destination="FCO", currency="JPY",
                   departure="2027-07-04", return_date="2027-07-11")
rome_finish = dict(done, budget=dict(amount=200000, currency="JPY", basis="total"))


@pytest.mark.parametrize("answer,expected_date,basis", [
    ("Round trip, per person", "2027-07-11", "per_person"),
    ("One way for both of us", None, "total"),
    ("Return, total", "2027-07-11", "total"),
])
def test_rome_budget_before_lookup(answer, expected_date, basis):
    run = Run(rome_flight, rome_finish)
    prompt = run.send(ROME)
    assert prompt["status"] == "needs_input" and prompt["comparison"] is None
    assert "round trip" in prompt["text"] and "one way" in prompt["text"]
    assert "per person" in prompt["text"] and not run.calls and not run.states
    result = run.send(answer)
    assert result["status"] == "complete"
    assert run.calls == [dict(rome_flight, return_date=expected_date)]
    assert result["comparison"]["budget"]["basis"] == basis
    assert result["comparison"]["scope"] == "flight"


def test_rome_clarifies_only_missing_detail():
    run = Run(rome_flight, rome_finish)
    first = run.send(ROME)
    assert first["status"] == "needs_input"
    second = run.send("Round trip")
    assert second["status"] == "needs_input"
    assert "per person" in second["text"] and "one way" not in second["text"]
    assert not run.calls
    assert run.send("per person")["comparison"]["limit"] == 400000


def test_explicit_one_way_never_searches_a_return_or_asks_again():
    run = Run(rome_flight, rome_finish, rome_flight, rome_finish)
    assert run.send(ROME + ", one-way, total")["status"] == "complete"
    assert run.send("Raise my budget to ¥240,000")["status"] == "complete"
    assert all(q["return_date"] is None for q in run.calls)
