"""Spiellogik von QuizPoker, ohne Flask und ohne Datenbank.

Ein `Game` kennt Sitzordnung, Blinds und die laufende Hand. Chips verwaltet
die App bewusst nicht, die liegen echt auf dem Tisch.

Ablauf einer Hand:
    question  Frage liegt offen, alle schätzen, danach 1. Setzrunde
    hint1     2. Setzrunde
    hint2     3. Setzrunde
    solution  letzte Setzrunde
    showdown  Schätzungen werden verglichen
"""

from __future__ import annotations

import secrets
from dataclasses import asdict, dataclass, field
from typing import Any

from .numbers import parse_estimate

CARDS = ("question", "hint1", "hint2", "solution")
MAX_PLAYERS = 10
MAX_NAME = 14

# Vielfache des kleinsten Small Blind. Aus 5 wird 5, 10, 15, 25, 50, 75, ...
BLIND_LADDER = (1, 2, 3, 5, 10, 15, 20, 30, 40, 60, 100)


class GameError(Exception):
    """Regelverstoß mit einer Meldung, die so in der Oberfläche stehen darf."""


@dataclass
class Player:
    id: str
    name: str
    status: str = "active"  # active | out
    has_phone: bool = False
    pots_won: int = 0


@dataclass
class BlindClock:
    mode: str = "time"  # time | hands | off
    base: int = 5
    interval: int = 15  # Minuten oder Hände, je nach mode
    level: int = 0
    elapsed: float = 0.0
    running_since: float | None = None
    hands_in_level: int = 0

    def small(self, level: int | None = None) -> int:
        level = self.level if level is None else level
        return self.base * BLIND_LADDER[min(level, len(BLIND_LADDER) - 1)]

    @property
    def is_last(self) -> bool:
        return self.level >= len(BLIND_LADDER) - 1

    def elapsed_at(self, now: float) -> float:
        running = now - self.running_since if self.running_since is not None else 0.0
        return self.elapsed + max(running, 0.0)

    def remaining(self, now: float) -> float | None:
        if self.mode != "time" or self.is_last:
            return None
        return max(self.interval * 60 - self.elapsed_at(now), 0.0)

    def pause(self, now: float) -> None:
        self.elapsed = self.elapsed_at(now)
        self.running_since = None

    def resume(self, now: float) -> None:
        if self.running_since is None:
            self.running_since = now

    def set_level(self, level: int, now: float) -> None:
        self.level = max(0, min(level, len(BLIND_LADDER) - 1))
        self.elapsed = 0.0
        self.hands_in_level = 0
        if self.running_since is not None:
            self.running_since = now

    def is_due(self, now: float) -> bool:
        if self.is_last or self.mode == "off":
            return False
        if self.mode == "hands":
            return self.hands_in_level >= self.interval
        return self.elapsed_at(now) >= self.interval * 60

    def on_deal(self, now: float) -> None:
        """Blinds steigen nur zwischen zwei Händen, nie mittendrin."""
        if self.is_due(now):
            self.set_level(self.level + 1, now)
        self.hands_in_level += 1


@dataclass
class Hand:
    no: int
    question: dict[str, Any]
    order: list[str]
    dealer: str
    small_blind: str
    big_blind: str
    starter: str | None = None
    estimates: dict[str, float] = field(default_factory=dict)
    folded: list[str] = field(default_factory=list)
    revealed: list[str] = field(default_factory=lambda: ["question"])
    # Phase, in der alle bis auf einen gepasst haben. Damit lässt sich ein
    # versehentliches Passen zurücknehmen.
    ended_in: str | None = None

    @property
    def live(self) -> list[str]:
        return [pid for pid in self.order if pid not in self.folded]

    @property
    def missing(self) -> list[str]:
        return [pid for pid in self.live if pid not in self.estimates]


