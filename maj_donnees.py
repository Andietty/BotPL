"""Met a jour les 5 grands championnats (Ligues_5ans/ + docs/data/ligues/)
ainsi que le calendrier des matchs A VENIR (calendrier.csv + docs/data/calendrier.csv).

Sources :
- football-data.co.uk : resultats complets + tirs / tirs cadres (source principale)
- fixturedownload.com : resultats tres recents pas encore publies sur football-data
  + calendrier complet des prochains matchs des 5 ligues (uniquement dates >= aujourd'hui)

Usage :
    python maj_donnees.py
"""
import csv
import io
import json
import os
import shutil
import sys
import urllib.error
import urllib.request
from datetime import date, datetime

RACINE = os.path.dirname(os.path.abspath(__file__))
DIR_LOCAL = os.path.join(RACINE, "Ligues_5ans")
DIR_WEB = os.path.join(RACINE, "docs", "data", "ligues")
CSV_PL_LEGACY_LOCAL = os.path.join(RACINE, "PL_matchs_2023_2026.csv")
CSV_PL_LEGACY_WEB = os.path.join(RACINE, "docs", "data", "PL_matchs_2023_2026.csv")
CAL_LOCAL = os.path.join(RACINE, "PL_calendrier.csv")
CAL_WEB_PL = os.path.join(RACINE, "docs", "data", "PL_calendrier.csv")
CAL_MULTI_LOCAL = os.path.join(RACINE, "calendrier.csv")
CAL_MULTI_WEB = os.path.join(RACINE, "docs", "data", "calendrier.csv")
URL_FIXTURES = "https://www.football-data.co.uk/fixtures.csv"

LIGUES = {
    "E0": ("Premier League", "Premier_League.csv"),
    "SP1": ("La Liga", "La_Liga.csv"),
    "I1": ("Serie A", "Serie_A.csv"),
    "D1": ("Bundesliga", "Bundesliga.csv"),
    "F1": ("Ligue 1", "Ligue_1.csv"),
}

# Flux JSON fixturedownload.com pour la saison 2026-27 (et calcul auto des saisons suivantes)
FD_SLUGS = {
    "E0": "epl",
    "SP1": "la-liga",
    "I1": "serie-a",
    "D1": "bundesliga",
    "F1": "ligue-1",
}

# Correspondance exacte des noms fixturedownload.com -> football-data.co.uk
TEAM_MAP = {
    "E0": {
        "Man Utd": "Man United",
        "Spurs": "Tottenham",
    },
    "SP1": {
        "Athletic Club": "Ath Bilbao",
        "Atlético de Madrid": "Ath Madrid",
        "CA Osasuna": "Osasuna",
        "Deportivo Alavés": "Alaves",
        "Elche CF": "Elche",
        "FC Barcelona": "Barcelona",
        "Getafe CF": "Getafe",
        "Levante UD": "Levante",
        "Málaga CF": "Malaga",
        "R. Racing Club": "Santander",
        "RC Deportivo": "La Coruna",
        "RCD Espanyol de Barcelona": "Espanol",
        "Rayo Vallecano": "Vallecano",
        "Real Betis": "Betis",
        "Real Sociedad": "Sociedad",
        "Sevilla FC": "Sevilla",
        "Valencia CF": "Valencia",
        "Villarreal CF": "Villarreal",
    },
    "I1": {
        "Internazionale": "Inter",
    },
    "D1": {
        "1. FC Köln": "FC Koln",
        "1. FC Union Berlin": "Union Berlin",
        "1. FSV Mainz 05": "Mainz",
        "Bayer 04 Leverkusen": "Leverkusen",
        "Borussia Dortmund": "Dortmund",
        "Borussia Mönchengladbach": "M'gladbach",
        "Eintracht Frankfurt": "Ein Frankfurt",
        "FC Augsburg": "Augsburg",
        "FC Bayern München": "Bayern Munich",
        "FC Schalke 04": "Schalke 04",
        "Hamburger SV": "Hamburg",
        "SC Paderborn 07": "Paderborn",
        "SV Elversberg": "Elversberg",
        "SV Werder Bremen": "Werder Bremen",
        "Sport-Club Freiburg": "Freiburg",
        "TSG Hoffenheim": "Hoffenheim",
        "VfB Stuttgart": "Stuttgart",
    },
    "F1": {
        "AJ Auxerre": "Auxerre",
        "AS Monaco": "Monaco",
        "Angers SCO": "Angers",
        "ESTAC Troyes": "Troyes",
        "FC Lorient": "Lorient",
        "Havre Athletic Club": "Le Havre",
        "LOSC Lille": "Lille",
        "Le Mans FC": "Le Mans",
        "OGC Nice": "Nice",
        "Olympique Lyonnais": "Lyon",
        "Olympique de Marseille": "Marseille",
        "Paris Saint-Germain": "Paris SG",
        "RC Lens": "Lens",
        "RC Strasbourg Alsace": "Strasbourg",
        "Stade Brestois 29": "Brest",
        "Stade Rennais FC": "Rennes",
        "Toulouse FC": "Toulouse",
    },
}

