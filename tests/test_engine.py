import json

import pytest

from app.engine import BLIND_LADDER, Game, GameError
from app.numbers import format_number, parse_estimate, short_number


def question(qid=1, answer=100):
    return {"id": qid, "answer": answer, "kind": "number", "unit": "Meter", "question": "?",
            "hint1": "a", "hint2": "b", "note": "", "source": "", "as_of": None,
            "category": "Geografie", "difficulty": 1}


def table(*names, answer=100, dealer=None):
    game = Game(code="TEST", gid="x")
    ids = {name: game.add_player(name).id for name in names}
    if dealer:
        game.set_next_dealer(ids[dealer])
    game.deal(question(answer=answer), now=0)
    return game, ids


def play_to(game, phase, estimates=None):
    for i, pid in enumerate(game.hand.live):
        if pid not in game.hand.estimates:
            game.estimate(pid, (estimates or {}).get(pid, 100 + i))
    while game.phase != phase:
        game.advance()


# --- Positionen -------------------------------------------------------------

def test_positions_with_four_players():
    game, ids = table("A", "B", "C", "D", dealer="A")
    hand = game.hand
    assert (hand.dealer, hand.small_blind, hand.big_blind) == (ids["A"], ids["B"], ids["C"])
    assert hand.starter == ids["D"], "vor dem ersten Hinweis beginnt der Platz nach dem Big Blind"


def test_three_players_dealer_starts_first_round():
    game, ids = table("A", "B", "C", dealer="A")
    assert game.hand.starter == ids["A"]


def test_heads_up_dealer_is_small_blind():
    game, ids = table("A", "B", dealer="A")
    hand = game.hand
    assert (hand.dealer, hand.small_blind, hand.big_blind) == (ids["A"], ids["A"], ids["B"])
    assert hand.starter == ids["A"]
    play_to(game, "hint1")
    assert game.hand.starter == ids["B"], "nach der Karte beginnt zu zweit der Big Blind"


def test_starter_skips_folded_players():
    game, ids = table("A", "B", "C", "D", dealer="A")
    for pid in game.hand.order:
        game.estimate(pid, 50)
    game.fold(ids["B"])
    game.advance()
    assert game.hand.starter == ids["C"]


def test_button_moves_and_skips_eliminated():
    game, ids = table("A", "B", "C", "D", dealer="A")
    play_to(game, "showdown")
    game.set_status(ids["B"], "out")
    game.deal(question(2), now=0)
    assert game.hand.dealer == ids["C"]
    assert game.hand.small_blind == ids["D"]
    assert game.hand.big_blind == ids["A"]
    assert ids["B"] not in game.hand.order


def test_button_moves_on_when_dealer_was_eliminated():
    game, ids = table("A", "B", "C", "D", dealer="B")
    play_to(game, "showdown")
    game.set_status(ids["B"], "out")
    game.deal(question(2), now=0)
    assert game.hand.dealer == ids["C"]


def test_elimination_down_to_heads_up_and_return():
    game, ids = table("A", "B", "C", dealer="A")
    play_to(game, "showdown")
    game.set_status(ids["C"], "out")
    game.deal(question(2), now=0)
    assert game.hand.dealer == game.hand.small_blind == ids["B"]
    play_to(game, "showdown")
    game.set_status(ids["C"], "active")
    game.deal(question(3), now=0)
    assert game.hand.order == [ids["A"], ids["B"], ids["C"]]
    assert game.hand.dealer == ids["C"]


def test_every_player_deals_once_per_orbit():
    game, ids = table("A", "B", "C", "D", "E", dealer="A")
    dealers = [game.hand.dealer]
    for no in range(2, 6):
        play_to(game, "showdown")
        game.deal(question(no), now=0)
        dealers.append(game.hand.dealer)
    assert dealers == [ids[n] for n in "ABCDE"]


