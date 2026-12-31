"""Laufende Partien.

Die Wahrheit liegt im Arbeitsspeicher dieses einen Prozesses, die Datenbank
bekommt nach jeder Änderung eine Kopie. Deshalb darf Gunicorn nur einen
Worker starten (siehe gunicorn.conf.py).
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from flask import abort

from .db import Database, Writer
from .engine import Game

# Ohne Zeichen, die sich auf dem Fernseher verwechseln lassen (0/O, 1/I, ...).
CODE_ALPHABET = "ABCDEFGHJKLMNPQRTUVWXY346789"
KEEP_SECONDS = 48 * 3600


class GameStore:
    def __init__(self, db: Database, writer: Writer):
        self._db = db
        self._writer = writer
        self._games: dict[str, Game] = {}
        self._changed = threading.Condition(threading.RLock())

    def purge(self) -> None:
        """Löscht Partien, die zwei Tage niemand angefasst hat."""
        limit = time.time() - KEEP_SECONDS
        with self._changed:
            for code in [c for c, g in self._games.items() if g.updated_at < limit]:
                del self._games[code]
        self._writer.submit("purge", lambda: self._db.execute(
            "DELETE FROM games WHERE updated_at < ?", [limit]))

    def _load(self, code: str) -> Game | None:
        with self._changed:
            if code in self._games:
                return self._games[code]
        # Nicht unter der Sperre lesen, ein Kaltstart kann Sekunden dauern.
        row = self._db.fetchone("SELECT state FROM games WHERE code = ?", [code])
        if row is None:
            return None
        game = Game.from_dict(json.loads(row["state"]))
        with self._changed:
            return self._games.setdefault(code, game)

    def _save(self, game: Game) -> None:
        state = json.dumps(game.to_dict(), ensure_ascii=False)
        args = [game.code, state, game.updated_at]
        self._writer.submit(f"game:{game.code}", lambda: self._db.execute(
            "INSERT INTO games (code, state, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at",
            args))

    def create(self) -> Game:
        self.purge()
        while True:
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
            if self._load(code) is None:
                break
        now = time.time()
        game = Game(code=code, gid=secrets.token_hex(8), created_at=now, updated_at=now)
        with self._changed:
            self._games[code] = game
            self._save(game)
        return game

    @contextmanager
    def read(self, code: str) -> Iterator[Game | None]:
        self._load(code)
        with self._changed:
            yield self._games.get(code)

    @contextmanager
    def edit(self, code: str) -> Iterator[Game]:
        """Ändert eine Partie. Bei einem Fehler bleibt der alte Stand erhalten."""
        if self._load(code) is None:
            raise KeyError(code)
        with self._changed:
            before = self._games[code]
            draft = Game.from_dict(json.loads(json.dumps(before.to_dict())))
            yield draft
            if draft == before:
                return
            draft.version = before.version + 1
            draft.updated_at = time.time()
            self._games[code] = draft
            self._save(draft)
            self._changed.notify_all()

    @contextmanager
    def edit_or_404(self, code: str) -> Iterator[Game]:
        if self._load(code) is None:
            abort(404)
        with self.edit(code) as draft:
            yield draft

    def wait_for_change(self, code: str, version: int, timeout: float) -> bool:
        """Wartet, bis die Partie eine andere Version hat."""
        def moved() -> bool:
            game = self._games.get(code)
            return game is None or game.version != version

        with self._changed:
            return self._changed.wait_for(moved, timeout)
