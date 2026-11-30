# SDS Age Management

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv`. Voir `../../tools/README.md`.

Documentation pour l'audit d'anciennete et le renouvellement des SDS.

## Vue d'ensemble

Les SDS doivent etre maintenues a jour (recommandation: < 5 ans). Le script `tools/audit/audit_sds_age.py` extrait les dates de revision des PDF et identifie les SDS obsoletes.

## Script: audit_sds_age.py

### Utilisation

```bash
# Auditer toutes les SDS (extrait dates de revision)
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS

# Lister les SDS obsoletes (> 5 ans)
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --list-outdated

# Rapport JSON complet
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --report > sds_age_report.json

# Forcer re-audit (meme si deja traite)
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --force
```

### Colonnes ajoutees (inventory.sqlite)

| Colonne | Type | Description |
|---------|------|-------------|
| `sds_revision_date` | TEXT | Date ISO de revision (ex: 2018-03-15) |
| `sds_age_status` | TEXT | 'current', 'outdated', 'unknown' |

## Statistiques actuelles (2026-04-13)

| Statut | Nombre | Pourcentage |
|--------|--------|-------------|
| **Actuelles** (< 5 ans) | 13 | 0.5% |
| **Obsoletes** (> 5 ans) | 26 | 1.1% |
| **Inconnues** (date non extractible) | 1483 | 61.5% |
| **Sans SDS lie** | 889 | 36.9% |
| **Total produits** | 2411 | 100% |

**Constat:** 98% des SDS n'ont pas de date extractible. Les SDS telechargees depuis ChemBlink (2015-2018) utilisent un format PDF dont la date de revision n'est pas parseable. Seules les SDS recentes de Fisher Scientific (2024-2025) ont des dates structurees.

## Extraction des dates

Le script extrait les dates depuis les 3 premieres pages du PDF:
- `Revision date: MM/DD/YYYY`
- `Printing date: MM/DD/YYYY`
- `Date of issue: MM/DD/YYYY`

### Compatibilite par source

| Source | Format PDF | Extraction date |
|--------|------------|-----------------|
| **Fisher Scientific** | Structure moderne | **OK** |
| **Carl Roth** | Structure moderne | **OK** |
| ChemBlink | Images scannees / texte non-structure | **Echec** |

**Note:** Les SDS ChemBlink (bulk 2015-2018) sont souvent des scans ou PDF mal structures. La date n'est pas extractible par `pdfplumber`. Pour obtenir des dates fiables, re-telecharger depuis Fisher Scientific.

## Re-telechargement des SDS obsoletes

```bash
# Re-telecharger les SDS obsoletes (limite a 10 pour test)
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --refresh-outdated --limit 10
```

**Note:** Le re-telechargement utilise `find_sds.py` qui peut ne pas trouver de SDS plus recente pour tous les produits.

## Sources SDS et limitations

**Etat des sources testees (2026-03-10):**

| Source | Methode | Acces | Fraicheur | Notes |
|--------|---------|-------|-----------|-------|
| **Fisher Scientific** | Playwright | OK | **2025** | **Recommande** |
| ChemBlink (multi) | HTTP | OK | 2015-2018 | Cache, pas de mises a jour |
| Carl Roth | Playwright | Limite | 2025 | 18:00-04:00 UTC uniquement |
| Sigma-Aldrich | Playwright | Bloque | - | Anti-bot agressif |
| Merck Millipore | HTTP/Playwright | Bloque | - | HTTP 403 |
| ECHA | HTTP | Bloque | - | HTTP 403 |

## Solutions pour SDS a jour

| Solution | Cout | Effort | Fraicheur |
|----------|------|--------|-----------|
| **Browser automation (Fisher)** | Gratuit | Faible | **2025** |
| Abonnement commercial | $$$ | Faible | Excellente |
| Contact fournisseurs | Gratuit | Eleve | Variable |

**Recommandation:** Utiliser `tools/sds/download_sds_browser.py` avec Fisher Scientific pour :
1. Obtenir des SDS recentes (2024-2025)
2. Avoir des dates de revision extractibles
3. Beneficier d'un format PDF structure

Voir: [sds-automation.md](sds-automation.md) pour les details du workflow de telechargement.

### Distribution par annee (SDS avec date extractible)

| Annee | Nombre | % |
|-------|--------|---|
| 2024-2025 | 12 | 31% |
| 2018 | 16 | 41% |
| 2015-2016 | 8 | 21% |
| < 2015 | 3 | 8% |
| **Total avec date** | **39** | 100% |

*Sur 1522 SDS lies, seules 39 (2.6%) ont une date extractible.*

### Services commerciaux SDS (si besoin)

- VelocityEHS (ex-MSDSonline)
- 3E Company (Verisk)
- Chemwatch
- SDS Manager

## Workflow complet de renouvellement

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

# 4. Re-auditer pour verifier les nouvelles dates
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS --force
```

## Structure des dossiers

| Dossier | Role |
|---------|------|
| `server_display/SDS/` | SDS actives (production) |
| `server_display/SDSMAJ/` | Staging pour mises a jour (persistant) |
| `server_display/SDS_archive_YYYYMMDD/` | Archives des anciennes versions |
