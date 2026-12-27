"""Bot de prediction Premier League (Elo + Poisson Dixon-Coles + tirs cadres).
Python 3.8+, aucune bibliotheque externe a installer.

   python bot.py                                -> interface graphique Tkinter
   python bot.py test                           -> backtest complet (v1 vs v2)
   python bot.py "Coventry" "Chelsea"           -> prediction a la date du jour
   python bot.py "Coventry" "Chelsea" 2027-01-15 -> prediction a la date souhaitee
   python bot.py cli                            -> menu en console
"""
import csv
import math
import os
import sys
from datetime import date, datetime

DOSSIER = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
BASE_EXE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
FICHIER = os.path.join(BASE_EXE, "PL_matchs_2023_2026.csv")
if not os.path.exists(FICHIER):
    FICHIER = os.path.join(DOSSIER, "PL_matchs_2023_2026.csv")

# Parametres du modele v2 (valides par walk-forward sans fuite de donnees)
DC_RHO = -0.10          # Correction Dixon-Coles des petits scores (0-0, 0-1, 1-0, 1-1)
SOT_POIDS = 0.25        # Part de proxy "tirs cadres" (HST/AST) si disponible
ELO_REGRESSION = 0.15   # Retour partiel vers la moyenne entre deux saisons
POIDS_ELO = 0.40        # Poids du modele Elo dans le melange (Poisson = 0.60)
POISSON_DEMI_VIE = 365
POISSON_PRUDENCE = 6


