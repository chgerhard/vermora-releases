#!/usr/bin/env python3
"""Driftschutz fuer die Seite funktionen/ (Issue #1615).

Vergleicht die Menuepunkte der App (navigation.ts, Release-Tag) mit den Ueberschriften
(h2) und Menuenamen (dt) auf src/funktionen/index.html. Zusaetzlich: Satzzahl je
Abschnitt, Stand-Zeile und verbotene Woerter.

Aufruf:
  python pruefen_funktionen.py --ref v6.10.0 [--portfolio ../portfolio] [--seite <datei>]
  python pruefen_funktionen.py --ref v6.10.0 --stand-setzen

Ausgabe, eine Zeile je Befund (maschinenlesbar):
  fehlt: <Gruppe>/<Label>      Menuepunkt der App steht nicht auf der Seite
  fehlt: <Gruppe>              Gruppe der App steht nicht auf der Seite
  veraltet: <Label>            steht auf der Seite, nicht mehr im Menue
  umbenannt: <alt> -> <neu>    gleicher Routenname (data-menue), anderer Menuename
  zu lang: <abschnitt> ...     mehr als 10 Saetze
  stand: ...                   "Stand: Vermora X.Y.Z" passt nicht zu --ref
  wort: <begriff>              verbotene Wortwahl
Exit 0 = deckungsgleich, 1 = Abweichung, 2 = Fehler (Tag/Checkout/Seite fehlt).
Ohne --ref wird der Arbeitsstand des Portfolio-Checkouts gelesen (nur zur Vorschau,
main kann noch nicht ausgelieferte Menuepunkte enthalten).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

HIER = Path(__file__).resolve().parent
SEITE = HIER / "src" / "funktionen" / "index.html"
NAV_REL = "frontend/src/data/navigation.ts"
MAX_SAETZE = 10
VERBOTEN = ("Steuerberechnung", "empfiehlt", "lohnt sich", "optimal")
STAND_RE = re.compile(r'(<p class="stand">Stand: Vermora )([^<]*)(</p>)')
_STR = r"'((?:[^'\\]|\\.)*)'"


class Fehler(Exception):
    """Aufruf- oder Quellenfehler, Exit 2."""


def _entschaerfen(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def lese_nav(portfolio: Path, ref: str | None) -> str:
    if not (portfolio / ".git").exists():
        raise Fehler(f"Portfolio-Checkout fehlt: {portfolio}")
    if ref:
        lauf = subprocess.run(
            ["git", "-C", str(portfolio), "show", f"{ref}:{NAV_REL}"],
            capture_output=True, text=True, encoding="utf-8",
        )
        if lauf.returncode != 0:
            raise Fehler(f"Tag oder Datei nicht lesbar: {ref}:{NAV_REL}")
        return lauf.stdout
    datei = portfolio / NAV_REL
    if not datei.is_file():
        raise Fehler(f"Datei fehlt: {datei}")
    return datei.read_text(encoding="utf-8")


def parse_menue(ts: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Liefert [(Gruppenlabel, [(routenname, label), ...]), ...] in Menuereihenfolge."""
    start = ts.find("export const navGroups")
    if start < 0:
        raise Fehler("navGroups in navigation.ts nicht gefunden")
    ende = ts.find("\n]\n", start)
    block = ts[start:ende if ende > 0 else len(ts)]
    kopf = list(re.finditer(r"\n  \{\s*\n(?:\s*//[^\n]*\n)*\s*id:\s*'[^']+',\s*\n\s*label:\s*" + _STR, block))
    if not kopf:
        raise Fehler("keine Gruppen in navGroups gefunden")
    gruppen = []
    for i, m in enumerate(kopf):
        ende_i = kopf[i + 1].start() if i + 1 < len(kopf) else len(block)
        rumpf = block[m.end():ende_i]
        punkte = [
            (n.group(1), _entschaerfen(n.group(2)))
            for n in re.finditer(r"name:\s*'([^']+)',[^{}]*?\blabel:\s*" + _STR, rumpf)
        ]
        gruppen.append((_entschaerfen(m.group(1)), punkte))
    hilfe = re.search(r"helpLink\s*=\s*\{[^}]*?label:\s*" + _STR, ts)
    if hilfe:
        gruppen.append((_entschaerfen(hilfe.group(1)), []))
    return gruppen


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class Seite(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.gruppen: list[tuple[str, list[tuple[str, str | None]]]] = []
        self.abschnitte: dict[str, list[str]] = {}
        self.stand: str | None = None
        self.text: list[str] = []
        self._stack: list[str] = []
        self._ziel: str | None = None
        self._puffer: list[str] = []
        self._name: str | None = None

    def handle_starttag(self, tag: str, attrs: list) -> None:
        a = dict(attrs)
        if tag == "section":
            self._stack.append(a.get("id") or "?")
        elif tag in ("h2", "dt", "dd") or (tag == "p" and "stand" in (a.get("class") or "").split()):
            self._ziel, self._puffer, self._name = tag, [], a.get("data-menue")

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._ziel:
            self._puffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "section" and self._stack:
            self._stack.pop()
        elif tag == self._ziel:
            text = _norm("".join(self._puffer))
            if tag == "h2":
                self.gruppen.append((text, []))
            elif tag == "dt" and self.gruppen:
                self.gruppen[-1][1].append((text, self._name))
            elif tag == "dd":
                self.abschnitte.setdefault(self._stack[-1] if self._stack else "?", []).append(text)
            elif tag == "p":
                self.stand = re.sub(r"^Stand:\s*Vermora\s*", "", text)
            self._ziel = None


def saetze(text: str) -> int:
    return len([s for s in re.split(r"(?<=[.?!])\s+(?=[A-ZÄÖÜ„\"])", _norm(text)) if s])


def vergleiche(menue, seite: Seite, ref: str | None) -> list[str]:
    befunde: list[str] = []
    seite_gruppen = {g: p for g, p in seite.gruppen}
    seite_namen = {n: l for _, p in seite.gruppen for l, n in p if n}
    menue_paare = {(g, l) for g, pts in menue for _, l in pts}
    menue_namen = {n for _, pts in menue for n, _ in pts}
    umbenannt: set[str] = set()
    for gruppe, punkte in menue:
        if gruppe not in seite_gruppen:
            befunde.append(f"fehlt: {gruppe}")
        vorhanden = {l for l, _ in seite_gruppen.get(gruppe, [])}
        for name, label in punkte:
            if label in vorhanden:
                continue
            alt = seite_namen.get(name)
            if alt and alt != label:
                umbenannt.add(alt)
                befunde.append(f"umbenannt: {alt} -> {label}")
            else:
                befunde.append(f"fehlt: {gruppe}/{label}")
    menue_gruppen = {g for g, _ in menue}
    for gruppe, punkte in seite.gruppen:
        if gruppe not in menue_gruppen:
            befunde.append(f"veraltet: {gruppe}")
        for label, name in punkte:
            if (gruppe, label) not in menue_paare and label not in umbenannt:
                befunde.append(f"veraltet: {label}")
    for abschnitt, dds in seite.abschnitte.items():
        n = sum(saetze(t) for t in dds)
        if n > MAX_SAETZE:
            befunde.append(f"zu lang: {abschnitt} hat {n} Saetze (max {MAX_SAETZE})")
    if ref:
        soll = ref.lstrip("v")
        if seite.stand is None:
            befunde.append(f"stand: Zeile 'Stand: Vermora' fehlt, Release {soll}")
        elif seite.stand != soll:
            befunde.append(f"stand: Seite {seite.stand}, Release {soll}")
    volltext = " ".join(seite.text)
    for wort in VERBOTEN:
        if wort in volltext:
            befunde.append(f"wort: {wort}")
    return befunde


def stand_setzen(datei: Path, ref: str) -> bool:
    """Schreibt 'Stand: Vermora X.Y.Z'. Gibt False zurueck, wenn die Zeile fehlt."""
    alt = datei.read_text(encoding="utf-8")
    neu, n = STAND_RE.subn(lambda m: m.group(1) + ref.lstrip("v") + m.group(3), alt)
    if not n:
        return False
    if neu != alt:
        datei.write_text(neu, encoding="utf-8", newline="")
    return True


def lauf(args: argparse.Namespace) -> int:
    seite_pfad = Path(args.seite)
    if not seite_pfad.is_file():
        raise Fehler(f"Seite fehlt: {seite_pfad}")
    if args.stand_setzen:
        if not args.ref:
            raise Fehler("--stand-setzen braucht --ref")
        if not stand_setzen(seite_pfad, args.ref):
            raise Fehler('Zeile <p class="stand">Stand: Vermora ...</p> fehlt auf der Seite')
    menue = parse_menue(lese_nav(Path(args.portfolio), args.ref))
    seite = Seite()
    seite.feed(seite_pfad.read_text(encoding="utf-8"))
    befunde = vergleiche(menue, seite, args.ref)
    for zeile in befunde:
        print(zeile)
    if not befunde:
        n = sum(len(p) for _, p in menue)
        print(f"ok: {len(menue)} Gruppen, {n} Menuepunkte deckungsgleich")
    return 1 if befunde else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--portfolio", default=str(HIER.parent / "portfolio"))
    p.add_argument("--ref", help="Release-Tag im Portfolio-Repo, z. B. v6.10.0")
    p.add_argument("--seite", default=str(SEITE))
    p.add_argument("--stand-setzen", action="store_true", help="Stand-Zeile auf --ref setzen")
    try:
        return lauf(p.parse_args(argv))
    except Fehler as e:
        print(f"fehler: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