COLONNES = [
    "Season", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR",
    "HTHG", "HTAG", "HTR", "Referee", "HS", "AS", "HST", "AST",
    "HF", "AF", "HC", "AC", "HY", "AY", "HR", "AR",
]
COLONNES_CAL = ["Date", "Time", "HomeTeam", "AwayTeam"]
COLONNES_CAL_MULTI = ["Div", "Date", "Time", "HomeTeam", "AwayTeam"]


def normaliser_equipe(code_ligue, nom):
    s = (nom or "").strip()
    return TEAM_MAP.get(code_ligue, {}).get(s, s)


def saison_courante(aujourd_hui=None):
    d = aujourd_hui or date.today()
    y = d.year if d.month >= 7 else d.year - 1
    return y, f"{y}-{(y + 1) % 100:02d}"


def saisons_a_telecharger(aujourd_hui=None, debut=2021):
    """Genere la liste (code_url, libelle) depuis 2021-22 jusqu'a la saison en cours."""
    derniere_annee, _ = saison_courante(aujourd_hui)
    out = []
    for y in range(debut, derniere_annee + 1):
        code = f"{y % 100:02d}{(y + 1) % 100:02d}"
        label = f"{y}-{(y + 1) % 100:02d}"
        out.append((code, label))
    return out


def convertir_date_fd(texte):
    """Convertit une date football-data (DD/MM/YYYY ou DD/MM/YY ou YYYY-MM-DD) en ISO."""
    s = (texte or "").strip()
    for fmt in ("%d/%m/%Y", "%d/%m/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def parser_csv_saison(contenu_texte, saison_label):
    """Transforme un CSV football-data.co.uk en liste de dicts normalises."""
    lignes = []
    reader = csv.DictReader(io.StringIO(contenu_texte.lstrip("\ufeff")))
    for r in reader:
        home = (r.get("HomeTeam") or "").strip()
        away = (r.get("AwayTeam") or "").strip()
        fthg = (r.get("FTHG") or "").strip()
        ftag = (r.get("FTAG") or "").strip()
        d_iso = convertir_date_fd(r.get("Date"))
        if not (home and away and d_iso and fthg != "" and ftag != ""):
            continue
        try:
            int(fthg)
            int(ftag)
        except ValueError:
            continue
        row = {col: (r.get(col) or "").strip() for col in COLONNES if col != "Season"}
        row["Season"] = saison_label
        row["Date"] = d_iso
        lignes.append(row)
    return lignes


def parser_calendrier_fd(contenu_texte, divisions=None, date_min=None):
    """Extrait les prochains matchs des divisions demandees (par defaut E0) depuis fixtures.csv.
    Si `date_min` (ISO AAAA-MM-JJ) est fourni, ignore strictement les dates anterieures.
    """
    cibles = set(divisions) if divisions is not None else {"E0"}
    lignes = []
    vus = set()
    reader = csv.DictReader(io.StringIO(contenu_texte.lstrip("\ufeff")))
    for r in reader:
        div = (r.get("Div") or "").strip()
        if div not in cibles:
            continue
        home = (r.get("HomeTeam") or "").strip()
        away = (r.get("AwayTeam") or "").strip()
        d_iso = convertir_date_fd(r.get("Date"))
        heure = (r.get("Time") or "").strip()
        if not (home and away and d_iso):
            continue
        if date_min and d_iso < date_min:
            continue
        cle = (div, d_iso, home, away)
        if cle in vus:
            continue
        vus.add(cle)
        item = {"Date": d_iso, "Time": heure, "HomeTeam": home, "AwayTeam": away}
        if divisions is not None:
            item["Div"] = div
        lignes.append(item)
    return sorted(lignes, key=lambda x: (x["Date"], x["Time"], x.get("Div", ""), x["HomeTeam"], x["AwayTeam"]))


def parser_fixturedownload_json(data, code_ligue, saison_label, date_min_iso):
    """Separe le flux JSON fixturedownload en :
    - `resultats` : matchs joues (utilises seulement s'ils manquent dans football-data)
    - `a_venir` : matchs non joues avec Date >= date_min_iso
    """
    resultats = []
    a_venir = []
    for m in data:
        dt_utc = (m.get("DateUtc") or "").strip()
        if len(dt_utc) < 16:
            continue
        d_iso = dt_utc[:10]
        heure = dt_utc[11:16]
        h = normaliser_equipe(code_ligue, m.get("HomeTeam"))
        a = normaliser_equipe(code_ligue, m.get("AwayTeam"))
        if not (h and a):
            continue
        hs = m.get("HomeTeamScore")
        as_ = m.get("AwayTeamScore")
        if hs is not None and as_ is not None:
            bh, ba = int(hs), int(as_)
            ftr = "H" if bh > ba else "A" if bh < ba else "D"
            row = {col: "" for col in COLONNES}
            row.update({
                "Season": saison_label,
                "Date": d_iso,
                "HomeTeam": h,
                "AwayTeam": a,
                "FTHG": str(bh),
                "FTAG": str(ba),
                "FTR": ftr,
            })
            resultats.append(row)
        elif d_iso >= date_min_iso:
            a_venir.append({"Div": code_ligue, "Date": d_iso, "Time": heure, "HomeTeam": h, "AwayTeam": a})
    return resultats, a_venir


def charger_existant(chemin):
    if not os.path.exists(chemin):
        return []
    with open(chemin, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


STATS_TIRS = ("HS", "AS", "HST", "AST")


def a_stats_detaillees(row):
    """Vrai si les 4 statistiques de tirs (HS, AS, HST, AST) sont presentes."""
    return all((row.get(c) or "").strip() != "" for c in STATS_TIRS)


def _fusionner_ligne(existante, nouvelle, preferer_nouvelle=True):
    """Complete une ligne existante sur place sans jamais effacer des stats de tirs existantes.
    Retourne (ligne_fusionnee, tirs_completes).
    """
    avant_tirs = sum(1 for c in STATS_TIRS if (existante.get(c) or "").strip() != "")
    maj = {col: (existante.get(col) or "").strip() for col in COLONNES}
    for col in COLONNES:
        val_new = (nouvelle.get(col) or "").strip()
        val_old = maj[col]
        if not val_new:
            continue
        if not val_old:
            maj[col] = val_new
        elif preferer_nouvelle and (a_stats_detaillees(nouvelle) or not a_stats_detaillees(existante)):
            maj[col] = val_new
    apres_tirs = sum(1 for c in STATS_TIRS if (maj.get(c) or "").strip() != "")
    return maj, (apres_tirs > avant_tirs)


def fusionner_matchs(existants, nouveaux, ecraser_sans_stats=True, retour_maj=False):
    """Fusionne et deduplique par (Season, HomeTeam, AwayTeam) — un match aller par saison.
    Quand football-data.co.uk publie HS, AS, HST, AST, la ligne existante est mise a jour
    sur place sans creer de doublon et sans jamais effacer des stats deja presentes.
    """
    index = {}
    for row in existants:
        cle = (row["Season"], row["HomeTeam"], row["AwayTeam"])
        propre = {col: (row.get(col) or "").strip() for col in COLONNES}
        if cle in index:
            index[cle], _ = _fusionner_ligne(index[cle], propre, preferer_nouvelle=True)
        else:
            index[cle] = propre

    ajouts = 0
    maj_tirs = 0
    for row in nouveaux:
        cle = (row["Season"], row["HomeTeam"], row["AwayTeam"])
        propre = {col: (row.get(col) or "").strip() for col in COLONNES}
        if cle not in index:
            ajouts += 1
            index[cle] = propre
        else:
            index[cle], complete = _fusionner_ligne(index[cle], propre, preferer_nouvelle=ecraser_sans_stats)
            if complete:
                maj_tirs += 1

    resultat = sorted(index.values(), key=lambda x: (x["Date"], x["HomeTeam"], x["AwayTeam"]))
    if retour_maj:
        return resultat, ajouts, maj_tirs
    return resultat, ajouts


def ecrire_csv(chemin, lignes, fieldnames=COLONNES):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(lignes)


def telecharger(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 BotPL-Updater/3.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def synchroniser_ligue_existante(code):
    _, nom = LIGUES[code]
    src = os.path.join(DIR_LOCAL, nom)
    dst = os.path.join(DIR_WEB, nom)
    if os.path.exists(src) and not os.path.exists(dst):
        os.makedirs(DIR_WEB, exist_ok=True)
        shutil.copy2(src, dst)


def mettre_a_jour():
    aujourd_hui_iso = date.today().isoformat()
    annee_s, label_s = saison_courante()
    saisons = saisons_a_telecharger()
    total_ajouts = 0
    calendrier_multi = []
    matchs_joues_cles = {}

    for code, (nom_ligue, nom_fichier) in LIGUES.items():
        chemin_local = os.path.join(DIR_LOCAL, nom_fichier)
        chemin_web = os.path.join(DIR_WEB, nom_fichier)
        existants = charger_existant(chemin_local)
        nouveaux_fd = []
        succes_fd = 0
        for s_code, s_label in saisons:
            url = f"https://www.football-data.co.uk/mmz4281/{s_code}/{code}.csv"
            try:
                texte = telecharger(url)
                nouveaux_fd.extend(parser_csv_saison(texte, s_label))
                succes_fd += 1
            except (urllib.error.URLError, TimeoutError, OSError):
                continue

        fusion, ajouts, maj_tirs = (
            fusionner_matchs(existants, nouveaux_fd, ecraser_sans_stats=True, retour_maj=True)
            if succes_fd
            else (existants, 0, 0)
        )

        # Complement en temps reel via fixturedownload.com (resultats recents + calendrier a venir)
        slug = FD_SLUGS[code]
        url_json = f"https://fixturedownload.com/feed/json/{slug}-{annee_s}"
        ajouts_recents = 0
        nb_avenir = 0
        try:
            data_json = json.loads(telecharger(url_json))
            res_recents, a_venir = parser_fixturedownload_json(data_json, code, label_s, aujourd_hui_iso)
            fusion, ajouts_recents = fusionner_matchs(fusion, res_recents, ecraser_sans_stats=False)
            calendrier_multi.extend(a_venir)
            nb_avenir = len(a_venir)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            print(f"[IGNORE] Calendrier fixturedownload {nom_ligue} ({e})")

        cles_joues = {(r["Season"], r["HomeTeam"], r["AwayTeam"]) for r in fusion}
        matchs_joues_cles[code] = cles_joues

        total_ajouts += ajouts + ajouts_recents
        if fusion:
            ecrire_csv(chemin_local, fusion, fieldnames=COLONNES)
            ecrire_csv(chemin_web, fusion, fieldnames=COLONNES)
            if code == "E0":
                pl_recent = [r for r in fusion if r["Season"] >= "2023-24"]
                ecrire_csv(CSV_PL_LEGACY_LOCAL, pl_recent, fieldnames=COLONNES)
                ecrire_csv(CSV_PL_LEGACY_WEB, pl_recent, fieldnames=COLONNES)
            derniere = fusion[-1]["Date"]
            sans_tirs = sum(1 for r in fusion if r["Season"] == label_s and not a_stats_detaillees(r))
            print(
                f"[OK] {nom_ligue:15s} ({code}) : {len(fusion)} matchs (+{ajouts}+{ajouts_recents} recents, "
                f"{maj_tirs} tirs completes, {sans_tirs} sans tirs), derniere={derniere}, a_venir={nb_avenir}"
            )
        else:
            synchroniser_ligue_existante(code)

    # Fallback supplementaire football-data fixtures.csv (uniquement dates >= aujourd'hui et non joues)
    vus_cal = {(r["Div"], r["Date"], r["HomeTeam"], r["AwayTeam"]) for r in calendrier_multi}
    try:
        texte_fix = telecharger(URL_FIXTURES)
        for item in parser_calendrier_fd(texte_fix, divisions=LIGUES.keys(), date_min=aujourd_hui_iso):
            cle = (item["Div"], item["Date"], item["HomeTeam"], item["AwayTeam"])
            if cle in vus_cal:
                continue
            if (label_s, item["HomeTeam"], item["AwayTeam"]) in matchs_joues_cles.get(item["Div"], set()):
                continue
            vus_cal.add(cle)
            calendrier_multi.append(item)
    except (urllib.error.URLError, TimeoutError, OSError):
        pass

    # Filtrage strict final : uniquement matchs non joues et >= aujourd'hui
    calendrier_multi = [
        r for r in calendrier_multi
        if r["Date"] >= aujourd_hui_iso
        and (label_s, r["HomeTeam"], r["AwayTeam"]) not in matchs_joues_cles.get(r["Div"], set())
    ]
    calendrier_multi.sort(key=lambda x: (x["Date"], x["Time"], x["Div"], x["HomeTeam"], x["AwayTeam"]))

    ecrire_csv(CAL_MULTI_LOCAL, calendrier_multi, fieldnames=COLONNES_CAL_MULTI)
    ecrire_csv(CAL_MULTI_WEB, calendrier_multi, fieldnames=COLONNES_CAL_MULTI)
    lignes_pl = [{k: r[k] for k in COLONNES_CAL} for r in calendrier_multi if r["Div"] == "E0"]
    ecrire_csv(CAL_LOCAL, lignes_pl, fieldnames=COLONNES_CAL)
    ecrire_csv(CAL_WEB_PL, lignes_pl, fieldnames=COLONNES_CAL)
    print(f"[OK] Calendrier a venir (>= {aujourd_hui_iso}) : {len(calendrier_multi)} matchs ({len(lignes_pl)} PL)")
    return total_ajouts


if __name__ == "__main__":
    mettre_a_jour()
    sys.exit(0)