def charger(chemin=None):
    """Charge et trie les matchs chronologiquement.
    Chaque entree : (date, season, home, away, fthg, ftag, hst, ast).
    """
    cible = chemin or FICHIER
    matchs = []
    with open(cible, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            hst = float(r["HST"]) if r.get("HST") not in (None, "") else None
            ast = float(r["AST"]) if r.get("AST") not in (None, "") else None
            matchs.append((
                date.fromisoformat(r["Date"]),
                r["Season"],
                r["HomeTeam"],
                r["AwayTeam"],
                int(r["FTHG"]),
                int(r["FTAG"]),
                hst,
                ast,
            ))
    return sorted(matchs, key=lambda x: (x[0], x[2], x[3]))


def parser_date(texte):
    """Accepte AAAA-MM-JJ (ISO) ou JJ/MM/AAAA (FR)."""
    if isinstance(texte, date) and not isinstance(texte, datetime):
        return texte
    s = (texte or "").strip()
    if not s:
        return date.today()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Date '{s}' invalide. Format attendu : AAAA-MM-JJ (ex. 2027-01-15) ou JJ/MM/AAAA.")


# ---------- Elo : une note de force par equipe ----------
class Elo:
    def __init__(self, k=20, avantage=60, nouveau=1420, regression=0.0):
        self.k, self.av, self.nouveau = k, avantage, nouveau
        self.regression = regression
        self.n = {}
        self.derniere_saison = None

    def changer_saison(self, saison):
        if self.derniere_saison is not None and saison != self.derniere_saison and self.regression > 0 and self.n:
            moy = sum(self.n.values()) / len(self.n)
            self.n = {e: r * (1.0 - self.regression) + moy * self.regression for e, r in self.n.items()}
        self.derniere_saison = saison

    def note(self, e, debut=False):
        return self.n.get(e, 1500.0 if debut else float(self.nouveau))

    def apprendre(self, h, a, bh, ba, debut, saison=None):
        if saison is not None:
            self.changer_saison(saison)
        rh, ra = self.note(h, debut), self.note(a, debut)
        attendu = 1.0 / (1.0 + 10.0 ** ((ra - rh - self.av) / 400.0))
        reel = 1.0 if bh > ba else 0.0 if bh < ba else 0.5
        gain = self.k * (reel - attendu) * math.sqrt(max(1, abs(bh - ba)))
        self.n[h], self.n[a] = rh + gain, ra - gain

    def probas(self, h, a):
        e = 1.0 / (1.0 + 10.0 ** ((self.note(a) - self.note(h) - self.av) / 400.0))
        nul = 0.30 * (1.0 - abs(2.0 * e - 1.0) ** 2)
        v = min(max(e - nul / 2.0, 0.02), 0.96)
        d = max(1.0 - v - nul, 0.02)
        s = v + nul + d
        return v / s, nul / s, d / s


# ---------- Poisson + Dixon-Coles (+ proxy tirs cadres optionnel) ----------
def dixon_coles_tau(i, j, lh, la, rho):
    if rho == 0.0:
        return 1.0
    if i == 0 and j == 0:
        return 1.0 - lh * la * rho
    if i == 0 and j == 1:
        return 1.0 + lh * rho
    if i == 1 and j == 0:
        return 1.0 + la * rho
    if i == 1 and j == 1:
        return 1.0 - rho
    return 1.0


def poisson_fit(passes, jour, demi_vie=POISSON_DEMI_VIE, prudence=POISSON_PRUDENCE, sot_w=0.0):
    w = [0.5 ** (max(0, (jour - m[0]).days) / demi_vie) for m in passes]
    sw = sum(w)
    eq = {m[2] for m in passes} | {m[3] for m in passes}
    mh = sum(x * m[4] for x, m in zip(w, passes)) / sw
    ma = sum(x * m[5] for x, m in zip(w, passes)) / sw

    if sot_w > 0.0:
        valides = [(x, m) for x, m in zip(w, passes) if len(m) >= 8 and m[6] is not None and m[7] is not None]
        sh = sum(x * m[6] for x, m in valides)
        sa = sum(x * m[7] for x, m in valides)
        if sh > 0 and sa > 0:
            ech_h = sum(x * m[4] for x, m in valides) / sh
            ech_a = sum(x * m[5] for x, m in valides) / sa
            bh_eff = [
                (1.0 - sot_w) * m[4] + sot_w * m[6] * ech_h if len(m) >= 8 and m[6] is not None else float(m[4])
                for m in passes
            ]
            ba_eff = [
                (1.0 - sot_w) * m[5] + sot_w * m[7] * ech_a if len(m) >= 8 and m[7] is not None else float(m[5])
                for m in passes
            ]
        else:
            bh_eff = [float(m[4]) for m in passes]
            ba_eff = [float(m[5]) for m in passes]
    else:
        bh_eff = [float(m[4]) for m in passes]
        ba_eff = [float(m[5]) for m in passes]

    att = dict.fromkeys(eq, 1.0)
    dfn = dict.fromkeys(eq, 1.0)
    for _ in range(15):
        num = dict.fromkeys(eq, float(prudence))
        den = dict.fromkeys(eq, float(prudence))
        for x, m, bh, ba in zip(w, passes, bh_eff, ba_eff):
            h, a = m[2], m[3]
            num[h] += x * bh
            den[h] += x * mh * dfn[a]
            num[a] += x * ba
            den[a] += x * ma * dfn[h]
        att = {e: num[e] / den[e] for e in eq}

        num = dict.fromkeys(eq, float(prudence))
        den = dict.fromkeys(eq, float(prudence))
        for x, m, bh, ba in zip(w, passes, bh_eff, ba_eff):
            h, a = m[2], m[3]
            num[a] += x * bh
            den[a] += x * mh * att[h]
            num[h] += x * ba
            den[h] += x * ma * att[a]
        dfn = {e: num[e] / den[e] for e in eq}
    return mh, ma, att, dfn


def poisson_probas(mod, h, a, rho=0.0):
    mh, ma, att, dfn = mod
    lh = mh * att.get(h, 0.8) * dfn.get(a, 1.2)
    la = ma * att.get(a, 0.8) * dfn.get(h, 1.2)
    ph = [math.exp(-lh) * lh ** i / math.factorial(i) for i in range(11)]
    pa = [math.exp(-la) * la ** j / math.factorial(j) for j in range(11)]
    g = {}
    s = 0.0
    for i in range(11):
        for j in range(11):
            p = ph[i] * pa[j] * dixon_coles_tau(i, j, lh, la, rho)
            if p < 0.0:
                p = 0.0
            g[(i, j)] = p
            s += p
    v = sum(p for (i, j), p in g.items() if i > j) / s
    n = sum(p for (i, j), p in g.items() if i == j) / s
    plus25 = sum(p for (i, j), p in g.items() if i + j > 2) / s
    top_scores = [
        (i, j, p / s) for (i, j), p in sorted(g.items(), key=lambda kv: kv[1], reverse=True)[:3]
    ]
    score = (top_scores[0][0], top_scores[0][1])
    return (v, n, max(0.0, 1.0 - v - n)), lh, la, plus25, score, top_scores


# ---------- Tests : on rejoue l'histoire jour par jour ----------
def rejouer(matchs):
    elo_v1 = Elo()
    elo_v2 = Elo(regression=ELO_REGRESSION)
    sortie = []
    premiere = matchs[0][1]
    i = 0
    while i < len(matchs):
        j = matchs[i][0]
        du_jour = [m for m in matchs[i:] if m[0] == j]
        passes = matchs[:i]
        saison = du_jour[0][1]
        elo_v2.changer_saison(saison)
        if saison != premiere:
            mod_v1 = poisson_fit(passes, j, sot_w=0.0)
            mod_v2 = poisson_fit(passes, j, sot_w=SOT_POIDS)
            freq = [
                sum((p[4] > p[5], p[4] == p[5], p[4] < p[5])[k] for p in passes) / len(passes)
                for k in range(3)
            ]
            for m in du_jour:
                pe1 = elo_v1.probas(m[2], m[3])
                pp1 = poisson_probas(mod_v1, m[2], m[3], rho=0.0)[0]
                mix_v1 = tuple((x + y) / 2.0 for x, y in zip(pe1, pp1))

                pe2 = elo_v2.probas(m[2], m[3])
                pp2 = poisson_probas(mod_v2, m[2], m[3], rho=DC_RHO)[0]
                mix_v2 = tuple(POIDS_ELO * x + (1.0 - POIDS_ELO) * y for x, y in zip(pe2, pp2))

                reel = 0 if m[4] > m[5] else 1 if m[4] == m[5] else 2
                sortie.append((
                    saison,
                    reel,
                    {
                        "Hasard informe": freq,
                        "Elo v2": pe2,
                        "Poisson DC+SoT": pp2,
                        "Mixte v1 (orig)": mix_v1,
                        "Mixte v2 (DC+SoT)": mix_v2,
                    },
                ))
        for m in du_jour:
            debut = m[1] == premiere
            elo_v1.apprendre(m[2], m[3], m[4], m[5], debut=debut)
            elo_v2.apprendre(m[2], m[3], m[4], m[5], debut=debut, saison=saison)
        i += len(du_jour)
    return sortie


def brier_rps(lot, nom):
    n = len(lot)
    brier = sum(sum((p[nom][k] - (1.0 if k == y else 0.0)) ** 2 for k in range(3)) for _, y, p in lot) / n
    rps = 0.0
    for _, y, p in lot:
        c0 = p[nom][0] - (1.0 if y == 0 else 0.0)
        c1 = (p[nom][0] + p[nom][1]) - (1.0 if y <= 1 else 0.0)
        rps += 0.5 * (c0 * c0 + c1 * c1)
    return brier, rps / n


def tests():
    res = rejouer(charger())
    print("Reussite = issue la plus probable. Erreur = log-loss / Brier / RPS (plus bas = mieux).")
    for s in sorted({r[0] for r in res}) + ["TOUT"]:
        lot = [r for r in res if s in (r[0], "TOUT")]
        print(f"\n{s} ({len(lot)} matchs)")
        for nom in lot[0][2]:
            ok = sum(max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in lot) / len(lot)
            ll = -sum(math.log(max(p[nom][y], 1e-12)) for _, y, p in lot) / len(lot)
            brier, rps = brier_rps(lot, nom)
            print(f"  {nom:18} reussite {ok:5.1%}   log-loss {ll:.4f}   brier {brier:.4f}   rps {rps:.4f}")
    print("\nFiabilite du modele Mixte v2 (DC+SoT) (favori annonce -> favori reellement gagnant)")
    for lo, hi in [(0, .45), (.45, .55), (.55, .65), (.65, 1.01)]:
        lot = [(max(p["Mixte v2 (DC+SoT)"]), max(range(3), key=lambda k: p["Mixte v2 (DC+SoT)"][k]) == y) for _, y, p in res]
        lot = [t for t in lot if lo <= t[0] < hi]
        if lot:
            print(f"  annonce {sum(a for a,_ in lot)/len(lot):.0%}  ->  observe {sum(b for _,b in lot)/len(lot):.0%}  ({len(lot)} matchs)")


def calculer_prediction(h, a, jour=None, matchs=None):
    """Calcule la prediction a la date `jour` sans aucune fuite de donnees futures.
    Retourne un dictionnaire complet (exploitable par CLI et Tkinter).
    """
    m_tous = matchs if matchs is not None else charger()
    if not m_tous:
        raise ValueError("Aucun match disponible dans le fichier de donnees.")
    date_prono = parser_date(jour)

    equipes = {x[2] for x in m_tous if x[1] == m_tous[-1][1]} | {x[2] for x in m_tous}
    equipes_saison = {x[2] for x in m_tous if x[1] == m_tous[-1][1]}

    def trouver(t):
        q = t.strip().lower()
        c = [e for e in equipes_saison if e.lower() == q] or [e for e in equipes if e.lower() == q]
        if not c:
            c = [e for e in equipes_saison if q in e.lower()] or [e for e in equipes if q in e.lower()]
        if len(c) != 1:
            raise ValueError(f"Equipe '{t}' non reconnue. Choix : {', '.join(sorted(equipes_saison))}")
        return c[0]

    h, a = trouver(h), trouver(a)

    # Si la date choisie est anterieure ou egale au dernier match connu, on ne garde
    # strictement que les matchs joues AVANT `date_prono` (pas de fuite du futur).
    derniere_base = m_tous[-1][0]
    mode_historique = date_prono <= derniere_base
    m = [x for x in m_tous if x[0] < date_prono] if mode_historique else m_tous
    if len(m) < 20:
        raise ValueError(
            f"Pas assez de matchs avant le {date_prono:%d/%m/%Y} (base a partir du {m_tous[0][0]:%d/%m/%Y})."
        )

    elo = Elo(regression=ELO_REGRESSION)
    premiere = m[0][1]
    for x in m:
        elo.apprendre(x[2], x[3], x[4], x[5], debut=x[1] == premiere, saison=x[1])

    mod = poisson_fit(m, date_prono, sot_w=SOT_POIDS)
    pp, lh, la, p25, sc, top_scores = poisson_probas(mod, h, a, rho=DC_RHO)
    pe = elo.probas(h, a)
    mix = tuple(POIDS_ELO * x + (1.0 - POIDS_ELO) * y for x, y in zip(pe, pp))

    return {
        "home": h,
        "away": a,
        "date_prono": date_prono,
        "derniere_date": m[-1][0],
        "nb_matchs": len(m),
        "mode_historique": mode_historique,
        "mix": mix,
        "elo": pe,
        "poisson": pp,
        "lh": lh,
        "la": la,
        "plus25": p25,
        "score": sc,
        "top_scores": top_scores,
        "elo_home": elo.note(h),
        "elo_away": elo.note(a),
    }


def formater_top_scores(top_scores):
    return " | ".join(f"{i}-{j} ({p:.0%})" for i, j, p in top_scores)


def predire(h, a, jour=None):
    r = calculer_prediction(h, a, jour)
    note_hist = f" | historique : {r['nb_matchs']} matchs avant le {r['date_prono']:%d/%m/%Y}" if r["mode_historique"] else ""
    print(
        f"\n{r['home']} - {r['away']}   (match du {r['date_prono']:%d/%m/%Y} | donnees jusqu'au {r['derniere_date']:%d/%m/%Y}{note_hist})"
    )
    print(f"  {r['home']} gagne {r['mix'][0]:.0%} | nul {r['mix'][1]:.0%} | {r['away']} gagne {r['mix'][2]:.0%}")
    print(
        f"  buts attendus {r['lh']:.1f} - {r['la']:.1f} | top 3 scores : {formater_top_scores(r['top_scores'])} | plus de 2,5 buts {r['plus25']:.0%}"
    )
    print(
        f"  detail -> Elo ({r['elo_home']:.0f} vs {r['elo_away']:.0f}): {r['elo'][0]:.0%}/{r['elo'][1]:.0%}/{r['elo'][2]:.0%} "
        f"| Poisson DC+SoT: {r['poisson'][0]:.0%}/{r['poisson'][1]:.0%}/{r['poisson'][2]:.0%}"
    )


def interface():
    import tkinter as tk
    from tkinter import ttk, messagebox

    try:
        m = charger()
    except OSError as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Erreur", f"Impossible de charger les donnees :\n{e}")
        root.destroy()
        return

    equipes = sorted({x[2] for x in m if x[1] == m[-1][1]})
    derniere_date = m[-1][0]

    fenetre = tk.Tk()
    fenetre.title("BotPL - Prediction Premier League")
    fenetre.resizable(False, False)

    cadre = ttk.Frame(fenetre, padding=18)
    cadre.grid(row=0, column=0, sticky="nsew")

    ttk.Label(cadre, text="Prediction Premier League", font=("Segoe UI", 14, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w"
    )
    ttk.Label(
        cadre,
        text=f"Elo + Poisson Dixon-Coles + tirs cadres  •  donnees jusqu'au {derniere_date:%d/%m/%Y}",
        foreground="#555555",
    ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 14))

    ttk.Label(cadre, text="Equipe a domicile :").grid(row=2, column=0, sticky="w", pady=4)
    var_dom = tk.StringVar(value=equipes[0] if equipes else "")
    ttk.Combobox(cadre, textvariable=var_dom, values=equipes, state="readonly", width=24).grid(
        row=2, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=4
    )

    ttk.Label(cadre, text="Equipe a l'exterieur :").grid(row=3, column=0, sticky="w", pady=4)
    var_ext = tk.StringVar(value=equipes[1] if len(equipes) > 1 else (equipes[0] if equipes else ""))
    ttk.Combobox(cadre, textvariable=var_ext, values=equipes, state="readonly", width=24).grid(
        row=3, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=4
    )

    ttk.Label(cadre, text="Date du pronostic :").grid(row=4, column=0, sticky="w", pady=4)
    var_date = tk.StringVar(value=date.today().isoformat())
    ttk.Entry(cadre, textvariable=var_date, width=16).grid(
        row=4, column=1, sticky="ew", padx=(10, 4), pady=4
    )
    ttk.Button(cadre, text="Aujourd'hui", width=11, command=lambda: var_date.set(date.today().isoformat())).grid(
        row=4, column=2, sticky="e", pady=4
    )

    zone_resultat = ttk.LabelFrame(cadre, text="Resultat", padding=12)
    zone_resultat.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(10, 0))

    var_match = tk.StringVar(value="Choisissez deux equipes et une date puis cliquez sur « Predire ».")
    var_probas = tk.StringVar(value="")
    var_details = tk.StringVar(value="")
    var_meta = tk.StringVar(value="")

    ttk.Label(zone_resultat, textvariable=var_match, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")

    barre = tk.Canvas(zone_resultat, width=410, height=22, highlightthickness=1, highlightbackground="#cccccc")
    barre.grid(row=1, column=0, sticky="ew", pady=(8, 6))

    ttk.Label(zone_resultat, textvariable=var_probas, font=("Segoe UI", 10)).grid(row=2, column=0, sticky="w")
    ttk.Label(zone_resultat, textvariable=var_details, foreground="#333333").grid(row=3, column=0, sticky="w", pady=(6, 0))
    ttk.Label(zone_resultat, textvariable=var_meta, foreground="#666666", font=("Segoe UI", 8)).grid(
        row=4, column=0, sticky="w", pady=(4, 0)
    )

    def dessiner_barre(p_dom, p_nul, p_ext):
        barre.delete("all")
        largeur = 410
        w_dom = round(largeur * p_dom)
        w_nul = round(largeur * p_nul)
        w_ext = largeur - w_dom - w_nul
        barre.create_rectangle(0, 0, w_dom, 22, fill="#2e7d32", width=0)
        barre.create_rectangle(w_dom, 0, w_dom + w_nul, 22, fill="#9e9e9e", width=0)
        barre.create_rectangle(w_dom + w_nul, 0, w_dom + w_nul + w_ext, 22, fill="#1565c0", width=0)

    def action_predire():
        h = var_dom.get()
        a = var_ext.get()
        date_txt = var_date.get()
        if not h or not a:
            var_match.set("Veuillez selectionner deux equipes.")
            var_probas.set("")
            var_details.set("")
            var_meta.set("")
            barre.delete("all")
            return
        if h == a:
            var_match.set("Choisissez deux equipes differentes.")
            var_probas.set("")
            var_details.set("")
            var_meta.set("")
            barre.delete("all")
            return
        try:
            r = calculer_prediction(h, a, jour=date_txt)
        except (ValueError, OSError) as e:
            var_match.set("Erreur de prediction")
            var_probas.set(str(e))
            var_details.set("")
            var_meta.set("")
            barre.delete("all")
            return

        var_match.set(f"{r['home']} - {r['away']}   (match du {r['date_prono']:%d/%m/%Y})")
        dessiner_barre(r["mix"][0], r["mix"][1], r["mix"][2])
        var_probas.set(
            f"{r['home']} gagne {r['mix'][0]:.0%}  |  nul {r['mix'][1]:.0%}  |  {r['away']} gagne {r['mix'][2]:.0%}"
        )
        var_details.set(
            f"Buts attendus : {r['lh']:.1f} - {r['la']:.1f}  |  Plus de 2,5 buts : {r['plus25']:.0%}\n"
            f"Top 3 scores : {formater_top_scores(r['top_scores'])}"
        )
        mode = (
            f"Mode historique ({r['nb_matchs']} matchs avant le {r['date_prono']:%d/%m/%Y})"
            if r["mode_historique"]
            else f"Base complete ({r['nb_matchs']} matchs jusqu'au {r['derniere_date']:%d/%m/%Y})"
        )
        var_meta.set(
            f"{mode}  •  Elo {r['elo_home']:.0f} vs {r['elo_away']:.0f}  •  "
            f"Poisson DC+SoT {r['poisson'][0]:.0%}/{r['poisson'][1]:.0%}/{r['poisson'][2]:.0%}"
        )

    ttk.Button(cadre, text="Prédire", command=action_predire).grid(
        row=5, column=0, columnspan=3, sticky="ew", pady=(12, 2)
    )
    fenetre.bind("<Return>", lambda _e: action_predire())
    fenetre.mainloop()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        if args == ["test"]:
            tests()
        elif len(args) in (2, 3):
            predire(*args)
        elif args == ["cli"]:
            while True:
                h = input("\nEquipe a domicile (ou 'test', 'q' pour quitter) : ").strip()
                if h.lower() == "q":
                    break
                if h.lower() == "test":
                    tests()
                    continue
                a = input("Equipe a l'exterieur : ")
                d = input("Date du match AAAA-MM-JJ (vide = aujourd'hui) : ").strip() or None
                try:
                    predire(h, a, d)
                except ValueError as e:
                    print(e)
        else:
            interface()
    except ValueError as e:
        print(e)
