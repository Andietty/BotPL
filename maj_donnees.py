"""Met a jour les 5 grands championnats (Ligues_5ans/ + docs/data/ligues/)
ainsi que le calendrier des matchs a venir (calendrier.csv + docs/data/calendrier.csv)
depuis football-data.co.uk (aucune bibliotheque externe requise).

Usage :
    python maj_donnees.py
"""
import csv
import io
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

COLONNES = [
    "Season", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR",
    "HTHG", "HTAG", "HTR", "Referee", "HS", "AS", "HST", "AST",
    "HF", "AF", "HC", "AC", "HY", "AY", "HR", "AR",
]
COLONNES_CAL = ["Date", "Time", "HomeTeam", "AwayTeam"]
COLONNES_CAL_MULTI = ["Div", "Date", "Time", "HomeTeam", "AwayTeam"]


def saisons_a_telecharger(aujourd_hui=None, debut=2021):
    """Genere la liste (code_url, libelle) depuis 2021-22 jusqu'a la saison en cours."""
    d = aujourd_hui or date.today()
    derniere_annee = d.year if d.month >= 7 else d.year - 1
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


def parser_calendrier_fd(contenu_texte, divisions=None):
    """Extrait les prochains matchs des divisions demandees (par defaut E0) depuis fixtures.csv."""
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
        cle = (div, d_iso, home, away)
        if cle in vus:
            continue
        vus.add(cle)
        item = {"Date": d_iso, "Time": heure, "HomeTeam": home, "AwayTeam": away}
        if divisions is not None:
            item["Div"] = div
        lignes.append(item)
    return sorted(lignes, key=lambda x: (x["Date"], x["Time"], x.get("Div", ""), x["HomeTeam"], x["AwayTeam"]))


def charger_existant(chemin):
    if not os.path.exists(chemin):
        return []
    with open(chemin, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def fusionner_matchs(existants, nouveaux):
    """Fusionne et deduplique par (Season, Date, HomeTeam, AwayTeam)."""
    index = {}
    for row in existants:
        cle = (row["Season"], row["Date"], row["HomeTeam"], row["AwayTeam"])
        index[cle] = {col: row.get(col, "") for col in COLONNES}
    ajouts = 0
    for row in nouveaux:
        cle = (row["Season"], row["Date"], row["HomeTeam"], row["AwayTeam"])
        if cle not in index:
            ajouts += 1
        index[cle] = {col: row.get(col, "") for col in COLONNES}
    resultat = sorted(index.values(), key=lambda x: (x["Date"], x["HomeTeam"], x["AwayTeam"]))
    return resultat, ajouts


def ecrire_csv(chemin, lignes, fieldnames=COLONNES):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(lignes)


def telecharger(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "BotPL-Updater/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def synchroniser_ligue_existante(code):
    _, nom = LIGUES[code]
    src = os.path.join(DIR_LOCAL, nom)
    dst = os.path.join(DIR_WEB, nom)
    if os.path.exists(src) and not os.path.exists(dst):
        os.makedirs(DIR_WEB, exist_ok=True)
        shutil.copy2(src, dst)


def mettre_a_jour_calendrier():
    try:
        texte = telecharger(URL_FIXTURES)
        lignes_multi = parser_calendrier_fd(texte, divisions=LIGUES.keys())
        if not lignes_multi:
            print("[INFO] Aucun match des 5 ligues trouve dans fixtures.csv.")
            return 0
        ecrire_csv(CAL_MULTI_LOCAL, lignes_multi, fieldnames=COLONNES_CAL_MULTI)
        ecrire_csv(CAL_MULTI_WEB, lignes_multi, fieldnames=COLONNES_CAL_MULTI)
        lignes_pl = [
            {k: r[k] for k in COLONNES_CAL}
            for r in lignes_multi
            if r["Div"] == "E0"
        ]
        if lignes_pl:
            ecrire_csv(CAL_LOCAL, lignes_pl, fieldnames=COLONNES_CAL)
            ecrire_csv(CAL_WEB_PL, lignes_pl, fieldnames=COLONNES_CAL)
        print(f"[OK] Calendrier : {len(lignes_multi)} matchs a venir ({len(lignes_pl)} PL)")
        return len(lignes_multi)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"[IGNORE] Calendrier inaccessible ({e})")
        return 0


def mettre_a_jour():
    total_ajouts = 0
    saisons = saisons_a_telecharger()
    for code, (nom_ligue, nom_fichier) in LIGUES.items():
        chemin_local = os.path.join(DIR_LOCAL, nom_fichier)
        chemin_web = os.path.join(DIR_WEB, nom_fichier)
        existants = charger_existant(chemin_local)
        nouveaux = []
        succes = 0
        for s_code, s_label in saisons:
            url = f"https://www.football-data.co.uk/mmz4281/{s_code}/{code}.csv"
            try:
                texte = telecharger(url)
                lignes = parser_csv_saison(texte, s_label)
                nouveaux.extend(lignes)
                succes += 1
            except (urllib.error.URLError, TimeoutError, OSError):
                continue

        if succes == 0:
            print(f"[IGNORE] {nom_ligue} ({code}) inaccessible — base locale conservee.")
            synchroniser_ligue_existante(code)
            continue

        fusion, ajouts = fusionner_matchs(existants, nouveaux)
        total_ajouts += ajouts
        ecrire_csv(chemin_local, fusion, fieldnames=COLONNES)
        ecrire_csv(chemin_web, fusion, fieldnames=COLONNES)
        if code == "E0":
            # Compatibilite ascendante avec les anciens chemins PL
            pl_recent = [r for r in fusion if r["Season"] >= "2023-24"]
            ecrire_csv(CSV_PL_LEGACY_LOCAL, pl_recent, fieldnames=COLONNES)
            ecrire_csv(CSV_PL_LEGACY_WEB, pl_recent, fieldnames=COLONNES)
        derniere = fusion[-1]["Date"] if fusion else "aucune"
        print(f"[OK] {nom_ligue:15s} ({code}) : {len(fusion)} matchs (+{ajouts}), derniere={derniere}")

    mettre_a_jour_calendrier()
    return total_ajouts


if __name__ == "__main__":
    mettre_a_jour()
    sys.exit(0)
