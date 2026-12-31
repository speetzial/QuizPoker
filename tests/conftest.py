import json
import sqlite3

import httpx
import pytest

from app import create_app
from app.bunny_database import BunnyDatabase, _from_value, _to_value
from app.db import LocalDatabase
from app.questions import CATEGORIES

ANSWER, HINT1, HINT2, NOTE = 4711, "erster Hinweis", "zweiter Hinweis", "Hintergrund"


def make_seeds(count=30):
    return [{
        "id": f"geo-{i:03d}", "category": CATEGORIES[i % len(CATEGORIES)], "difficulty": i % 3 + 1,
        "kind": "number", "question": f"Frage Nummer {i}?", "answer": ANSWER, "unit": "Meter",
        "hint1": HINT1, "hint2": HINT2, "note": NOTE, "source": "https://www.example.org/x", "as_of": None,
    } for i in range(count)]


class FakeBunny:
    """Spricht das Hrana-Protokoll von Bunny, rechnet aber mit SQLite."""

    def __init__(self):
        self.con = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.fail = 0

    def _execute(self, stmt):
        args = [_from_value(a) for a in stmt.get("args", [])]
        cursor = self.con.execute(stmt["sql"], args)
        columns = [{"name": c[0]} for c in cursor.description or []]
        rows = [[_to_value(v) for v in row] for row in cursor.fetchall()]
        return {"cols": columns, "rows": rows, "affected_row_count": max(cursor.rowcount, 0),
                "last_insert_rowid": None, "replication_index": "1"}

    def _condition(self, cond, results):
        if cond is None:
            return True
        if cond["type"] == "ok":
            return results[cond["step"]] is not None
        if cond["type"] == "not":
            return not self._condition(cond["cond"], results)
        return all(self._condition(c, results) for c in cond["conds"])

    def _batch(self, steps):
        results, errors = [], []
        for step in steps:
            result = error = None
            if self._condition(step.get("condition"), results):
                try:
                    result = self._execute(step["stmt"])
                except sqlite3.Error as exc:
                    error = {"message": str(exc), "code": "SQLITE"}
            results.append(result)
            errors.append(error)
        return {"step_results": results, "step_errors": errors}

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v2/pipeline"
        assert request.headers["authorization"] == "Bearer geheim"
        if self.fail:
            self.fail -= 1
            return httpx.Response(503, text="failover")
        answers = []
        for item in json.loads(request.content)["requests"]:
            if item["type"] == "execute":
                result = self._execute(item["stmt"])
            elif item["type"] == "batch":
                result = self._batch(item["batch"]["steps"])
            elif item["type"] == "sequence":
                self.con.executescript(item["sql"])
                result = None
            else:
                result = None
            answers.append({"type": "ok", "response": {"type": item["type"], "result": result}})
        return httpx.Response(200, json={"baton": None, "results": answers})

    def client(self):
        db = BunnyDatabase("libsql://test.lite.bunnydb.net", "geheim", backoff_base=0)
        db._client = httpx.Client(transport=httpx.MockTransport(self.handle), headers=dict(db._client.headers))
        return db


@pytest.fixture(autouse=True)
def _no_real_settings(monkeypatch):
    """Tests lesen nie die .env, sonst liefen sie gegen die echte Datenbank."""
    monkeypatch.setattr("app.load_dotenv", lambda *args, **kwargs: False)
    for name in ("APP_ENV", "SECRET_KEY", "ADMIN_PASSWORD", "PUBLIC_URL",
                 "BUNNY_DATABASE_URL", "BUNNY_DATABASE_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(params=["sqlite", "bunny"])
def db(request):
    return LocalDatabase(":memory:") if request.param == "sqlite" else FakeBunny().client()


@pytest.fixture
def app(db, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "test")
    return create_app(db=db, seeds=make_seeds(), TESTING=True, ADMIN_PASSWORD="pw", PUBLIC_URL="")
