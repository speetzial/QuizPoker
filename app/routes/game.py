"""Seiten und Schnittstellen für Fernseher, Tablet und Handy."""

from __future__ import annotations

import io
import json
import threading
import time
from typing import Any

import segno
from flask import (Blueprint, Response, abort, current_app, jsonify, redirect,
                   render_template, request, url_for)

from ..engine import Game, GameError
from ..present import build_view
from ..questions import CATEGORIES, DIFFICULTIES
from .access import (check_role, is_host, leave_seat, make_host, my_seat, read_link, sign_link, take_seat)

bp = Blueprint("game", __name__)

HEARTBEAT = 15  # Sekunden
STREAM_LIFETIME = 600  # danach verbindet sich der Browser von selbst neu
_streams = threading.Semaphore(80)  # Rest der Threads bleibt für normale Anfragen


def store():
    return current_app.extensions["store"]


def book():
    return current_app.extensions["questions"]


def writer():
    return current_app.extensions["writer"]


def public_url(endpoint: str, **values: Any) -> str:
    base = current_app.config["PUBLIC_URL"]
    return base + url_for(endpoint, **values) if base else url_for(endpoint, _external=True, **values)


def fail(message: str, status: int = 400):
    return jsonify(error=message), status


@bp.app_errorhandler(GameError)
def _game_error(exc: GameError):
    return fail(str(exc))


# --- Seiten -------------------------------------------------------------------

@bp.get("/")
def home():
    return render_template("home.html")


@bp.post("/neu")
def new_game():
    game = store().create()
    saved = book().last_settings()
    if saved:
        with store().edit(game.code) as draft:
            try:
                apply_settings(draft, saved)
            except GameError:
                pass  # veraltete Einstellungen, dann gelten die Vorgaben
    make_host(game)
    return redirect(url_for("game.host", code=game.code))


@bp.get("/los")
def go():
    """Nimmt den Code von der Startseite entgegen."""
    code = clean_code(request.args.get("code", ""))
    target = "game.tv" if request.args.get("als") == "tv" else "game.seat"
    with store().read(code) as game:
        if game is None:
            return render_template("home.html", error="Diesen Tisch gibt es nicht. Stimmt der Code?",
                                   code=code), 404
    return redirect(url_for(target, code=code))


def clean_code(raw: str) -> str:
    return "".join(ch for ch in raw.upper() if ch.isalnum())[:4]


@bp.get("/tv/<code>")
def tv(code: str):
    with store().read(clean_code(code)) as game:
        if game is None:
            abort(404)
        return render_template("tv.html", code=game.code,
                               join_label=public_url("game.seat", code=game.code).split("://", 1)[1])


@bp.get("/tablet/<code>")
def host(code: str):
    with store().read(clean_code(code)) as game:
        if game is None:
            abort(404)
        if not is_host(game):
            return render_template("message.html", title="Dieses Gerät leitet den Tisch nicht",
                                   text="Auf dem Tablet, das die Partie eröffnet hat, findest du im Menü "
                                        "den Punkt „Leitung übergeben“."), 403
        return render_template(
            "host.html", code=game.code, categories=CATEGORIES, difficulties=DIFFICULTIES,
            counts=book().counts(),
            join_label=public_url("game.seat", code=game.code).split("://", 1)[1],
            tv_label=public_url("game.tv", code=game.code).split("://", 1)[1])


@bp.get("/s/<code>")
def seat(code: str):
    with store().read(clean_code(code)) as game:
        if game is None:
            abort(404)
        if my_seat(game):
            if is_host(game):  # die Leitung hat ihren Platz auf der eigenen Seite
                return redirect(url_for("game.host", code=game.code))
            return render_template("play.html", code=game.code)
        free = [p for p in game.players if not p.has_phone]
        return render_template("join.html", code=game.code, free=free)


@bp.get("/leitung/<token>")
def take_over(token: str):
    code, gid, _ = read_link(token)
    with store().read(code) as game:
        if game is None or game.gid != gid:
            abort(404)
        make_host(game)
    return redirect(url_for("game.host", code=code))