def test_late_joiner_waits_for_next_hand():
    game, ids = table("A", "B", dealer="A")
    late = game.add_player("C").id
    with pytest.raises(GameError):
        game.estimate(late, 5)
    play_to(game, "showdown")
    game.deal(question(2), now=0)
    assert late in game.hand.order


def test_needs_two_active_players():
    game = Game(code="TEST", gid="x")
    game.add_player("A")
    with pytest.raises(GameError):
        game.deal(question(), now=0)


# --- Ablauf -----------------------------------------------------------------

def test_cards_are_revealed_in_order():
    game, _ = table("A", "B")
    seen = [list(game.hand.revealed)]
    for pid in game.hand.order:
        game.estimate(pid, 1)
    while game.phase != "showdown":
        game.advance()
        seen.append(list(game.hand.revealed))
    assert seen[-1] == ["question", "hint1", "hint2", "solution"]
    assert [len(s) for s in seen] == [1, 2, 3, 4, 4]


def test_advance_waits_for_estimates_and_force_folds_missing():
    game, ids = table("A", "B", "C")
    with pytest.raises(GameError):
        game.advance(force=True)
    game.estimate(ids["A"], 1)
    game.estimate(ids["B"], 2)
    with pytest.raises(GameError):
        game.advance()
    game.advance(force=True)
    assert game.phase == "hint1"
    assert game.hand.folded == [ids["C"]]


def test_estimate_is_final_until_host_returns_it():
    game, ids = table("A", "B")
    game.estimate(ids["A"], "12.5")
    with pytest.raises(GameError):
        game.estimate(ids["A"], 13)
    game.clear_estimate(ids["A"])
    game.estimate(ids["A"], 13)
    assert game.hand.estimates[ids["A"]] == 13
    game.estimate(ids["B"], 1)
    game.advance()
    with pytest.raises(GameError):
        game.clear_estimate(ids["A"])


def test_last_player_standing_wins_and_fold_can_be_undone():
    game, ids = table("A", "B", "C")
    play_to(game, "hint1")
    game.fold(ids["A"])
    game.fold(ids["B"])
    assert game.phase == "showdown" and game.is_uncontested
    assert game.winners() == [ids["C"]]
    with pytest.raises(GameError):
        game.fold(ids["C"])
    game.unfold(ids["B"])
    assert game.phase == "hint1" and not game.is_uncontested


def test_unfold_after_all_cards_are_open_stays_in_showdown():
    game, ids = table("A", "B")
    play_to(game, "hint1")
    game.fold(ids["A"])
    game.reveal_rest()
    game.unfold(ids["A"])
    assert game.phase == "showdown"
    assert len(game.ranking()) == 2


def test_forgotten_fold_in_showdown_changes_winner():
    game, ids = table("A", "B", "C")
    play_to(game, "showdown", {ids["A"]: 100, ids["B"]: 90, ids["C"]: 50})
    assert game.winners() == [ids["A"]]
    game.fold(ids["A"])
    assert game.winners() == [ids["B"]]


def test_swap_question_resets_estimates():
    game, ids = table("A", "B")
    game.estimate(ids["A"], 1)
    game.swap_question(question(9))
    assert game.hand.estimates == {} and game.hand.question["id"] == 9
    assert game.used_questions == [1, 9]
    play_to(game, "hint1")
    with pytest.raises(GameError):
        game.swap_question(question(10))


# --- Auswertung -------------------------------------------------------------

def test_ranking_and_split_pot():
    game, ids = table("A", "B", "C", "D")
    play_to(game, "showdown", {ids["A"]: 90, ids["B"]: 110, ids["C"]: 101.5, ids["D"]: 300})
    ranks = {row["id"]: row["rank"] for row in game.ranking()}
    assert ranks == {ids["C"]: 1, ids["A"]: 2, ids["B"]: 2, ids["D"]: 4}
    game.fold(ids["C"])
    assert sorted(game.winners()) == sorted([ids["A"], ids["B"]])


