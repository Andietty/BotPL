# BotPL — Prédiction Premier League (PC + Web/PWA)

BotPL prédit les matchs de Premier League avec un modèle combinant **Elo** (avec retour partiel vers la moyenne entre saisons) et **Poisson** avec correction **Dixon-Coles** et proxy **tirs cadrés** (`HST`/`AST`).

Le projet fonctionne sous deux formes :
1. **Application Windows** : `bot.py` (interface Tkinter ou CLI) et `dist/BotPL.exe`.
2. **Application Web / PWA** (`docs/`) : hébergeable gratuitement sur **GitHub Pages**, installable sur Android/iOS/PC, avec **mise à jour automatique des matchs** via **GitHub Actions**.

---

## Amélioration du modèle (v1 → v2)

Validation *walk-forward* jour par jour sur **920 matchs** (saisons `2024-25`, `2025-26`, `2026-27`, zéro fuite de données futures) :

| Modèle | Réussite | Log-loss | Brier | RPS |
|---|---:|---:|---:|---:|
| Hasard informé | 42,0 % | 1,0838 | 0,6564 | 0,2303 |
| **Mixte v1 (original)** | 49,1 % | 1,0063 | 0,6032 | 0,2047 |
| **Mixte v2 (DC + SoT)** | **49,7 %** | **1,0035** | **0,6012** | **0,2040** |

Calibration du modèle v2 (probabilité annoncée → fréquence réellement observée) :
- `40 % → 38 %` (au lieu de `36 %`)
- `50 % → 49 %` (au lieu de `47 %`)
- `59 % → 59 %` (au lieu de `56 %`)
- `71 % → 72 %` (au lieu de `69 %`)

### Choix de la date du pronostic
- Vous pouvez saisir une date **future** ou **passée**.
- Si la date choisie est antérieure ou égale au dernier match présent dans la base, le moteur passe automatiquement en **mode historique** et ne conserve strictement que les matchs joués **avant** cette date (aucune fuite du futur, et plus d'exposant négatif dans la décroissance temporelle).

---

## Utilisation locale (Windows)

```bat
python bot.py                                  :: interface Tkinter
python bot.py test                             :: backtest complet v1 vs v2
python bot.py "Coventry" "Chelsea"             :: prédiction à la date du jour
python bot.py "Coventry" "Chelsea" 2027-01-15  :: prédiction à une date précise (ou 15/01/2027)
python bot.py cli                              :: ancien menu console
python maj_donnees.py                          :: mettre à jour les CSV depuis football-data.co.uk
```

Recompiler `dist/BotPL.exe` : double-cliquez sur `creer_exe.bat`.

---

## Mettre en ligne sur GitHub (gratuit + mise à jour auto)

### 1. Créer le dépôt GitHub
1. Créez un nouveau dépôt **public** sur [github.com](https://github.com/new) (ex. `BotPL`).
2. Dans le dossier `BotPL`, exécutez :

```bash
git init
git add .
git commit -m "BotPL v2 avec interface Tkinter, PWA et mise a jour auto"
git branch -M main
git remote add origin https://github.com/<VOTRE_PSEUDO>/BotPL.git
git push -u origin main
```

### 2. Activer GitHub Pages (site web / PWA)
1. Sur GitHub, ouvrez **Settings → Pages**.
2. Sous **Build and deployment → Source**, choisissez **Deploy from a branch**.
3. Sélectionnez la branche **`main`** et le dossier **`/docs`**, puis cliquez sur **Save**.
4. Après ~1 minute, votre application sera en ligne sur :
   `https://<VOTRE_PSEUDO>.github.io/BotPL/`

### 3. Activer la mise à jour automatique des données
1. Sur GitHub, ouvrez **Settings → Actions → General**.
2. Vérifiez que **Workflow permissions** est réglé sur **Read and write permissions**.
3. Le workflow `.github/workflows/update_data.yml` s'exécutera automatiquement **chaque lundi et jeudi à 07h00 UTC** (et peut être lancé manuellement depuis l'onglet **Actions → Run workflow**).
4. Il télécharge les derniers résultats Premier League sur `football-data.co.uk`, met à jour `PL_matchs_2023_2026.csv` et `docs/data/PL_matchs_2023_2026.csv`, puis redéploie l'application web automatiquement.

### 4. Installer comme application mobile (PWA ou APK)
- **Méthode la plus simple (PWA)** : ouvrez l'URL GitHub Pages sur Chrome (Android) ou Safari (iPhone), puis **Installer l'app** / **Ajouter à l'écran d'accueil**. L'app fonctionne en plein écran, hors ligne, et récupère les nouveaux matchs dès que vous avez du réseau.
- **Si vous voulez un vrai fichier `.apk` Android** : collez l'URL `https://<VOTRE_PSEUDO>.github.io/BotPL/` sur [pwabuilder.com](https://www.pwabuilder.com/), cliquez sur **Package for Stores → Android**, puis téléchargez l'APK généré.
