import json
import math
import os
import sys
import tkinter as tk
from tkinter import ttk
from datetime import date
import unittest

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)

import bot
import maj_donnees


class TestBotPL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matchs = bot.charger()

    def test_charger_tri_chronologique(self):
        self.assertGreaterEqual(len(self.matchs), 1000)
        dates = [m[0] for m in self.matchs]
        self.assertEqual(dates, sorted(dates))
        self.assertIsNotNone(self.matchs[0][6])
        self.assertIsNotNone(self.matchs[0][7])

    def test_parser_date(self):
        self.assertEqual(bot.parser_date("2027-01-15"), date(2027, 1, 15))
        self.assertEqual(bot.parser_date("15/01/2027"), date(2027, 1, 15))
        self.assertEqual(bot.parser_date("15-01-2027"), date(2027, 1, 15))
        self.assertEqual(bot.parser_date(""), date.today())
        self.assertEqual(bot.parser_date(date(2026, 5, 1)), date(2026, 5, 1))
        with self.assertRaises(ValueError):
            bot.parser_date("2027/99/99")
        with self.assertRaises(ValueError):
            bot.parser_date("demain")

    def test_probas_valides(self):
        r = bot.calculer_prediction("Arsenal", "Man City", "2027-01-10", matchs=self.matchs)
        self.assertAlmostEqual(sum(r["mix"]), 1.0, places=9)
        self.assertAlmostEqual(sum(r["elo"]), 1.0, places=9)
        self.assertAlmostEqual(sum(r["poisson"]), 1.0, places=9)
        for p in r["mix"]:
            self.assertGreaterEqual(p, 0.0)
            self.assertLessEqual(p, 1.0)
        self.assertGreaterEqual(r["plus25"], 0.0)
        self.assertLessEqual(r["plus25"], 1.0)
        self.assertGreaterEqual(r["score"][0], 0)
        self.assertGreaterEqual(r["score"][1], 0)
        self.assertEqual(len(r["top_scores"]), 3)
        self.assertEqual(r["top_scores"][0][:2], r["score"])
        probs_top = [ts[2] for ts in r["top_scores"]]
        self.assertEqual(probs_top, sorted(probs_top, reverse=True))
        self.assertLessEqual(sum(probs_top), 1.0 + 1e-9)

    def test_mode_historique_sans_fuite(self):
        cible = date(2026, 10, 1)
        r = bot.calculer_prediction("Coventry", "Chelsea", cible, matchs=self.matchs)
        self.assertTrue(r["mode_historique"])
        self.assertLess(r["derniere_date"], cible)
        tronques = [m for m in self.matchs if m[0] < cible]
        r_tronq = bot.calculer_prediction("Coventry", "Chelsea", cible, matchs=tronques)
        self.assertEqual(r["nb_matchs"], r_tronq["nb_matchs"])
        for a, b in zip(r["mix"], r_tronq["mix"]):
            self.assertAlmostEqual(a, b, places=12)

    def test_date_future(self):
        r = bot.calculer_prediction("Coventry", "Chelsea", "2027-03-01", matchs=self.matchs)
        self.assertFalse(r["mode_historique"])
        self.assertEqual(r["nb_matchs"], len(self.matchs))

    def test_date_trop_ancienne(self):
        with self.assertRaises(ValueError):
            bot.calculer_prediction("Arsenal", "Chelsea", "2023-08-15", matchs=self.matchs)

    def test_equipe_inconnue(self):
        with self.assertRaises(ValueError):
            bot.calculer_prediction("EquipeInexistante", "Chelsea", matchs=self.matchs)

    def test_poisson_sans_tirs_cadres(self):
        sans_sot = [m[:6] + (None, None) for m in self.matchs]
        mod_sans = bot.poisson_fit(sans_sot, date(2026, 12, 27), sot_w=0.25)
        mod_pur = bot.poisson_fit(sans_sot, date(2026, 12, 27), sot_w=0.0)
        self.assertAlmostEqual(mod_sans[0], mod_pur[0], places=9)
        self.assertAlmostEqual(mod_sans[1], mod_pur[1], places=9)

    def test_dixon_coles_effet(self):
        mod = bot.poisson_fit(self.matchs, date(2026, 12, 27), sot_w=0.0)
        p0 = bot.poisson_probas(mod, "Fulham", "Everton", rho=0.0)[0]
        pdc = bot.poisson_probas(mod, "Fulham", "Everton", rho=-0.10)[0]
        self.assertGreater(pdc[1], p0[1])

    def test_v2_meilleur_que_v1(self):
        res = bot.rejouer(self.matchs)
        def eval_nom(nom):
            n = len(res)
            acc = sum(max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in res) / n
            ll = -sum(math.log(max(p[nom][y], 1e-12)) for _, y, p in res) / n
            brier, rps = bot.brier_rps(res, nom)
            return acc, ll, brier, rps
        v1 = eval_nom("Mixte v1 (orig)")
        v2 = eval_nom("Mixte v2 (DC+SoT)")
        self.assertGreaterEqual(v2[0], v1[0])
        self.assertLess(v2[1], v1[1])
        self.assertLess(v2[2], v1[2])
        self.assertLess(v2[3], v1[3])

    def test_maj_donnees(self):
        saisons = maj_donnees.saisons_a_telecharger(date(2026, 12, 27))
        self.assertIn(("2324", "2023-24"), saisons)
        self.assertIn(("2627", "2026-27"), saisons)
        self.assertEqual(maj_donnees.convertir_date_fd("15/08/2026"), "2026-08-15")
        self.assertEqual(maj_donnees.convertir_date_fd("15/08/26"), "2026-08-15")
        self.assertIsNone(maj_donnees.convertir_date_fd("bad"))

        sample_csv = (
            "Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HST,AST\n"
            "28/12/2026,Arsenal,Chelsea,2,1,H,6,4\n"
            "29/12/2026,Liverpool,Everton,,,\n"
        )
        parsed = maj_donnees.parser_csv_saison(sample_csv, "2026-27")
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["Date"], "2026-12-28")

        fusion, ajouts = maj_donnees.fusionner_matchs(parsed, parsed)
        self.assertEqual(len(fusion), 1)
        self.assertEqual(ajouts, 0)

        sample_fix = (
            "Div,Date,Time,HomeTeam,AwayTeam\n"
            "E0,27/12/2026,14:00,Coventry,Chelsea\n"
            "E0,27/12/2026,14:00,Coventry,Chelsea\n"
            "E1,27/12/2026,15:00,Norwich,Watford\n"
        )
        cal = maj_donnees.parser_calendrier_fd(sample_fix)
        self.assertEqual(len(cal), 1)
        self.assertEqual(cal[0], {"Date": "2026-12-27", "Time": "14:00", "HomeTeam": "Coventry", "AwayTeam": "Chelsea"})

    def test_gui_tkinter(self):
        captured = {}
        orig_mainloop = tk.Tk.mainloop

        def fake_mainloop(root):
            root.update()
            cadre = root.winfo_children()[0]
            combos = [w for w in cadre.winfo_children() if isinstance(w, ttk.Combobox)]
            entries = [w for w in cadre.winfo_children() if type(w) is ttk.Entry]
            btns = [w for w in cadre.winfo_children() if isinstance(w, ttk.Button)]
            btn_predire = [b for b in btns if b.cget("text") == "Prédire"][0]
            zone = [w for w in cadre.winfo_children() if isinstance(w, ttk.LabelFrame)][0]
            labels = [w for w in zone.winfo_children() if isinstance(w, ttk.Label)]
            canvas = [w for w in zone.winfo_children() if isinstance(w, tk.Canvas)][0]

            captured["combos"] = len(combos)
            captured["entries"] = len(entries)
            captured["teams"] = len(combos[0]["values"])

            # Date historique FR
            combos[0].set("Coventry")
            combos[1].set("Chelsea")
            entries[0].delete(0, tk.END)
            entries[0].insert(0, "01/10/2026")
            btn_predire.invoke()
            root.update()
            captured["hist_title"] = labels[0].cget("text")
            captured["hist_meta"] = labels[3].cget("text")
            captured["bar_items"] = len(canvas.find_all())

            # Date invalide
            entries[0].delete(0, tk.END)
            entries[0].insert(0, "invalide")
            btn_predire.invoke()
            root.update()
            captured["bad_date"] = labels[1].cget("text")

            # Meme equipe
            entries[0].delete(0, tk.END)
            entries[0].insert(0, "2027-01-15")
            combos[0].set("Arsenal")
            combos[1].set("Arsenal")
            btn_predire.invoke()
            root.update()
            captured["same_team"] = labels[0].cget("text")
            root.destroy()

        try:
            tk.Tk.mainloop = fake_mainloop
            bot.interface()
        finally:
            tk.Tk.mainloop = orig_mainloop

        self.assertEqual(captured["combos"], 2)
        self.assertEqual(captured["entries"], 1)
        self.assertEqual(captured["teams"], 20)
        self.assertIn("01/10/2026", captured["hist_title"])
        self.assertIn("Mode historique", captured["hist_meta"])
        self.assertEqual(captured["bar_items"], 3)
        self.assertIn("invalide", captured["bad_date"])
        self.assertIn("differentes", captured["same_team"])

    def test_pwa_files_valid(self):
        docs = os.path.join(RACINE, "docs")
        with open(os.path.join(docs, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        for icon in manifest["icons"]:
            path = os.path.join(docs, icon["src"].lstrip("./"))
            self.assertTrue(os.path.exists(path), f"Icone manquante : {path}")
        for rel in ("index.html", "style.css", "app.js", "sw.js", "data/PL_matchs_2023_2026.csv", "data/PL_calendrier.csv"):
            self.assertTrue(os.path.exists(os.path.join(docs, rel)), f"Fichier manquant : {rel}")
        with open(os.path.join(RACINE, "PL_calendrier.csv"), "rb") as f1, open(
            os.path.join(docs, "data", "PL_calendrier.csv"), "rb"
        ) as f2:
            self.assertEqual(f1.read(), f2.read())
        with open(os.path.join(RACINE, "PL_matchs_2023_2026.csv"), "rb") as f1, open(
            os.path.join(docs, "data", "PL_matchs_2023_2026.csv"), "rb"
        ) as f2:
            self.assertEqual(f1.read(), f2.read())
        with open(os.path.join(docs, "app.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn(f"const DC_RHO = {bot.DC_RHO:.2f};", js)
        self.assertIn(f"const SOT_POIDS = {bot.SOT_POIDS:.2f};", js)
        self.assertIn(f"const ELO_REGRESSION = {bot.ELO_REGRESSION:.2f};", js)
        self.assertIn(f"const POIDS_ELO = {bot.POIDS_ELO:.2f};", js)


if __name__ == "__main__":
    unittest.main(verbosity=2)
