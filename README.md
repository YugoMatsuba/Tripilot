# Tripilot

**Flights & stays on a budget.** Tripilot helps travelers decide which flights and accommodation to book. Ask for either one or compare both together. Give it a spending limit to see what fits, or leave the budget open to explore prices. Tripilot compares quotes and leaves booking to you.

## Demo

> Find round-trip flights from Osaka to Melbourne and accommodation for two adults. Depart 4 July and return 11 July 2027. Our combined flight and hotel budget is ¥300,000 per person.

![Tripilot showing Osaka to Melbourne flights alongside hotel photos, with Scoot and ibis Melbourne Central selected](docs/images/tripilot-demo.png)

The chat highlights the **cheapest compatible pair** at ¥132,218 per person. The purple bar tracks **your selection**. Here, Scoot and ibis Melbourne Central cost ¥157,716.50 per person. The flight arrives on 5 July, so the stay covers six nights.

## Quickstart

With Docker Compose installed, run these commands from the repository root on first setup.

```sh
(umask 077; test -f .env || printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)" > .env)
cp -n backend/.env.example backend/.env
```

Set `OPENAI_API_KEY` in `backend/.env`. Add `SERPAPI_API_KEY` for live searches or leave it blank for simulated results. Model and live search calls may incur charges.

```sh
docker compose up -d --build --wait
```

Open [Tripilot](http://127.0.0.1:8080) and create an account. The PostgreSQL volume survives restarts. **`docker compose down -v` deletes saved data.**

## How the agent works

The React client sends each message to FastAPI, which runs a [LangGraph workflow](backend/app/agent.py) and streams progress and results back to the browser. The agent’s goal is to find priced options that fit the requested dates, party size and budget. If it cannot find a match, it asks which constraint the traveler wants to change.

```mermaid
flowchart TD
    Start([New message]) --> D["decide · Choose and validate one action"]
    D -->|Search flights or hotels| S["search · Query SerpApi MCP or simulator"]
    S -->|Results, empty response or failure| D
    D -->|Invalid output, one retry| D
    D -->|Clarification needed| A["ask_user · Save state and pause"]
    A -->|Traveler replies in the same trip| D
    D -->|Respond or finish after searching| C{"Do the quotes meet the constraints?"}
    C -->|No| A
    C -->|Yes| R([Show comparison])
    D -->|Direct answer| T([Reply in chat])
    D -->|Unrecoverable error or limit| E([End turn with error])
```

The graph has three nodes. The comparison check runs inside `decide`.

1. **`decide`** usually makes one OpenAI Responses API call. The [system instructions](backend/app/prompt.py) define the agent’s role. The current trip state supplies the traveler’s goal. The model returns structured JSON with one action and optional updates to the goal, immediate objective or preferences. Python [validates the decision](backend/app/schema.py) and chooses the next node.
2. **`search`** executes one lookup and records the query, outcome and results. The next decision can use the flight’s local arrival date to search for accommodation, try another date within the traveler’s flexibility or finish the comparison.
3. **`ask_user`** pauses with a LangGraph `interrupt()`. A reply in the same trip resumes the graph with `Command(resume=...)` and sends the updated conversation back to `decide`.

## Search tools and MCP

The [Python search adapter](backend/app/providers.py) connects to **SerpApi’s hosted Model Context Protocol (MCP) server** at `https://mcp.serpapi.com/mcp` using LangChain MCP Adapters over Streamable HTTP. The backend authenticates with `SERPAPI_API_KEY` and calls one MCP tool, `search`. Python maps the model’s action to the appropriate engine.

| Agent action | SerpApi engine | Results used by Tripilot |
| --- | --- | --- |
| `search_flights` | `google_flights` | Party fare, outbound legs, airports, duration and layovers |
| `search_hotels` | `google_hotels` | Property name, stay or nightly price, rating, reviews and photos |

With no SerpApi key, the backend uses simulated search results. The agent still calls OpenAI, so this mode requires an OpenAI key.

## Guardrails

| Situation | What Tripilot does |
| --- | --- |
| Only flights or only accommodation requested | [Restricts the available actions](backend/app/scope.py) to the requested search category and tells the model to skip questions about the other one. |
| Ambiguous flight-only budget | Asks whether the amount covers a one-way or round-trip fare and whether it applies per person or to the whole party when unclear. Python can ask before calling the model. |
| Invalid or conflicting inputs | Validates dates, adult counts and code formats. An assumed preference cannot overwrite a confirmed one. Invalid model output gets one correction attempt. |
| Repeated or failed searches | Skips identical queries within a turn. An empty result allows a different query. A timeout or unavailable provider blocks further lookups in that category for the turn. |
| No compatible or affordable option | Pauses for clarification before showing a comparison. A failed lookup prompts a retry because it gives no evidence that flights or rooms are sold out. |
| Runaway loop | Limits each user message to eight model attempts, including corrections. The graph allows up to 45 seconds per inference and 40 seconds per lookup. |

### How prices are checked

[Python calculates the comparison](backend/app/comparison.py) from search results. It matches currency and party size, aligns check-in with flight arrival when available and checks round-trip stays against the return date. Selecting a different flight updates the compatible stays.

- **Per-person budget** — Tripilot compares the party cost against the limit multiplied by the adult count. It displays the average cost and remaining budget per adult.
- **Total budget** — Tripilot compares the full party cost directly against the stated limit.
- **No budget** — Tripilot can still search and show prices without applying a spending limit.

Hotel totals based on nightly rates are estimates. Round-trip fares show the outbound schedule only. Verify prices and return times before booking.

## Context and memory

**What survives a restart?** Each trip ID identifies a LangGraph thread. PostgreSQL commits the graph checkpoints and visible chat turn together when the agent answers or pauses. Reopening a trip restores its latest checkpoint. A new trip starts independently.

**What does the model see?** For every inference, Tripilot [rebuilds the context](backend/app/providers.py) from the full trip conversation, goal, objective, preferences, search scope, fare details, previous budget and validation feedback. It includes up to five results per current lookup without photo URLs. Across turns, it carries forward up to 16 query and outcome summaries. Prices mentioned in earlier messages may be stale.

## Evaluating the agent

See the [development guide](DEVELOPMENT.md#evaluating-the-agent) for test commands, [evaluation results](backend/Evaluation.md) for scoring, and [the Paris case study](reflection1.md) for an example of improving the loop.
