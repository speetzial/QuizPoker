#!/usr/bin/env python3
"""Prüft die Fragendateien auf Format, Längen, Dubletten und verratene Lösungen.

Aufruf:
    python3 scripts/check_questions.py                  # alle Dateien
    python3 scripts/check_questions.py data/questions/geografie.json
"""

from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUESTION_DIR = ROOT / "data" / "questions"

CATEGORIES = {
    "geo": "Geografie",
    "deu": "Deutschland",
    "his": "Geschichte",
    "nat": "Natur & Tiere",
    "kor": "Mensch & Körper",
    "wis": "Weltall & Wissenschaft",
    "tec": "Technik & Bauwerke",
    "spo": "Sport",
    "kul": "Film, Musik & Kultur",
    "all": "Alltag & Genuss",
}
LIMITS = {"question": 150, "hint1": 160, "hint2": 160, "note": 180}
FIELDS = {
    "id", "category", "difficulty", "kind", "question", "answer",
    "unit", "hint1", "hint2", "note", "source", "as_of",
}
SCALE = {"tausend": 1e3, "million": 1e6, "millionen": 1e6, "mio": 1e6,
         "milliarde": 1e9, "milliarden": 1e9, "mrd": 1e9}
NUMBER = re.compile(
    r"(?<![\w.,])(\d{1,3}(?:[.\u202f\u00a0 ]\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"
    r"(?:\s*(tausend|millionen|million|mio|milliarden|milliarde|mrd))?",
    re.IGNORECASE,
)


def numbers_in(text: str) -> list[float]:
    found = []
    for raw, scale in NUMBER.findall(text):
        value = float(re.sub(r"[.\u202f\u00a0 ]", "", raw).replace(",", "."))
        found.append(value * SCALE.get(scale.lower(), 1))
    return found


def check(question: dict) -> list[str]:
    errors = []
    missing = FIELDS - question.keys()
    extra = question.keys() - FIELDS
    if missing:
        return [f"Felder fehlen: {', '.join(sorted(missing))}"]
    if extra:
        errors.append(f"unbekannte Felder: {', '.join(sorted(extra))}")

    match = re.fullmatch(r"([a-z]{3})-(\d{3})", str(question["id"]))
    if not match or match[1] not in CATEGORIES:
        errors.append("id passt nicht zum Muster geo-001")
    elif CATEGORIES[match[1]] != question["category"]:
        errors.append(f"Kategorie müsste „{CATEGORIES[match[1]]}“ heißen")

    if question["difficulty"] not in (1, 2, 3):
        errors.append("difficulty muss 1, 2 oder 3 sein")
    if question["kind"] not in ("number", "year"):
        errors.append("kind muss number oder year sein")

    answer = question["answer"]
    if isinstance(answer, bool) or not isinstance(answer, (int, float)):
        return errors + ["answer muss eine Zahl sein"]
    if question["kind"] == "year" and (question["unit"] or not float(answer).is_integer()):
        errors.append("Jahreszahlen sind ganzzahlig und haben keine Einheit")
    if question["kind"] == "number" and not question["unit"]:
        errors.append("unit fehlt")
    if answer < 0:
        errors.append("Antwort ist negativ, das Ziffernfeld hat kein Minus")
    elif answer <= 5:
        errors.append("Antwort zu klein, da liegen zu viele gleichauf")
    if round(answer, 2) != answer:
        errors.append("höchstens 2 Nachkommastellen")

    for field, limit in LIMITS.items():
        text = question[field]
        if not isinstance(text, str) or not text.strip():
            errors.append(f"{field} ist leer")
        elif len(text) > limit:
            errors.append(f"{field} hat {len(text)} Zeichen, erlaubt sind {limit}")
    for field in ("question", "hint1", "hint2"):
        if any(abs(n - answer) < 1e-9 for n in numbers_in(str(question[field]))):
            errors.append(f"{field} verrät die Lösung")
    if not str(question["question"]).strip().endswith("?"):
        errors.append("question endet nicht mit einem Fragezeichen")
    if not str(question["source"]).startswith("https://"):
        errors.append("source ist keine https-URL")
    if question["as_of"] is not None and not isinstance(question["as_of"], str):
        errors.append("as_of muss Text oder null sein")
    return errors


def main(argv: list[str]) -> int:
    paths = [Path(p) for p in argv] or sorted(QUESTION_DIR.glob("*.json"))
    problems = 0
    seen_ids: dict[str, str] = {}
    texts: list[tuple[str, str]] = []
    total = 0

    for path in paths:
        try:
            questions = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"{path.name}: nicht lesbar ({exc})")
            problems += 1
            continue
        levels = {1: 0, 2: 0, 3: 0}
        for question in questions:
            total += 1
            qid = str(question.get("id"))
            errors = check(question)
            if qid in seen_ids:
                errors.append(f"id schon in {seen_ids[qid]} vergeben")
            seen_ids[qid] = path.name
            levels[question.get("difficulty")] = levels.get(question.get("difficulty"), 0) + 1
            texts.append((qid, str(question.get("question", "")).lower()))
            for error in errors:
                problems += 1
                print(f"{path.name} {qid}: {error}")
        print(f"{path.name}: {len(questions)} Fragen, Stufen {levels[1]}/{levels[2]}/{levels[3]}")

    for i, (id_a, a) in enumerate(texts):
        for id_b, b in texts[i + 1:]:
            matcher = difflib.SequenceMatcher(None, a, b)
            if matcher.real_quick_ratio() > 0.9 and matcher.quick_ratio() > 0.9 and matcher.ratio() > 0.9:
                print(f"Hinweis: {id_a} und {id_b} klingen sehr ähnlich")

    print(f"{total} Fragen geprüft, {problems} Probleme")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
