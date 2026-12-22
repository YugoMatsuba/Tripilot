import hashlib
import os
import secrets
from contextlib import asynccontextmanager
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, EmailStr, Field
from starlette.concurrency import run_in_threadpool

from .comparison import clarification, display_reply

router = APIRouter()
hasher = PasswordHasher()
COOKIE = "tripilot_session"
TTL = 7 * 86400

DDL = """
CREATE TABLE IF NOT EXISTS accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text UNIQUE NOT NULL,
    password_hash text NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest bytea PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts ON DELETE CASCADE,
    expires timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS trips (
    id uuid PRIMARY KEY,
    owner uuid NOT NULL REFERENCES accounts ON DELETE CASCADE,
    title text NOT NULL,
    updated timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS trips_owner ON trips(owner, updated DESC);
CREATE TABLE IF NOT EXISTS turns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    trip_id uuid NOT NULL REFERENCES trips ON DELETE CASCADE,
    prompt text NOT NULL,
    reply jsonb NOT NULL,
    sent timestamptz NOT NULL DEFAULT now(),
    received timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS turns_trip ON turns(trip_id, id);
"""


async def connect():
    return await AsyncConnection.connect(os.getenv("DATABASE_URL", ""), autocommit=True,
                                         row_factory=dict_row, prepare_threshold=0)


@asynccontextmanager
async def lifespan(app):
    async with await connect() as db:
        await db.execute(DDL, prepare=False)
        await AsyncPostgresSaver(db).setup()
    yield


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


def digest(token):
    return hashlib.sha256(token.encode()).digest()


async def current_user(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        async with await connect() as db:
            user = await (await db.execute("""
                SELECT accounts.id, email FROM accounts JOIN sessions ON account_id=accounts.id
                WHERE digest=%s AND expires > now()
            """, (digest(token),))).fetchone()
            if user:
                return user
    raise HTTPException(401, "Sign in again")


async def session(db, user, response):
    token = secrets.token_urlsafe(32)
    await db.execute("DELETE FROM sessions WHERE expires <= now()")
    await db.execute("INSERT INTO sessions VALUES (%s, %s, now() + interval '7 days')",
                     (digest(token), user["id"]))
    response.set_cookie(COOKIE, token, max_age=TTL, httponly=True, samesite="strict",
                        secure=os.getenv("COOKIE_SECURE") == "true")
    return {"email": user["email"]}


@router.post("/auth/register")
async def register(data: Credentials, response: Response):
    encoded = await run_in_threadpool(hasher.hash, data.password)
    async with await connect() as db, db.transaction():
        user = await (await db.execute("""
            INSERT INTO accounts(email,password_hash) VALUES (%s,%s)
            ON CONFLICT DO NOTHING RETURNING id,email
        """, (data.email.lower(), encoded))).fetchone()
        if not user:
            raise HTTPException(409, "Email already registered")
        return await session(db, user, response)


@router.post("/auth/login")
async def login(data: Credentials, response: Response):
    async with await connect() as db:
        user = await (await db.execute("SELECT * FROM accounts WHERE email=%s",
                                      (data.email.lower(),))).fetchone()
        if user:
            try:
                await run_in_threadpool(hasher.verify, user["password_hash"], data.password)
                return await session(db, user, response)
            except VerifyMismatchError:
                pass
        else:
            await run_in_threadpool(hasher.hash, data.password)
    raise HTTPException(401, "Incorrect email or password")


@router.post("/auth/logout")
async def logout(request: Request, response: Response):
    async with await connect() as db:
        await db.execute("DELETE FROM sessions WHERE digest=%s",
                         (digest(request.cookies.get(COOKIE, "")),))
    response.delete_cookie(COOKIE)
    return {"ok": True}


@router.get("/auth/me")
async def me(user=Depends(current_user)):
    return {"email": user["email"]}


@router.get("/trips")
async def history(user=Depends(current_user)):
    async with await connect() as db:
        rows = await (await db.execute("""
            SELECT trips.id, title, prompt, reply, sent, received
            FROM trips JOIN turns ON trip_id=trips.id
            WHERE owner=%s ORDER BY updated DESC, trips.id, turns.id
        """, (user["id"],))).fetchall()
    trips = {}
    for row in rows:
        trip = trips.setdefault(row["id"], {"id": row["id"], "title": row["title"],
                                          "dates": "", "messages": []})
        reply = row["reply"]
        # Older clients saved failed comparisons as finished turns.
        question = clarification(reply.get("comparison"))
        if question:
            prefix = "[Simulated search] " if reply.get("simulated") else ""
            reply = {**reply, "text": prefix + question, "comparison": None}
        trip["messages"].extend([
            {"role": "user", "text": row["prompt"], "time": row["sent"]},
            {"role": "assistant", "text": display_reply(reply), "time": row["received"],
             "comparison": reply.get("comparison"),
             "itinerary": reply.get("itinerary") if reply["status"] == "complete" else None},
        ])
    return list(trips.values())


@router.delete("/trips/{trip_id}", status_code=204)
async def delete_trip(trip_id: UUID, user=Depends(current_user)):
    async with await connect() as db, db.transaction():
        # Deleting the owned row locks the trip and cascades to its chat turns.
        deleted = await db.execute("DELETE FROM trips WHERE id=%s AND owner=%s RETURNING id",
                                   (trip_id, user["id"]))
        if not await deleted.fetchone():
            raise HTTPException(404, "Trip unavailable")
        await AsyncPostgresSaver(db).adelete_thread(str(trip_id))


@asynccontextmanager
async def turn(user, trip_id, text):
    async with await connect() as db, db.transaction():
        await db.execute("INSERT INTO trips(id,owner,title) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
                         (trip_id, user["id"], text[:90]))
        owned = await (await db.execute(
            "SELECT id FROM trips WHERE id=%s AND owner=%s FOR UPDATE",
            (trip_id, user["id"]))).fetchone()
        if not owned:
            raise HTTPException(404, "Trip unavailable")

        async def save(reply):
            await db.execute("INSERT INTO turns(trip_id,prompt,reply) VALUES (%s,%s,%s)",
                             (trip_id, text, Jsonb(reply)))
            await db.execute("UPDATE trips SET updated=clock_timestamp() WHERE id=%s", (trip_id,))

        yield AsyncPostgresSaver(db), save
