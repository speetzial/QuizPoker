"""Wer darf was: Rollen stehen signiert im Session-Cookie."""

from __future__ import annotations

from flask import abort, current_app, session
from itsdangerous import BadSignature, URLSafeSerializer

from ..engine import Game

KEEP_GAMES = 8


def _remember(kind: str, code: str, value: object) -> None:
    entries = dict(session.get(kind, {}))
    entries.pop(code, None)
    entries[code] = value
    session[kind] = dict(list(entries.items())[-KEEP_GAMES:])
    session.permanent = True


def make_host(game: Game) -> None:
    _remember("hosts", game.code, game.gid)


def is_host(game: Game) -> bool:
    return session.get("hosts", {}).get(game.code) == game.gid


def take_seat(game: Game, pid: str) -> None:
    _remember("seats", game.code, [game.gid, pid])


def leave_seat(game: Game) -> None:
    session["seats"] = {code: seat for code, seat in session.get("seats", {}).items() if code != game.code}


def my_seat(game: Game) -> str | None:
    gid, pid = session.get("seats", {}).get(game.code, (None, None))
    if gid != game.gid or all(p.id != pid for p in game.players):
        return None
    return pid


def check_role(game: Game, role: str) -> str | None:
    """Bricht ab, wenn das Gerät die Rolle nicht hat. Liefert den eigenen Platz."""
    if role == "tv":
        return None
    if role == "host" and is_host(game):
        return my_seat(game)  # die Leitung darf selbst mitspielen
    if role == "player" and (pid := my_seat(game)):
        return pid
    abort(403)


def _serializer() -> URLSafeSerializer:
    return URLSafeSerializer(current_app.secret_key, salt="quizpoker-link")


def sign_link(game: Game, pid: str = "") -> str:
    """Link, der ein anderes Gerät zur Spielleitung oder zu einem Platz macht."""
    return _serializer().dumps([game.code, game.gid, pid])


def read_link(token: str) -> tuple[str, str, str]:
    try:
        code, gid, pid = _serializer().loads(token)
    except (BadSignature, ValueError):
        abort(404)
    return code, gid, pid
