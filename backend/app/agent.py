import asyncio
from datetime import date
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from pydantic import ValidationError

from .schema import Ask, Decision, Finish, Flight, Respond, SearchError

LIMIT = 8


class State(TypedDict, total=False):
    goal: str
    objective: str | None
    preferences: dict
    search_history: list[dict]
    messages: list[dict]
    observations: list[dict]
    itinerary: list[dict] | None
    decision: dict | None
    attempts: int
    retried: bool
    correction: str | None
    error: str | None


async def prior_searches(graph, config, state):
    """Recover the most recent lookup for pre-history threads on their next turn."""
    if not state or "search_history" in state or state.get("observations"):
        return []
    async for snapshot in graph.aget_state_history(config, limit=24):
        if snapshot.values.get("observations"):
            return [{k: v for k, v in obs.items() if k != "results"}
                    for obs in snapshot.values["observations"]][-16:]
    return []


def new_turn(messages, text, previous=None):
    previous = previous or {}
    # Carry evidence across both normal turns and interrupts, never stale quotes.
    history = [*previous.get("search_history", [])]
    for item in previous.get("observations", []):
        history.append({k: v for k, v in item.items() if k != "results"})
    history = history[-16:]
    return State(messages=[*messages, {"role": "user", "content": text}],
                 search_history=history, objective=None, observations=[],
                 attempts=0, retried=False, correction=None, error=None, decision=None)


def preserve_duration(action, observations):
    """Keep the original round-trip length when substituting for an empty result."""
    if not isinstance(action, Flight) or action.return_date is None:
        return action
    for item in observations:
        query = item["query"]
        if item["status"] == "empty" and query["type"] == "search_flights" and query["return_date"]:
            nights = date.fromisoformat(query["return_date"]) - date.fromisoformat(query["departure"])
            return action.model_copy(update={"return_date": action.departure + nights})
    return action


def build_graph(infer, lookup, saver=None):
    async def decide(state: State):
        count = state["attempts"] + 1
        update = State(attempts=count, decision=None)
        try:
            raw = await asyncio.wait_for(infer(state), timeout=45)
            decision = Decision.model_validate(raw)
            action = preserve_duration(decision.action, state["observations"])
        except ValidationError as exc:
            if state.get("retried") or count == LIMIT:
                return {**update, "error": "Invalid model decision"}
            issues = exc.errors(include_input=False, include_context=False)
            return {**update, "retried": True, "correction": str([(e["loc"], e["msg"]) for e in issues])}

        except Exception:
            return {**update, "error": "Model unavailable"}

        patch = decision.state_update
        if patch:
            if patch.goal:
                update["goal"] = patch.goal
            update["objective"] = patch.objective
            preferences = dict(state.get("preferences", {}))
            for change in patch.preferences:
                current = preferences.get(change.key, {})
                if current.get("source") == "confirmed" and change.source == "assumed":
                    continue
                if change.value is None:
                    preferences.pop(change.key, None)
                else:
                    preferences[change.key] = change.model_dump(exclude={"key"})
            update["preferences"] = preferences

        update["correction"] = None
        update["decision"] = action.model_dump(mode="json")
        if isinstance(action, (Finish, Respond)):
            update["messages"] = [*state["messages"], {"role": "assistant", "content": action.reply}]
            if isinstance(action, Finish) and action.itinerary is not None:
                update["itinerary"] = update["decision"]["itinerary"]
        elif count == LIMIT and not isinstance(action, Ask):
            update["error"] = "Decision limit reached"
        return update

    def route(state: State):
        if state["error"]:
            return END
        if not state["decision"]:
            return "decide"
        return {"finish": END, "respond": END, "ask_user": "ask_user"}.get(state["decision"]["type"], "search")

    async def search(state: State):
        query = state["decision"]
        previous = state["observations"]
        item = {"query": query}
        if any(obs["query"] == query for obs in previous):
            item["status"] = "duplicate"
        elif any(obs["query"]["type"] == query["type"] and
                 obs["status"] in ("timeout", "unavailable") for obs in previous):
            item.update(status="skipped", reason="Earlier technical failure. Continue other tasks or finish.")
        else:
            try:
                results = await asyncio.wait_for(lookup(query), timeout=15)
                item.update(status="ok" if results else "empty", results=results)
            except SearchError as exc:
                item.update(status="unavailable", reason=exc.reason)
            except TimeoutError:
                item.update(status="timeout", reason="Search timed out before results arrived")
            except Exception:
                item.update(status="unavailable", reason="Search service failed. Inventory unknown.")
        return {"observations": [*previous, item]}

    def ask_user(state: State):
        question = state["decision"]["question"]
        answer = interrupt(question)
        if isinstance(answer, dict):
            state = {**state, "search_history": answer["history"]}
            answer = answer["text"]
        return new_turn([*state["messages"], {"role": "assistant", "content": question}], answer, state)

    graph = StateGraph(State)
    graph.add_node("decide", decide)
    graph.add_node("search", search)
    graph.add_node("ask_user", ask_user)
    graph.add_edge(START, "decide")
    graph.add_conditional_edges("decide", route, ["decide", "search", "ask_user", END])
    graph.add_edge("search", "decide")
    graph.add_edge("ask_user", "decide")
    return graph.compile(checkpointer=saver or InMemorySaver())