@dataclass
class Game:
    code: str
    gid: str
    phase: str = "lobby"  # lobby | question | hint1 | hint2 | solution | showdown | finished
    version: int = 1
    players: list[Player] = field(default_factory=list)
    blinds: BlindClock = field(default_factory=BlindClock)
    categories: list[str] = field(default_factory=list)  # leer = alle
    difficulties: list[int] = field(default_factory=lambda: [1, 2, 3])
    hand: Hand | None = None
    dealer: str | None = None
    next_dealer: str | None = None
    used_questions: list[str] = field(default_factory=list)
    created_at: float = 0.0
    updated_at: float = 0.0

    # --- Speichern und Laden -------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Game":
        data = dict(data)
        data["players"] = [Player(**p) for p in data["players"]]
        data["blinds"] = BlindClock(**data["blinds"])
        data["hand"] = Hand(**data["hand"]) if data["hand"] else None
        return cls(**data)

    # --- Spieler und Sitzordnung ---------------------------------------------

    def player(self, pid: str) -> Player:
        for player in self.players:
            if player.id == pid:
                return player
        raise GameError("Diesen Platz gibt es nicht mehr.")

    @property
    def active_ids(self) -> list[str]:
        return [p.id for p in self.players if p.status == "active"]

    def _clean_name(self, name: str, own_id: str | None = None) -> str:
        name = " ".join(str(name).split())
        if not name:
            raise GameError("Bitte einen Namen eingeben.")
        if len(name) > MAX_NAME:
            raise GameError(f"Der Name darf höchstens {MAX_NAME} Zeichen haben.")
        if any(p.name.casefold() == name.casefold() and p.id != own_id for p in self.players):
            raise GameError(f"„{name}“ sitzt schon am Tisch.")
        return name

    def add_player(self, name: str, has_phone: bool = False) -> Player:
        if self.phase == "finished":
            raise GameError("Diese Partie ist schon zu Ende.")
        name = self._clean_name(name)
        if len(self.players) >= MAX_PLAYERS:
            raise GameError(f"Am Tisch ist nur Platz für {MAX_PLAYERS}.")
        player = Player(id=secrets.token_hex(4), name=name, has_phone=has_phone)
        self.players.append(player)
        return player

    def rename(self, pid: str, name: str) -> None:
        self.player(pid).name = self._clean_name(name, own_id=pid)

    def remove_player(self, pid: str) -> None:
        player = self.player(pid)
        if self.phase != "lobby":
            raise GameError("Während der Partie bitte „Ausgeschieden“ verwenden.")
        self.players.remove(player)
        if self.next_dealer == pid:
            self.next_dealer = None

    def reorder(self, ids: list[str]) -> None:
        if sorted(ids) != sorted(p.id for p in self.players):
            raise GameError("Die Sitzordnung hat sich gerade geändert. Bitte noch einmal.")
        by_id = {p.id: p for p in self.players}
        self.players = [by_id[pid] for pid in ids]

    def set_status(self, pid: str, status: str) -> None:
        """Scheidet aus oder kommt zurück. Gilt ab der nächsten Hand."""
        if status not in ("active", "out"):
            raise GameError("Unbekannter Status.")
        self.player(pid).status = status

    def set_next_dealer(self, pid: str) -> None:
        if self.player(pid).status != "active":
            raise GameError("Wer ausgeschieden ist, kann nicht geben.")
        self.next_dealer = pid

    def _following(self, pid: str | None, pool: list[str]) -> str:
        """Nächster Platz im Uhrzeigersinn nach `pid`, der in `pool` vorkommt."""
        ids = [p.id for p in self.players]
        start = ids.index(pid) if pid in ids else -1
        for step in range(1, len(ids) + 1):
            candidate = ids[(start + step) % len(ids)]
            if candidate in pool:
                return candidate
        raise GameError("Es ist niemand mehr am Tisch.")

    # --- Hand ----------------------------------------------------------------

    def deal(self, question: dict[str, Any], now: float) -> None:
        """Startet die Partie oder die nächste Hand."""
        if self.phase not in ("lobby", "showdown"):
            raise GameError("Die laufende Hand ist noch nicht vorbei.")
        active = self.active_ids
        if len(active) < 2:
            raise GameError("Zum Spielen braucht es mindestens zwei.")

        if self.phase == "lobby":
            self.blinds.resume(now)
            dealer = self.next_dealer or secrets.choice(active)
        else:
            self._credit_winners()
            dealer = self.next_dealer or self._following(self.dealer, active)
        if dealer not in active:
            dealer = self._following(dealer, active)

        if len(active) == 2:
            # Zu zweit gibt der Small Blind.
            small = dealer
        else:
            small = self._following(dealer, active)
        big = self._following(small, active)

        self.blinds.on_deal(now)
        self.dealer = dealer
        self.next_dealer = None
        self.hand = Hand(
            no=(self.hand.no if self.hand else 0) + 1,
            question=question,
            order=active,
            dealer=dealer,
            small_blind=small,
            big_blind=big,
            starter=self._following(big, active),
        )
        self.used_questions.append(question["id"])
        self.phase = "question"

    def swap_question(self, question: dict[str, Any]) -> None:
        """Neue Frage für dieselbe Hand, wenn jemand die alte schon kennt."""
        hand = self._running_hand()
        if self.phase != "question":
            raise GameError("Die Frage lässt sich nur vor dem ersten Hinweis tauschen.")
        hand.question = question
        hand.estimates = {}
        hand.folded = []
        self.used_questions.append(question["id"])

    def _running_hand(self) -> Hand:
        if self.hand is None or self.phase not in (*CARDS, "showdown"):
            raise GameError("Gerade läuft keine Hand.")
        return self.hand

    def estimate(self, pid: str, raw: object) -> None:
        hand = self._running_hand()
        if self.phase != "question":
            raise GameError("Die Schätzungen sind schon geschlossen.")
        if pid not in hand.order:
            raise GameError("Du steigst mit der nächsten Hand ein.")
        if pid in hand.folded:
            raise GameError("Du hast in dieser Hand schon gepasst.")
        if pid in hand.estimates:
            raise GameError("Deine Schätzung liegt schon auf dem Tisch.")
        try:
            hand.estimates[pid] = parse_estimate(raw)
        except ValueError as exc:
            raise GameError(str(exc)) from None

    def clear_estimate(self, pid: str) -> None:
        hand = self._running_hand()
        if self.phase != "question":
            raise GameError("Die Schätzungen sind schon geschlossen.")
        hand.estimates.pop(pid, None)

    def fold(self, pid: str) -> None:
        hand = self._running_hand()
        if pid not in hand.order:
            raise GameError("Dieser Platz spielt in dieser Hand nicht mit.")
        if pid in hand.folded:
            return
        if len(hand.live) == 1:
            raise GameError("Wer als Letztes übrig ist, kann nicht passen.")
        hand.folded.append(pid)
        if len(hand.live) == 1 and self.phase != "showdown":
            hand.ended_in = self.phase
            self.phase = "showdown"

    def unfold(self, pid: str) -> None:
        """Nimmt ein versehentliches Passen zurück."""
        hand = self._running_hand()
        if pid not in hand.folded:
            return
        back_to = self.phase
        if self.phase == "showdown" and hand.ended_in and hand.revealed[-1] == hand.ended_in:
            back_to = hand.ended_in
        if pid not in hand.estimates and back_to != "question":
            raise GameError("Ohne Schätzung geht es nicht zurück in die Hand.")
        hand.folded.remove(pid)
        hand.ended_in = None
        self.phase = back_to

    def advance(self, force: bool = False) -> None:
        """Deckt die nächste Karte auf oder geht zum Showdown."""
        hand = self._running_hand()
        if self.phase == "showdown":
            raise GameError("Diese Hand ist schon vorbei.")
        if self.phase == "question" and hand.missing:
            if not force:
                raise GameError("Es fehlen noch Schätzungen.")
            if len(hand.live) - len(hand.missing) < 1:
                raise GameError("Es hat noch niemand geschätzt.")
            for pid in hand.missing:
                self.fold(pid)
            if self.phase == "showdown":
                return
        if self.phase == "solution":
            self.phase = "showdown"
            return
        self.phase = CARDS[CARDS.index(self.phase) + 1]
        hand.revealed.append(self.phase)
        # Ab der zweiten Setzrunde beginnt links vom Dealer, wer noch dabei ist.
        hand.starter = self._following(hand.dealer, hand.live)

    def reveal_rest(self) -> None:
        """Zeigt nach einem kampflosen Pott trotzdem alle Karten."""
        hand = self._running_hand()
        if self.phase != "showdown":
            raise GameError("Das geht erst, wenn die Hand vorbei ist.")
        hand.revealed = list(CARDS)

    # --- Auswertung ----------------------------------------------------------

    def ranking(self) -> list[dict[str, Any]]:
        """Alle noch beteiligten Schätzungen, die beste zuerst.

        Gleicher Abstand bedeutet gleicher Rang. Die Reihenfolge hilft auch
        beim Verteilen von Side Pots.
        """
        hand = self._running_hand()
        answer = hand.question["answer"]
        rows = [
            {"id": pid, "value": hand.estimates[pid],
             "diff": round(abs(hand.estimates[pid] - answer), 2)}
            for pid in hand.live if pid in hand.estimates
        ]
        rows.sort(key=lambda row: row["diff"])
        for index, row in enumerate(rows):
            tied = index > 0 and rows[index - 1]["diff"] == row["diff"]
            row["rank"] = rows[index - 1]["rank"] if tied else index + 1
        return rows

    @property
    def is_uncontested(self) -> bool:
        return self.phase == "showdown" and self.hand is not None and len(self.hand.live) == 1

    def winners(self) -> list[str]:
        if self.phase != "showdown" or self.hand is None:
            return []
        if self.is_uncontested:
            return list(self.hand.live)
        return [row["id"] for row in self.ranking() if row["rank"] == 1]

    def _credit_winners(self) -> None:
        for pid in self.winners():
            self.player(pid).pots_won += 1

    def finish(self, now: float) -> None:
        if self.phase == "lobby":
            raise GameError("Die Partie hat noch nicht begonnen.")
        if self.phase == "showdown":
            self._credit_winners()
        self.blinds.pause(now)
        self.phase = "finished"

    def rematch(self) -> None:
        """Zurück in die Lobby, mit denselben Leuten und frischen Blinds."""
        if self.phase != "finished":
            raise GameError("Die Partie läuft noch.")
        for player in self.players:
            player.status = "active"
            player.pots_won = 0
        self.blinds.level = 0
        self.blinds.elapsed = 0.0
        self.blinds.hands_in_level = 0
        self.hand = None
        self.dealer = None
        self.next_dealer = None
        self.phase = "lobby"
