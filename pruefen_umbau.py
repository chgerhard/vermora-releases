"""Wortlaut-Vergleich fuer den Seitenumbau (Issue #1581): kein Wort geht verloren, keines kommt dazu.

Der Umbau schneidet die Kapitel der Startseite auf Unterseiten und baut die Startseite neu. Der
Text muss dabei 1:1 bleiben (Wortlaut-Leitplanke). Dieses Werkzeug liest die Startseite aus einem
Git-Stand (`--basis`, Vorgabe: der Stand vor dem Umbau) und vergleicht je Kapitel-ID die Woerter
(sichtbarer Text wie `pruefen._text_aus`, dazu die Werte von alt und aria-label im Inneren) mit
derselben ID auf der neuen Seite. Zaehlt als Multimenge: Umstellen ist erlaubt, Weglassen und
Hinzufuegen nicht.

  python pruefen_umbau.py [--basis <git-ref>] [--nur kapitel|startseite]

Startseite: Hero (+ das Bild der Hero-Kante), Tour (ohne Verzeichnis `.tour-verz`) und je Kapitel
der erste Absatz als Teaser (#hilfe: die ersten zwei Saetze der ersten Bildunterschrift).
Exit 1 + Liste der Unterschiede, sonst 0. Gibt nur aus, schreibt nichts.
"""
from __future__ import annotations

import argparse
import html
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pruefen as pr
from pruefen_html import ATTR, ohne_kommentare, seite_lesen