@bp.get("/platz/<token>")
def take_named_seat(token: str):
    code, gid, pid = read_link(token)
    with store().edit_or_404(code) as game:
        if game.gid != gid:
            abort(404)
        game.player(pid).has_phone = True
        take_seat(game, pid)
    return redirect(url_for("game.seat", code=code))


@bp.get("/qr/<code>.svg")
def qr(code: str):
    """QR-Code zum Beitreten, für die Leitung auch zum Übergeben von Plätzen."""
    kind, pid = request.args.get("fuer", "tisch"), request.args.get("platz", "")
    with store().read(clean_code(code)) as game:
        if game is None:
            abort(404)
        if kind == "tisch":
            target = public_url("game.seat", code=game.code)
        else:
            check_role(game, "host")
            if kind == "leitung":
                target = public_url("game.take_over", token=sign_link(game))
            else:
                target = public_url("game.take_named_seat", token=sign_link(game, game.player(pid).id))
    svg = io.BytesIO()
    segno.make(target, error="m").save(svg, kind="svg", xmldecl=False, scale=8, border=2,
                                       dark="#1a1210", light="#f6efdf", omitsize=True)
    return Response(svg.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "no-store"})


# --- Live-Abgleich --------------------------------------------------------------

def render_state(game: Game, role: str, pid: str | None) -> str:
    now = time.time()
    return json.dumps(build_view(game, role, now, pid), ensure_ascii=False)


@bp.get("/api/<code>/state")
def state(code: str):
    role = request.args.get("als", "tv")
    with store().read(code) as game:
        if game is None:
            abort(404)
        pid = check_role(game, role)
        return Response(render_state(game, role, pid), mimetype="application/json",
                        headers={"Cache-Control": "no-store"})


