"""Tests fuer pruefen_funktionen.py (Issue #1615). Aufruf: python -m unittest pruefen_funktionen_test"""
from __future__ import annotations

import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path

import pruefen_funktionen as pf

NAV_V1 = """export const navGroups: NavGroup[] = [
  {
    id: 'dashboard',
    label: 'Dashboard',
    items: [
      { name: 'dashboard', label: 'Dashboard', help: 'dashboard' },
      {
        name: 'performance',
        label: 'Performance',
      },
    ],
  },
  {
    // Kommentar vor der Kennung
    id: 'steuer',
    label: 'Steuer',
    items: [
      { name: 'steuer-spenden', section: 'Abzüge', label: 'Spenden', help: 'x' },
    ],
  },
]

export const helpLink = {
  routeName: 'help',
  label: 'Hilfe',
}
"""
NAV_V2 = NAV_V1.replace(
    "      { name: 'steuer-spenden',",
    "      { name: 'neu-punkt', section: 'Abzüge', label: 'Neuer Punkt' },\n      { name: 'steuer-spenden',",
)


def seite(extra_dt: str = "", stand: str = "1.0.0", extra_dd: str = "Ein Satz.") -> str:
    return f"""<main>
<p class="stand">Stand: Vermora {stand}</p>
<section id="dashboard"><h2>Dashboard</h2>
<dl><dt data-menue="dashboard">Dashboard</dt><dd>Ein Satz. Noch einer.</dd>
<dt data-menue="performance">Performance</dt><dd>{extra_dd}</dd></dl></section>
<section id="steuer"><h2>Steuer</h2>
<section id="steuer-abzuege"><h3>Abzüge</h3>
<dl><dt data-menue="steuer-spenden">Spenden</dt><dd>Zuwendungen.</dd>{extra_dt}</dl></section></section>
<section id="hilfe"><h2>Hilfe</h2><p>Text.</p></section>
</main>"""


def git(wo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(wo), *args], check=True, capture_output=True)


class FunktionenTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.wurzel = Path(self._tmp.name)
        self.repo = self.wurzel / "portfolio"
        (self.repo / "frontend/src/data").mkdir(parents=True)
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "t@example.org")
        git(self.repo, "config", "user.name", "t")
        git(self.repo, "config", "commit.gpgsign", "false")
        self.nav = self.repo / pf.NAV_REL
        self.nav.write_text(NAV_V1, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "v1")
        git(self.repo, "tag", "v1.0.0")
        self.nav.write_text(NAV_V2, encoding="utf-8")
        git(self.repo, "commit", "-q", "-am", "v2")
        git(self.repo, "tag", "v1.1.0")
        self.seite = self.wurzel / "index.html"

    def lauf(self, *args: str) -> tuple[int, list[str]]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pf.main(["--portfolio", str(self.repo), "--seite", str(self.seite), *args])
        return code, out.getvalue().splitlines() + err.getvalue().splitlines()

    def test_parse_menue(self) -> None:
        menue = pf.parse_menue(NAV_V1)
        self.assertEqual([g for g, _ in menue], ["Dashboard", "Steuer", "Hilfe"])
        self.assertEqual([l for _, l in menue[0][1]], ["Dashboard", "Performance"])

    def test_deckungsgleich_exit0(self) -> None:
        self.seite.write_text(seite(), encoding="utf-8")
        code, zeilen = self.lauf("--ref", "v1.0.0")
        self.assertEqual(code, 0, zeilen)

    def test_ref_liest_tag_statt_arbeitsstand(self) -> None:
        # Arbeitsstand = v2 (neuer Punkt), Seite entspricht v1: --ref v1.0.0 muss gruen sein, v1.1.0 rot.
        self.seite.write_text(seite(), encoding="utf-8")
        self.assertEqual(self.lauf("--ref", "v1.0.0")[0], 0)
        code, zeilen = self.lauf("--ref", "v1.1.0")
        self.assertEqual(code, 1)
        self.assertIn("fehlt: Steuer/Neuer Punkt", zeilen)

    def test_veraltet(self) -> None:
        self.seite.write_text(seite('<dt data-menue="alt">Alter Punkt</dt><dd>Text.</dd>'), encoding="utf-8")
        code, zeilen = self.lauf("--ref", "v1.0.0")
        self.assertEqual(code, 1)
        self.assertIn("veraltet: Alter Punkt", zeilen)

    def test_umbenannt_bei_gleichem_namen(self) -> None:
        text = seite().replace(">Performance<", ">Wertentwicklung<")
        self.seite.write_text(text, encoding="utf-8")
        code, zeilen = self.lauf("--ref", "v1.0.0")
        self.assertEqual(code, 1)
        self.assertIn("umbenannt: Wertentwicklung -> Performance", zeilen)
        self.assertFalse([z for z in zeilen if z.startswith(("fehlt", "veraltet"))], zeilen)

    def test_entferntes_label_ist_fehler(self) -> None:
        self.seite.write_text(seite().replace('<dt data-menue="steuer-spenden">Spenden</dt>', ""), encoding="utf-8")
        code, zeilen = self.lauf("--ref", "v1.0.0")
        self.assertEqual(code, 1)
        self.assertIn("fehlt: Steuer/Spenden", zeilen)

    def test_gruppe_fehlt(self) -> None:
        text = seite().replace('<section id="hilfe"><h2>Hilfe</h2><p>Text.</p></section>', "")
        self.seite.write_text(text, encoding="utf-8")
        self.assertIn("fehlt: Hilfe", self.lauf("--ref", "v1.0.0")[1])

    def test_mehr_als_zehn_saetze(self) -> None:
        lang = " ".join(f"Satz Nummer {i}." for i in range(10))
        self.seite.write_text(seite(extra_dd=lang), encoding="utf-8")
        code, zeilen = self.lauf("--ref", "v1.0.0")
        self.assertEqual(code, 1)
        self.assertTrue([z for z in zeilen if z.startswith("zu lang: dashboard")], zeilen)

    def test_zehn_saetze_je_abschnitt_erlaubt(self) -> None:
        # Dashboard: 2 Saetze im ersten dd + 8 im zweiten = genau 10
        acht = " ".join(f"Satz Nummer {i}." for i in range(8))
        self.seite.write_text(seite(extra_dd=acht), encoding="utf-8")
        self.assertEqual(self.lauf("--ref", "v1.0.0")[0], 0)

    def test_stand_falsch_und_setzen_idempotent(self) -> None:
        self.seite.write_text(seite(stand="0.9.0"), encoding="utf-8")
        code, zeilen = self.lauf("--ref", "v1.0.0")
        self.assertEqual(code, 1)
        self.assertTrue([z for z in zeilen if z.startswith("stand:")], zeilen)
        self.assertEqual(self.lauf("--ref", "v1.0.0", "--stand-setzen")[0], 0)
        erstes = self.seite.read_bytes()
        self.assertIn(b"Stand: Vermora 1.0.0", erstes)
        self.assertEqual(self.lauf("--ref", "v1.0.0", "--stand-setzen")[0], 0)
        self.assertEqual(self.seite.read_bytes(), erstes)

    def test_verbotenes_wort(self) -> None:
        self.seite.write_text(seite(extra_dd="Die Steuerberechnung."), encoding="utf-8")
        self.assertIn("wort: Steuerberechnung", self.lauf("--ref", "v1.0.0")[1])

    def test_exit2_unbekannter_tag(self) -> None:
        self.seite.write_text(seite(), encoding="utf-8")
        self.assertEqual(self.lauf("--ref", "v9.9.9")[0], 2)

    def test_exit2_checkout_fehlt(self) -> None:
        self.seite.write_text(seite(), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stderr(out):
            code = pf.main(["--portfolio", str(self.wurzel / "gibt-es-nicht"), "--seite", str(self.seite)])
        self.assertEqual(code, 2)

    def test_exit2_stand_setzen_ohne_ref(self) -> None:
        self.seite.write_text(seite(), encoding="utf-8")
        self.assertEqual(self.lauf("--stand-setzen")[0], 2)

    def test_ohne_ref_liest_arbeitsstand(self) -> None:
        self.seite.write_text(seite(), encoding="utf-8")
        code, zeilen = self.lauf()
        self.assertEqual(code, 1)  # Arbeitsstand = v2, Seite kennt den neuen Punkt nicht
        self.assertIn("fehlt: Steuer/Neuer Punkt", zeilen)


if __name__ == "__main__":
    unittest.main()
