# SDS Automation & Validation

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv`. Voir `../../tools/README.md`.

Documentation pour le telechargement et la validation automatises des fiches de donnees de securite (SDS).

## Scripts disponibles

| Script | Description |
|--------|-------------|
| `tools/sds/find_sds-master/find_sds/find_sds.py` | Telechargeur SDS classique (ChemBlink, 2015-2018) |
| `tools/sds/download_sds_browser.py` | Telechargeur Playwright (Fisher, 2025) **Recommande** |
| `tools/sds/download_sds_optimized.py` | Multi-fournisseur ChemBlink (compare dates) |
| `tools/audit/validate_cas.py` | Validation et correction des numeros CAS |
| `tools/opendata/audit_sds.py` | Audit SDS vs inventaire |

## Telechargement classique (find_sds.py)

Le script `find_sds.py` telecharge automatiquement les SDS avec validation pour eviter les erreurs.

**Probleme resolu:** Certaines SDS telechargees correspondent a des solutions (ex: "nanoparticules d'or dans toluene") au lieu de la substance pure (ex: "Toluene"). Le script filtre ces resultats.

**Fonctionnalites:**
- **Validation des noms:** Rejette les SDS contenant "nanoparticles", "solution in", "standard", etc.
- **Sources multiples:** Essaie Known sources -> Web scraping -> API ChemicalSafety.com
- **API JSON ChemicalSafety:** Recherche parmi ~100 resultats et selectionne le meilleur match

```bash
# Telecharger toutes les SDS manquantes (ChemBlink)
python tools/sds/find_sds-master/find_sds/find_sds.py --inventory inventory.csv --cas-column cas_numbers --download-path SDS --pool-size 10

# Mode debug (affiche les rejets)
python tools/sds/find_sds-master/find_sds/find_sds.py --debug --inventory inventory.csv --cas-column cas_numbers --download-path SDS
```

**Dependencies:**
```bash
python -m pip install -r tools/sds/find_sds-master/requirements.txt
```

## Telechargement Playwright (download_sds_browser.py)

Le script `tools/sds/download_sds_browser.py` utilise Playwright pour acceder aux sites fabricants et telecharger des SDS recentes.

### Installation

```bash
venv/bin/pip install -r requirements-browser.txt
venv/bin/playwright install chromium
```

### Utilisation

```bash
# Telecharger SDS pour un CAS
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --sds-dir SDS

# Batch depuis inventaire (SDS obsoletes seulement)
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --db 260304/server_display/inventory.sqlite --outdated-only --limit 50 --sds-dir 260304/server_display/SDSMAJ

# Dry-run (voir ce qui serait telecharge)
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --db 260304/server_display/inventory.sqlite --outdated-only --dry-run

# Mode debug (navigateur visible)
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --no-headless --sds-dir SDS

# Specifier une source
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --source fisher --sds-dir SDS
```

### Sources browser disponibles

| Source | Alias | Status | Crawl-delay | Notes |
|--------|-------|--------|-------------|-------|
| Fisher Scientific | `fisher`, `fishersci` | **FONCTIONNEL** | 3s | Recommande, SDS decembre 2025 |
| Sigma-Aldrich | `sigma`, `sigma-aldrich` | Bloque | 3s | Anti-bot agressif |
| Carl Roth | `roth`, `carlroth` | Limite | 10s | 18:00-04:00 UTC uniquement |
| Merck | `merck` | TODO | 3s | Non implemente |

**Recommandation:** Fisher Scientific via Playwright fournit des SDS recentes (decembre 2025).

## Workflow recommande pour SDS a jour

```bash
# 1. Identifier les SDS obsoletes
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS

# 2. Telecharger les SDS recentes dans le dossier staging
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --db 260304/server_display/inventory.sqlite --outdated-only --sds-dir 260304/server_display/SDSMAJ --source fisher

