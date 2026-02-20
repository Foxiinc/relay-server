import secrets
import time

import aiosqlite

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _gen_code(length: int = 6) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


class Database:
    def __init__(self, path: str = "data/dragonegg.db") -> None:
        self._path = path
        self._db: aiosqlite.Connection | None = None

    async def init(self) -> None:
        import os

        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        self._db = await aiosqlite.connect(self._path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("""
            CREATE TABLE IF NOT EXISTS invites (
                code       TEXT PRIMARY KEY,
                payload    BLOB NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            )
        """)
        await self._db.commit()

    async def close(self) -> None:
        if self._db:
            await self._db.close()

    async def store_invite(self, encrypted_payload: bytes, ttl: int) -> str:
        now = time.time()
        for _ in range(10):
            code = _gen_code()
            try:
                await self._db.execute(
                    "INSERT INTO invites (code, payload, created_at, expires_at) VALUES (?, ?, ?, ?)",
                    (code, encrypted_payload, now, now + ttl),
                )
                await self._db.commit()
                return code
            except aiosqlite.IntegrityError:
                continue
        raise RuntimeError("failed to generate unique code")

    async def get_invite(self, code: str) -> dict | None:
        cur = await self._db.execute(
            "SELECT * FROM invites WHERE code = ? AND expires_at > ?",
            (code, time.time()),
        )
        row = await cur.fetchone()
        if row is None:
            return None
        return dict(row)

    async def delete_invite(self, code: str) -> None:
        await self._db.execute("DELETE FROM invites WHERE code = ?", (code,))
        await self._db.commit()

    async def cleanup_expired(self) -> int:
        cur = await self._db.execute(
            "DELETE FROM invites WHERE expires_at <= ?", (time.time(),)
        )
        await self._db.commit()
        return cur.rowcount
