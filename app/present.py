"""Baut aus einer Partie die Ansicht für Fernseher, Tablet und Handy.

Nur was hier hineingeschrieben wird, verlässt den Server. Verdeckte Karten und
fremde Schätzungen fehlen deshalb komplett, statt nur ausgeblendet zu sein.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from .engine import CARDS, Game
from .numbers import format_number, short_number
from .questions import DIFFICULTIES

ROUND = {"question": "1. Setzrunde", "hint1": "2. Setzrunde",
         "hint2": "3. Setzrunde", "solution": "Letzte Setzrunde"}
NEXT = {"lobby": "Spiel starten", "question": "Hinweis 1 aufdecken", "hint1": "Hinweis 2 aufdecken",
        "hint2": "Lösung aufdecken", "solution": "Showdown", "showdown": "Nächste Hand",
        "finished": "Noch eine Partie"}


def join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} und {names[-1]}"


def with_unit(value: float, question: dict[str, Any], short: bool = False) -> str:
    text = (short_number if short else format_number)(value, question["kind"])
    return f"{text}\u00a0{question['unit']}".strip()


def _cards(game: Game) -> dict[str, Any]:
    hand = game.hand
    q = hand.question
    cards: dict[str, Any] = {name: {"open": name in hand.revealed} for name in CARDS}
    cards["question"].update(text=q["question"], unit=q["unit"], kind=q["kind"],
                             category=q["category"], difficulty=DIFFICULTIES[q["difficulty"]])
    for name in ("hint1", "hint2"):
        if cards[name]["open"]:
            cards[name]["text"] = q[name]
    if cards["solution"]["open"]:
        short, full = short_number(q["answer"], q["kind"]), format_number(q["answer"], q["kind"])
        cards["solution"].update(
            value=short, full=full if full != short else None, unit=q["unit"], note=q["note"],
            as_of=q["as_of"], source=(urlsplit(q["source"]).hostname or "").removeprefix("www."),
        )
    return cards


def _prompt(game: Game) -> dict[str, str]:
    if game.phase == "lobby":
        count = len(game.active_ids)
        return {"title": "Der Tisch ist eröffnet",
                "detail": "Noch niemand da" if not count else f"{count} am Tisch"}
    if game.phase == "finished":
        return {"title": "Feierabend", "detail": "Danke fürs Mitspielen"}
    hand = game.hand
    names = {p.id: p.name for p in game.players}
    if game.phase == "showdown":
        winners = join_names([names[pid] for pid in game.winners()])
        if game.is_uncontested:
            return {"title": f"{winners} gewinnt kampflos", "detail": "Alle anderen haben gepasst"}
        if len(game.winners()) > 1:
            return {"title": f"{winners} teilen den Pott", "detail": "Gleich dicht dran"}
        return {"title": f"{winners} gewinnt den Pott", "detail": "Am dichtesten dran"}
    if game.phase == "question" and hand.missing:
        done = len(hand.live) - len(hand.missing)
        return {"title": "Schätzt jetzt", "detail": f"{done} von {len(hand.live)} haben geschätzt"}
    starter = hand.starter
    if starter in hand.folded:
        starter = game._following(starter, hand.live)
    return {"title": ROUND[game.phase], "detail": f"{names[starter]} beginnt"}


def _players(game: Game) -> list[dict[str, Any]]:
    hand = game.hand if game.phase != "lobby" else None
    betting = game.phase in CARDS and not (game.phase == "question" and hand.missing)
    winners = game.winners()
    result = []
    for player in game.players:
        roles = []
        if hand and game.phase != "finished":
            roles = [label for label, pid in
                     (("D", hand.dealer), ("SB", hand.small_blind), ("BB", hand.big_blind))
                     if pid == player.id]
        elif game.phase == "lobby" and game.next_dealer == player.id:
            roles = ["D"]
        playing = bool(hand) and game.phase != "finished" and player.id in hand.order
        result.append({
            "id": player.id,
            "name": player.name,
            "out": player.status == "out",
            "playing": playing,
            "folded": playing and player.id in hand.folded,
            "estimated": playing and player.id in hand.estimates,
            "starts": betting and hand.starter == player.id,
            "winner": player.id in winners,
            "roles": roles,
            "phone": player.has_phone,
            "pots": player.pots_won,
        })
    return result


def _blinds(game: Game, now: float) -> dict[str, Any]:
    clock = game.blinds
    hands_left = None
    if clock.mode == "hands" and not clock.is_last:
        hands_left = max(clock.interval - clock.hands_in_level, 0)
    return {
        "small": clock.small(), "big": clock.small() * 2,
        "next_small": None if clock.is_last else clock.small(clock.level + 1),
        "mode": clock.mode, "level": clock.level + 1,
        "remaining": clock.remaining(now), "running": clock.running_since is not None,
        "hands_left": hands_left, "due": clock.is_due(now),
    }


def _result(game: Game) -> dict[str, Any] | None:
    if game.phase != "showdown":
        return None
    q = game.hand.question
    if game.is_uncontested:
        return {"uncontested": True, "ranking": []}
    names = {p.id: p.name for p in game.players}
    return {"uncontested": False, "ranking": [
        {"id": row["id"], "name": names[row["id"]], "rank": row["rank"],
         "text": short_number(row["value"], q["kind"], rounded=True),
         "diff": "Volltreffer" if row["diff"] == 0 else f"{short_number(row['diff'], rounded=True)} daneben"}
        for row in game.ranking()
    ]}


def build_view(game: Game, role: str, now: float, pid: str | None = None) -> dict[str, Any]:
    in_hand = game.hand is not None and game.phase not in ("lobby", "finished")
    view: dict[str, Any] = {
        "code": game.code, "version": game.version, "phase": game.phase,
        "hand": game.hand.no if game.hand else 0,
        "prompt": _prompt(game), "players": _players(game), "blinds": _blinds(game, now),
        "cards": _cards(game) if in_hand else None,
        "result": _result(game),
    }
    if role == "host":
        view["host"] = _host(game)
    # Spielt die Leitung mit, sieht sie wie jedes Handy nur die eigene Schätzung.
    # Ihr Platz kann in der Lobby verschwinden, das Gerät leitet dann weiter.
    if role == "player" or (role == "host" and any(p.id == pid for p in game.players)):
        view["me"] = _me(game, pid)
    return view


def _host(game: Game) -> dict[str, Any]:
    hand = game.hand
    names = {p.id: p.name for p in game.players}
    active = len(game.active_ids)
    label, ready, notice = NEXT[game.phase], True, ""
    missing: list[str] = []
    if game.phase in ("lobby", "showdown") and active < 2:
        ready = False
        notice = "Mindestens zwei am Tisch nötig" if game.phase == "lobby" else "Nur noch eine Person im Spiel"
    if game.phase == "question":
        missing = [names[pid] for pid in hand.missing]
    return {
        "next": label, "ready": ready, "notice": notice, "missing": missing,
        "can_reveal_rest": game.is_uncontested and len(hand.revealed) < len(CARDS),
        "can_swap": game.phase == "question",
        "question_id": hand.question["id"] if hand else None,
        "settings": {
            "categories": game.categories, "difficulties": game.difficulties,
            "blind_mode": game.blinds.mode, "blind_base": game.blinds.base,
            "blind_interval": game.blinds.interval,
        },
    }


def _me(game: Game, pid: str) -> dict[str, Any]:
    player = game.player(pid)
    hand = game.hand if game.phase not in ("lobby", "finished") else None
    me: dict[str, Any] = {"id": pid, "name": player.name, "out": player.status == "out",
                          "playing": bool(hand) and pid in hand.order, "estimate": None, "diff": None}
    if hand and pid in hand.estimates:
        q, value = hand.question, hand.estimates[pid]
        me["estimate"] = format_number(value, q["kind"])
        if "solution" in hand.revealed:
            diff = round(abs(value - q["answer"]), 2)
            me["diff"] = "Volltreffer!" if diff == 0 else f"{with_unit(diff, {**q, 'kind': 'number'})} daneben"
    return me
