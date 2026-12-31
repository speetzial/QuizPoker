#!/usr/bin/env python3
"""Ruft die Quelle jeder Frage ab und sucht dort nach der Lösung.

Ein Fehltreffer heißt nicht, dass die Zahl falsch ist: Manche Seiten sperren
automatische Abrufe, runden anders oder nennen die Zahl als Wort. Die Liste
zeigt, wo sich ein zweiter Blick lohnt.

Wikipedia verlangt von Skripten eine Kontaktangabe. Ohne sie werden diese
Quellen übersprungen. Der Kontakt geht nur an Wikipedia:
    SOURCE_CHECK_CONTACT=name@example.org python3 scripts/check_sources.py

PDF-Quellen liest das Skript, wenn `pdftotext` installiert ist.

Aufruf:
    python3 scripts/check_sources.py [--belege] [data/questions/geografie.json ...]

`--belege` zeigt zu jedem Treffer die Textstelle. So sieht man, ob die Zahl
dort wirklich das Gefragte meint und nicht nur zufällig auf der Seite steht.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

import httpx

QUESTION_DIR = Path(__file__).resolve().parent.parent / "data" / "questions"
HEADERS = {"User-Agent": "source-check/1.0 (python-httpx)", "Accept-Language": "de,en;q=0.8"}
TIMEOUT = 10
PER_HOST = 2  # höchstens zwei Abrufe gleichzeitig je Seite
BUDGET = 50  # Sekunden für alle Abrufe zusammen
CONTACT = os.environ.get("SOURCE_CHECK_CONTACT", "").strip()
CLIENT = httpx.Client(headers=HEADERS, timeout=TIMEOUT, follow_redirects=True)


def variants(value: float) -> set[str]:
    """Schreibweisen einer Zahl: 1250000 -> 1.250.000, 1,250,000, 1,25 Mio. ..."""
    forms = set()
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    whole, _, decimals = text.partition(".")
    for separator in ("", ".", ",", " "):
        grouped = f"{int(whole):,}".replace(",", separator)
        if decimals:
            forms.update(f"{grouped}{point}{digits}" for point in ",." if point != separator
                         for digits in {decimals, decimals.ljust(2, "0")})
        else:
            forms.add(grouped)
    for scale in (1e3, 1e6, 1e9, 1e12):
        scaled = value / scale
        if scaled >= 1 and abs(round(scaled, 2) - scaled) < 1e-9:
            short = f"{scaled:.2f}".rstrip("0").rstrip(".")
            forms.update(f"{form} {word}" for form in (short, short.replace(".", ","))
                         for word in ("thousand", "tausend", "million", "Mio", "billion", "Milliarde", "Mrd",
                                      "trillion", "Billion"))
    return forms


def is_wikipedia(url: str) -> bool:
    parts = urlsplit(url)
    return parts.hostname.endswith(".wikipedia.org") and parts.path.startswith("/wiki/")


def fetch_wikipedia(host: str, urls: list[str]) -> dict[str, str]:
    """Holt mehrere Artikel mit einem einzigen API-Aufruf."""
    titles = {url: unquote(urlsplit(url).path.removeprefix("/wiki/")).replace("_", " ") for url in urls}
    params = {"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main", "redirects": 1,
              "format": "json", "formatversion": 2, "titles": "|".join(dict.fromkeys(titles.values()))}
    agent = {"User-Agent": f"source-check/1.0 ({CONTACT})"}
    try:
        response = CLIENT.get(f"https://{host}/w/api.php", params=params, headers=agent, timeout=20)
    except httpx.HTTPError as exc:
        return dict.fromkeys(urls, f"FEHLER nicht erreichbar ({type(exc).__name__})")
    if response.status_code != 200:
        return dict.fromkeys(urls, f"FEHLER Status {response.status_code}")
    query = response.json()["query"]
    moved = {m["from"]: m["to"] for key in ("normalized", "redirects") for m in query.get(key, [])}
    pages = {p["title"]: p["revisions"][0]["slots"]["main"]["content"]
             for p in query["pages"] if "revisions" in p}
    texts = {}
    for url, title in titles.items():
        for _ in range(3):
            title = moved.get(title, title)
        texts[url] = pages.get(title, "FEHLER Artikel fehlt")
    return texts


def read_pdf(content: bytes) -> str:
    if not shutil.which("pdftotext"):
        return "FEHLER PDF, pdftotext fehlt"
    try:
        run = subprocess.run(["pdftotext", "-layout", "-", "-"], input=content, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        return "FEHLER PDF zu groß"
    return html.escape(run.stdout.decode("utf-8", "replace")) or "FEHLER PDF ohne Text"


def fetch_page(url: str) -> str:
    try:
        response = CLIENT.get(url)
    except httpx.HTTPError as exc:
        return f"FEHLER nicht erreichbar ({type(exc).__name__})"
    if response.status_code != 200:
        return f"FEHLER Status {response.status_code}"
    kind = response.headers.get("content-type", "html")
    if "pdf" in kind or response.content[:5] == b"%PDF-":
        return read_pdf(response.content)
    if "html" not in kind and "text" not in kind:
        return "FEHLER kein HTML"
    return response.text


def fetch_all(urls: list[str]) -> dict[str, str]:
    texts: dict[str, str] = {}
    deadline = time.monotonic() + BUDGET
    wiki, limits = defaultdict(list), defaultdict(lambda: threading.Semaphore(PER_HOST))
    others = []
    for url in dict.fromkeys(urls):
        host = urlsplit(url).hostname
        limits[host]
        (wiki[host] if is_wikipedia(url) else others).append(url)

    def polite(url: str) -> tuple[str, str]:
        with limits[urlsplit(url).hostname]:
            if time.monotonic() > deadline:
                return url, "FEHLER Zeit abgelaufen"
            return url, fetch_page(url)

    def wikipedia(host: str, group: list[str]) -> dict[str, str]:
        found: dict[str, str] = {}
        for i in range(0, len(group), 25):
            batch = group[i:i + 25]
            if not CONTACT:
                found.update(dict.fromkeys(batch, "FEHLER Wikipedia übersprungen"))
            elif time.monotonic() > deadline:
                found.update(dict.fromkeys(batch, "FEHLER Zeit abgelaufen"))
            else:
                found.update(fetch_wikipedia(host, batch))
        return found

    with ThreadPoolExecutor(24) as pool:
        jobs = [pool.submit(wikipedia, host, group) for host, group in wiki.items()]
        texts.update(pool.map(polite, others))
        for job in jobs:
            texts.update(job.result())
    return texts


def plain(raw: str) -> str:
    if raw.startswith("FEHLER"):
        return raw
    text = re.sub(r"(?s)<(script|style)\b.*?</\1>", " ", raw)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"[\s\u00a0\u202f\u2009]+", " ", text).lower()


def evidence(question: dict, text: str) -> tuple[str | None, str]:
    """Problem (oder None) und die Textstelle, die am besten zur Frage passt."""
    if text.startswith("FEHLER"):
        return text.removeprefix("FEHLER "), ""
    words = {w[:6] for w in re.findall(r"[a-zäöüß]{5,}", f"{question.get('question', '')} {question.get('unit', '')}".lower())}
    best, score = "", -1
    for form in map(str.lower, variants(question["answer"])):
        if form not in text:
            continue
        for match in re.finditer(rf"(?<![\d.,]){re.escape(form)}(?!\d|[.,]\d)", text):
            snippet = text[max(0, match.start() - 90):match.end() + 60]
            hits = sum(word in snippet for word in words)
            if hits > score:
                best, score = snippet, hits
    return (None, best) if score >= 0 else ("Zahl nicht gefunden", "")


def check(question: dict, text: str) -> str | None:
    return evidence(question, text)[0]


def main(argv: list[str]) -> int:
    show = "--belege" in argv
    paths = [Path(p) for p in argv if p != "--belege"] or sorted(QUESTION_DIR.glob("*.json"))
    questions = [q for path in paths for q in json.loads(path.read_text(encoding="utf-8"))]
    texts = {url: plain(raw) for url, raw in fetch_all([q["source"] for q in questions]).items()}
    found = [evidence(q, texts[q["source"]]) for q in questions]
    results = [problem for problem, _ in found]
    for question, (problem, snippet) in zip(questions, found):
        if show and not problem:
            print(f"{question['id']}  [{question['answer']} {question['unit']}]  {snippet}")
        if problem:
            print(f"{question['id']}  {problem}\n    {question['question']}  -> {question['answer']} "
                  f"{question['unit']}\n    {question['source']}")
    skipped = results.count("Wikipedia übersprungen")
    print(f"{results.count(None)} von {len(questions)} Lösungen auf der Quellseite gefunden, "
          f"{skipped} Wikipedia-Quellen übersprungen")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
