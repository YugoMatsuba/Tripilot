# Tripilot

Tripilot is a conversational travel planner built with React, FastAPI, LangGraph and PostgreSQL. It searches flights, hotels and attractions and builds a day-by-day itinerary you can revise in chat.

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

## Agent loop

Each [LangGraph decision](backend/app/agent.py) uses one OpenAI call. The model returns a structured action and optional state updates. Python validates them and routes the action.

- **Search** — Query SerpApi through MCP, add the result or failure to the current turn, then decide again.
- **Ask** — Pause for clarification and resume when the user replies.
- **Respond or finish** — Answer a question or deliver a plan, then end the turn.

The loop allows up to eight model calls per user message.

## Context and memory

**PostgreSQL stores state per trip.** Each trip ID identifies a LangGraph thread. The app commits the graph checkpoints and visible chat turn together when it answers or pauses. Returning to that trip restores the latest checkpoint. A new trip starts independently.

**Tripilot rebuilds [model context](backend/app/providers.py) for every call.** It sends the full conversation, goal, current objective, preferences, itinerary, current search results and any validation feedback. Across turns, it carries forward up to 16 search summaries without the result payloads. Previous prices in chat may be stale.

## Evaluating the agent

See the [development guide](DEVELOPMENT.md#evaluating-the-agent) for test commands, [evaluation results](backend/Evaluation.md) for scoring, and [the Paris case study](reflection1.md) for an example of improving the loop.
