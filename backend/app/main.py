import asyncio
import json
import os
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from langgraph.types import Command

from . import storage
from .agent import build_graph, new_turn, prior_searches
from .providers import events, openai_inference, serp_search, simulated_search
from .schema import Message, Response

LABELS = {"search_flights": "Searching flights…", "search_hotels": "Checking accommodation…",
          "search_attractions": "Finding places to visit…"}


def create_app(infer=None, lookup=None):
    simulated = lookup is None and not os.getenv("SERPAPI_API_KEY")
    if lookup is None:
        lookup = simulated_search if simulated else serp_search(os.environ["SERPAPI_API_KEY"])
    if infer is None and os.getenv("OPENAI_API_KEY"):
        infer = openai_inference(os.environ["OPENAI_API_KEY"],
                                 os.getenv("OPENAI_MODEL", "gpt-4.1-mini"), simulated)
    app = FastAPI(title="Tripilot", lifespan=storage.lifespan)
    app.include_router(storage.router)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if request.method == "POST" and request.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "JSON required"}, status_code=415)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        return JSONResponse({"detail": "Invalid input"}, status_code=422)

    @app.get("/health")
    async def health():
        async with await storage.connect() as db:
            await db.execute("SELECT 1")
        return {"ok": True}

    async def run(user, trip_id, message, queue=None):
        async def search(query):
            if queue is not None:
                queue.put_nowait({"progress": LABELS[query["type"]]})
            return await lookup(query)

        config = {"configurable": {"thread_id": str(trip_id)}, "recursion_limit": 24}
        async with storage.turn(user, trip_id, message.text) as (saver, save):
            graph = build_graph(infer, search, saver)
            snapshot = await graph.aget_state(config)
            recovered = await prior_searches(graph, config, snapshot.values)
            if snapshot.interrupts:
                request = Command(resume={"text": message.text, "history": recovered}
                                  if recovered else message.text)
            else:
                request = new_turn(snapshot.values.get("messages", []), message.text, snapshot.values)
                if recovered:
                    request["search_history"] = recovered
                if not snapshot.values:
                    request["goal"] = message.text
            result = await graph.ainvoke(request, config)
            if result.get("error"):
                raise HTTPException(503, result["error"])
            pauses = result.get("__interrupt__")
            text = pauses[0].value if pauses else result["decision"]["reply"]
            reply = Response(status="needs_input" if pauses else "complete",
                             text=f"[Simulated search] {text}" if simulated else text,
                             itinerary=result.get("itinerary") if pauses else result["decision"].get("itinerary"),
                             simulated=simulated)
            await save(reply.model_dump(mode="json"))
        return reply

    async def stream(user, trip_id, message):
        queue = asyncio.Queue()

        async def produce():
            events.set(queue)
            try:
                reply = await run(user, trip_id, message, queue)
                queue.put_nowait({"result": reply.model_dump(mode="json")})
            except HTTPException as exc:
                queue.put_nowait({"error": exc.detail})
            except Exception:
                queue.put_nowait({"error": "Unable to complete this message"})

        task = asyncio.create_task(produce())
        try:
            yield '{"progress":"Planning…"}\n'
            while True:
                item = await queue.get()
                yield json.dumps(item) + "\n"
                if "error" in item or "result" in item:
                    break
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    @app.post("/trips/{trip_id}/messages")
    async def send(trip_id: UUID, message: Message, request: Request,
                   user=Depends(storage.current_user)):
        if infer is None:
            raise HTTPException(503, "Set OPENAI_API_KEY to enable chat")
        if "application/x-ndjson" in request.headers.get("accept", ""):
            return StreamingResponse(stream(user, trip_id, message),
                                     media_type="application/x-ndjson",
                                     headers={"X-Accel-Buffering": "no"})
        return await run(user, trip_id, message)

    return app


app = create_app()
