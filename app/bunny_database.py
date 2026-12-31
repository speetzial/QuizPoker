"""
BunnyDatabase: Schmaler Python-Wrapper für die Bunny.net Database HTTP SQL API
(libSQL Remote Protocol, Hrana over HTTP, Endpoint /v2/pipeline).

Designziel:
- Keine nativen Abhängigkeiten ausser httpx, läuft in jedem Python >= 3.9.
- sqlite3-ähnliche Bedienung (execute, fetchone, fetchall, executemany).
- Row-Mapping zu Python-Dicts statt der rohen Hrana-Value-Listen.
- Connection-Reuse über httpx.Client mit Keep-Alive.
- Idempotente Retries mit Exponential-Backoff für transiente Fehler.
- Atomare Transaktionen über den Hrana-Request-Typ "batch" mit Conditions
  (gleiches Muster wie Bunnys eigener @bunny.net/database-client).
- replication_index für Read-after-Write über Instanz- und Request-Grenzen.
- Multi-Statement-Skripte über den Request-Typ "sequence".

Wichtig zum Konsistenzmodell:
Jeder Pipeline-Request mit "close" ist aus Sicht des Servers eine eigene
Connection. Bunny garantiert "eine Connection sieht ihre eigenen Writes" nur
innerhalb dieser Connection. Zwei Aufrufe von execute() sind zwei Connections.
Wer nach einem Write auf einer anderen Instanz (oder im nächsten HTTP-Request)
garantiert den Write sehen will, nimmt den replication_index aus dem
Write-Result und gibt ihn beim Read mit.

Nicht abgedeckt (bewusst):
- Embedded Replicas (dafür das libsql Package, Bunny-Support ungeprüft).
- Interactive Sessions mit baton über mehrere HTTP-Roundtrips (bei Bunny nur auf Anfrage).
- ORM (dafür sqlalchemy-libsql).
"""

from __future__ import annotations

import base64
import logging
import os
import time
from contextlib import contextmanager
from typing import Any, Iterable, Iterator, Mapping, Sequence

import httpx

logger = logging.getLogger(__name__)

_TRANSACTION_KEYWORDS = {"BEGIN", "COMMIT", "END", "ROLLBACK"}


