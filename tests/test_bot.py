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
        cls.matchs = bot.charger(ligue="E0")

    def test_cinq_ligues_disponibles(self):
        banque = bot.charger_toutes_ligues()
        self.assertEqual(set(banque.keys()), {"E0", "SP1", "I1", "D1", "F1"})
        for code, rows in banque.items():
            self.assertGreaterEqual(len(rows), 1500, f"Trop peu de matchs pour {code}")
            dates = [m[0] for m in rows]
            self.assertEqual(dates, sorted(dates))

    def test_parser_date(self):
        self.assertEqual(bot.parser_date("2026-12-29"), date(2026, 12, 29))
        self.assertEqual(bot.parser_date("29/12/2026"), date(2026, 12, 29))
        self.assertEqual(bot.parser_date("29-12-2026"), date(2026, 12, 29))
        self.assertEqual(bot.parser_date(""), date.today())
        with self.assertRaises(ValueError):
            bot.parser_date("demain")

    def test_probas_et_top3_valides(self):
        r = bot.calculer_prediction("Arsenal", "Man City", "2027-01-10", matchs=self.matchs, ligue="E0")
        self.assertAlmostEqual(sum(r["mix"]), 1.0, places=9)
        self.assertAlmostEqual(sum(r["elo"]), 1.0, places=9)
        self.assertAlmostEqual(sum(r["poisson"]), 1.0, places=9)
        self.assertEqual(len(r["top_scores"]), 3)
        self.assertEqual(r["top_scores"][0][:2], r["score"])
        probs = [ts[2] for ts in r["top_scores"]]
        self.assertEqual(probs, sorted(probs, reverse=True))
        self.assertLessEqual(sum(probs), 1.0 + 1e-9)

    def test_mode_historique_sans_fuite(self):
        cible = date(2026, 10, 1)
        r = bot.calculer_prediction("Coventry", "Chelsea", cible, matchs=self.matchs, ligue="E0")
        self.assertTrue(r["mode_historique"])
        self.assertLess(r["derniere_date"], cible)
        tronques = [m for m in self.matchs if m[0] < cible]
        r2 = bot.calculer_prediction("Coventry", "Chelsea", cible, matchs=tronques, ligue="E0")
        self.assertEqual(r["nb_matchs"], r2["nb_matchs"])
        for a, b in zip(r["mix"], r2["mix"]):
            self.assertAlmostEqual(a, b, places=12)

    def test_date_future_et_trop_ancienne(self):
        r = bot.calculer_prediction("Hull", "Leeds", "2027-03-01", matchs=self.matchs, ligue="E0")
        self.assertFalse(r["mode_historique"])
        self.assertEqual(r["nb_matchs"], len(self.matchs))
        with self.assertRaises(ValueError):
            bot.calculer_prediction("Arsenal", "Chelsea", "2021-08-15", matchs=self.matchs, ligue="E0")

    def test_fallback_sans_tirs(self):
        sans = [m[:6] + (None, None, None, None) for m in self.matchs]
        mod1 = bot.poisson_fit(sans, date(2026, 12, 28), sot_w=0.35, sh_w=0.15)
        mod2 = bot.poisson_fit(sans, date(2026, 12, 28), sot_w=0.0, sh_w=0.0)
        self.assertAlmostEqual(mod1[0], mod2[0], places=9)
        self.assertAlmostEqual(mod1[1], mod2[1], places=9)

    def test_combine_calcul(self):
        p1 = bot.calculer_prediction("Hull", "Leeds", "2026-12-29", matchs=self.matchs, ligue="E0")
        p2 = bot.calculer_prediction("Tottenham", "Brighton", "2026-12-29", matchs=self.matchs, ligue="E0")
        p3 = bot.calculer_prediction("Everton", "Man City", "2026-12-29", matchs=self.matchs, ligue="E0")
        cb = bot.analyser_combine([p1, p2, p3])
        self.assertEqual(len(cb["matchs"]), 3)
        self.assertEqual(cb["avertissement"], "Aucune garantie de gain")
        prod_s = 1.0
        prod_d = 1.0
        for row, r in zip(cb["matchs"], [p1, p2, p3]):
            self.assertEqual(row["simple_prob"], max(r["mix"]))
            ph, pd, pa = r["mix"]
            self.assertAlmostEqual(row["double_prob"], max(ph + pd, ph + pa, pd + pa), places=12)
            prod_s *= row["simple_prob"]
            prod_d *= row["double_prob"]
        self.assertAlmostEqual(cb["proba_simple"], prod_s, places=12)
        self.assertAlmostEqual(cb["proba_double"], prod_d, places=12)
        with self.assertRaises(ValueError):
            bot.analyser_combine([p1])
        with self.assertRaises(ValueError):
            bot.analyser_combine([p1, p2, p3, p1, p2])

    def test_v3_solidite_vs_v1(self):
        res = bot.rejouer(self.matchs, refit_jours=7)
        def eval_nom(nom):
            n = len(res)
            acc = sum(max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in res) / n
            ll = -sum(math.log(max(p[nom][y], 1e-12)) for _, y, p in res) / n
            hc = [max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in res if max(p[nom]) >= 0.60]
            hc_acc = sum(hc) / len(hc)
            return acc, ll, hc_acc
        v1 = eval_nom("Mixte v1 (orig)")
        v3 = eval_nom("Mixte v3 (DC+xG)")
        self.assertGreaterEqual(v3[0], v1[0])
        self.assertLessEqual(v3[1], v1[1] + 0.002)
        self.assertGreater(v3[2], v1[2])

    def test_maj_donnees(self):
        saisons = maj_donnees.saisons_a_telecharger(date(2026, 12, 28))
        self.assertIn(("2122", "2021-22"), saisons)
        self.assertIn(("2627", "2026-27"), saisons)
        self.assertEqual(maj_donnees.convertir_date_fd("29/12/2026"), "2026-12-29")
        sample_fix = (
            "Div,Date,Time,HomeTeam,AwayTeam\n"
            "E0,29/12/2026,19:30,Hull,Leeds\n"
            "SP1,30/12/2026,20:00,Barcelona,Sevilla\n"
            "E1,29/12/2026,19:45,Norwich,Watford\n"
        )
        cal = maj_donnees.parser_calendrier_fd(sample_fix, divisions=maj_donnees.LIGUES.keys(), date_min="2026-12-28")
        self.assertEqual(len(cal), 2)
        self.assertEqual({r["Div"] for r in cal}, {"E0", "SP1"})

        fd_json = [
            {"DateUtc": "2026-12-27 14:00:00Z", "HomeTeam": "Spurs", "AwayTeam": "Man Utd", "HomeTeamScore": 2, "AwayTeamScore": 1},
            {"DateUtc": "2026-12-29 19:30:00Z", "HomeTeam": "Hull", "AwayTeam": "Leeds", "HomeTeamScore": None, "AwayTeamScore": None},
            {"DateUtc": "2026-12-26 15:00:00Z", "HomeTeam": "Fulham", "AwayTeam": "Brighton", "HomeTeamScore": None, "AwayTeamScore": None},
        ]
        res, av = maj_donnees.parser_fixturedownload_json(fd_json, "E0", "2026-27", "2026-12-28")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["HomeTeam"], "Tottenham")
        self.assertEqual(res[0]["AwayTeam"], "Man United")
        self.assertEqual(len(av), 1)
        self.assertEqual(av[0]["Date"], "2026-12-29")

        # 1) Une ligne riche (HS, AS, HST, AST) ne doit pas etre ecrasee par une ligne sans stats
        riche = dict(res[0], HS="14", AS="9", HST="6", AST="4")
        vide = dict(res[0], HS="", AS="", HST="", AST="")
        f_res, aj_1, maj_1 = maj_donnees.fusionner_matchs([riche], [vide], ecraser_sans_stats=False, retour_maj=True)
        self.assertEqual(len(f_res), 1)
        self.assertEqual((aj_1, maj_1), (0, 0))
        self.assertEqual((f_res[0]["HS"], f_res[0]["AS"], f_res[0]["HST"], f_res[0]["AST"]), ("14", "9", "6", "4"))

        # 2) Quand football-data arrive plus tard avec HS/AS/HST/AST (meme avec date decalee),
        #    la ligne existante est mise a jour sur place sans doublon.
        fd_tardif = dict(res[0], Date="2026-12-28", HS="15", AS="8", HST="7", AST="3")
        f_up, aj_2, maj_2 = maj_donnees.fusionner_matchs([vide], [fd_tardif], ecraser_sans_stats=True, retour_maj=True)
        self.assertEqual(len(f_up), 1)
        self.assertEqual((aj_2, maj_2), (0, 1))
        self.assertEqual(f_up[0]["Date"], "2026-12-28")
        self.assertEqual((f_up[0]["HS"], f_up[0]["AS"], f_up[0]["HST"], f_up[0]["AST"]), ("15", "8", "7", "3"))

        # 3) Completion partielle : si seuls HS/AS manquaient, ils sont remplis sans effacer HST/AST.
        partiel = dict(res[0], HS="", AS="", HST="7", AST="3")
        source_hs = dict(res[0], HS="16", AS="10", HST="", AST="")
        f_part, aj_3, maj_3 = maj_donnees.fusionner_matchs([partiel], [source_hs], ecraser_sans_stats=True, retour_maj=True)
        self.assertEqual(len(f_part), 1)
        self.assertEqual((aj_3, maj_3), (0, 1))
        self.assertEqual((f_part[0]["HS"], f_part[0]["AS"], f_part[0]["HST"], f_part[0]["AST"]), ("16", "10", "7", "3"))

    def test_gui_tkinter(self):
        captured = {}
        orig_mainloop = tk.Tk.mainloop

        def fake_mainloop(root):
            root.update()
            cadre = root.winfo_children()[0]
            combos = [w for w in cadre.winfo_children() if type(w) is ttk.Combobox]
            entries = [w for w in cadre.winfo_children() if type(w) is ttk.Entry]
            btns = [w for w in cadre.winfo_children() if isinstance(w, ttk.Button)]
            btn_comb = [b for b in btns if b.cget("text") == "+ Combiné"][0]
            zones = [w for w in cadre.winfo_children() if isinstance(w, ttk.LabelFrame)]
            lbl_comb = [w for w in zones[1].winfo_children() if isinstance(w, ttk.Label)][0]

            captured["combos"] = len(combos)
            captured["entries"] = len(entries)
            entries[0].delete(0, tk.END)
            entries[0].insert(0, "2026-12-29")
            combos[1].set("Hull")
            combos[2].set("Leeds")
            btn_comb.invoke()
            combos[1].set("Tottenham")
            combos[2].set("Brighton")
            btn_comb.invoke()
            root.update()
            captured["combine_txt"] = lbl_comb.cget("text")
            root.destroy()

        try:
            tk.Tk.mainloop = fake_mainloop
            bot.interface()
        finally:
            tk.Tk.mainloop = orig_mainloop

        self.assertEqual(captured["combos"], 3)
        self.assertEqual(captured["entries"], 1)
        self.assertIn("Aucune garantie de gain", captured["combine_txt"])
        self.assertIn("Double chance", captured["combine_txt"])

    def test_pwa_parite_constantes(self):
        docs = os.path.join(RACINE, "docs")
        with open(os.path.join(docs, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        for icon in manifest["icons"]:
            self.assertTrue(os.path.exists(os.path.join(docs, icon["src"].lstrip("./"))))
        for _, nom in bot.LIGUES.values():
            p_src = os.path.join(RACINE, "Ligues_5ans", nom)
            p_web = os.path.join(docs, "data", "ligues", nom)
            self.assertTrue(os.path.exists(p_src))
            self.assertTrue(os.path.exists(p_web))
        with open(os.path.join(docs, "app.js"), encoding="utf-8") as f:
            js = f.read()
        self.assertIn(f"const DC_RHO = {bot.DC_RHO:.2f};", js)
        self.assertIn(f"const SOT_POIDS = {bot.SOT_POIDS:.2f};", js)
        self.assertIn(f"const SH_POIDS = {bot.SH_POIDS:.2f};", js)
        self.assertIn(f"const ELO_REGRESSION = {bot.ELO_REGRESSION:.2f};", js)
        self.assertIn(f"const POIDS_ELO = {bot.POIDS_ELO:.2f};", js)
        self.assertIn(f"const POISSON_DEMI_VIE = {bot.POISSON_DEMI_VIE};", js)
        self.assertIn(f"const POISSON_PRUDENCE = {bot.POISSON_PRUDENCE};", js)
        with open(os.path.join(docs, "index.html"), encoding="utf-8") as f:
            html = f.read()
        self.assertIn("Combiné proposé", html)
        self.assertIn("Aucune garantie de gain", html)
        self.assertIn("Calendrier à mettre à jour", js)
        self.assertNotIn(".slice(-10)", js)
        import re
        ids_html = set(re.findall(r'id="([^"]+)"', html))
        ids_js = set(re.findall(r'getElementById\("([^"]+)"\)', js))
        self.assertEqual(ids_js - ids_html, set(), f"IDs manquants dans index.html : {ids_js - ids_html}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
