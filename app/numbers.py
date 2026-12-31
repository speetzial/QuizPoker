"""Zahlen im deutschen Format anzeigen und Eingaben vom Handy lesen."""

from __future__ import annotations

import re

_INPUT = re.compile(r"\d{1,15}(?:\.\d{1,2})?")


def parse_estimate(raw: object) -> float:
    """Liest eine Schätzung in Maschinenform ("1250000" oder "3.5").

    Die Oberfläche schickt immer diese Form, Tausenderpunkte und Komma gibt es
    nur in der Anzeige. Damit ist "1.250" nie mehrdeutig.
    """
    text = str(raw).strip()
    if not _INPUT.fullmatch(text):
        raise ValueError("Bitte eine Zahl eingeben.")
    return tidy(float(text))


def tidy(value: float) -> float:
    """Rundet auf zwei Stellen und macht aus 5.0 wieder 5."""
    value = round(float(value), 2)
    return int(value) if value.is_integer() else value


def format_number(value: float, kind: str = "number") -> str:
    """1250000 -> "1.250.000", 3.5 -> "3,5", Jahreszahlen ohne Punkt."""
    value = tidy(value)
    if kind == "year":
        return str(value).replace(".", ",")
    if isinstance(value, int):
        return f"{value:,}".replace(",", ".")
    whole, _, decimals = f"{value:,.2f}".partition(".")
    return f"{whole.replace(',', '.')},{decimals.rstrip('0')}"


def short_number(value: float, kind: str = "number", rounded: bool = False) -> str:
    """Kompakte Form für große Zahlen: 149600000 -> "149,6 Mio.".

    Ohne `rounded` nur, wenn dabei nichts verloren geht.
    """
    if kind == "number":
        for limit, label in ((1e12, "Bio."), (1e9, "Mrd."), (1e6, "Mio.")):
            if abs(value) >= limit:
                scaled = value / limit
                if rounded or abs(round(scaled, 2) - scaled) < 1e-9:
                    return f"{format_number(scaled)}\u00a0{label}"
                break
    return format_number(value, kind)
