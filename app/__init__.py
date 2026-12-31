"""QuizPoker: Poker mit Schätzfragen statt Karten."""

from __future__ import annotations

import atexit
import os
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from flask import Flask, abort, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

from .db import Database, Writer, connect, init_schema
from .questions import QuestionBook, read_seed_files
from .store import GameStore

ROOT = Path(__file__).resolve().parent.parent
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.bunny.net; "
       "font-src https://fonts.bunny.net; img-src 'self' data:; frame-ancestors 'self'")


def create_app(db: Database | None = None, seeds: list[dict] | None = None, **config) -> Flask:
    load_dotenv(ROOT / ".env")
    production = os.environ.get("APP_ENV") == "production"
    app = Flask(__name__)
    app.secret_key = os.environ.get("SECRET_KEY") or None
    if app.secret_key is None:
        if production:
            raise RuntimeError("SECRET_KEY fehlt. Bitte in Coolify unter „Environment Variables“ eintragen.")
        app.secret_key = secrets.token_hex(32)
    app.config.update(
        PUBLIC_URL=os.environ.get("PUBLIC_URL", "").rstrip("/"),
        ADMIN_PASSWORD=os.environ.get("ADMIN_PASSWORD", ""),
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        SESSION_COOKIE_NAME="quizpoker",
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=production,
        MAX_CONTENT_LENGTH=64 * 1024,
    )
    app.config.update(config)
    # Coolify stellt einen Traefik-Proxy davor.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db = db or connect(production, ROOT / "instance" / "quizpoker.db")
    init_schema(db)
    writer = Writer()
    atexit.register(writer.flush)
    questions = QuestionBook(db, writer)
    questions.load(read_seed_files() if seeds is None else seeds)
    app.extensions.update(writer=writer, questions=questions, store=GameStore(db, writer))

    from .routes import admin, game
    app.register_blueprint(game.bp)
    app.register_blueprint(admin.bp)

    @app.before_request
    def _same_origin():
        """Schreibende Anfragen nur von der eigenen Seite."""
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and urlsplit(origin).netloc != request.host:
                abort(403)

    @app.after_request
    def _headers(response):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.errorhandler(404)
    def _not_found(_):
        if request.path.startswith("/api/"):
            return {"error": "Diesen Tisch gibt es nicht mehr."}, 404
        return render_template("message.html", title="Hier liegt keine Karte",
                               text="Diesen Tisch gibt es nicht oder nicht mehr. "
                                    "Partien verschwinden nach zwei Tagen."), 404

    @app.errorhandler(403)
    def _forbidden(_):
        if request.path.startswith("/api/"):
            return {"error": "Dieses Gerät darf das an diesem Tisch nicht."}, 403
        return render_template("message.html", title="Kein Zutritt",
                               text="Dieses Gerät gehört nicht zu diesem Tisch."), 403

    return app