def test_decimal_distances_tie_despite_float_noise():
    game, ids = table("A", "B", answer=9.58)
    play_to(game, "showdown", {ids["A"]: 9.48, ids["B"]: 9.68})
    assert len(game.winners()) == 2


def test_pots_are_counted_once_per_hand():
    game, ids = table("A", "B")
    play_to(game, "showdown", {ids["A"]: 100, ids["B"]: 1})
    game.deal(question(2), now=0)
    assert game.player(ids["A"]).pots_won == 1
    play_to(game, "showdown", {ids["A"]: 100, ids["B"]: 1})
    game.finish(now=0)
    assert game.player(ids["A"]).pots_won == 2
    game.rematch()
    assert game.phase == "lobby" and game.player(ids["A"]).pots_won == 0


# --- Blinds -----------------------------------------------------------------

def test_time_blinds_rise_only_between_hands():
    game, _ = table("A", "B")
    clock = game.blinds
    assert clock.small() == 5
    assert clock.remaining(now=60) == 14 * 60
    assert clock.remaining(now=5000) == 0
    assert clock.small() == 5
    play_to(game, "showdown")
    game.deal(question(2), now=5000)
    assert clock.small() == 10
    assert clock.remaining(now=5000) == 15 * 60


def test_pause_stops_the_clock():
    game, _ = table("A", "B")
    game.blinds.pause(now=100)
    assert game.blinds.remaining(now=9999) == 800
    game.blinds.resume(now=9999)
    assert game.blinds.remaining(now=10099) == 700


def test_hand_blinds():
    game, _ = table("A", "B")
    game.blinds.mode, game.blinds.interval = "hands", 2
    levels = [game.blinds.level]
    for no in range(2, 6):
        play_to(game, "showdown")
        game.deal(question(no), now=0)
        levels.append(game.blinds.level)
    assert levels == [0, 0, 1, 1, 2]


def test_blinds_stop_at_last_level():
    game, _ = table("A", "B")
    game.blinds.set_level(99, now=0)
    assert game.blinds.level == len(BLIND_LADDER) - 1
    assert game.blinds.remaining(now=10) is None
    assert not game.blinds.is_due(now=1e9)


# --- Namen, Speichern, Zahlen -----------------------------------------------

def test_names_are_unique_and_limited():
    game = Game(code="TEST", gid="x")
    game.add_player("  Kim ")
    for bad in ("kim", "", "x" * 15):
        with pytest.raises(GameError):
            game.add_player(bad)
    for i in range(9):
        game.add_player(f"P{i}")
    with pytest.raises(GameError):
        game.add_player("Zuviel")


def test_reorder_needs_the_same_players():
    game = Game(code="TEST", gid="x")
    a, b = game.add_player("A").id, game.add_player("B").id
    game.reorder([b, a])
    assert [p.name for p in game.players] == ["B", "A"]
    with pytest.raises(GameError):
        game.reorder([a])


def test_survives_json_roundtrip():
    game, ids = table("A", "B", "C")
    play_to(game, "hint2")
    copy = Game.from_dict(json.loads(json.dumps(game.to_dict())))
    assert copy == game
    copy.advance()
    assert copy.phase == "solution"


def test_number_formats():
    assert format_number(1250000) == "1.250.000"
    assert format_number(3.5) == "3,5"
    assert format_number(1234.05) == "1.234,05"
    assert format_number(1989, "year") == "1989"
    assert short_number(149600000) == "149,6\u00a0Mio."
    assert short_number(1234567) == "1.234.567"
    assert short_number(1234567, rounded=True) == "1,23\u00a0Mio."
    assert parse_estimate("5.0") == 5


@pytest.mark.parametrize("bad", ["", "abc", "-3", "1,5", "1e9", "nan", "1.234", "9" * 16])
def test_rejects_bad_estimates(bad):
    with pytest.raises(ValueError):
        parse_estimate(bad)
