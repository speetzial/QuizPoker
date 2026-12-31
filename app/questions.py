"""Fragenbestand: Einspielen, Auswahl und Pflege.

Der Bestand liegt komplett im Arbeitsspeicher (rund 500 kurze Zeilen). Jede
Änderung geht zuerst in die Datenbank und dann in diese Kopie.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Collection

from .db import Database, Writer
from .numbers import tidy

QUESTION_DIR = Path(__file__).resolve().parent.parent / "data" / "questions"

CATEGORIES = (
    "Geografie", "Deutschland", "Geschichte", "Natur & Tiere", "Mensch & Körper",
    "Weltall & Wissenschaft", "Technik & Bauwerke", "Sport", "Film, Musik & Kultur",
    "Alltag & Genuss",
)
DIFFICULTIES = {1: "leicht", 2: "mittel", 3: "schwer"}
CONTENT = ("category", "difficulty", "kind", "question", "answer", "unit",
           "hint1", "hint2", "note", "source", "as_of")
LIMITS = {"question": 150, "hint1": 160, "hint2": 160, "note": 180}


class QuestionError(Exception):
    """Ungültige Eingabe in der Fragenverwaltung."""


def _hash(question: dict[str, Any]) -> str:
    payload = json.dumps([question[f] for f in CONTENT], ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


def read_seed_files(directory: Path = QUESTION_DIR) -> list[dict[str, Any]]:
    questions = []
    for path in sorted(directory.glob("*.json")):
        questions.extend(json.loads(path.read_text(encoding="utf-8")))
    return questions


def validate(form: dict[str, Any]) -> dict[str, Any]:
    """Prüft das Formular der Fragenverwaltung und liefert saubere Werte."""
    data: dict[str, Any] = {}
    for name in ("question", "hint1", "hint2", "note", "unit", "source", "as_of"):
        data[name] = " ".join(str(form.get(name) or "").split())
    for name, label in (("question", "Frage"), ("hint1", "Hinweis 1"), ("hint2", "Hinweis 2")):
        if not data[name]:
            raise QuestionError(f"{label} fehlt.")
    for name, limit in LIMITS.items():
        if len(data[name]) > limit:
            raise QuestionError(f"Ein Text ist zu lang für die Karte (höchstens {limit} Zeichen).")
    if data["source"] and not data["source"].startswith(("https://", "http://")):
        raise QuestionError("Die Quelle muss mit https:// beginnen.")
    data["as_of"] = data["as_of"] or None

    data["category"] = form.get("category")
    if data["category"] not in CATEGORIES:
        raise QuestionError("Bitte eine Kategorie wählen.")
    try:
        data["difficulty"] = int(form.get("difficulty", ""))
    except ValueError:
        data["difficulty"] = 0
    if data["difficulty"] not in DIFFICULTIES:
        raise QuestionError("Bitte eine Schwierigkeit wählen.")
    data["kind"] = "year" if form.get("kind") == "year" else "number"
    if data["kind"] == "year":
        data["unit"] = ""

    raw = str(form.get("answer") or "").strip().replace(".", "").replace(",", ".")
    try:
        data["answer"] = tidy(float(raw))
    except ValueError:
        raise QuestionError("Die Lösung muss eine Zahl sein, z. B. 1.250 oder 3,5.") from None
    if not 0 <= data["answer"] < 1e15:
        raise QuestionError("Die Lösung muss zwischen 0 und 999 Billionen liegen.")
    return data


class QuestionBook:
    def __init__(self, db: Database, writer: Writer):
        self._db = db
        self._writer = writer
        self._lock = threading.Lock()
        self._items: dict[str, dict[str, Any]] = {}

    # --- Start ---------------------------------------------------------------

    def load(self, seeds: list[dict[str, Any]]) -> None:
        """Spielt neue und korrigierte Fragen ein und liest den Bestand."""
        known = {r["id"]: r["seed_hash"] for r in self._db.fetchall("SELECT id, seed_hash FROM questions")}
        changed = []
        for seed in seeds:
            digest = _hash(seed)
            if seed["id"] in known and known[seed["id"]] in (None, digest):
                continue
            changed.append([seed["id"], *(seed[f] for f in CONTENT), digest])
        if changed:
            columns = ("id", *CONTENT, "seed_hash")
            updates = ", ".join(f"{c} = excluded.{c}" for c in columns[1:])
            self._db.executemany(
                f"INSERT INTO questions ({', '.join(columns)}) "
                f"VALUES ({', '.join('?' * len(columns))}) "
                f"ON CONFLICT(id) DO UPDATE SET {updates}",
                changed, batch_size=100,
            )
        # Aus den Dateien gestrichen: weg damit, außer jemand hat die Frage selbst bearbeitet.
        shipped = {seed["id"] for seed in seeds}
        dropped = {qid for qid, digest in known.items() if digest and qid not in shipped} if seeds else set()
        if dropped:
            self._db.executemany("DELETE FROM questions WHERE id = ?", [[qid] for qid in dropped], batch_size=100)
        rows = [r for r in self._db.fetchall("SELECT * FROM questions") if r["id"] not in dropped]
        for row in rows:
            row["answer"] = tidy(row["answer"])
        # Frisch eingespielte Zeilen könnte eine Replica noch nicht kennen.
        items = {row["id"]: row for row in rows}
        for seed in seeds:
            items.setdefault(seed["id"], {**seed, "active": 1, "flagged": 0, "seed_hash": _hash(seed),
                                          "play_count": 0, "last_played_at": None})
        with self._lock:
            self._items = items

    # --- Lesen ---------------------------------------------------------------

    def get(self, qid: str) -> dict[str, Any] | None:
        with self._lock:
            item = self._items.get(qid)
            return dict(item) if item else None

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(q) for q in self._items.values()]

    def counts(self) -> dict[str, dict[int, int]]:
        """Spielbare Fragen je Kategorie und Schwierigkeit."""
        counter = Counter((q["category"], q["difficulty"]) for q in self.all() if q["active"])
        return {c: {d: counter[c, d] for d in DIFFICULTIES} for c in CATEGORIES}

    def pick(self, categories: Collection[str], difficulties: Collection[int],
             exclude: Collection[str], last_category: str | None = None) -> dict[str, Any] | None:
        """Wählt eine Frage: nicht in dieser Partie gespielt, möglichst lange her."""
        pool = [q for q in self.all()
                if q["active"]
                and (not categories or q["category"] in categories)
                and q["difficulty"] in difficulties
                and q["id"] not in exclude]
        if not pool:
            return None
        fresh = [q for q in pool if q["last_played_at"] is None]
        if fresh:
            pool = fresh
        else:
            pool.sort(key=lambda q: q["last_played_at"])
            pool = pool[:max(len(pool) // 4, 1)]
        other = [q for q in pool if q["category"] != last_category]
        chosen = secrets.choice(other or pool)
        return {f: chosen[f] for f in ("id", *CONTENT)}

    # --- Schreiben -----------------------------------------------------------

    def mark_played(self, qid: str) -> None:
        now = time.time()
        with self._lock:
            item = self._items.get(qid)
            if item is None:
                return
            item["last_played_at"] = now
            item["play_count"] += 1
            count = item["play_count"]
        self._writer.submit(f"played:{qid}", lambda: self._db.execute(
            "UPDATE questions SET last_played_at = ?, play_count = ? WHERE id = ?", [now, count, qid]))

    def _set(self, qid: str, **values: int) -> None:
        columns = ", ".join(f"{name} = ?" for name in values)
        self._db.execute(f"UPDATE questions SET {columns} WHERE id = ?", [*values.values(), qid])
        with self._lock:
            if qid in self._items:
                self._items[qid].update(values)

    def set_active(self, qid: str, active: bool) -> None:
        self._set(qid, active=int(active))

    def set_flagged(self, qid: str, flagged: bool) -> None:
        self._set(qid, flagged=int(flagged))

    def save(self, data: dict[str, Any], qid: str | None = None) -> str:
        """Legt eine Frage an oder ändert sie. `data` kommt aus `validate()`."""
        values = [data[f] for f in CONTENT]
        if qid is None:
            qid = f"eig-{secrets.token_hex(4)}"
            self._db.execute(
                f"INSERT INTO questions (id, {', '.join(CONTENT)}) "
                f"VALUES ({', '.join('?' * (len(CONTENT) + 1))}) ON CONFLICT(id) DO NOTHING",
                [qid, *values],
            )
            base = {"id": qid, "active": 1, "play_count": 0, "last_played_at": None}
        else:
            base = self.get(qid)
            if base is None:
                raise QuestionError("Diese Frage gibt es nicht mehr.")
            columns = ", ".join(f"{f} = ?" for f in CONTENT)
            self._db.execute(
                f"UPDATE questions SET {columns}, flagged = 0, seed_hash = NULL WHERE id = ?",
                [*values, qid],
            )
        with self._lock:
            self._items[qid] = {**base, **data, "flagged": 0, "seed_hash": None}
        return qid

    # --- Zuletzt benutzte Spieleinstellungen -----------------------------------

    def last_settings(self) -> dict[str, Any] | None:
        row = self._db.fetchone("SELECT value FROM settings WHERE name = 'game'")
        return json.loads(row["value"]) if row else None

    def remember_settings(self, values: dict[str, Any]) -> None:
        text = json.dumps(values, ensure_ascii=False)
        self._writer.submit("settings", lambda: self._db.execute(
            "INSERT INTO settings (name, value) VALUES ('game', ?) "
            "ON CONFLICT(name) DO UPDATE SET value = excluded.value", [text]))
