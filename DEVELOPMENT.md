# Tripilot development guide

Start with the [Docker quickstart](README.md#quickstart).

Nginx serves the frontend and forwards `/api/` requests to FastAPI. Only the web port is published, on loopback. Set `TRIPILOT_PORT` in the root `.env` to change the port. PostgreSQL 17 stores accounts, sessions, conversations, itineraries and LangGraph checkpoints in the named `tripilot_data` volume. The root `.env` password initializes a fresh volume. Keep it across restarts.

Use `docker compose stop` to pause and `docker compose start` to resume. Rebuild after code changes. `docker compose down` preserves the data volume. Adding `-v` deletes the saved data.

## Accounts and chat

- POST JSON to `/api/auth/register` or `/api/auth/login` with email and password. Passwords use Argon2id. The server sets an HTTP-only, SameSite Strict session cookie and stores the token digest. Sessions expire after seven days. POST an empty JSON object to `/api/auth/logout` to revoke the current session.
- GET `/api/auth/me` returns the signed-in email. GET `/api/trips` restores that account's trips and messages. Each trip has a UUID and a single owner. The first successful turn creates a trip. A database row lock serializes turns on the same trip.
- POST `{"text":"Plan a trip to Tokyo"}` to `/api/trips/{uuid}/messages`. The JSON response includes `status` (needs_input or complete), `text`, `comparison` and `simulated`. Reply to the same UUID to resume or revise the plan.
- Set `Accept: application/x-ndjson` for live progress and preview records. The final record contains `result` after commit, or `error` on failure. Previews are provisional. Only committed turns appear in history. Chat input is limited to 4000 characters.
- The default setup targets local development. For public deployment, configure TLS, set `COOKIE_SECURE=true`, restrict registration and provider spending, and plan database backups. Email verification and password recovery are not implemented. Hotel lookup supports one room. Check generated prices and totals independently.

## Development and tests

Run the complete test suite against the Compose database with the stack running. The PostgreSQL tests use an isolated temporary schema and scripted model responses.

```sh
docker compose run --rm --no-deps -e TRIPILOT_TEST_DB=1 \
  -v "$PWD/backend/tests:/srv/tests:ro" -v "$PWD/backend/evaluate.py:/srv/evaluate.py:ro" \
  api python -m pytest -q -p no:cacheprovider tests
```

For native development, use Python 3.11, uv and a separate local PostgreSQL database. Set `DATABASE_URL` in `backend/.env` to a database where the app can create tables. Compose overrides this variable to use its internal database. Run from the repository root.

```sh
cd backend
uv venv --python 3.11
uv pip install -r requirements.txt
.venv/bin/python -m pytest -q
.venv/bin/python -m uvicorn app.main:app --env-file .env
```

In another terminal run `cd frontend && npm ci && npm run dev` with Node.js 24. Vite proxies requests to port 8000. The native server exposes the API without the `/api` prefix. Run `npm run lint` and `npm run build` inside `frontend/` for frontend checks.

### Evaluating the agent

Run these from `backend/`. Each command uses the configured OpenAI model and can incur charges. The first two force simulated search even if SerpApi is configured. The last uses the hosted SerpApi MCP server for a synthetic Tokyo trip.

```sh
.venv/bin/python evaluate.py
.venv/bin/python evaluate.py --trials 5 > mock-eval.log
.venv/bin/python evaluate.py --live > live-eval.log
```

The runner prints one JSON record per turn and a final trial count. Exit code 1 indicates failed automated checks. Review the replies separately for factual accuracy, prices and feasibility. See [evaluation results](backend/Evaluation.md#observed-results).
