import json
from contextvars import ContextVar
from datetime import date

from pydantic_core import from_json

from .prompt import instructions
from .schema import Decision, Explanation, SearchError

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
                   ("goal", "objective", "preferences", "messages", "observations",
                    "search_history", "itinerary", "correction")}
        explain = is_explanation(state["messages"])
        prompt = instructions(date.today(), simulated)
        if explain:
            prompt += ("\nOnly explain the preceding exchange. State what is known from the last "
                       "search and admit any unknown cause. Use one or two declarative sentences. Do not ask a question or restart planning.")
        options = dict(
            model=model, store=False, text_format=Explanation if explain else Decision,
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
                if text and text != previous:
                    queue.put_nowait({"preview": f"[Simulated search] {text}" if simulated else text})
                    previous = text
            parsed = (await stream.get_final_response()).output_parsed
            return parsed.model_dump() if parsed else None
    return infer


async def simulated_search(query):
    example = {
        "search_flights": {"airline": "Example Air", "party_total": 1600},
        "search_hotels": {"name": "Example Hotel", "nightly": 180},
        "search_attractions": {"title": "Example city museum"},
    }[query["type"]]
    return [{"simulated": True, **example}]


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
    if q["type"] == "search_attractions":
        return dict(engine="google", q=f'{q["destination"]} {q["query"]}')
    raise ValueError("Unsupported action")


def normalize(engine, data):
    if not isinstance(data, dict) or data.get("error"):
        raise SearchError("rejected")
    keys, fields = {
        "google_flights": (["best_flights", "other_flights"], ["price", "total_duration", "flights"]),
        "google_hotels": (["properties"], ["name", "rate_per_night", "total_rate", "overall_rating"]),
        "google": (["organic_results"], ["title", "snippet", "link"]),
    }[engine]
    if not any(k in data for k in keys):
        raise SearchError("format")
    rows = [row for key in keys for row in data.get(key, [])]
    results = []
    for row in rows[:5]:
        item = {field: row[field] for field in fields if field in row}
        if "flights" in item:
            item["flights"] = [
                {k: leg.get(k) for k in ("airline", "departure_airport", "arrival_airport")}
                for leg in item["flights"]
            ]
        results.append(item)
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