# 3. Archiver les anciennes et importer les nouvelles
mkdir -p server_display/SDS_archive_$(date +%Y%m%d)
for pdf in server_display/SDSMAJ/*.pdf; do
    cas=$(basename "$pdf" -SDS.pdf)
    old="server_display/SDS/${cas}-SDS.pdf"
    [ -f "$old" ] && mv "$old" "server_display/SDS_archive_$(date +%Y%m%d)/"
done
cp server_display/SDSMAJ/*.pdf server_display/SDS/
```

## Structure des dossiers SDS

| Dossier | Role |
|---------|------|
| `server_display/SDS/` | SDS actives (production) |
| `server_display/SDSMAJ/` | Staging pour mises a jour (persistant) |
| `server_display/SDS_archive_YYYYMMDD/` | Archives des anciennes versions |

**Note:** Le dossier `SDSMAJ/` est conserve entre les mises a jour. Le script ne re-telecharge pas les SDS deja presentes dans le dossier cible.

## Audit des SDS existantes

```bash
# Auditer les SDS (genere audit_report.json)
tools/.venv/Scripts/python tools/opendata/audit_sds.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS

# Auditer ET mettre a jour la base (sds_validated = 1 ou -1)
tools/.venv/Scripts/python tools/opendata/audit_sds.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS --apply

# Voir le rapport
cat audit_report.json | python -m json.tool
```

## Colonnes de validation (inventory.sqlite)

| Colonne | Valeurs | Description |
|---------|---------|-------------|
| `sds_validated` | 0, 1, -1 | 0=non verifie, 1=valide, -1=mismatch |
| `sds_mismatch_reason` | TEXT | Raison du mismatch (ex: "name_mismatch") |
| `cas_validated` | 0, 1, -1 | Issue de la passe d'enrichissement, **pas** la validite du CAS : 1=enrichi, -1=echec, 0=non traite |
| `cas_confidence` | 1.0 / 0.5 / 0.0 | Trois valeurs seulement : un drapeau, pas un score continu |

> `cas_validated` / `cas_confidence` ont ete recalcules le 2026-10-04
> (`tools/opendata/enrich_inventory_local.py`) ; `sds_validated` / `sds_mismatch_reason`
> datent toujours du 2026-03-02 (`tools/opendata/audit_sds.py`, non relance). Pour la validite reelle des CAS, utiliser
> `tools/audit/audit_cas_quality.py` (lecture seule).

**Statistiques apres audit:**
```sql
-- Repartition SDS
SELECT sds_validated, COUNT(*) FROM inventory GROUP BY sds_validated;
-- 1 = valide, -1 = mismatch (traduction ou mauvaise SDS)

-- Repartition CAS
SELECT cas_validated, COUNT(*) FROM inventory GROUP BY cas_validated;
```

## CAS Validation & Correction

Script de validation et correction des numeros CAS invalides ou errones.

**Script:** `tools/audit/validate_cas.py`

### Problemes courants

| Type d'erreur | Exemple | Cause |
|---------------|---------|-------|
| **Erreur de lecture** | `13478-19-9` au lieu de `13478-10-9` | Confusion 0/9, 1/7 |
| **Checksum invalide** | `77050-84-9` | CAS inexistant |
| **Confusion hydrate** | `7791-18-6` (MgCl2) vs `13478-10-9` (FeCl2) | Meme structure cristalline |
| **Forme anhydre/hydratee** | `7758-94-3` (FeCl2) vs `13478-10-9` (FeCl2-4H2O) | Composes differents |

### Lecons apprises

1. **Toujours verifier le contenu SDS** - Le nom du fichier peut correspondre a un autre compose
2. **PubChem GHS souvent absent pour hydrates** - Utiliser la SDS comme source primaire
3. **Sources SDS automatisees limitees** - Recherche web manuelle parfois necessaire

### Utilisation validate_cas.py

```bash
# Lister les CAS invalides (checksum echoue)
tools/.venv/Scripts/python tools/audit/validate_cas.py --db 260304/server_display/inventory.sqlite --check

# Mode interactif: proposer corrections
tools/.venv/Scripts/python tools/audit/validate_cas.py --db 260304/server_display/inventory.sqlite --interactive

# Corriger un CAS specifique
tools/.venv/Scripts/python tools/audit/validate_cas.py --db 260304/server_display/inventory.sqlite --fix 2227 --new-cas 13478-10-9

# Telecharger SDS pour un CAS (recherche web)
tools/.venv/Scripts/python tools/audit/validate_cas.py --db 260304/server_display/inventory.sqlite --download-sds 13478-10-9

# Rapport complet (JSON)
tools/.venv/Scripts/python tools/audit/validate_cas.py --db 260304/server_display/inventory.sqlite --report > cas_report.json
```

### Pipeline de correction recommande

```
1. Identifier CAS invalides     -> tools/.venv/Scripts/python tools/audit/validate_cas.py --check --db 260304/server_display/inventory.sqlite
2. Rechercher CAS correct       -> PubChem par nom chimique
3. Corriger dans la base        -> tools/.venv/Scripts/python tools/audit/validate_cas.py --fix <rowid> --new-cas <cas> --db 260304/server_display/inventory.sqlite
4. Telecharger SDS              -> tools/.venv/Scripts/python tools/audit/validate_cas.py --download-sds <cas> --db 260304/server_display/inventory.sqlite
5. Extraire H/P depuis SDS      -> tools/.venv/Scripts/python tools/enrich/enrich_from_sds.py --db 260304/server_display/inventory.sqlite --force
6. Verifier                     -> tools/.venv/Scripts/python tools/audit/validate_cas.py --check --db 260304/server_display/inventory.sqlite
```

### Sources SDS alternatives

Quand `find_sds.py` echoue, essayer manuellement:

| Fournisseur | URL | Notes |
|-------------|-----|-------|
| **Carl Roth** | carlroth.com | Recherche par CAS, PDF direct |
| **Sigma-Aldrich** | sigmaaldrich.com | Large catalogue |
| **Fisher Scientific** | fishersci.com | SDS section dediee |
| **TCI Chemicals** | tcichemicals.com | Produits japonais |
| **Alfa Aesar** | alfa.com | Metaux et inorganiques |

## Script optimise multi-fournisseur

Le script `tools/sds/download_sds_optimized.py` compare plusieurs fournisseurs ChemBlink et selectionne la SDS la plus recente.

```bash
# Telecharger SDS la plus recente pour un CAS
tools/.venv/Scripts/python tools/sds/download_sds_optimized.py --cas 64-17-5 --sds-dir SDS -v

# Traiter les entrees obsoletes (compare fournisseurs)
tools/.venv/Scripts/python tools/sds/download_sds_optimized.py --db 260304/server_display/inventory.sqlite --outdated-only --limit 50

# Mode verbeux (affiche tous les fournisseurs testes)
tools/.venv/Scripts/python tools/sds/download_sds_optimized.py --db 260304/server_display/inventory.sqlite -v
```

**Fournisseurs testes (ordre de priorite):**
Sigma-Aldrich, Alfa-Aesar, TCI, Acros, Oakwood, Matrix, Chem-Impex, Combi-Blocks, AK-Scientific, Ambeed, BLD-Pharm

Voir aussi: [docs/plan_sds_playwright.md](plan_sds_playwright.md) pour details techniques sur l'implementation Playwright.
