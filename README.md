# QuizPoker

Poker mit Schätzfragen statt Karten. Gespielt wird zusammen am Tisch mit echten Chips. Die App zeigt Karten, Positionen und Blinds, Geld verwaltet sie nicht.

## So läuft ein Abend

1. Am Tablet die Seite öffnen und **Neuen Tisch eröffnen**. Das Tablet ist die Spielleitung. Ein Handy geht auch.
2. Am Fernseher dieselbe Seite öffnen, den Tisch-Code eintippen und **Als Fernseher anzeigen**. Ohne Fernseher reicht das Tablet, es zeigt den Tisch auch.
3. Alle scannen den QR-Code und geben ihren Namen ein. Wer kein Handy hat, wird am Tablet dazugesetzt, die Spielleitung tippt dann die Schätzung ein. Die Spielleitung kann auch **Selbst mitspielen**: Name eingeben, dann schätzt und passt sie auf demselben Gerät und deckt weiter die Karten auf.
4. Unter **Tisch** Sitzordnung, Kategorien, Schwierigkeit und Blinds einstellen. Dann starten.

Eine Hand:

| Karte | Danach |
|---|---|
| Frage | Alle schätzen verdeckt am Handy, 1. Setzrunde |
| Hinweis 1 | 2. Setzrunde |
| Hinweis 2 | 3. Setzrunde |
| Lösung | letzte Setzrunde, dann Showdown |

Wer am dichtesten dran ist, gewinnt. Bei Gleichstand wird geteilt. Die Rangliste hilft bei Side-Pots. Gepasst wird am Handy oder am Tablet.

## Auf Coolify bringen

**1. Datenbank bei Bunny anlegen.** Dashboard > Edge Platform > Database, Modus *Single region*, Region Deutschland. Unter *Access* einen Token mit **Full Access** erzeugen. Tabellen und Fragen legt die App beim ersten Start selbst an.

**2. Anwendung in Coolify anlegen.** Git-Repository verbinden, Build Pack **Dockerfile**, Port **8000**, Domain mit `https://`. Ein Volume ist nicht nötig.

**3. Umgebungsvariablen eintragen.**

| Variable | Pflicht | Bedeutung |
|---|---|---|
| `SECRET_KEY` | ja | langer Zufallswert, danach nicht mehr ändern (sonst verlieren alle Geräte ihren Platz) |
| `BUNNY_DATABASE_URL` | ja | `libsql://….lite.bunnydb.net` |
| `BUNNY_DATABASE_AUTH_TOKEN` | ja | der Token aus Schritt 1 |
| `ADMIN_PASSWORD` | empfohlen | schaltet die Fragenverwaltung unter `/fragen/` ein |
| `PUBLIC_URL` | empfohlen | z. B. `https://poker.example.org`, steht im QR-Code |

Einen `SECRET_KEY` erzeugt:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

**Bitte beachten**

- **Genau eine Instanz.** Laufende Partien liegen im Arbeitsspeicher. Mit mehreren Containern sähen Geräte verschiedene Stände.
- **Nicht während einer Partie deployen.** Der Stand wird zwar gespeichert und nach dem Neustart geladen, die Geräte sind aber kurz getrennt.
- Wer den Link zur Seite kennt, kann einen Tisch eröffnen. An einen bestehenden Tisch kommt man nur mit dessen Code.
- Partien werden nach zwei Tagen gelöscht.
- Die Schriften kommen von `fonts.bunny.net`.

## Fragen pflegen

Es gibt zwei Wege:

- **Im Browser** unter `/fragen/`: suchen, ändern, sperren, neue anlegen. Am Tablet als falsch gemeldete Fragen stehen dort unter dem Status „gemeldet“.
- **In den Dateien** unter `data/questions/`, Regeln in [data/FRAGEN.md](data/FRAGEN.md). Änderungen kommen beim nächsten Deploy an, gestrichene Fragen verschwinden. Was im Browser geändert wurde, bleibt unangetastet.

```bash
python3 scripts/check_questions.py
```

prüft Format, Längen und verratene Lösungen.

```bash
.venv/bin/python scripts/check_sources.py
```

ruft die Quellen ab und sucht dort nach der Lösung. Mit `--belege` zeigt es auch die Textstelle. PDF-Quellen brauchen `pdftotext`. Wikipedia verlangt von Skripten eine Kontaktangabe. Ohne `SOURCE_CHECK_CONTACT` werden diese Quellen übersprungen.

## Lokal entwickeln

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python wsgi.py
```

Die Seite läuft dann auf <http://localhost:5050>. Ohne `BUNNY_DATABASE_URL` nutzt sie eine SQLite-Datei unter `instance/`. Einstellungen stehen in `.env`, Vorlage ist [.env.example](.env.example). Die Zugangsdaten der echten Datenbank lokal besser weglassen.

```bash
.venv/bin/python -m pytest
```

Die Tests lesen die `.env` nicht und laufen gegen SQLite und eine nachgestellte Bunny-Schnittstelle.

## Aufbau

| Ort | Inhalt |
|---|---|
| `app/engine.py` | Spielregeln: Phasen, Blinds, Gewinner |
| `app/present.py` | was TV, Tablet und Handy jeweils sehen dürfen |
| `app/store.py` | laufende Partien, Speichern, Live-Aktualisierung |
| `app/questions.py` | Fragenbestand und Auswahl |
| `app/routes/` | Seiten und Schnittstellen |
| `app/static/`, `app/templates/` | Oberfläche ohne Build-Schritt |
| `data/questions/` | 1000 Fragen in zehn Kategorien |