class BunnyDatabaseError(RuntimeError):
    """HTTP-, Transport- oder SQL-Fehler von Bunny in Python-Form.

    Attribute:
        code: SQLite-Code (z. B. "SQLITE_CONSTRAINT"), HTTP-Status als String
            oder ein Client-Code ("TRANSPORT", "PROTOCOL").
        sql: Betroffenes Statement, falls bekannt.
        batch_index: Position des gescheiterten Statements in transaction().

    Die Server-Message enthält Schema-Details. Loggen, aber nie ungefiltert
    in eine HTTP-Response geben.
    """

    def __init__(
        self,
        message: str,
        code: str | None = None,
        sql: str | None = None,
        batch_index: int | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.sql = sql
        self.batch_index = batch_index


# --- Hrana-Value-Konvertierung -----------------------------------------------

def _to_value(v: Any) -> dict:
    """Konvertiert einen Python-Wert ins Hrana-Value-Format.

    Server-Regeln (sonst 400):
    - integer MUSS ein JSON-String sein (Precision-Schutz).
    - float MUSS eine JSON-Zahl sein.
    - blob liegt im Feld "base64", nicht in "value".
    """
    if v is None:
        return {"type": "null"}
    if isinstance(v, bool):
        # bool vor int prüfen, bool ist Subtyp von int.
        return {"type": "integer", "value": "1" if v else "0"}
    if isinstance(v, int):
        return {"type": "integer", "value": str(v)}
    if isinstance(v, float):
        return {"type": "float", "value": v}
    if isinstance(v, (bytes, bytearray, memoryview)):
        return {"type": "blob", "base64": base64.b64encode(bytes(v)).decode()}
    # Strings, datetime, Enums, UUID etc. landen als TEXT.
    # datetime bewusst per str() -> ISO-8601 (ohne "T"-Trenner bei datetime,
    # wer strikt ISO will, gibt vorher .isoformat() rein).
    return {"type": "text", "value": str(v)}


def _from_value(cell: Mapping[str, Any]) -> Any:
    """Konvertiert ein Hrana-Value zurück zu Python."""
    t = cell.get("type")
    if t == "null":
        return None
    if t == "integer":
        return int(cell["value"])
    if t == "float":
        return float(cell["value"])
    if t == "text":
        return cell["value"]
    if t == "blob":
        raw = cell["base64"]
        # Antworten kommen base64 ohne Padding, Python's Decoder ist strikt.
        raw += "=" * ((4 - len(raw) % 4) % 4)
        return base64.b64decode(raw)
    return cell.get("value")


def _first_keyword(sql: str) -> str:
    for line in sql.lstrip(" \t\r\n;").splitlines():
        s = line.strip()
        if not s or s.startswith("--"):
            continue
        word = ""
        for ch in s:
            if ch.isalpha():
                word += ch
            else:
                break
        return word.upper()
    return ""


class BunnyDatabase:
    """Verbindung zu einer Bunny.net Database via HTTP SQL API.

    Beispiel:
        db = BunnyDatabase.from_env()
        res = db.execute("INSERT INTO users(email) VALUES (?)", ["a@b.de"])
        idx = res["replication_index"]           # für spätere Reads merken
        row = db.fetchone("SELECT * FROM users WHERE email = ?", ["a@b.de"],
                          replication_index=idx)
    """

    def __init__(
        self,
        url: str,
        auth_token: str,
        *,
        timeout: float = 30.0,
        max_retries: int = 3,
        backoff_base: float = 0.5,
    ):
        """
        Args:
            url: Bunny Database URL, ``libsql://...`` oder ``https://...``.
                Der Pfad ``/v2/pipeline`` wird automatisch angehängt.
            auth_token: Bearer-Token (Full Access oder Read Only).
            timeout: HTTP-Timeout pro Request in Sekunden. 30s ist bewusst
                grosszügig: Cold-Start nach Idle und Failover (Writes bis 60s
                offen) produzieren sonst Phantom-Fehler.
            max_retries: Retries bei 5xx und Transportfehlern. 4xx wird nie
                retried. Writes werden gleich behandelt wie Reads, der Aufrufer
                muss selbst für Idempotenz sorgen oder max_retries=0 setzen.
            backoff_base: Basis für Exponential-Backoff (0.5 -> 0.5s, 1s, 2s).
        """
        if "?" in url or "@" in url.split("://", 1)[-1].split("/", 1)[0]:
            raise BunnyDatabaseError(
                "Datenbank-URL darf keine Credentials oder Query-Parameter tragen, "
                "Token über auth_token übergeben.",
                code="URL_INVALID",
            )
        normalized = url.replace("libsql://", "https://", 1).rstrip("/")
        if not normalized.endswith("/v2/pipeline"):
            normalized += "/v2/pipeline"
        self._endpoint = normalized
        self._timeout = timeout
        self._max_retries = max_retries
        self._backoff_base = backoff_base

        self._client = httpx.Client(
            headers={
                "Authorization": f"Bearer {auth_token}",
                "Content-Type": "application/json",
                "User-Agent": "bunny-database-python",
            },
            timeout=timeout,
        )

    @classmethod
    def from_env(
        cls,
        prefix: str = "BUNNY_DATABASE",
        *,
        read_only: bool = False,
        **kwargs,
    ) -> "BunnyDatabase":
        """Lädt URL und Token aus Environment-Variablen.

        Erwartet ``{prefix}_URL`` und ``{prefix}_AUTH_TOKEN`` (die offiziellen
        Namen, die Magic Containers, Edge Scripting und die CLI setzen).
        Mit ``read_only=True`` wird ``{prefix}_READ_TOKEN`` genommen.
        Wirft KeyError, wenn etwas fehlt, ein stiller Fallback wäre gefährlich.
        """
        url = os.environ[f"{prefix}_URL"]
        token = os.environ[f"{prefix}_READ_TOKEN" if read_only else f"{prefix}_AUTH_TOKEN"]
        return cls(url, token, **kwargs)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "BunnyDatabase":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # --- Low-Level: Pipeline-Request -----------------------------------------

    def _send(self, requests: list[dict]) -> list[dict]:
        """Schickt einen Pipeline-Request (plus close) und liefert ``results``.

        Retries bei 5xx und Transportfehlern. 4xx wird nicht retried, das ist
        fast immer dauerhaft (falsche URL, falsches Token, kaputtes Statement,
        falsche Value-Shape).
        """
        payload = {"baton": None, "requests": [*requests, {"type": "close"}]}
        last_exc: Exception | None = None

        for attempt in range(self._max_retries + 1):
            try:
                resp = self._client.post(self._endpoint, json=payload)
            except httpx.TransportError as e:
                last_exc = e
                if attempt < self._max_retries:
                    sleep = self._backoff_base * (2 ** attempt)
                    logger.warning("Bunny DB transport error, retry in %.1fs: %s", sleep, e)
                    time.sleep(sleep)
                    continue
                raise BunnyDatabaseError(f"Transport error: {e}", code="TRANSPORT") from e

            if 500 <= resp.status_code < 600:
                if attempt < self._max_retries:
                    sleep = self._backoff_base * (2 ** attempt)
                    logger.warning(
                        "Bunny DB %d, retry in %.1fs: %s",
                        resp.status_code, sleep, resp.text[:200],
                    )
                    time.sleep(sleep)
                    continue
                raise BunnyDatabaseError(
                    f"Server error {resp.status_code}: {resp.text[:500]}",
                    code=str(resp.status_code),
                )

            if resp.status_code >= 400:
                raise BunnyDatabaseError(
                    f"HTTP {resp.status_code}: {resp.text[:500]}",
                    code=str(resp.status_code),
                )

            try:
                data = resp.json()
            except ValueError as e:
                raise BunnyDatabaseError("Antwort ist kein JSON", code="PROTOCOL") from e
            results = data.get("results")
            if not isinstance(results, list):
                raise BunnyDatabaseError("Antwort ohne results-Liste", code="PROTOCOL")
            for r in results:
                if r.get("type") == "error":
                    err = r.get("error") or {}
                    raise BunnyDatabaseError(
                        err.get("message", "Unknown SQL error"),
                        code=err.get("code"),
                    )
            return results

        raise BunnyDatabaseError(f"Exhausted retries: {last_exc}", code="TRANSPORT")

    @staticmethod
    def _build_stmt(
        sql: str,
        args: Sequence[Any] | Mapping[str, Any] | None,
        replication_index: str | int | None = None,
        want_rows: bool = True,
    ) -> dict:
        stmt: dict = {"sql": sql, "want_rows": want_rows}
        if isinstance(args, Mapping):
            # Named-Args: :name, @name oder $name im SQL, Name hier ohne Sigil.
            stmt["named_args"] = [
                {"name": k.lstrip(":@$"), "value": _to_value(v)} for k, v in args.items()
            ]
        elif args is not None:
            stmt["args"] = [_to_value(v) for v in args]
        if replication_index is not None:
            # Server akzeptiert String oder Zahl, antwortet immer mit String.
            stmt["replication_index"] = str(replication_index)
        return stmt

    @staticmethod
    def _result_to_dict(result: Mapping[str, Any]) -> dict[str, Any]:
        cols = [c.get("name") or f"column{i + 1}" for i, c in enumerate(result.get("cols", []))]
        rows = [
            {col: _from_value(cell) for col, cell in zip(cols, raw)}
            for raw in result.get("rows", [])
        ]
        lastrowid = result.get("last_insert_rowid")
        return {
            "rows": rows,
            "columns": cols,
            "rowcount": int(result.get("affected_row_count", 0)),
            "lastrowid": int(lastrowid) if lastrowid is not None else None,
            # Als String belassen: Log-Positionen können 2^53 überschreiten.
            "replication_index": result.get("replication_index"),
        }

    # --- High-Level API ------------------------------------------------------

    def execute(
        self,
        sql: str,
        args: Sequence[Any] | Mapping[str, Any] | None = None,
        *,
        replication_index: str | int | None = None,
    ) -> dict[str, Any]:
        """Führt ein einzelnes Statement aus.

        Args:
            replication_index: Position eines früheren Writes. Die Replica
                wartet, bis sie diese Position angewendet hat, bevor sie
                antwortet. Nur für Reads setzen, die den Write sehen müssen.

        Returns:
            ``{"rows": list[dict], "columns": list[str], "rowcount": int,
              "lastrowid": int | None, "replication_index": str | None}``
        """
        results = self._send([
            {"type": "execute", "stmt": self._build_stmt(sql, args, replication_index)},
        ])
        return self._result_to_dict(results[0]["response"]["result"])

    def fetchall(
        self,
        sql: str,
        args: Sequence[Any] | Mapping[str, Any] | None = None,
        *,
        replication_index: str | int | None = None,
    ) -> list[dict[str, Any]]:
        return self.execute(sql, args, replication_index=replication_index)["rows"]

    def fetchone(
        self,
        sql: str,
        args: Sequence[Any] | Mapping[str, Any] | None = None,
        *,
        replication_index: str | int | None = None,
    ) -> dict[str, Any] | None:
        rows = self.fetchall(sql, args, replication_index=replication_index)
        return rows[0] if rows else None

    def executemany(
        self,
        sql: str,
        seq_of_args: Iterable[Sequence[Any] | Mapping[str, Any]],
        *,
        atomic: bool = True,
        batch_size: int = 500,
    ) -> int:
        """Führt dasselbe Statement für viele Parameter-Sätze aus.

        Mit ``atomic=True`` (Default) läuft jeder Chunk als eigene Transaktion
        über ``transaction()``. Mit ``atomic=False`` wird eine Liste von
        execute-Requests geschickt; ein Fehler bricht dann nichts ab, was
        vorher schon gelaufen ist.

        ``batch_size`` begrenzt die Request-Grösse. Eine offizielle Obergrenze
        für den Pipeline-Body ist nicht dokumentiert, 500 Statements sind
        in der Praxis unkritisch.

        Returns:
            Summe der affected_row_count über alle Statements.
        """
        total = 0
        chunk: list = []
        for a in seq_of_args:
            chunk.append(a)
            if len(chunk) >= batch_size:
                total += self._run_many(sql, chunk, atomic)
                chunk = []
        if chunk:
            total += self._run_many(sql, chunk, atomic)
        return total

    def _run_many(self, sql: str, chunk: list, atomic: bool) -> int:
        if atomic:
            with self.transaction() as tx:
                for a in chunk:
                    tx.execute(sql, a)
            return sum(r["rowcount"] for r in tx.results)
        results = self._send([
            {"type": "execute", "stmt": self._build_stmt(sql, a, want_rows=False)}
            for a in chunk
        ])
        return sum(
            int(r["response"]["result"].get("affected_row_count", 0))
            for r in results
            if r.get("type") == "ok" and r.get("response", {}).get("type") == "execute"
        )

    def exec_script(self, sql: str) -> None:
        """Führt ein mehrzeiliges SQL-Skript aus (Request-Typ ``sequence``).

        Keine Parameter, keine Rows. Gedacht für Schema-Setup beim Start.
        Alles, was auf anderen Datenbanken reproduzierbar sein muss, gehört
        stattdessen in ``bunny db migrations``.
        """
        self._send([{"type": "sequence", "sql": sql}])

    @contextmanager
    def transaction(
        self,
        *,
        mode: str = "deferred",
        foreign_keys: bool = True,
    ) -> Iterator["TransactionBatch"]:
        """Sammelt Statements und schickt sie als atomaren Hrana-``batch``.

        Alle Statements laufen in EINER Transaktion und EINEM Roundtrip.
        Scheitert eines, wird nichts committed (Conditions auf jedem Step,
        ROLLBACK am Ende, falls COMMIT nicht lief). Das ist der Unterschied
        zu einer Liste von execute-Requests mit BEGIN/COMMIT, bei der nach
        einem Fehler die restlichen Statements trotzdem weiterlaufen.

        Args:
            mode: "deferred" (SQLite-Default, Write-Lock beim ersten Write),
                "immediate" (Write-Lock sofort; nehmen, wenn erst gelesen und
                dann geschrieben wird, sonst droht SQLITE_BUSY) oder "exclusive".
            foreign_keys: False klammert den Batch mit
                ``PRAGMA foreign_keys=off`` / ``=on``. Nötig für Table-Rebuilds,
                SQLite ignoriert das PRAGMA innerhalb einer Transaktion.

        Nach dem ``with``-Block stehen die Ergebnisse in ``tx.results``
        (eine Liste wie bei ``execute()``, pro Statement).

        Beispiel:
            with db.transaction(mode="immediate") as tx:
                tx.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", [100, 1])
                tx.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", [100, 2])
            print(tx.results[0]["rowcount"])
        """
        mode_upper = mode.upper()
        if mode_upper not in ("DEFERRED", "IMMEDIATE", "EXCLUSIVE"):
            raise BunnyDatabaseError(f"Unbekannter Transaktionsmodus: {mode}", code="ARGUMENT_INVALID")

        batch = TransactionBatch()
        yield batch
        # Bei Exception im with-Block wird nichts geschickt (Generator wird
        # mit throw() beendet, der Code unterhalb läuft nicht).
        if not batch._statements:
            batch.results = []
            return

        for i, (sql, _) in enumerate(batch._statements):
            if _first_keyword(sql) in _TRANSACTION_KEYWORDS:
                raise BunnyDatabaseError(
                    f"Statement {i} beginnt mit {_first_keyword(sql)}; transaction() "
                    "öffnet die Transaktion selbst.",
                    code="ARGUMENT_INVALID", sql=sql, batch_index=i,
                )

        def control(sql: str, condition: dict | None = None) -> dict:
            step = {"stmt": {"sql": sql, "want_rows": False}}
            if condition:
                step["condition"] = condition
            return step

        def ok(step: int) -> dict:
            return {"type": "ok", "step": step}

        unchecked = not foreign_keys
        prelude = [control("PRAGMA foreign_keys=off")] if unchecked else []
        begin = len(prelude)
        first = begin + 1
        last = begin + len(batch._statements)
        commit = last + 1

        steps = [
            *prelude,
            control(f"BEGIN {mode_upper}"),
            *(
                {"stmt": self._build_stmt(sql, args), "condition": ok(begin + i)}
                for i, (sql, args) in enumerate(batch._statements)
            ),
            control("COMMIT", ok(last)),
            # Nur zurückrollen, wenn BEGIN lief und COMMIT nicht.
            control("ROLLBACK", {"type": "and", "conds": [ok(begin), {"type": "not", "cond": ok(commit)}]}),
            *([control("PRAGMA foreign_keys=on")] if unchecked else []),
        ]

        results = self._send([{"type": "batch", "batch": {"steps": steps}}])
        result = results[0]["response"]["result"]
        step_errors = result.get("step_errors") or []
        failed = next((i for i, e in enumerate(step_errors) if e), None)
        if failed is not None:
            err = step_errors[failed]
            idx = failed - first
            in_user_range = 0 <= idx < len(batch._statements)
            raise BunnyDatabaseError(
                err.get("message", "Batch-Statement fehlgeschlagen"),
                code=err.get("code"),
                sql=batch._statements[idx][0] if in_user_range else None,
                batch_index=idx if in_user_range else None,
            )

        step_results = result.get("step_results") or []
        batch.results = [
            self._result_to_dict(step_results[first + i] or {})
            for i in range(len(batch._statements))
        ]


class TransactionBatch:
    """Sammelt Statements für transaction(), kein direkter Server-Kontakt."""

    def __init__(self):
        self._statements: list[tuple[str, Any]] = []
        self.results: list[dict[str, Any]] = []

    def execute(
        self,
        sql: str,
        args: Sequence[Any] | Mapping[str, Any] | None = None,
    ) -> None:
        self._statements.append((sql, args))


# Convenience-Singleton für Flask-Apps mit genau einer DB.
_default: BunnyDatabase | None = None


def get_db() -> BunnyDatabase:
    """Lazy-initialisiert eine globale BunnyDatabase aus den Env-Variablen.

    Einmal pro Worker-Prozess, danach geteilt. httpx.Client ist threadsafe,
    die Erst-Initialisierung hier nicht. Wer Threads hat, legt die Instanz
    beim App-Start in app.extensions ab (siehe flask_example.py).
    """
    global _default
    if _default is None:
        _default = BunnyDatabase.from_env()
    return _default
