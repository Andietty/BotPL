"""Met a jour PL_matchs_2023_2026.csv et docs/data/PL_matchs_2023_2026.csv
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
CSV_LOCAL = os.path.join(RACINE, "PL_matchs_2023_2026.csv")
CSV_WEB = os.path.join(RACINE, "docs", "data", "PL_matchs_2023_2026.csv")
CAL_LOCAL = os.path.join(RACINE, "PL_calendrier.csv")
CAL_WEB = os.path.join(RACINE, "docs", "data", "PL_calendrier.csv")
URL_FIXTURES = "https://www.football-data.co.uk/fixtures.csv"

COLONNES = [
    "Season", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR",
    "HTHG", "HTAG", "HTR", "Referee", "HS", "AS", "HST", "AST",
    "HF", "AF", "HC", "AC", "HY", "AY", "HR", "AR",
]
COLONNES_CAL = ["Date", "Time", "HomeTeam", "AwayTeam"]


def saisons_a_telecharger(aujourd_hui=None, debut=2023):
    """Genere la liste (code_url, libelle) depuis 2023-24 jusqu'a la saison en cours."""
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


def ecrire_csv(chemin, lignes):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLONNES)
        w.writeheader()
        w.writerows(lignes)


def parser_calendrier_fd(contenu_texte):
    """Extrait les prochains matchs de Premier League (Div=E0) depuis fixtures.csv."""
    lignes = []
    vus = set()
    reader = csv.DictReader(io.StringIO(contenu_texte.lstrip("\ufeff")))
    for r in reader:
        if (r.get("Div") or "").strip() != "E0":
            continue
        home = (r.get("HomeTeam") or "").strip()
        away = (r.get("AwayTeam") or "").strip()
        d_iso = convertir_date_fd(r.get("Date"))
        heure = (r.get("Time") or "").strip()
        if not (home and away and d_iso):
            continue
        cle = (d_iso, home, away)
        if cle in vus:
            continue
        vus.add(cle)
        lignes.append({"Date": d_iso, "Time": heure, "HomeTeam": home, "AwayTeam": away})
    return sorted(lignes, key=lambda x: (x["Date"], x["Time"], x["HomeTeam"], x["AwayTeam"]))


def ecrire_calendrier(chemin, lignes):
    os.makedirs(os.path.dirname(chemin), exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLONNES_CAL)
        w.writeheader()
        w.writerows(lignes)


def mettre_a_jour_calendrier():
    try:
        texte = telecharger(URL_FIXTURES)
        lignes = parser_calendrier_fd(texte)
        if not lignes:
            print("[INFO] Aucun match Premier League trouve dans fixtures.csv.")
            return 0
        ecrire_calendrier(CAL_LOCAL, lignes)
        ecrire_calendrier(CAL_WEB, lignes)
        print(f"[OK] Calendrier : {len(lignes)} matchs a venir enregistres ({URL_FIXTURES})")
        return len(lignes)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        print(f"[IGNORE] Calendrier inaccessible ({e})")
        if os.path.exists(CAL_LOCAL) and not os.path.exists(CAL_WEB):
            os.makedirs(os.path.dirname(CAL_WEB), exist_ok=True)
            shutil.copy2(CAL_LOCAL, CAL_WEB)
        return 0


def telecharger(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "BotPL-Updater/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def mettre_a_jour():
    existants = charger_existant(CSV_LOCAL)
    nouveaux = []
    succes = 0
    for code, label in saisons_a_telecharger():
        url = f"https://www.football-data.co.uk/mmz4281/{code}/E0.csv"
        try:
            texte = telecharger(url)
            lignes = parser_csv_saison(texte, label)
            print(f"[OK] {label} : {len(lignes)} matchs recuperes ({url})")
            nouveaux.extend(lignes)
            succes += 1
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            print(f"[IGNORE] {label} inaccessible ({e})")

    ajouts = 0
    if succes == 0:
        print("Aucune saison n'a pu etre telechargee. Base existante conservee.")
        if os.path.exists(CSV_LOCAL) and not os.path.exists(CSV_WEB):
            os.makedirs(os.path.dirname(CSV_WEB), exist_ok=True)
            shutil.copy2(CSV_LOCAL, CSV_WEB)
    else:
        fusion, ajouts = fusionner_matchs(existants, nouveaux)
        ecrire_csv(CSV_LOCAL, fusion)
        ecrire_csv(CSV_WEB, fusion)
        derniere = fusion[-1]["Date"] if fusion else "aucune"
        print(f"Termine : {len(fusion)} matchs au total (+{ajouts} nouveaux), derniere date : {derniere}")

    mettre_a_jour_calendrier()
    return ajouts


if __name__ == "__main__":
    mettre_a_jour()
    sys.exit(0)