@bp.get("/api/<code>/stream")
def stream(code: str):
    role = request.args.get("als", "tv")
    games = store()
    with games.read(code) as game:
        if game is None:
            abort(404)
        pid = check_role(game, role)
    if not _streams.acquire(blocking=False):
        return fail("Gerade sind zu viele Geräte verbunden.", 503)  # Browser fragt dann regelmäßig nach

    def events():
        version, started = -1, time.monotonic()
        try:
            while time.monotonic() - started < STREAM_LIFETIME:
                if not games.wait_for_change(code, version, HEARTBEAT):
                    yield "event: da\ndata: 1\n\n"
                    continue
                with games.read(code) as current:
                    if current is None:
                        return
                    try:
                        payload = render_state(current, role, pid)
                    except GameError:  # Platz wurde in der Lobby entfernt
                        yield "event: weg\ndata: {}\n\n"
                        return
                    version = current.version
                yield f"data: {payload}\n\n"
        finally:
            _streams.release()

    return Response(events(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# --- Handy ----------------------------------------------------------------------

def body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


@bp.post("/api/<code>/join")
def join(code: str):
    data = body()
    with store().edit_or_404(code) as game:
        if data.get("claim"):
            player = game.player(str(data["claim"]))
            if player.has_phone:
                raise GameError("Diesen Platz hat schon ein anderes Handy.")
            player.has_phone = True
        else:
            player = game.add_player(str(data.get("name", "")), has_phone=True)
        take_seat(game, player.id)
    return jsonify(ok=True)


@bp.post("/api/<code>/leave")
def leave(code: str):
    """Löst den eigenen Platz von diesem Gerät. Der Platz selbst bleibt am Tisch."""
    with store().edit_or_404(code) as game:
        game.player(check_role(game, "player")).has_phone = False
        leave_seat(game)
    return jsonify(ok=True)


@bp.post("/api/<code>/play")
def play(code: str):
    data = body()
    with store().edit_or_404(code) as game:
        pid = check_role(game, "player")
        # Schützt vor einem Tippen, das erst nach dem Kartenwechsel ankommt.
        if data.get("hand") != (game.hand.no if game.hand else 0):
            raise GameError("Die nächste Hand läuft schon.")
        if data.get("action") == "estimate":
            game.estimate(pid, data.get("value"))
        elif data.get("action") == "fold":
            game.fold(pid)
        else:
            abort(400)
    return jsonify(ok=True)


# --- Tablet ---------------------------------------------------------------------

def draw_question(game: Game) -> dict[str, Any]:
    last = game.hand.question["category"] if game.hand else None
    question = book().pick(game.categories, game.difficulties, game.used_questions, last)
    if question is None:
        raise GameError("Für diese Auswahl sind alle Fragen gespielt. Bitte mehr Kategorien "
                        "oder Schwierigkeiten zulassen.")
    return question


def whole(value: Any, low: int, high: int, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = low - 1
    if not low <= number <= high:
        raise GameError(f"{label} muss zwischen {low} und {high} liegen.")
    return number


def apply_settings(game: Game, data: dict[str, Any]) -> None:
    if "categories" in data:
        chosen = [c for c in CATEGORIES if c in (data["categories"] or [])]
        game.categories = [] if len(chosen) == len(CATEGORIES) else chosen
    if "difficulties" in data:
        chosen = [d for d in DIFFICULTIES if d in (data["difficulties"] or [])]
        if not chosen:
            raise GameError("Mindestens eine Schwierigkeit muss dabei sein.")
        game.difficulties = chosen
    clock = game.blinds
    if "blind_mode" in data:
        if data["blind_mode"] not in ("time", "hands", "off"):
            raise GameError("Unbekannte Blind-Einstellung.")
        if data["blind_mode"] != clock.mode:
            clock.mode = data["blind_mode"]
            clock.interval = 6 if clock.mode == "hands" else 15
            clock.set_level(clock.level, time.time())
    if "blind_base" in data:
        clock.base = whole(data["blind_base"], 1, 10000, "Der Small Blind")
    if "blind_interval" in data:
        clock.interval = whole(data["blind_interval"], 1, 120, "Der Abstand")


@bp.post("/api/<code>/host")
def host_action(code: str):
    data = body()
    action = str(data.get("action", ""))
    now = time.time()
    played: str | None = None
    settings: dict[str, Any] | None = None

    with store().edit_or_404(code) as game:
        check_role(game, "host")
        pid = str(data.get("player", ""))

        if action == "next":
            # Doppeltes Tippen darf nicht zwei Karten aufdecken.
            if data.get("phase") != game.phase or data.get("hand") != (game.hand.no if game.hand else 0):
                return jsonify(ok=True)
            if game.phase in ("lobby", "showdown"):
                question = draw_question(game)
                game.deal(question, now)
                played = question["id"]
            elif game.phase == "finished":
                game.rematch()
            else:
                game.advance(force=bool(data.get("force")))
        elif action == "swap":
            question = draw_question(game)
            game.swap_question(question)
            played = question["id"]
        elif action == "reveal_rest":
            game.reveal_rest()
        elif action == "finish":
            game.finish(now)
        elif action == "add":
            game.add_player(str(data.get("name", "")))
        elif action == "rename":
            game.rename(pid, str(data.get("name", "")))
        elif action == "remove":
            game.remove_player(pid)
        elif action == "order":
            game.reorder([str(i) for i in data.get("ids") or []])
        elif action == "dealer":
            game.set_next_dealer(pid)
        elif action in ("out", "back"):
            game.set_status(pid, "out" if action == "out" else "active")
        elif action == "fold":
            game.fold(pid)
        elif action == "unfold":
            game.unfold(pid)
        elif action == "estimate":
            game.estimate(pid, data.get("value"))
        elif action == "clear_estimate":
            game.clear_estimate(pid)
        elif action == "settings":
            apply_settings(game, data)
            settings = {"categories": game.categories or list(CATEGORIES),
                        "difficulties": game.difficulties, "blind_mode": game.blinds.mode,
                        "blind_base": game.blinds.base, "blind_interval": game.blinds.interval}
        elif action == "clock":
            game.blinds.resume(now) if data.get("run") else game.blinds.pause(now)
        elif action == "level":
            game.blinds.set_level(game.blinds.level + (1 if data.get("up") else -1), now)
        elif action == "flag":
            if game.hand is None:
                raise GameError("Gerade liegt keine Frage auf dem Tisch.")
        else:
            abort(400)
        flagged = game.hand.question["id"] if action == "flag" else None

    if played:
        book().mark_played(played)
    if settings:
        book().remember_settings(settings)
    if flagged:
        book().set_flagged(flagged, True)
    return jsonify(ok=True)


@bp.get("/health")
def health():
    return jsonify(ok=True, questions=len(book().all()))
