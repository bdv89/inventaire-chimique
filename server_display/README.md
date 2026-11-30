# Inventory Display (Local)

Local web UI for the chemical inventory (SQLite + FTS5): fast search, editing with automatic
CAS handling (checksum, SDS linked by CAS), ICPE, stock, printing and metrics.

## Quick start

1) (Premiere installation seulement) Importer un CSV existant dans SQLite (avec FTS5)
```bash
python3 scripts/migrate_csv_to_sqlite.py --csv inventory.csv --db inventory.sqlite
```

2) Start the server (FastAPI - recommande)
```bash
# Mode lecture publique (developpement)
venv/bin/python run.py --db inventory.sqlite

# Mode securise (production/intranet)
venv/bin/python run.py --db inventory.sqlite \
    --read-password "lecteur123" \
    --edit-password "editeur456" \
    --rate-limit 60
```

3) Open in browser
```
http://<ip>:8000                 # acces direct
http://<serveur>/inventory/       # via le reverse-proxy nginx (production)
```

**Defaults:** host `0.0.0.0` (accessible sur le reseau), SDS root `server_display/SDS/`.

> **Reverse-proxy :** l'app est servie sous le sous-chemin `/inventory/`. Tous les
> chemins front-end et les URLs renvoyees par le backend doivent rester **relatifs**
> (sans `/` initial), sinon le proxy casse. Voir
> [docs/server-operation.md](../docs/server-operation.md#https-certificat-ssl).

## Securite

| Option | Description |
|--------|-------------|
| `--read-password` | Protege la lecture (vide = acces public) |
| `--edit-password` | Protege l'edition (vide = desactive) |
| `--rate-limit` | Limite requetes/minute par IP (defaut: 60) |

**HTTPS:** Voir [docs/server-operation.md](../docs/server-operation.md#https-certificat-ssl) pour la configuration SSL.

## Features

### Tableau principal
- **Recherche live** : filtrage instantané sur tous les champs (y compris `code_produit`)
- **Tri par colonne** : cliquez sur un en-tête pour trier
- **Colonne "Produit / Chimie"** : affichage empilé avec nom produit (gras), nom chimique (gris), formule moléculaire (monospace), pureté (orange), code produit (en bas)
- **Colonne "Masse / Volume"** : combinaison des quantités
- **Colonne CAS** : lien vers la fiche SDS (PDF)
- **Pictogrammes GHS** : affichage graphique des pictogrammes de danger
- **Phrases H/P** : badges avec tooltip au survol

### Compteurs en-tete
- **xxx / yyy lignes** : nombre de resultats affiches / total filtre
- **CAS xxx / yyy** : nombre d'entrees avec CAS / total base
- **Risques xxx / yyy** : nombre d'entrees avec pictogrammes ou phrases H / total base

### Récapitulatif ICPE
Bouton **"Récap. ICPE"** à côté de la barre de recherche. Ouvre une **page dédiée** (`/icpe.html`) affichant les quantités par catégorie de danger **et par emplacement** :

| Catégorie | Critère | Unité |
|-----------|---------|-------|
| Point éclair < 0°C | H224 | Litres |
| Point éclair < 55°C | H224, H225, H226 | Litres |
| Très toxique | GHS06 + H300/H310/H330 | kg |
| Toxique | GHS06 + H301/H311/H331 | kg |
| Comburant | GHS03 | kg |
| Dangereux environnement | GHS09 | kg |
| Corrosif, Irritant, Nocif | GHS05, GHS07 | kg |

**Colonnes par emplacement :**
- **SMPC / Galvano** : emplacements commençant par "SMPC" ou égal à "galvano"
- **Sol-gel** : emplacements commençant par "solgel"
- **Chips** : emplacements commençant par "chips"
- **TOTAL** : somme des trois colonnes

## API Endpoints

| Endpoint | Description |
|----------|-------------|
| `/api/columns` | Liste des colonnes disponibles |
| `/api/search?q=...&sort=...&dir=...` | Recherche avec tri et pagination |
| `/api/search?...&f_<colonne>=...` | Filtre par colonne (`LIKE %texte%`, cumulable avec `q` et entre filtres) |
| `/api/icpe-summary` | Totaux ICPE globaux par catégorie |
| `/api/icpe-summary-by-place` | Totaux ICPE par catégorie ET par emplacement |
| `/sds/<filename>` | Téléchargement des fiches SDS (PDF) |

## Notes

- La colonne `place` est requise dans `inventory.csv` pour le récapitulatif ICPE par emplacement.
- Column `cas_numbers` is rendered as a link to the SDS PDF.
- `sds_path` rules:
  - If absolute (e.g. `D:\...`), the `SDS` subfolder is detected and preserved.
  - If relative and starts with `SDS/`, it is served from the SDS root.
  - Other relative paths preserve subfolders as-is.
  - Editing `cas_numbers` recomputes it (`_sds_for_cas`, `app/routes/inventory.py`): points to
    `SDS/<cas>-SDS.pdf` when that file exists, clears a CAS-named SDS of the old CAS, never
    touches a product-named SDS. See `docs/server-operation.md` (SDS Upload).
- H/P statements are expanded from `static/data/h_statements.json` and `static/data/p_statements.json`.
- Manual overrides live in `static/data/hp_overrides.json` for codes not present in the official datasets.
- H/P codes display as badges; hover shows a tooltip (up to 3 lines) with smart placement.

## Common options

- Change port: `--port 8080`
- Change host: `--host 0.0.0.0`
- Change SDS root: `--sds-root <path>`

## Data source

H/P statement lists are sourced from the official CLP dataset published by mhchem
(license CC BY 4.0). The raw file is stored at:
`static/data/hpstatements-fr-latest.json`.

Additional overrides for missing codes are defined in `static/data/hp_overrides.json`.

## Technical Notes

### FTS5 Search Query Sanitization
The search function wraps each token in double quotes to handle special characters safely:
- **Digits only** (`0`, `00`, `123-45-6`): FTS5 interprets bare numbers as column identifiers
- **Apostrophes** (`d'ammonium`, `l'acide`): FTS5 syntax characters cause parse errors
- **Other special chars**: Parentheses, colons, etc.

Query transformation: `sulfate d'ammonium` → `"sulfate"* AND "d'ammonium"*`
