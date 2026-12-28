"""Bot de prediction multi-ligues v3 (Elo adaptatif + Poisson Dixon-Coles + tirs cadres + tirs totaux).
Python 3.8+, aucune bibliotheque externe a installer.

   python bot.py                                                        -> interface graphique Tkinter
   python bot.py test [E0|SP1|I1|D1|F1|ALL]                             -> backtest v1 vs v2 vs v3
   python bot.py "Hull" "Leeds" [2026-12-29] [E0]                       -> prediction simple
   python bot.py combine "Hull:Leeds" "Tottenham:Brighton" "Everton:Man City" [2026-12-29] [E0]
   python bot.py cli                                                    -> menu en console
"""
import csv
import math
import os
import statistics
import sys
from datetime import date, datetime

DOSSIER = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
BASE_EXE = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))

# Registre des 5 grands championnats (code football-data.co.uk -> nom, fichier)
LIGUES = {
    "E0": ("Premier League", "Premier_League.csv"),
    "SP1": ("La Liga", "La_Liga.csv"),
    "I1": ("Serie A", "Serie_A.csv"),
    "D1": ("Bundesliga", "Bundesliga.csv"),
    "F1": ("Ligue 1", "Ligue_1.csv"),
}
LIGUE_DEFAUT = "E0"

# Parametres du modele v3_sot35_sh15 (valides sur 7 826 matchs, 5 ligues, sans fuite)
DC_RHO = -0.12          # Correction Dixon-Coles des petits scores (0-0, 0-1, 1-0, 1-1)
SOT_POIDS = 0.35        # Proxy tirs cadres (HST/AST)
SH_POIDS = 0.15         # Proxy tirs totaux (HS/AS)
ELO_REGRESSION = 0.15   # Retour partiel vers la moyenne entre saisons
POIDS_ELO = 0.35        # Poids du modele Elo (Poisson DC+xG = 0.65)
POISSON_DEMI_VIE = 420  # Demi-vie plus longue = variance plus faible
POISSON_PRUDENCE = 8    # Regularisation legerement renforcee
DRAW_SCALE = 1.18       # Facteur d'adaptation du taux de nul empirique
DRAW_FENETRE = 400      # Nombre de matchs recents pour estimer le taux de nul
DRAW_MIN = 0.20
DRAW_MAX = 0.42

# Anciens parametres conserves uniquement pour le backtest comparatif dans tests()
V2_DC_RHO = -0.10
V2_SOT_POIDS = 0.25
V2_POIDS_ELO = 0.40
V2_DEMI_VIE = 365
V2_PRUDENCE = 6


def chemin_ligue(code="E0"):
    """Resout le chemin du CSV d'une ligue (priorite au dossier de l'exe/script)."""
    code = (code or LIGUE_DEFAUT).upper()
    if code not in LIGUES:
        raise ValueError(f"Ligue '{code}' inconnue. Choix : {', '.join(LIGUES)}")
    _, nom_fichier = LIGUES[code]
    candidats = [
        os.path.join(BASE_EXE, "Ligues_5ans", nom_fichier),
        os.path.join(BASE_EXE, "docs", "data", "ligues", nom_fichier),
        os.path.join(DOSSIER, "Ligues_5ans", nom_fichier),
        os.path.join(DOSSIER, "docs", "data", "ligues", nom_fichier),
    ]
    if code == "E0":
        candidats.extend([
            os.path.join(BASE_EXE, "PL_matchs_2023_2026.csv"),
            os.path.join(DOSSIER, "PL_matchs_2023_2026.csv"),
        ])
    for p in candidats:
        if os.path.exists(p):
            return p
    return candidats[0]


FICHIER = chemin_ligue("E0")


