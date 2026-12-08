from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Sequence

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS builds (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    created    INTEGER NOT NULL,
    exe_path   TEXT NOT NULL,
    config     TEXT NOT NULL,
    runs       INTEGER NOT NULL DEFAULT 0,
    owner      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS logs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    build_id TEXT,
    event    TEXT NOT NULL,
    host     TEXT,
    user     TEXT,
    text     TEXT,
    ts       INTEGER NOT NULL,
    owner    INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_logs_ts ON logs(ts DESC);

CREATE TABLE IF NOT EXISTS access (
    user_id    INTEGER PRIMARY KEY,
    username   TEXT NOT NULL DEFAULT '',
    full_name  TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'pending',
    requested  INTEGER NOT NULL,
    decided    INTEGER NOT NULL DEFAULT 0,
    decided_by INTEGER NOT NULL DEFAULT 0,
    note       TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_access_status ON access(status, requested DESC);
"""

PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"
# Approved with a cut: the worker keeps the panel, but every log his builds
# produce is routed to the admins and goes to whoever takes it first.
PERCENT = "percent"


class Database:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._db: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._db = await aiosqlite.connect(self._path)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA)
        await self._migrate()
        await self._db.commit()

    async def _migrate(self) -> None:
        """Brings a panel.db written before per-user isolation up to date."""
        for table in ("builds", "logs"):
            cursor = await self.db.execute(f"PRAGMA table_info({table})")
            columns = {row["name"] for row in await cursor.fetchall()}
            await cursor.close()
            if "owner" not in columns:
                await self.db.execute(
                    f"ALTER TABLE {table} ADD COLUMN owner INTEGER NOT NULL DEFAULT 0"
                )

        cursor = await self.db.execute("PRAGMA table_info(logs)")
        log_columns = {row["name"] for row in await cursor.fetchall()}
        await cursor.close()
        # Percent logs are owned by an admin but belong to a worker; the take
        # columns record who claimed the log first, so a second admin cannot
        # double-claim the same archive.
        for name, ddl in (
            ("percent", "INTEGER NOT NULL DEFAULT 0"),
            ("worker", "INTEGER NOT NULL DEFAULT 0"),
            ("taken_by", "INTEGER NOT NULL DEFAULT 0"),
            ("taken_at", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in log_columns:
                await self.db.execute(f"ALTER TABLE logs ADD COLUMN {name} {ddl}")

        await self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_logs_owner ON logs(owner, ts DESC)"
        )
        await self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_builds_owner ON builds(owner, created DESC)"
        )

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    @property
    def db(self) -> aiosqlite.Connection:
        if self._db is None:
            raise RuntimeError("database is not connected")
        return self._db

    async def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        await self.db.execute(sql, params)
        await self.db.commit()

    async def fetchone(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        cursor = await self.db.execute(sql, params)
        row = await cursor.fetchone()
        await cursor.close()
        return row

    async def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        cursor = await self.db.execute(sql, params)
        rows = await cursor.fetchall()
        await cursor.close()
        return list(rows)

    # Settings ---------------------------------------------------------------

    async def get_setting(self, key: str, default: str = "") -> str:
        row = await self.fetchone("SELECT value FROM settings WHERE key = ?", (key,))
        return row["value"] if row else default

    async def set_setting(self, key: str, value: str) -> None:
        await self.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def all_settings(self) -> dict[str, str]:
        rows = await self.fetchall("SELECT key, value FROM settings")
        return {row["key"]: row["value"] for row in rows}

    # Builds -----------------------------------------------------------------

    async def add_build(
        self, build_id: str, name: str, exe_path: Path, config: dict, owner: int
    ) -> None:
        await self.execute(
            "INSERT INTO builds(id, name, created, exe_path, config, owner) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (
                build_id,
                name,
                int(time.time()),
                str(exe_path),
                json.dumps(config, ensure_ascii=False),
                int(owner),
            ),
        )

    async def get_build(self, build_id: str) -> aiosqlite.Row | None:
        return await self.fetchone("SELECT * FROM builds WHERE id = ?", (build_id,))

    async def list_builds(self, owner: int, limit: int = 20) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM builds WHERE owner = ? ORDER BY created DESC LIMIT ?",
            (int(owner), limit),
        )

    async def bump_runs(self, build_id: str) -> None:
        await self.execute("UPDATE builds SET runs = runs + 1 WHERE id = ?", (build_id,))

    # Logs -------------------------------------------------------------------

    async def add_log(
        self,
        event: str,
        build_id: str = "",
        host: str = "",
        user: str = "",
        text: str = "",
        owner: int = 0,
        percent: bool = False,
        worker: int = 0,
    ) -> int:
        """Writes one log row and returns its id, so a card can point back at it."""
        cursor = await self.db.execute(
            "INSERT INTO logs(build_id, event, host, user, text, ts, owner, percent, worker) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                build_id,
                event,
                host,
                user,
                text,
                int(time.time()),
                int(owner),
                1 if percent else 0,
                int(worker),
            ),
        )
        await self.db.commit()
        log_id = int(cursor.lastrowid or 0)
        await cursor.close()
        return log_id

    async def recent_logs(self, owner: int, limit: int = 20) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM logs WHERE owner = ? ORDER BY ts DESC LIMIT ?",
            (int(owner), limit),
        )

    async def get_log(self, log_id: int) -> aiosqlite.Row | None:
        return await self.fetchone("SELECT * FROM logs WHERE id = ?", (log_id,))

    async def take_log(self, log_id: int, admin: int) -> aiosqlite.Row | None:
        """Claims a percent log for one admin. None when it was already taken.

        The single UPDATE ... WHERE taken_by = 0 is the whole race guard: two
        admins pressing at the same instant cannot both win, and the winner gets
        the refreshed row back to message the worker.
        """
        cursor = await self.db.execute(
            "UPDATE logs SET taken_by = ?, taken_at = ? "
            "WHERE id = ? AND percent = 1 AND taken_by = 0",
            (int(admin), int(time.time()), int(log_id)),
        )
        await self.db.commit()
        claimed = cursor.rowcount == 1
        await cursor.close()
        if not claimed:
            return None
        return await self.get_log(log_id)

    async def stats(self, owner: int) -> dict[str, int]:
        builds = await self.fetchone(
            "SELECT COUNT(*) AS n FROM builds WHERE owner = ?", (int(owner),)
        )
        runs = await self.fetchone(
            "SELECT COUNT(*) AS n FROM logs WHERE event = 'start' AND owner = ?",
            (int(owner),),
        )
        uploads = await self.fetchone(
            "SELECT COUNT(*) AS n FROM logs WHERE event = 'upload' AND owner = ?",
            (int(owner),),
        )
        return {
            "builds": builds["n"] if builds else 0,
            "runs": runs["n"] if runs else 0,
            "uploads": uploads["n"] if uploads else 0,
        }

    # Access -----------------------------------------------------------------

    async def access_status(self, user_id: int) -> str | None:
        row = await self.fetchone(
            "SELECT status FROM access WHERE user_id = ?", (int(user_id),)
        )
        return row["status"] if row else None

    async def access_row(self, user_id: int) -> aiosqlite.Row | None:
        return await self.fetchone(
            "SELECT * FROM access WHERE user_id = ?", (int(user_id),)
        )

    async def request_access(
        self, user_id: int, username: str = "", full_name: str = ""
    ) -> str:
        """Files a join request, or re-opens a rejected one. Returns the status.

        An approved user calling this stays approved — a repeated /start must
        never knock someone back out of the panel.
        """
        user_id = int(user_id)
        current = await self.access_status(user_id)
        if current in (APPROVED, PERCENT):
            await self.execute(
                "UPDATE access SET username = ?, full_name = ? WHERE user_id = ?",
                (username, full_name, user_id),
            )
            return current

        await self.execute(
            "INSERT INTO access(user_id, username, full_name, status, requested, decided, decided_by) "
            "VALUES(?, ?, ?, ?, ?, 0, 0) "
            "ON CONFLICT(user_id) DO UPDATE SET "
            "  username = excluded.username,"
            "  full_name = excluded.full_name,"
            "  status = excluded.status,"
            "  requested = excluded.requested,"
            "  decided = 0,"
            "  decided_by = 0,"
            "  note = ''",
            (user_id, username, full_name, PENDING, int(time.time())),
        )
        return PENDING

    async def set_access(
        self, user_id: int, status: str, by: int = 0, note: str = ""
    ) -> None:
        if status not in (PENDING, APPROVED, REJECTED, PERCENT):
            raise ValueError(f"unknown access status: {status}")
        await self.execute(
            "UPDATE access SET status = ?, decided = ?, decided_by = ?, note = ? "
            "WHERE user_id = ?",
            (status, int(time.time()), int(by), note, int(user_id)),
        )

    async def list_access(
        self, status: str = PENDING, limit: int = 20
    ) -> list[aiosqlite.Row]:
        return await self.fetchall(
            "SELECT * FROM access WHERE status = ? ORDER BY requested DESC LIMIT ?",
            (status, limit),
        )

    async def pending_count(self) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS n FROM access WHERE status = ?", (PENDING,)
        )
        return row["n"] if row else 0

    async def count_access(self, status: str) -> int:
        row = await self.fetchone(
            "SELECT COUNT(*) AS n FROM access WHERE status = ?", (status,)
        )
        return row["n"] if row else 0

    async def broadcast_targets(self) -> list[int]:
        """Everyone who ever pressed /start — approved, pending or rejected.

        The access row is written the first time a person opens the bot, so this
        list is the whole audience of the panel, not just the admitted users.
        """
        rows = await self.fetchall("SELECT user_id FROM access ORDER BY user_id")
        return [int(row["user_id"]) for row in rows]

