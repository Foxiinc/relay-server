"""DragonEgg relay + invite server.

Provides:
  POST   /api/invites       – store encrypted invite, get 6-char code
  GET    /api/invites/{code} – fetch invite by code
  DELETE /api/invites/{code} – remove invite
  WS     /ws                – signaling / data relay (room_id as first msg)
  GET    /health            – liveness probe
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Dict, List

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from .database import Database
from .encryption import ServerEncryption

logger = logging.getLogger("dragonegg")

# ── In-memory relay rooms ────────────────────────────────────────────

rooms: Dict[str, List[WebSocket]] = {}

# ── Global singletons (populated in lifespan) ────────────────────────

db: Database
crypto: ServerEncryption


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global db, crypto
    db = Database()
    await db.init()
    crypto = ServerEncryption()
    logger.info("server ready")

    cleanup = asyncio.create_task(_cleanup_loop())
    yield
    cleanup.cancel()
    await db.close()


app = FastAPI(title="DragonEgg Relay", lifespan=lifespan)


# ── Models ───────────────────────────────────────────────────────────


class InviteCreate(BaseModel):
    payload: str
    ttl: int = 3600


class InviteOut(BaseModel):
    code: str
    payload: str | None = None
    expires_at: str | None = None


# ── REST — invites ───────────────────────────────────────────────────


@app.post("/api/invites", response_model=InviteOut)
async def create_invite(body: InviteCreate):
    encrypted = crypto.encrypt(body.payload.encode())
    code = await db.store_invite(encrypted, body.ttl)
    exp = datetime.now(timezone.utc).timestamp() + body.ttl
    return InviteOut(
        code=code,
        expires_at=datetime.fromtimestamp(exp, timezone.utc).isoformat(),
    )


@app.get("/api/invites/{code}", response_model=InviteOut)
async def get_invite(code: str):
    row = await db.get_invite(code.upper())
    if not row:
        raise HTTPException(404, "invite not found or expired")
    payload = crypto.decrypt(row["payload"]).decode()
    return InviteOut(code=code, payload=payload)


@app.delete("/api/invites/{code}")
async def delete_invite(code: str):
    await db.delete_invite(code.upper())
    return {"ok": True}


# ── Health ───────────────────────────────────────────────────────────


@app.get("/health")
async def health():
    return {"status": "ok"}


# ── WebSocket relay ──────────────────────────────────────────────────


@app.websocket("/ws")
async def websocket_relay(ws: WebSocket):
    await ws.accept()

    try:
        room_id = await ws.receive_text()
    except WebSocketDisconnect:
        return

    if room_id not in rooms:
        rooms[room_id] = []

    room = rooms[room_id]
    room.append(ws)
    logger.info("peer joined room %s (%d peers)", room_id[:8], len(room))

    # Notify existing peers
    for peer in room:
        if peer is not ws:
            try:
                await peer.send_text('{"type":"peer_joined"}')
            except Exception:
                pass

    try:
        while True:
            msg = await ws.receive_text()
            for peer in list(room):
                if peer is not ws:
                    try:
                        await peer.send_text(msg)
                    except Exception:
                        room.remove(peer)
    except WebSocketDisconnect:
        pass
    finally:
        if ws in room:
            room.remove(ws)
        if not room:
            rooms.pop(room_id, None)
        logger.info("peer left room %s", room_id[:8])


# ── Background cleanup ──────────────────────────────────────────────


async def _cleanup_loop():
    while True:
        await asyncio.sleep(300)
        try:
            n = await db.cleanup_expired()
            if n:
                logger.info("cleaned %d expired invites", n)
        except Exception:
            pass
