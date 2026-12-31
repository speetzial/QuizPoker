"""Fragenverwaltung hinter einem Passwort."""

from __future__ import annotations

import hmac
import threading
import time
from functools import wraps

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)

from ..numbers import format_number
from ..questions import CATEGORIES, DIFFICULTIES, LIMITS, QuestionError, validate

bp = Blueprint("admin", __name__, url_prefix="/fragen")

PER_PAGE = 40
MAX_TRIES, TRY_WINDOW = 8, 600  # Fehlversuche je 10 Minuten
_tries: list[float] = []
_tries_lock = threading.Lock()


def book():
    return current_app.extensions["questions"]


def _locked() -> bool:
    with _tries_lock:
        limit = time.monotonic() - TRY_WINDOW
        _tries[:] = [t for t in _tries if t > limit]
        return len(_tries) >= MAX_TRIES


def protected(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not current_app.config["ADMIN_PASSWORD"]:
            return render_template("message.html", title="Fragenverwaltung ist aus",
                                   text="Setze die Umgebungsvariable ADMIN_PASSWORD, um sie einzuschalten."), 404
        if not session.get("admin"):
            return redirect(url_for("admin.login"))
        return view(*args, **kwargs)
    return wrapper


@bp.route("/anmelden", methods=["GET", "POST"])
def login():
    password = current_app.config["ADMIN_PASSWORD"]
    if not password:
        return redirect(url_for("admin.index"))
    error = None
    if request.method == "POST":
        if _locked():
            error = "Zu viele Versuche. Bitte in zehn Minuten noch einmal."
        elif hmac.compare_digest(request.form.get("password", "").encode(), password.encode()):
            session["admin"] = True
            session.permanent = True
            return redirect(url_for("admin.index"))
        else:
            with _tries_lock:
                _tries.append(time.monotonic())
            error = "Das Passwort stimmt nicht."
    return render_template("admin_login.html", error=error), 401 if error else 200


@bp.post("/abmelden")
def logout():
    session.pop("admin", None)
    return redirect(url_for("game.home"))


@bp.get("/")
@protected
def index():
    text = request.args.get("suche", "").strip()
    category = request.args.get("kategorie", "")
    status = request.args.get("status", "")
    items = book().all()
    totals = {"alle": len(items), "gemeldet": sum(q["flagged"] for q in items),
              "gesperrt": sum(not q["active"] for q in items)}
    if text:
        needle = text.casefold()
        items = [q for q in items if needle in f"{q['id']} {q['question']} {q['hint1']} {q['hint2']}".casefold()]
    if category in CATEGORIES:
        items = [q for q in items if q["category"] == category]
    if status == "gemeldet":
        items = [q for q in items if q["flagged"]]
    elif status == "gesperrt":
        items = [q for q in items if not q["active"]]
    items.sort(key=lambda q: q["id"])
    pages = max((len(items) + PER_PAGE - 1) // PER_PAGE, 1)
    page = min(max(request.args.get("seite", 1, type=int), 1), pages)
    return render_template(
        "admin_list.html", items=items[(page - 1) * PER_PAGE:page * PER_PAGE], found=len(items),
        page=page, pages=pages, totals=totals, categories=CATEGORIES, difficulties=DIFFICULTIES,
        filters={"suche": text, "kategorie": category, "status": status}, fmt=format_number)


@bp.route("/neu", methods=["GET", "POST"], defaults={"qid": None})
@bp.route("/<qid>", methods=["GET", "POST"])
@protected
def edit(qid: str | None):
    current = book().get(qid) if qid else None
    if qid and current is None:
        abort(404)
    error, form = None, current or {"kind": "number", "difficulty": 2, "category": CATEGORIES[0]}
    if request.method == "POST":
        form = request.form.to_dict()
        try:
            saved = book().save(validate(form), qid)
        except QuestionError as exc:
            error = str(exc)
        else:
            flash("Frage gespeichert." if qid else "Frage angelegt.")
            return redirect(url_for("admin.index", suche=saved))
    elif current:
        form = {**current, "answer": format_number(current["answer"], current["kind"])}
    return render_template("admin_edit.html", form=form, qid=qid, current=current, error=error,
                           categories=CATEGORIES, difficulties=DIFFICULTIES, limits=LIMITS), 400 if error else 200


@bp.post("/<qid>/status")
@protected
def status(qid: str):
    if book().get(qid) is None:
        abort(404)
    action = request.form.get("action")
    if action in ("sperren", "freigeben"):
        book().set_active(qid, action == "freigeben")
        flash("Frage gesperrt." if action == "sperren" else "Frage ist wieder im Spiel.")
    elif action == "geprueft":
        book().set_flagged(qid, False)
        flash("Meldung erledigt.")
    else:
        abort(400)
    return redirect(request.form.get("zurueck") if str(request.form.get("zurueck", "")).startswith("/fragen/")
                    else url_for("admin.index"))
