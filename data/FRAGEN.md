# Fragen schreiben

Jede Kategorie ist eine JSON-Datei in `data/questions/`. Die Datei enthält eine Liste von Fragen:

```json
[
  {
    "id": "geo-001",
    "category": "Geografie",
    "difficulty": 2,
    "kind": "number",
    "question": "Wie hoch ist der Kilimandscharo?",
    "answer": 5895,
    "unit": "Meter",
    "hint1": "Auf dem Gipfel liegt trotz der Nähe zum Äquator noch Eis.",
    "hint2": "Er ist fast exakt doppelt so hoch wie die Zugspitze.",
    "note": "Der Kibo ist der höchste Punkt Afrikas und ein ruhender Vulkan.",
    "source": "https://de.wikipedia.org/wiki/Kilimandscharo",
    "as_of": null
  }
]
```

## Felder

| Feld | Bedeutung |
|---|---|
| `id` | Kürzel der Kategorie plus laufende Nummer. Nie wiederverwenden. |
| `difficulty` | 1 leicht (gutes Bauchgefühl möglich), 2 mittel, 3 schwer. |
| `kind` | `number` für Mengen und Maße, `year` für Jahreszahlen (Anzeige ohne Tausenderpunkt). |
| `question` | Eine Frage, höchstens 150 Zeichen. Die gesuchte Einheit muss klar sein. |
| `answer` | Zahl ohne Anführungszeichen. Dezimalpunkt erlaubt, höchstens 2 Nachkommastellen. |
| `unit` | Einheit, wie sie hinter der Zahl steht („Meter“, „Kilometer“, „Prozent“). Bei `year` leer. |
| `hint1` | Vager Hinweis, höchstens 160 Zeichen. Grenzt ein, verrät aber wenig. |
| `hint2` | Starker Hinweis, höchstens 160 Zeichen. Am besten ein Vergleich, mit dem man rechnen kann. |
| `note` | Ein Satz Hintergrund zur Lösung, höchstens 180 Zeichen. Erscheint auf der Lösungskarte. |
| `source` | URL, unter der die Zahl steht. `scripts/check_sources.py` muss sie dort finden. Neue Fragen deshalb nicht mit Wikipedia belegen, die Seite sperrt Skripte. |
| `as_of` | Stand als Text („2025“), wenn sich der Wert ändern kann, sonst `null`. |

## Was eine gute Frage ausmacht

- Man kann schätzen, statt es nur zu wissen oder nicht zu wissen.
- Die Antwort ist eindeutig: genau eine belegte Zahl, Messweise und Bezug stehen in der Frage.
- Zeitlos vor aktuell. Rekorde und Bestandszahlen nur mit `as_of` und nur, wenn sie sich selten ändern.
- Die Lösung steht weder in der Frage noch in einem Hinweis, auch nicht ausgeschrieben.
- Keine Antworten zwischen 0 und 5, da liegen zu viele Spieler gleichauf. Keine negativen Zahlen, das Ziffernfeld hat kein Minus.

## Was gute Hinweise ausmacht

- `hint1` hilft ein bisschen: eine Größenordnung, ein Zeitgeist, ein überraschender Umstand.
- `hint2` hilft spürbar: ein Vergleich mit etwas Bekanntem, ein Anteil, ein benachbarter Wert.
- Wer beide kennt, soll näher drankommen, aber nicht exakt rechnen können.
- Hinweise müssen selbst stimmen. Keine irreführenden Hinweise.

## Prüfen

```bash
python3 scripts/check_questions.py
```
