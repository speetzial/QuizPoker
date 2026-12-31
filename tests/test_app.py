import json

import pytest

from app import create_app
from app.db import LocalDatabase
from app.questions import QuestionBook, QuestionError, validate
from app.db import Writer, init_schema

from .conftest import ANSWER, HINT1, HINT2, NOTE, FakeBunny, make_seeds


class Seat:
    """Ein Gerät mit eigenem Cookie-Speicher."""

    def __init__(self, app, code, role):
        self.client, self.code, self.role = app.test_client(), code, role

    def state(self):
        response = self.client.get(f"/api/{self.code}/state?als={self.role}")
        assert response.status_code == 200, response.text
        return response.get_json()

    def post(self, path, **data):
        return self.client.post(f"/api/{self.code}/{path}", json=data)

    def play(self, **data):
        return self.post("play", hand=self.state()["hand"], **data)

    def next(self, **data):
        state = self.state()
        return self.post("host", action="next", phase=state["phase"], hand=state["hand"], **data)


@pytest.fixture
def game(app):
    host = Seat(app, "", "host")
    location = host.client.post("/neu").headers["Location"]
    host.code = location.rsplit("/", 1)[1]
    players = []
    for name in ("Nora", "Kim", "Toni"):
        seat = Seat(app, host.code, "player")
        assert seat.post("join", name=name).status_code == 200
        players.append(seat)
    return host, players, Seat(app, host.code, "tv")


def test_full_hand_and_secrecy(game):
    host, players, tv = game
    assert host.next().status_code == 200
    devices = [host, tv, *players]

    def dump(device):
        return json.dumps(device.state(), ensure_ascii=False)

    for i, seat in enumerate(players):
        assert seat.play(action="estimate", value=str(4000 + i * 700)).status_code == 200
    for device in devices:
        text = dump(device)
        for secret in (str(ANSWER), "4.711", HINT1, HINT2, NOTE, "example.org"):
            assert secret not in text, f"{device.role} sieht {secret}"
    # 4000, 4700 und 5400: Jede Schätzung kennt nur das eigene Handy.
    for text in (dump(host), dump(tv), dump(players[0])):
        assert "4.700" not in text and "4700" not in text
    assert players[1].state()["me"]["estimate"] == "4.700"

    host.next()
    assert HINT1 in dump(tv) and HINT2 not in dump(tv)
    host.next()
    assert HINT2 in dump(tv) and "4.711" not in dump(tv)
    host.next()
    assert tv.state()["cards"]["solution"]["value"] == "4.711"
    assert "4.700" not in dump(tv), "Schätzungen bleiben bis zum Showdown verdeckt"
    assert players[1].state()["me"]["diff"] == "11\u00a0Meter daneben"
    host.next()
    state = tv.state()
    assert [row["name"] for row in state["result"]["ranking"]] == ["Kim", "Toni", "Nora"]
    assert state["prompt"]["title"] == "Kim gewinnt den Pott"


def test_folded_estimates_stay_hidden(game):
    host, players, tv = game
    host.next()
    for seat, value in zip(players, ("4711", "1", "2")):
        seat.play(action="estimate", value=value)
    players[0].play(action="fold")
    for _ in range(4):
        host.next()
    state = tv.state()
    assert [row["name"] for row in state["result"]["ranking"]] == ["Toni", "Kim"]
    assert "Volltreffer" not in json.dumps(state)


def test_uncontested_pot_keeps_cards_closed(game):
    host, players, tv = game
    host.next()
    for seat in players:
        seat.play(action="estimate", value="5")
    players[0].play(action="fold")
    players[1].play(action="fold")
    state = tv.state()
    assert state["phase"] == "showdown" and state["result"] == {"uncontested": True, "ranking": []}
    assert not state["cards"]["solution"]["open"]
    assert host.post("host", action="reveal_rest").status_code == 200
    assert tv.state()["cards"]["solution"]["value"] == "4.711"


def test_double_tap_reveals_only_one_card(game):
    host, players, _ = game
    host.next()
    for seat in players:
        seat.play(action="estimate", value="5")
    seen = host.state()
    for _ in range(3):
        host.post("host", action="next", phase=seen["phase"], hand=seen["hand"])
    assert host.state()["phase"] == "hint1"