def charger(chemin=None, ligue=None):
    """Charge et trie les matchs chronologiquement.
    Chaque entree : (date, season, home, away, fthg, ftag, hst, ast, hs, as).
    """
    cible = chemin or chemin_ligue(ligue or LIGUE_DEFAUT)
    matchs = []
    with open(cible, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            hst = float(r["HST"]) if r.get("HST") not in (None, "") else None
            ast = float(r["AST"]) if r.get("AST") not in (None, "") else None
            hs = float(r["HS"]) if r.get("HS") not in (None, "") else None
            a_s = float(r["AS"]) if r.get("AS") not in (None, "") else None
            matchs.append((
                date.fromisoformat(r["Date"]),
                r["Season"],
                r["HomeTeam"],
                r["AwayTeam"],
                int(r["FTHG"]),
                int(r["FTAG"]),
                hst,
                ast,
                hs,
                a_s,
            ))
    return sorted(matchs, key=lambda x: (x[0], x[2], x[3]))


def charger_toutes_ligues():
    """Charge toutes les ligues disponibles localement."""
    donnees = {}
    for code in LIGUES:
        p = chemin_ligue(code)
        if os.path.exists(p):
            donnees[code] = charger(p)
    return donnees


def detecter_ligue(h, a, donnees=None):
    """Trouve la ligue contenant les deux equipes (par defaut E0)."""
    banque = donnees if donnees is not None else charger_toutes_ligues()
    qh, qa = h.strip().lower(), a.strip().lower()
    for code, matchs in banque.items():
        eq = {m[2].lower() for m in matchs} | {m[3].lower() for m in matchs}
        if any(qh == e or qh in e for e in eq) and any(qa == e or qa in e for e in eq):
            return code
    return LIGUE_DEFAUT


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
    raise ValueError(f"Date '{s}' invalide. Format attendu : AAAA-MM-JJ (ex. 2026-12-29) ou JJ/MM/AAAA.")


# ---------- Elo : note de force par equipe ----------
def draw_c_adaptatif(passes):
    """Adapte le coefficient de match nul Elo a la frequence empirique de la ligue."""
    rec = passes[-DRAW_FENETRE:]
    if not rec:
        return 0.30
    dr_emp = sum(1 for m in rec if m[4] == m[5]) / len(rec)
    return min(DRAW_MAX, max(DRAW_MIN, dr_emp * DRAW_SCALE))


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

    def probas(self, h, a, draw_c=0.30):
        e = 1.0 / (1.0 + 10.0 ** ((self.note(a) - self.note(h) - self.av) / 400.0))
        nul = draw_c * (1.0 - abs(2.0 * e - 1.0) ** 2)
        v = min(max(e - nul / 2.0, 0.02), 0.96)
        d = max(1.0 - v - nul, 0.02)
        s = v + nul + d
        return v / s, nul / s, d / s


# ---------- Poisson + Dixon-Coles + proxy tirs cadres / tirs totaux ----------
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


def poisson_fit(passes, jour, demi_vie=POISSON_DEMI_VIE, prudence=POISSON_PRUDENCE, sot_w=0.0, sh_w=0.0, iters=15):
    w = [0.5 ** (max(0, (jour - m[0]).days) / demi_vie) for m in passes]
    sw = sum(w)
    eq = {m[2] for m in passes} | {m[3] for m in passes}
    mh = sum(x * m[4] for x, m in zip(w, passes)) / sw
    ma = sum(x * m[5] for x, m in zip(w, passes)) / sw

    gw = 1.0 - sot_w - sh_w
    if sot_w > 0.0 or sh_w > 0.0:
        val_sot = [(x, m) for x, m in zip(w, passes) if len(m) >= 8 and m[6] is not None and m[7] is not None]
        sh_tot = sum(x * m[6] for x, m in val_sot)
        sa_tot = sum(x * m[7] for x, m in val_sot)
        ech_sot_h = sum(x * m[4] for x, m in val_sot) / sh_tot if sh_tot > 0 else 0.0
        ech_sot_a = sum(x * m[5] for x, m in val_sot) / sa_tot if sa_tot > 0 else 0.0

        val_sh = [(x, m) for x, m in zip(w, passes) if len(m) >= 10 and m[8] is not None and m[9] is not None]
        th_tot = sum(x * m[8] for x, m in val_sh)
        ta_tot = sum(x * m[9] for x, m in val_sh)
        ech_sh_h = sum(x * m[4] for x, m in val_sh) / th_tot if th_tot > 0 else 0.0
        ech_sh_a = sum(x * m[5] for x, m in val_sh) / ta_tot if ta_tot > 0 else 0.0

        bh_eff = [
            gw * m[4]
            + (sot_w * m[6] * ech_sot_h if (sot_w > 0 and len(m) >= 8 and m[6] is not None and sh_tot > 0) else sot_w * m[4])
            + (sh_w * m[8] * ech_sh_h if (sh_w > 0 and len(m) >= 10 and m[8] is not None and th_tot > 0) else sh_w * m[4])
            for m in passes
        ]
        ba_eff = [
            gw * m[5]
            + (sot_w * m[7] * ech_sot_a if (sot_w > 0 and len(m) >= 8 and m[7] is not None and sa_tot > 0) else sot_w * m[5])
            + (sh_w * m[9] * ech_sh_a if (sh_w > 0 and len(m) >= 10 and m[9] is not None and ta_tot > 0) else sh_w * m[5])
            for m in passes
        ]
    else:
        bh_eff = [float(m[4]) for m in passes]
        ba_eff = [float(m[5]) for m in passes]

    att = dict.fromkeys(eq, 1.0)
    dfn = dict.fromkeys(eq, 1.0)
    for _ in range(iters):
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


# ---------- Prediction simple & Combine ----------
def calculer_prediction(h, a, jour=None, matchs=None, ligue=None):
    """Calcule la prediction v3 a la date `jour` sans aucune fuite de donnees futures."""
    code_ligue = (ligue or LIGUE_DEFAUT).upper()
    m_tous = matchs if matchs is not None else charger(ligue=code_ligue)
    if not m_tous:
        raise ValueError("Aucun match disponible dans le fichier de donnees.")
    date_prono = parser_date(jour)

    equipes = {x[2] for x in m_tous} | {x[3] for x in m_tous}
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

    draw_c = draw_c_adaptatif(m)
    mod = poisson_fit(m, date_prono, demi_vie=POISSON_DEMI_VIE, prudence=POISSON_PRUDENCE, sot_w=SOT_POIDS, sh_w=SH_POIDS)
    pp, lh, la, p25, sc, top_scores = poisson_probas(mod, h, a, rho=DC_RHO)
    pe = elo.probas(h, a, draw_c=draw_c)
    mix = tuple(POIDS_ELO * x + (1.0 - POIDS_ELO) * y for x, y in zip(pe, pp))

    return {
        "ligue": code_ligue,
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
        "draw_c": draw_c,
    }


def analyser_combine(predictions):
    """Construit un combine de 2 a 4 matchs a partir des predictions existantes.
    Utilise les probabilites non arrondies : produit des issues simples et des doubles chances.
    """
    if not (2 <= len(predictions) <= 4):
        raise ValueError("Un combine doit contenir entre 2 et 4 matchs.")
    lignes = []
    prod_simple = 1.0
    prod_double = 1.0
    for r in predictions:
        ph, pd, pa = r["mix"]
        h, a = r["home"], r["away"]
        simples = [
            ("1", h, ph),
            ("N", "Nul", pd),
            ("2", a, pa),
        ]
        code_s, label_s, prob_s = max(simples, key=lambda x: x[2])

        doubles = [
            ("1N", f"{h} ou nul", ph + pd),
            ("12", f"{h} ou {a}", ph + pa),
            ("N2", f"{a} ou nul", pd + pa),
        ]
        code_d, label_d, prob_d = max(doubles, key=lambda x: x[2])

        prod_simple *= prob_s
        prod_double *= prob_d
        lignes.append({
            "home": h,
            "away": a,
            "date_prono": r["date_prono"],
            "ligue": r["ligue"],
            "simple_code": code_s,
            "simple_label": label_s,
            "simple_prob": prob_s,
            "double_code": code_d,
            "double_label": label_d,
            "double_prob": prob_d,
            "mix": r["mix"],
        })
    return {
        "matchs": lignes,
        "proba_simple": prod_simple,
        "proba_double": prod_double,
        "avertissement": "Aucune garantie de gain",
    }


def formater_top_scores(top_scores):
    return " | ".join(f"{i}-{j} ({p:.0%})" for i, j, p in top_scores)


def predire(h, a, jour=None, ligue=None):
    code = ligue or detecter_ligue(h, a)
    r = calculer_prediction(h, a, jour, ligue=code)
    nom_ligue = LIGUES.get(r["ligue"], (r["ligue"], ""))[0]
    note_hist = f" | historique : {r['nb_matchs']} matchs avant le {r['date_prono']:%d/%m/%Y}" if r["mode_historique"] else ""
    print(
        f"\n[{nom_ligue}] {r['home']} - {r['away']}   (match du {r['date_prono']:%d/%m/%Y} | donnees jusqu'au {r['derniere_date']:%d/%m/%Y}{note_hist})"
    )
    print(f"  {r['home']} gagne {r['mix'][0]:.0%} | nul {r['mix'][1]:.0%} | {r['away']} gagne {r['mix'][2]:.0%}")
    print(
        f"  buts attendus {r['lh']:.1f} - {r['la']:.1f} | top 3 scores : {formater_top_scores(r['top_scores'])} | plus de 2,5 buts {r['plus25']:.0%}"
    )
    print(
        f"  detail -> Elo ({r['elo_home']:.0f} vs {r['elo_away']:.0f}): {r['elo'][0]:.0%}/{r['elo'][1]:.0%}/{r['elo'][2]:.0%} "
        f"| Poisson DC+xG: {r['poisson'][0]:.0%}/{r['poisson'][1]:.0%}/{r['poisson'][2]:.0%}"
    )


def afficher_combine(specs, jour=None, ligue=None):
    """specs: liste de 'Home:Away' (2 a 4 matchs)."""
    donnees = charger_toutes_ligues()
    preds = []
    for sp in specs:
        if ":" not in sp:
            raise ValueError(f"Format de match invalide '{sp}'. Attendu : 'Domicile:Exterieur'.")
        h, a = sp.split(":", 1)
        code = ligue or detecter_ligue(h, a, donnees)
        preds.append(calculer_prediction(h, a, jour, matchs=donnees[code], ligue=code))
    cb = analyser_combine(preds)
    print(f"\n=== Combine propose ({len(cb['matchs'])} matchs) ===")
    for x in cb["matchs"]:
        print(
            f"  {x['home']} - {x['away']} ({x['date_prono']:%d/%m/%Y}) : "
            f"Simple {x['simple_label']} ({x['simple_prob']:.1%}) | "
            f"Double {x['double_label']} ({x['double_prob']:.1%})"
        )
    print(f"  Probabilite combinee (issues simples) : {cb['proba_simple']:.1%}")
    print(f"  Probabilite combinee (double chance)  : {cb['proba_double']:.1%}")
    print(f"  {cb['avertissement']}.")
    return cb


# ---------- Tests walk-forward (v1 vs v2 vs v3) ----------
def rejouer(matchs, refit_jours=1):
    elo_v1 = Elo()
    elo_v2 = Elo(regression=ELO_REGRESSION)
    elo_v3 = Elo(regression=ELO_REGRESSION)
    sortie = []
    premiere = matchs[0][1]
    i = 0
    last_fit = None
    mod_v1 = mod_v2 = mod_v3 = None
    while i < len(matchs):
        j = matchs[i][0]
        du_jour = [m for m in matchs[i:] if m[0] == j]
        passes = matchs[:i]
        saison = du_jour[0][1]
        elo_v2.changer_saison(saison)
        elo_v3.changer_saison(saison)
        if saison != premiere:
            if mod_v3 is None or last_fit is None or (j - last_fit).days >= refit_jours:
                mod_v1 = poisson_fit(passes, j, demi_vie=V2_DEMI_VIE, prudence=V2_PRUDENCE, sot_w=0.0, sh_w=0.0)
                mod_v2 = poisson_fit(passes, j, demi_vie=V2_DEMI_VIE, prudence=V2_PRUDENCE, sot_w=V2_SOT_POIDS, sh_w=0.0)
                mod_v3 = poisson_fit(passes, j, demi_vie=POISSON_DEMI_VIE, prudence=POISSON_PRUDENCE, sot_w=SOT_POIDS, sh_w=SH_POIDS)
                last_fit = j
            dc3 = draw_c_adaptatif(passes)
            for m in du_jour:
                pe1 = elo_v1.probas(m[2], m[3])
                pp1 = poisson_probas(mod_v1, m[2], m[3], rho=0.0)[0]
                mix_v1 = tuple((x + y) / 2.0 for x, y in zip(pe1, pp1))

                pe2 = elo_v2.probas(m[2], m[3])
                pp2 = poisson_probas(mod_v2, m[2], m[3], rho=V2_DC_RHO)[0]
                mix_v2 = tuple(V2_POIDS_ELO * x + (1.0 - V2_POIDS_ELO) * y for x, y in zip(pe2, pp2))

                pe3 = elo_v3.probas(m[2], m[3], draw_c=dc3)
                pp3 = poisson_probas(mod_v3, m[2], m[3], rho=DC_RHO)[0]
                mix_v3 = tuple(POIDS_ELO * x + (1.0 - POIDS_ELO) * y for x, y in zip(pe3, pp3))

                reel = 0 if m[4] > m[5] else 1 if m[4] == m[5] else 2
                sortie.append((
                    saison,
                    reel,
                    {
                        "Mixte v1 (orig)": mix_v1,
                        "Mixte v2 (DC+SoT)": mix_v2,
                        "Mixte v3 (DC+xG)": mix_v3,
                    },
                ))
        for m in du_jour:
            debut = m[1] == premiere
            elo_v1.apprendre(m[2], m[3], m[4], m[5], debut=debut)
            elo_v2.apprendre(m[2], m[3], m[4], m[5], debut=debut, saison=saison)
            elo_v3.apprendre(m[2], m[3], m[4], m[5], debut=debut, saison=saison)
        i += len(du_jour)
    return sortie


def brier_rps(lot, nom):
    n = len(lot)
    brier = sum(sum((p[nom][k] - (1.0 if k == y else 0.0)) ** 2 for k in range(3)) for _, y, p in lot) / n
    rps = sum(
        0.5 * ((p[nom][0] - (1.0 if y == 0 else 0.0)) ** 2 + ((p[nom][0] + p[nom][1]) - (1.0 if y <= 1 else 0.0)) ** 2)
        for _, y, p in lot
    ) / n
    return brier, rps


def tests(cible="E0"):
    cible = (cible or "E0").upper()
    codes = list(LIGUES.keys()) if cible == "ALL" else [cible]
    print("Reussite = issue la plus probable. Erreur = log-loss / Brier / RPS (plus bas = mieux).")
    global_res = []
    for code in codes:
        nom_l = LIGUES[code][0]
        res = rejouer(charger(ligue=code), refit_jours=7 if len(codes) > 1 else 1)
        global_res.extend(res)
        print(f"\n=== {nom_l} ({len(res)} matchs evalues) ===")
        for nom in res[0][2]:
            ok = sum(max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in res) / len(res)
            ll = -sum(math.log(max(p[nom][y], 1e-12)) for _, y, p in res) / len(res)
            br, rps = brier_rps(res, nom)
            hc = [max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in res if max(p[nom]) >= 0.60]
            hcs = f"{sum(hc)/len(hc):5.1%} ({len(hc)})" if hc else "-"
            print(f"  {nom:18} acc={ok:5.1%}  ll={ll:.4f}  br={br:.4f}  rps={rps:.4f}  >=60%: {hcs}")
    if len(codes) > 1:
        print(f"\n=== GLOBAL ({len(global_res)} matchs) ===")
        for nom in global_res[0][2]:
            ok = sum(max(range(3), key=lambda k: p[nom][k]) == y for _, y, p in global_res) / len(global_res)
            ll = -sum(math.log(max(p[nom][y], 1e-12)) for _, y, p in global_res) / len(global_res)
            br, rps = brier_rps(global_res, nom)
            s_lls = [
                -sum(math.log(max(p[nom][y], 1e-12)) for s, y, p in global_res if s == se)
                / sum(1 for s, _, _ in global_res if s == se)
                for se in sorted({r[0] for r in global_res})
            ]
            print(
                f"  {nom:18} acc={ok:5.1%}  ll={ll:.4f}  br={br:.4f}  rps={rps:.4f}  std={statistics.pstdev(s_lls):.4f}"
            )


def interface():
    import tkinter as tk
    from tkinter import ttk, messagebox

    banque = charger_toutes_ligues()
    if not banque:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Erreur", "Impossible de charger les donnees des championnats.")
        root.destroy()
        return

    codes_dispo = list(banque.keys())
    noms_map = {f"{LIGUES[c][0]} ({c})": c for c in codes_dispo}
    labels_ligues = list(noms_map.keys())
    selection_combine = []

    fenetre = tk.Tk()
    fenetre.title("BotPL v3 - Prediction Multi-Ligues")
    fenetre.resizable(False, False)

    cadre = ttk.Frame(fenetre, padding=16)
    cadre.grid(row=0, column=0, sticky="nsew")

    ttk.Label(cadre, text="BotPL v3 — Multi-Ligues", font=("Segoe UI", 14, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w"
    )
    var_info = tk.StringVar(value="")
    ttk.Label(cadre, textvariable=var_info, foreground="#555555").grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(2, 12)
    )

    ttk.Label(cadre, text="Ligue :").grid(row=2, column=0, sticky="w", pady=3)
    var_ligue = tk.StringVar(value=labels_ligues[0])
    combo_ligue = ttk.Combobox(cadre, textvariable=var_ligue, values=labels_ligues, state="readonly", width=26)
    combo_ligue.grid(row=2, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=3)

    ttk.Label(cadre, text="Equipe a domicile :").grid(row=3, column=0, sticky="w", pady=3)
    var_dom = tk.StringVar(value="")
    combo_dom = ttk.Combobox(cadre, textvariable=var_dom, values=[], state="readonly", width=26)
    combo_dom.grid(row=3, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=3)

    ttk.Label(cadre, text="Equipe a l'exterieur :").grid(row=4, column=0, sticky="w", pady=3)
    var_ext = tk.StringVar(value="")
    combo_ext = ttk.Combobox(cadre, textvariable=var_ext, values=[], state="readonly", width=26)
    combo_ext.grid(row=4, column=1, columnspan=2, sticky="ew", padx=(10, 0), pady=3)

    ttk.Label(cadre, text="Date du pronostic :").grid(row=5, column=0, sticky="w", pady=3)
    var_date = tk.StringVar(value=date.today().isoformat())
    ttk.Entry(cadre, textvariable=var_date, width=16).grid(row=5, column=1, sticky="ew", padx=(10, 4), pady=3)
    ttk.Button(cadre, text="Aujourd'hui", width=11, command=lambda: var_date.set(date.today().isoformat())).grid(
        row=5, column=2, sticky="e", pady=3
    )

    def code_courant():
        return noms_map[var_ligue.get()]

    def maj_equipes(_evt=None):
        code = code_courant()
        m = banque[code]
        equipes = sorted({x[2] for x in m if x[1] == m[-1][1]})
        combo_dom["values"] = equipes
        combo_ext["values"] = equipes
        var_dom.set(equipes[0] if equipes else "")
        var_ext.set(equipes[1] if len(equipes) > 1 else "")
        var_info.set(f"Elo + Poisson DC+xG v3  •  {len(m)} matchs jusqu'au {m[-1][0]:%d/%m/%Y}")

    combo_ligue.bind("<<ComboboxSelected>>", maj_equipes)
    maj_equipes()

    zone_resultat = ttk.LabelFrame(cadre, text="Resultat", padding=10)
    zone_resultat.grid(row=7, column=0, columnspan=3, sticky="ew", pady=(10, 0))

    var_match = tk.StringVar(value="Choisissez une ligue, deux equipes et une date.")
    var_probas = tk.StringVar(value="")
    var_details = tk.StringVar(value="")
    var_meta = tk.StringVar(value="")

    ttk.Label(zone_resultat, textvariable=var_match, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w")
    barre = tk.Canvas(zone_resultat, width=420, height=20, highlightthickness=1, highlightbackground="#cccccc")
    barre.grid(row=1, column=0, sticky="ew", pady=(6, 5))
    ttk.Label(zone_resultat, textvariable=var_probas, font=("Segoe UI", 10)).grid(row=2, column=0, sticky="w")
    ttk.Label(zone_resultat, textvariable=var_details, foreground="#333333").grid(row=3, column=0, sticky="w", pady=(4, 0))
    ttk.Label(zone_resultat, textvariable=var_meta, foreground="#666666", font=("Segoe UI", 8)).grid(
        row=4, column=0, sticky="w", pady=(3, 0)
    )

    zone_comb = ttk.LabelFrame(cadre, text="Combine propose (2 a 4 matchs)", padding=10)
    zone_comb.grid(row=8, column=0, columnspan=3, sticky="ew", pady=(10, 0))
    var_combine = tk.StringVar(value="Ajoutez 2 a 4 matchs avec « + Combine ». Aucune garantie de gain.")
    ttk.Label(zone_comb, textvariable=var_combine, justify="left").grid(row=0, column=0, columnspan=2, sticky="w")

    def dessiner_barre(p_dom, p_nul, p_ext):
        barre.delete("all")
        largeur = 420
        w_dom = round(largeur * p_dom)
        w_nul = round(largeur * p_nul)
        w_ext = largeur - w_dom - w_nul
        barre.create_rectangle(0, 0, w_dom, 20, fill="#2e7d32", width=0)
        barre.create_rectangle(w_dom, 0, w_dom + w_nul, 20, fill="#9e9e9e", width=0)
        barre.create_rectangle(w_dom + w_nul, 0, w_dom + w_nul + w_ext, 20, fill="#1565c0", width=0)

    def action_predire():
        h, a, d_txt = var_dom.get(), var_ext.get(), var_date.get()
        if not h or not a or h == a:
            var_match.set("Choisissez deux equipes differentes.")
            var_probas.set("")
            var_details.set("")
            var_meta.set("")
            barre.delete("all")
            return None
        try:
            code = code_courant()
            r = calculer_prediction(h, a, jour=d_txt, matchs=banque[code], ligue=code)
        except (ValueError, OSError) as e:
            var_match.set("Erreur de prediction")
            var_probas.set(str(e))
            var_details.set("")
            var_meta.set("")
            barre.delete("all")
            return None
        var_match.set(f"{r['home']} - {r['away']}   (match du {r['date_prono']:%d/%m/%Y})")
        dessiner_barre(r["mix"][0], r["mix"][1], r["mix"][2])
        var_probas.set(f"{r['home']} gagne {r['mix'][0]:.0%}  |  nul {r['mix'][1]:.0%}  |  {r['away']} gagne {r['mix'][2]:.0%}")
        var_details.set(
            f"Buts attendus : {r['lh']:.1f} - {r['la']:.1f}  |  Plus de 2,5 buts : {r['plus25']:.0%}\n"
            f"Top 3 scores : {formater_top_scores(r['top_scores'])}"
        )
        mode = (
            f"Mode historique ({r['nb_matchs']} matchs avant le {r['date_prono']:%d/%m/%Y})"
            if r["mode_historique"]
            else f"Base complete ({r['nb_matchs']} matchs jusqu'au {r['derniere_date']:%d/%m/%Y})"
        )
        var_meta.set(f"{mode}  •  Elo {r['elo_home']:.0f} vs {r['elo_away']:.0f}")
        return r

    def rafraichir_combine():
        if not selection_combine:
            var_combine.set("Ajoutez 2 a 4 matchs avec « + Combine ». Aucune garantie de gain.")
            return
        if len(selection_combine) == 1:
            r = selection_combine[0]
            var_combine.set(f"1/4 : {r['home']} - {r['away']} ({r['date_prono']:%d/%m/%Y}). Ajoutez au moins 1 match.")
            return
        cb = analyser_combine(selection_combine)
        lignes = [
            f"• {x['home']} - {x['away']} : {x['simple_label']} ({x['simple_prob']:.0%}) | DC {x['double_label']} ({x['double_prob']:.0%})"
            for x in cb["matchs"]
        ]
        lignes.append(
            f"Combine ({len(cb['matchs'])} matchs) → Simple : {cb['proba_simple']:.1%} | Double chance : {cb['proba_double']:.1%}"
        )
        lignes.append("Aucune garantie de gain.")
        var_combine.set("\n".join(lignes))

    def action_ajouter_combine():
        if len(selection_combine) >= 4:
            var_combine.set("Maximum 4 matchs dans le combine. Cliquez sur « Vider » pour recommencer.")
            return
        r = action_predire()
        if r is None:
            return
        cle = (r["ligue"], r["date_prono"], r["home"], r["away"])
        if any((x["ligue"], x["date_prono"], x["home"], x["away"]) == cle for x in selection_combine):
            return
        selection_combine.append(r)
        rafraichir_combine()

    def action_vider_combine():
        selection_combine.clear()
        rafraichir_combine()

    ttk.Button(cadre, text="Prédire", command=action_predire).grid(
        row=6, column=0, columnspan=2, sticky="ew", pady=(10, 2), padx=(0, 4)
    )
    ttk.Button(cadre, text="+ Combiné", command=action_ajouter_combine).grid(
        row=6, column=2, sticky="ew", pady=(10, 2)
    )
    ttk.Button(zone_comb, text="Vider", command=action_vider_combine).grid(row=1, column=1, sticky="e", pady=(6, 0))

    fenetre.bind("<Return>", lambda _e: action_predire())
    fenetre.mainloop()


if __name__ == "__main__":
    args = sys.argv[1:]
    try:
        if args and args[0] == "test":
            tests(args[1] if len(args) > 1 else "E0")
        elif args and args[0] == "combine":
            specs = [a for a in args[1:] if ":" in a]
            extras = [a for a in args[1:] if ":" not in a]
            jour = next((e for e in extras if e.upper() not in LIGUES), None)
            ligue = next((e.upper() for e in extras if e.upper() in LIGUES), None)
            afficher_combine(specs, jour=jour, ligue=ligue)
        elif len(args) in (2, 3, 4):
            h, a = args[0], args[1]
            jour = args[2] if len(args) >= 3 else None
            ligue = args[3] if len(args) >= 4 else None
            predire(h, a, jour, ligue)
        elif args == ["cli"]:
            while True:
                h = input("\nEquipe a domicile (ou 'test', 'q' pour quitter) : ").strip()
                if h.lower() == "q":
                    break
                if h.lower() == "test":
                    tests("ALL")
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
