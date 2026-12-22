# Tripilot backend implementation plan

## One decision per iteration

Use a single LangGraph StateGraph. Each visit to `decide` makes one structured OpenAI call. Python validates the result with Pydantic and a conditional edge selects the next node. The edges back to `decide` implement the loop. One chat message may require several iterations.

```mermaid
flowchart TD
    START --> decide
    decide -->|search_flights, search_hotels, search_attractions| search
    search -->|results or error| decide
    decide -->|ask_user| ask_user
    ask_user -->|after resume| decide
    decide -->|finish| END
```

- `decide(state)` reads the goal, conversation, current itinerary and relevant search results. Return a validated decision and increment the inference count. For `finish`, also append the assistant answer and save any revised itinerary. Route directly to END.
- `search(state)` dispatches one validated request through a fixed mapping to SerpApi MCP tools. Use Google Flights, Google Hotels and Google Search respectively. Return a compact observation with the query, results, source and any error. Keep provider-specific argument translation in separate Python functions. Split out graph nodes if providers later need different routing or retry policies.
- `ask_user(state)` calls `interrupt(question)`. On resume, append the question and reply to the conversation once, reset the per-message counters and return to `decide`. Keep inference and external calls outside this node because it restarts on resume.

## Data contracts

Use a TypedDict for graph state. Keep the original goal, ordered messages, latest decision, observations, current itinerary and per-message counters. Append messages and observations with reducers. Replace the latest decision and counters. Treat later user corrections as authoritative and exclude stale results from planning.

Use a Pydantic wrapper with a discriminated union under `action`. Forbid unexpected fields. Example model response for a one-way search

```json
{
  "action": {
    "type": "search_flights",
    "origin": "MEL",
    "destination": "NRT",
    "departure": "2027-04-10",
    "return_date": null,
    "adults": 1,
    "currency": "AUD"
  }
}
```

| Action type | Required payload |
| --- | --- |
| search_flights | Airport codes, departure, nullable return date, adults, currency |
| search_hotels | Destination, check-in, check-out, adults, rooms, currency |
| search_attractions | Destination and search query |
| ask_user | Question text |
| finish | Reply text and nullable day-by-day itinerary |

Validate date order, positive counts and consistency with confirmed user constraints before calling a provider. Never dispatch an arbitrary tool name. Check the generated schema against the chosen OpenAI model before connecting live search.

## Chat lifecycle

Proposed FastAPI endpoint `POST /trips/{trip_id}/messages` accepts `{"text":"..."}` and returns `{"status":"needs_input","text":"..."}` or `{"status":"complete","text":"..."}`. The existing ChatClient can return the text in both cases.

Compile once with a checkpointer. For a local prototype use the trip ID as the thread ID. Serialize requests per trip. Inspect the thread for a pending interrupt before invoking the graph.

- New or completed thread — append the new user message, initialize the goal on the first turn and reset counters. Keep prior context for revisions.
- Paused thread — invoke with `Command(resume=text)` on the same thread. Let the resumed node record the reply.
- Interrupt — return the question immediately and release the HTTP request.
- END — return the saved assistant answer. The thread remains available for follow-ups.

Start with an in-memory checkpointer for tests. Use durable storage for restart recovery and enforce trip ownership before multi-user deployment.

## Implementation sequence and acceptance tests

1. Write fixtures for missing dates, a complete request, corrected dates, provider failure and two independent trips. Specify expected routes and forbidden calls.
2. Build schemas and the three nodes with scripted decisions and mock search adapters. Verify an ask, resume, search and finish sequence takes three model decisions and one search. Verify finish alone takes one decision.
3. Add bounds. Start with eight model calls per user message and a separate graph recursion limit as a fallback. Count invalid outputs, allow one correction and block repeated identical searches within the turn. On exhaustion return a clear partial result or error without another inference. Apply provider timeouts and distinguish unavailable results from empty results.
4. Add FastAPI and the React adapter. Verify pause and resume across HTTP requests, trip isolation and revisions after completion.
5. Connect OpenAI, then enable the three SerpApi tools through LangChain MCP Adapters one at a time. Compare tool arguments and call counts against fixtures. Verify that unavailable prices are never presented as confirmed.
6. Add the local budget calculator from the specification, durable checkpoints and streaming after the basic loop works. Test currency consistency and totals in Python.

References include the [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api) and [interrupt and resume semantics](https://docs.langchain.com/oss/python/langgraph/interrupts).