BASIS_VORGABE = "cd63413"
# Seit dem Umbau bewusst ergaenzte Verweise auf funktionen/ (Issue #1615); nur diese Woerter gelten als erlaubt neu.
NEU_UMFANG = '<p class="fussnote">Nach Menüpunkten der Anwendung geordnet: <a href="../funktionen/">Alle Funktionen im Überblick</a>.</p>'
NEU_TOUR = '<p class="tour-alle"><a href="funktionen/">Alle Funktionen im Überblick</a>, nach den Menüpunkten der Anwendung geordnet</p>'
# Kapitel-ID -> Seite, auf der das Kapitel nach dem Umbau steht
KAPITEL = {
    "warum": "warum/index.html",
    "umfang": "umfang/index.html",
    "selbst-erklaeren": "steuer/index.html",
    "herkunft": "steuer/index.html",
    "grenzen": "grenzen/index.html",
    "wo": "wo/index.html",
    "hilfe": "hilfe/index.html",
    "start": "index.html",
}
TEASER_IDS = ("warum", "umfang", "selbst-erklaeren", "herkunft", "grenzen", "wo", "hilfe")
# Teaser ohne Kapitel in der Basis: erster Absatz (Lead) der Hero-Zeile der Unterseite, wortgleich
UNTERSEITEN_TEASER = {
    "auslandsbroker": "auslandsbroker-steuer-anlage-kap/index.html",
    "umzug": "portfolio-performance-umzug/index.html",
}
_ATTR_TEXT_RE = re.compile(r"""\s(?:alt|aria-label)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_OEFFNER_RE = re.compile(rf"<(\w+)\b({ATTR})>", re.DOTALL)


def basis_lesen(ref: str, wurzel: Path) -> str:
    """Quelle der Startseite im Git-Stand `ref`."""
    r = subprocess.run(
        ["git", "show", f"{ref}:src/index.html"],
        cwd=wurzel, capture_output=True, text=True, encoding="utf-8",
    )
    if r.returncode != 0:
        raise SystemExit(f"git show {ref}:src/index.html fehlgeschlagen: {r.stderr.strip()}")
    return r.stdout


def _spanne(text: str, attrs_re: str) -> tuple[int, int, int, int] | None:
    """(Start Oeffner, Ende Oeffner, Start Schliesser, Ende Schliesser) des ersten Elements,
    dessen Oeffnungs-Tag-Attribute `attrs_re` treffen. Ohne Schliesser: bis Textende."""
    for m in _OEFFNER_RE.finditer(text):
        if not re.search(attrs_re, m.group(2)):
            continue
        tiefe = 1
        for t in re.finditer(rf"<(/?){m.group(1)}\b[^>]*>", text[m.end():], re.IGNORECASE):
            tiefe += -1 if t.group(1) else 1
            if tiefe == 0:
                return m.start(), m.end(), m.end() + t.start(), m.end() + t.end()
        return m.start(), m.end(), len(text), len(text)
    return None


def inneres(roh: str, attrs_re: str) -> str | None:
    """Inneres HTML des ersten Elements, dessen Oeffnungs-Tag-Attribute `attrs_re` treffen."""
    text = ohne_kommentare(roh)
    s = _spanne(text, attrs_re)
    return None if s is None else text[s[1]:s[2]]


def _id_re(wert: str) -> str:
    return rf"""(?<![\w-])id\s*=\s*["']{re.escape(wert)}["']"""


def _klasse_re(wert: str) -> str:
    return rf"""(?<![\w-])class\s*=\s*["'][^"']*(?<![\w-]){re.escape(wert)}(?![\w-])[^"']*["']"""


def ohne_element(roh: str, attrs_re: str) -> str:
    """`roh` ohne alle Elemente (samt Inhalt), deren Oeffnungs-Tag `attrs_re` trifft."""
    text = ohne_kommentare(roh)
    while (s := _spanne(text, attrs_re)) is not None:
        text = text[: s[0]] + text[s[3]:]
    return text


def woerter(inn: str) -> list[str]:
    """Woerter eines HTML-Stuecks: sichtbarer Text plus Werte von alt und aria-label."""
    attrs = [a or b for a, b in _ATTR_TEXT_RE.findall(inn)]
    return html.unescape(" ".join([pr._text_aus(inn), *attrs])).split()


def _unterschied(was: str, soll: list[str], ist: list[str], erlaubt: list[str] = ()) -> list[str]:
    fehlt = Counter(soll) - Counter(ist)
    neu = Counter(ist) - Counter(soll) - Counter(erlaubt)
    funde = []
    if fehlt:
        funde.append(f"{was} -- fehlt: {' '.join(sorted(fehlt.elements()))}")
    if neu:
        funde.append(f"{was} -- neu dazu: {' '.join(sorted(neu.elements()))}")
    return funde


def _abschnitt(roh: str, art: str, wert: str) -> str | None:
    return inneres(roh, _id_re(wert) if art == "id" else _klasse_re(wert))


def vergleiche_kapitel(basis: str, src: Path) -> list[str]:
    """Je Kapitel-ID: Woerter der Basis gegen dieselbe ID auf der neuen Seite."""
    funde: list[str] = []
    for kid, rel in KAPITEL.items():
        soll_html = _abschnitt(basis, "id", kid)
        if soll_html is None:
            funde.append(f"#{kid} -- in der Basis nicht gefunden")
            continue
        seite = src / rel
        if not seite.is_file():
            funde.append(f"#{kid} -- Seite {rel} fehlt")
            continue
        ist_html = _abschnitt(seite_lesen(seite, src), "id", kid)
        if ist_html is None:
            funde.append(f"#{kid} -- auf {rel} nicht gefunden")
            continue
        erlaubt = woerter(NEU_UMFANG) if kid == "umfang" else []
        funde += _unterschied(f"#{kid} ({rel})", woerter(soll_html), woerter(ist_html), erlaubt)
    return funde


def _erster_absatz(inn: str) -> list[str]:
    """Woerter des ersten <p> ohne Dachzeile."""
    for m in re.finditer(rf"<p\b({ATTR})>(.*?)</p>", inn, re.DOTALL | re.IGNORECASE):
        if "dachzeile" not in m.group(1):
            return woerter(m.group(2))
    return []


def _hilfe_teaser(basis_hilfe: str) -> list[str]:
    """Q2: die ersten zwei Saetze der ersten Bildunterschrift (#hilfe hat keinen ersten Absatz)."""
    m = re.search(r"<figcaption\b[^>]*>(.*?)</figcaption>", basis_hilfe, re.DOTALL | re.IGNORECASE)
    if not m:
        return []
    saetze = re.split(r"(?<=[.!?])\s+", " ".join(woerter(m.group(1))))
    return " ".join(saetze[:2]).split()


def vergleiche_startseite(basis: str, src: Path) -> list[str]:
    """Hero, Tour und Teaser der neuen Startseite gegen die Basis."""
    index = src / "index.html"
    if not index.is_file():
        return ["index.html fehlt"]
    neu = seite_lesen(index, src)
    funde: list[str] = []

    hero_alt = _abschnitt(basis, "klasse", "hero")
    hero_neu = _abschnitt(neu, "klasse", "hero")
    folie = _abschnitt(basis, "klasse", "bs-folie") or ""
    bild_alt = [a or b for a, b in _ATTR_TEXT_RE.findall(folie)][:1]
    if hero_alt is None or hero_neu is None:
        funde.append("Hero -- nicht gefunden (Basis oder neue Startseite)")
    else:
        soll = woerter(hero_alt) + html.unescape(" ".join(bild_alt)).split()
        funde += _unterschied("Hero (+ Bild der Hero-Kante)", soll, woerter(hero_neu))

    tour_alt = _abschnitt(basis, "klasse", "bildstrecke")
    tour_neu = _abschnitt(neu, "id", "tour")
    if tour_alt is None or tour_neu is None:
        funde.append("Tour -- nicht gefunden (Basis: .bildstrecke, neu: #tour)")
    else:
        funde += _unterschied(
            "Tour", woerter(tour_alt), woerter(ohne_element(tour_neu, _klasse_re("tour-verz"))),
            woerter(NEU_TOUR),
        )

    for kid in TEASER_IDS:
        alt = _abschnitt(basis, "id", kid)
        teaser = _abschnitt(neu, "id", kid)
        if alt is None or teaser is None:
            funde.append(f"Teaser #{kid} -- nicht gefunden (Basis oder neue Startseite)")
            continue
        soll = _hilfe_teaser(alt) if kid == "hilfe" else _erster_absatz(alt)
        ist = _erster_absatz(teaser)
        if soll != ist:
            funde += _unterschied(f"Teaser #{kid}", soll, ist) or [f"Teaser #{kid} -- Reihenfolge weicht ab"]

    for kid, rel in UNTERSEITEN_TEASER.items():
        seite = src / rel
        teaser = _abschnitt(neu, "id", kid)
        if not seite.is_file() or teaser is None:
            funde.append(f"Teaser #{kid} -- Unterseite {rel} oder Teaser fehlt")
            continue
        hero = _abschnitt(seite_lesen(seite, src), "klasse", "hero")
        soll = _erster_absatz(hero) if hero else []
        ist = _erster_absatz(teaser)
        if not soll or soll != ist:
            funde += _unterschied(f"Teaser #{kid}", soll, ist) or [f"Teaser #{kid} -- weicht von {rel} ab"]
    return funde


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Wortlaut-Vergleich Seitenumbau (Issue #1581)")
    ap.add_argument("--basis", default=BASIS_VORGABE, help="Git-Stand mit der alten Startseite")
    ap.add_argument("--nur", choices=("kapitel", "startseite"), help="nur diesen Teil pruefen")
    args = ap.parse_args(argv)
    basis = basis_lesen(args.basis, pr.WURZEL)
    funde: list[str] = []
    if args.nur in (None, "kapitel"):
        funde += vergleiche_kapitel(basis, pr.SRC)
    if args.nur in (None, "startseite"):
        funde += vergleiche_startseite(basis, pr.SRC)
    for f in funde:
        print(f)
    print(f"pruefen_umbau: {'rot' if funde else 'gleich'} ({len(funde)} Befund(e))")
    return 1 if funde else 0


if __name__ == "__main__":
    sys.exit(main())