def test_roles_are_enforced(app, game):
    host, players, _ = game
    stranger = Seat(app, host.code, "tv")
    assert stranger.post("host", action="next", phase="lobby", hand=0).status_code == 403
    assert players[0].post("host", action="next", phase="lobby", hand=0).status_code == 403
    assert stranger.post("play", action="fold", hand=0).status_code == 403
    for role in ("host", "player", "quatsch"):
        assert stranger.client.get(f"/api/{host.code}/state?als={role}").status_code == 403
        assert stranger.client.get(f"/api/{host.code}/stream?als={role}").status_code == 403
    assert stranger.client.get(f"/tablet/{host.code}").status_code == 403
    assert stranger.client.get(f"/qr/{host.code}.svg?fuer=leitung").status_code == 403
    assert stranger.client.get("/leitung/kaputt").status_code == 404


def test_other_origin_is_rejected(app, game):
    host, _, _ = game
    response = host.client.post(f"/api/{host.code}/host", json={"action": "finish"},
                                headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_handover_and_seat_links(app, game):
    from app.routes.access import sign_link
    host, players, _ = game
    with app.test_request_context(), app.extensions["store"].read(host.code) as current:
        host_token = sign_link(current)
        seat_token = sign_link(current, current.players[0].id)
    second = Seat(app, host.code, "host")
    assert second.client.get(f"/leitung/{host_token}").status_code == 302
    assert second.state()["host"]["next"] == "Spiel starten"
    phone = Seat(app, host.code, "player")
    assert phone.client.get(f"/platz/{seat_token}").status_code == 302
    assert phone.state()["me"]["name"] == "Nora"


def test_claim_seat_without_phone(app, game):
    host, _, _ = game
    host.post("host", action="add", name="Oma")
    oma = next(p for p in host.state()["players"] if p["name"] == "Oma")
    phone = Seat(app, host.code, "player")
    assert "Oma" in phone.client.get(f"/s/{host.code}").text
    assert phone.post("join", claim=oma["id"]).status_code == 200
    assert phone.state()["me"]["name"] == "Oma"
    assert Seat(app, host.code, "player").post("join", claim=oma["id"]).status_code == 400


def test_host_plays_along(game):
    host, players, tv = game
    assert "me" not in host.state()
    assert host.post("join", name="Sebastian").status_code == 200
    me = host.state()["me"]
    assert me["name"] == "Sebastian" and "me" not in tv.state()
    # Die Handy-Seite hat keine Leitungsknöpfe, deshalb geht es zurück zur Leitung.
    assert host.client.get(f"/s/{host.code}").headers["Location"] == f"/tablet/{host.code}"

    host.next()
    for seat, value in zip(players, ("4000", "4700", "5400")):
        seat.play(action="estimate", value=value)
    assert host.state()["host"]["missing"] == ["Sebastian"]
    assert host.post("host", action="estimate", player=me["id"], value="4712").status_code == 200
    assert host.state()["me"]["estimate"] == "4.712"
    host_view = json.dumps(host.state(), ensure_ascii=False)
    for secret in ("4.000", "4.700", "5.400", "4.711", HINT1):
        assert secret not in host_view, f"Die Leitung sieht {secret}"
    for device in (tv, *players):
        assert "4.712" not in json.dumps(device.state(), ensure_ascii=False)

    for _ in range(4):
        assert host.next().status_code == 200
    assert tv.state()["prompt"]["title"] == "Sebastian gewinnt den Pott"
    assert host.state()["me"]["diff"] == "1\u00a0Meter daneben"


def test_host_moves_seat_to_phone_and_back(app, game):
    host, _, tv = game
    host.post("host", action="add", name="Oma")
    oma = next(p["id"] for p in host.state()["players"] if p["name"] == "Oma")
    assert host.post("join", claim=oma).status_code == 200
    assert host.state()["me"]["id"] == oma
    assert host.post("leave").status_code == 200
    state = host.state()
    assert "me" not in state and state["host"]["next"] == "Spiel starten"
    assert not next(p for p in state["players"] if p["id"] == oma)["phone"]
    assert tv.post("leave").status_code == 403
    phone = Seat(app, host.code, "player")
    assert phone.post("join", claim=oma).status_code == 200
    assert host.post("join", claim=oma).status_code == 400


def test_host_keeps_control_when_own_seat_is_removed(game):
    host, _, _ = game
    host.post("join", name="Sebastian")
    chunks = iter(host.client.get(f"/api/{host.code}/stream?als=host").response)
    me = json.loads(next(chunks).decode().removeprefix("data: "))["me"]
    assert host.post("host", action="remove", player=me["id"]).status_code == 200
    state = json.loads(next(chunks).decode().removeprefix("data: "))
    assert "me" not in state and state["host"]["ready"]


def test_game_survives_restart(db, app, game):
    host, players, _ = game
    host.next()
    players[0].play(action="estimate", value="12.5")
    assert app.extensions["writer"].flush()
    before = host.state()
    again = create_app(db=db, seeds=make_seeds(), TESTING=True)
    host.client = _move_cookies(host.client, again)
    after = host.state()
    before["blinds"].pop("remaining"), after["blinds"].pop("remaining")
    assert after == before


def _move_cookies(client, app):
    fresh = app.test_client()
    fresh.set_cookie("quizpoker", client.get_cookie("quizpoker").value)
    return fresh


def test_stream_sends_state_and_updates(app, game):
    host, _, tv = game
    chunks = iter(tv.client.get(f"/api/{host.code}/stream?als=tv").response)
    assert json.loads(next(chunks).decode().removeprefix("data: "))["phase"] == "lobby"
    host.next()
    assert json.loads(next(chunks).decode().removeprefix("data: "))["phase"] == "question"


def test_settings_are_checked_and_remembered(app, game):
    host, _, _ = game
    assert host.post("host", action="settings", categories=["Sport"], difficulties=[1, 2, 3],
                     blind_base=25, blind_mode="hands").status_code == 200
    for bad in ({"difficulties": []}, {"blind_base": 0}, {"blind_interval": "x"}, {"blind_mode": "?"}):
        assert host.post("host", action="settings", **bad).status_code == 400
    host.next()
    state = host.state()
    assert state["cards"]["question"]["category"] == "Sport"
    assert (state["blinds"]["small"], state["blinds"]["big"]) == (25, 50)
    app.extensions["writer"].flush()
    location = host.client.post("/neu").headers["Location"]
    host.code = location.rsplit("/", 1)[1]
    assert host.state()["host"]["settings"]["categories"] == ["Sport"]


def test_runs_out_of_questions_politely(game):
    host, players, _ = game
    host.post("host", action="settings", categories=["Sport"], difficulties=[1])
    host.next()
    response = None
    for _ in range(5):
        for seat in players:
            seat.play(action="estimate", value="5")
        for _ in range(4):
            host.next()
        response = host.next()
        if response.status_code != 200:
            break
    assert response.status_code == 400 and "alle Fragen gespielt" in response.get_json()["error"]
    assert host.state()["phase"] == "showdown"


def test_pages_render(app, game):
    host, players, tv = game
    assert app.test_client().get("/").status_code == 200
    assert host.client.get(f"/tablet/{host.code}").status_code == 200
    assert tv.client.get(f"/tv/{host.code}").status_code == 200
    assert "Dein Platz" in players[0].client.get(f"/s/{host.code}").text
    assert tv.client.get(f"/qr/{host.code}.svg").data.startswith(b"<svg")
    assert app.test_client().get("/los?code=zzzz&als=tv").status_code == 404
    assert app.test_client().get(f"/los?code={host.code.lower()}&als=tv").headers["Location"] == f"/tv/{host.code}"
    assert app.test_client().get("/health").get_json() == {"ok": True, "questions": 30}


# --- Fragen -------------------------------------------------------------------

FORM = {"question": "Wie hoch?", "answer": "1.250,5", "unit": "Meter", "kind": "number", "category": "Sport",
        "difficulty": "2", "hint1": "a", "hint2": "b", "note": "", "source": "https://example.org", "as_of": ""}


def test_admin_flow(app, game):
    client = app.test_client()
    assert client.get("/fragen/").headers["Location"].endswith("/fragen/anmelden")
    assert client.post("/fragen/anmelden", data={"password": "falsch"}).status_code == 401
    assert client.post("/fragen/anmelden", data={"password": "pw"}).status_code == 302
    assert client.get("/fragen/").status_code == 200
    assert client.post("/fragen/neu", data=FORM).status_code == 302
    page = client.get("/fragen/?suche=wie+hoch").text
    assert "1.250,5 Meter" in page
    assert client.post("/fragen/geo-001", data={**FORM, "answer": "viel"}).status_code == 400
    assert client.post("/fragen/geo-001", data=FORM).status_code == 302
    assert app.extensions["questions"].get("geo-001")["answer"] == 1250.5
    assert client.post("/fragen/geo-002/status", data={"action": "sperren"}).status_code == 302
    assert not app.extensions["questions"].get("geo-002")["active"]
    host, _, _ = game
    host.next()
    host.post("host", action="flag")
    assert "als falsch gemeldet" in client.get("/fragen/?status=gemeldet").text


def test_seed_updates_keep_own_edits(db):
    init_schema(db)
    seeds = make_seeds(3)
    book = QuestionBook(db, Writer())
    book.load(seeds)
    book.save(validate(FORM), "geo-000")
    book.set_active("geo-001", False)
    seeds[0]["answer"] = seeds[1]["answer"] = 99
    fresh = QuestionBook(db, Writer())
    fresh.load(seeds)
    assert fresh.get("geo-000")["answer"] == 1250.5, "eigene Änderung bleibt"
    assert fresh.get("geo-001")["answer"] == 99, "Korrektur aus den Dateien kommt an"
    assert not fresh.get("geo-001")["active"], "gesperrt bleibt gesperrt"


def test_questions_dropped_from_the_files_disappear(db):
    init_schema(db)
    book = QuestionBook(db, Writer())
    book.load(make_seeds(4))
    book.save(validate(FORM), "geo-003")
    own = book.save(validate(FORM))
    fresh = QuestionBook(db, Writer())
    fresh.load(make_seeds(2))
    assert {q["id"] for q in fresh.all()} == {"geo-000", "geo-001", "geo-003", own}, "Bearbeitetes und Eigenes bleibt"
    assert len(db.fetchall("SELECT id FROM questions")) == 4
    fresh.load([])
    assert len(fresh.all()) == 4, "ohne Fragendateien wird nichts gelöscht"


def test_tests_ignore_the_env_file():
    import os
    create_app(db=LocalDatabase(":memory:"), seeds=[])
    assert "BUNNY_DATABASE_URL" not in os.environ and "SECRET_KEY" not in os.environ


def test_pick_prefers_unplayed_and_other_category(db):
    init_schema(db)
    book = QuestionBook(db, Writer())
    book.load(make_seeds(4))
    for qid in ("geo-000", "geo-001"):
        book.mark_played(qid)
    assert {book.pick([], [1, 2, 3], [])["id"] for _ in range(40)} == {"geo-002", "geo-003"}
    last = book.get("geo-002")["category"]
    assert {book.pick([], [1, 2, 3], [], last)["id"] for _ in range(20)} == {"geo-003"}
    assert book.pick([], [1, 2, 3], ["geo-002", "geo-003"])["id"] == "geo-000"
    assert book.pick(["Sport"], [1, 2, 3], []) is None


@pytest.mark.parametrize("change", [{"question": ""}, {"answer": "-5"}, {"category": "x"}, {"difficulty": "9"},
                                    {"hint1": "x" * 161}, {"source": "javascript:alert(1)"}])
def test_validate_rejects(change):
    with pytest.raises(QuestionError):
        validate({**FORM, **change})


def test_bunny_retries_during_failover():
    fake = FakeBunny()
    db = fake.client()
    init_schema(db)
    fake.fail = 2
    assert db.fetchall("SELECT id FROM questions") == []


def test_production_needs_configuration(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    for name in ("SECRET_KEY", "BUNNY_DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app(db=LocalDatabase(":memory:"), seeds=[])
    monkeypatch.setenv("SECRET_KEY", "x")
    with pytest.raises(RuntimeError, match="BUNNY_DATABASE_URL"):
        create_app(seeds=[])
