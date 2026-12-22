import json
from contextvars import ContextVar
from datetime import date

from pydantic_core import from_json

from .prompt import instructions
from .schema import Explanation, SearchError
from .scope import decision_schema

events = ContextVar("events", default=None)


def is_explanation(messages):
    # Restrict only standalone follow-ups. Compound requests can still use tools.
    if len(messages) < 2:
        return False
    latest = " ".join(messages[-1]["content"].casefold().split()).rstrip(" ?!.")
    return latest in {
        "why", "why though", "how come", "wdym", "what do you mean",
        "what happened", "why is that", "why unavailable", "can you explain",
        "wdym currently unavailable", "what do you mean by unavailable",
    }


def openai_inference(key, model, simulated):
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=key, max_retries=0, timeout=40)

    async def infer(state):
        context = {k: state.get(k) for k in
                   ("goal", "scope", "fare_type", "flight_basis", "objective", "preferences", "messages", "observations",
                    "search_history", "correction", "last_budget")}
        # Keep photo URLs and full route details out of each repeated inference.
        context["observations"] = [
            {**obs, "results": [{k: v for k, v in row.items() if k not in ("images", "originals")}
                                for row in obs.get("results", [])[:5]]}
            for obs in state.get("observations", [])
        ]
        explain = is_explanation(state["messages"])
        prompt = instructions(date.today(), simulated)
        if state.get("scope") in ("flight", "accommodation"):
            prompt += f"\nThis is a {state['scope']}-only request. Never ask about the other category."
        if explain:
            prompt += ("\nOnly explain the preceding exchange. State what is known from the last "
                       "search and admit any unknown cause. Use one or two declarative sentences. Do not ask a question or restart planning.")
        options = dict(
            model=model, store=False, text_format=Explanation if explain else decision_schema(state.get("scope")),
            instructions=prompt,
            input=json.dumps(context, ensure_ascii=False),
        )
        queue = events.get()
        if queue is None:
            parsed = (await client.responses.parse(**options)).output_parsed
            return parsed.model_dump() if parsed else None
        previous = ""
        async with client.responses.stream(**options) as stream:
            async for event in stream:
                if event.type != "response.output_text.delta":
                    continue
                try:
                    action = from_json(event.snapshot, allow_partial="trailing-strings").get("action", {})
                except ValueError:
                    continue
                text = action.get("reply") or action.get("question")
                # Search responses use a server-calculated comparison after validation.
                if action.get("type") == "ask_user" and state.get("scope"):
                    # Do not stream a question until the scope validator accepts it.
                    continue
                if state.get("observations") and action.get("type") != "ask_user":
                    continue
                if text and text != previous:
                    queue.put_nowait({"preview": f"[Simulated search] {text}" if simulated else text})
                    previous = text
            parsed = (await stream.get_final_response()).output_parsed
            return parsed.model_dump() if parsed else None
    return infer


async def simulated_search(query):
    if query["type"] == "search_hotels":
        return [{"simulated": True, "name": name, "nightly": nightly, "images": []}
                for name, nightly in [("Example Lodge", 120), ("Example Hotel", 180),
                                      ("Example Suites", 240)]]
    return [{"simulated": True, "price": cost * query["adults"], "minutes": minutes,
             "legs": [{"origin": query["origin"], "destination": query["destination"],
                       "airline": airline, "minutes": minutes}], "layovers": []}
            for airline, cost, minutes in [("Example Air", 800, 620), ("Demo Airways", 940, 580)]]


def parameters(q):
    if q["type"] == "search_flights":
        params = dict(engine="google_flights", departure_id=q["origin"],
                      arrival_id=q["destination"], outbound_date=q["departure"],
                      adults=q["adults"], currency=q["currency"], type=2)
        if q["return_date"]:
            params.update(type=1, return_date=q["return_date"])
        return params
    if q["type"] == "search_hotels":
        if q["rooms"] != 1:
            raise SearchError("rooms")
        return dict(engine="google_hotels", q=q["destination"], adults=q["adults"],
                    currency=q["currency"], check_in_date=q["check_in"],
                    check_out_date=q["check_out"])
    raise ValueError("Unsupported action")


def normalize(engine, data):
    if not isinstance(data, dict) or data.get("error"):
        raise SearchError("rejected")
    keys = {"google_flights": ["best_flights", "other_flights"],
            "google_hotels": ["properties"]}[engine]
    if not any(isinstance(data.get(k), list) for k in keys):
        raise SearchError("format")
    results = []
    for row in [r for key in keys for r in (data.get(key) or [])][:30]:
        if not isinstance(row, dict):
            continue
        if engine == "google_hotels":
            images, originals = [], []
            for photo in (row.get("images") or [])[:5]:
                url = photo.get("thumbnail") or photo.get("original_image")
                if isinstance(url, str) and url.startswith("https://"):
                    images.append(url)
                    original = photo.get("original_image")
                    originals.append(original if isinstance(original, str) and original.startswith("https://") else url)
            total = row.get("total_rate") or {}
            results.append(dict(name=row.get("name"), rating=row.get("overall_rating"),
                                reviews=row.get("reviews"), images=images, originals=originals,
                                nightly=(row.get("rate_per_night") or {}).get("extracted_lowest"),
                                price=total.get("extracted_after_taxes_fees") or total.get("extracted_lowest")))
        else:
            legs = []
            for leg in row.get("flights", []):
                start = leg.get("departure_airport") or {}
                end = leg.get("arrival_airport") or {}
                legs.append(dict(origin=start.get("id"), destination=end.get("id"),
                                 departure=start.get("time"), arrival=end.get("time"),
                                 airline=leg.get("airline"), number=leg.get("flight_number"),
                                 minutes=leg.get("duration")))
            results.append(dict(price=row.get("price"), minutes=row.get("total_duration"),
                                legs=legs, layovers=[{"airport": stop.get("id"),
                                                      "minutes": stop.get("duration")}
                                                     for stop in row.get("layovers") or []]))
    return results


def serp_search(key):
    from langchain_mcp_adapters.client import MultiServerMCPClient

    client = MultiServerMCPClient({"serp": {
        "transport": "streamable_http", "url": "https://mcp.serpapi.com/mcp",
        "headers": {"Authorization": f"Bearer {key}"},
    }})

    async def search(query):
        params = parameters(query)
        async with client.session("serp") as session:
            result = await session.call_tool("search", {"params": params})
        if result.isError:
            raise SearchError("rejected")
        data = result.structuredContent or {}
        data = data.get("result", data)
        if isinstance(data, str):
            data = json.loads(data)
        if not data:
            data = json.loads(result.content[0].text)
        return normalize(params["engine"], data)
    return search
