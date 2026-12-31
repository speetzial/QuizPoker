"""Datenbankzugang: Bunny Database im Betrieb, eine SQLite-Datei beim Entwickeln."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from .bunny_database import BunnyDatabase

logger = logging.getLogger(__name__)

SCHEMA = Path(__file__).with_name("schema.sql")


class LocalDatabase:
    """SQLite-Datei mit derselben Bedienung wie `BunnyDatabase`."""

    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(str(path), check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._lock = threading.Lock()

    def execute(self, sql: str, args: Sequence[Any] = ()) -> dict[str, Any]:
        with self._lock, self._con:
            cursor = self._con.execute(sql, args)
            return {"rows": [dict(r) for r in cursor.fetchall()], "rowcount": max(cursor.rowcount, 0)}

    def fetchall(self, sql: str, args: Sequence[Any] = ()) -> list[dict[str, Any]]:
        return self.execute(sql, args)["rows"]

    def fetchone(self, sql: str, args: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.fetchall(sql, args)
        return rows[0] if rows else None

    def executemany(self, sql: str, seq: Iterable[Sequence[Any]], *, batch_size: int = 500) -> int:
        with self._lock, self._con:
            return self._con.executemany(sql, list(seq)).rowcount

    def exec_script(self, sql: str) -> None:
        with self._lock, self._con:
            self._con.executescript(sql)

    def close(self) -> None:
        self._con.close()


Database = BunnyDatabase | LocalDatabase


def connect(production: bool, local_path: str | Path) -> Database:
    if os.environ.get("BUNNY_DATABASE_URL"):
        return BunnyDatabase.from_env()
    if production:
        raise RuntimeError(
            "BUNNY_DATABASE_URL und BUNNY_DATABASE_AUTH_TOKEN fehlen. "
            "Beide in Coolify unter „Environment Variables“ eintragen."
        )
    logger.warning("Keine Bunny Database eingetragen, nutze lokal %s", local_path)
    return LocalDatabase(local_path)


def init_schema(db: Database) -> None:
    db.exec_script(SCHEMA.read_text(encoding="utf-8"))


class Writer:
    """Schreibt im Hintergrund, damit kein Knopfdruck auf die Datenbank wartet.

    Aufträge mit demselben Schlüssel überholen sich: Vom Spielstand landet immer
    nur der neueste in der Datenbank.
    """

    RETRY_SECONDS = 5.0

    def __init__(self) -> None:
        self._jobs: dict[str, Callable[[], None]] = {}
        self._ready = threading.Condition()
        self._busy = False
        threading.Thread(target=self._run, name="db-writer", daemon=True).start()

    def submit(self, key: str, job: Callable[[], None]) -> None:
        with self._ready:
            self._jobs.pop(key, None)
            self._jobs[key] = job
            self._ready.notify_all()

    def _run(self) -> None:
        while True:
            with self._ready:
                while not self._jobs:
                    self._ready.wait()
                key = next(iter(self._jobs))
                job = self._jobs.pop(key)
                self._busy = True
            failed = False
            try:
                job()
            except Exception:
                failed = True
                logger.exception("Speichern fehlgeschlagen (%s), neuer Versuch folgt", key)
            with self._ready:
                self._busy = False
                if failed:
                    self._jobs.setdefault(key, job)
                self._ready.notify_all()
            if failed:
                time.sleep(self.RETRY_SECONDS)

    def flush(self, timeout: float = 10.0) -> bool:
        """Wartet, bis alles geschrieben ist. False, wenn die Zeit nicht reicht."""
        with self._ready:
            return self._ready.wait_for(lambda: not self._jobs and not self._busy, timeout)
