# Database Enrichment

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv`. Voir `../../tools/README.md`.

Documentation pour l'enrichissement de l'inventaire avec les bases chimiques locales et distantes.

## Vue d'ensemble

L'enrichissement ajoute des identifiants chimiques et des donnees GHS a l'inventaire depuis:
- **Bases locales:** PubChem, ChEMBL, ChEBI, UniChem (~35 GB)
- **APIs distantes:** PubChem GHS API
- **SDS PDFs:** Extraction H/P depuis Section 2

## Enrichissement Local (tools/opendata/)

> **Historique.** Ces scripts vivaient dans `260126/opendata_to_db/`, hors du depot : le
> 2026-08-09 on les a crus disparus. Ils ont ete rapatries dans `tools/opendata/` le
> 2026-10-04 (bases ~63 Go a cote, hors git) et refonctionnent. Les colonnes qu'ils
> alimentent ont ete recalculees le **2026-10-04** sur toute la base (`--include-validated`) :
> 1181 lignes, `chembl_id` 1101 et `chebi_id` 798 renseignes pour la premiere fois (UniChem
> etait lu a l'envers jusque-la), 152 `pubchem_cid`, 178 `cas_validated` mis a jour.
> **`inchikey` reste vide** : seuls les synonymes PubChem ont ete importes en mars ; il faut
> `import_pubchem.py` sans `--synonyms-only` (fichier `CID-InChI-Key.gz`) pour le remplir.
> `sds_validated` / `sds_mismatch_reason` (`audit_sds.py`) datent toujours du 2026-03-02.
>
> Le script ecrit desormais comme les autres outils : **simulation par defaut**, `--apply`
> apres sauvegarde, chaque champ dans `edit_log`. Un CAS deduit du **nom** n'est qu'une
> proposition (rapport `tools/reports/enrich_local_*.txt`) ; `--fill-cas` l'ecrit apres relecture.

Enrichit l'inventaire avec les bases chimiques locales (sans appels API).

### Prerequis: Importer PubChem synonymes

```bash
tools/.venv/Scripts/python tools/opendata/import_pubchem.py --synonyms-only  # ~116M synonymes, ~2h
```

### Migration du schema

```bash
tools/.venv/Scripts/python tools/opendata/migrate_inventory_schema.py --db 260304/server_display/inventory.sqlite
```

### Lancer l'enrichissement

```bash
# Dry-run (voir ce qui serait modifie)
tools/.venv/Scripts/python tools/opendata/enrich_inventory_local.py --db 260304/server_display/inventory.sqlite --limit 100

# Lancer l'enrichissement complet (apres relecture du rapport)
tools/.venv/Scripts/python tools/opendata/enrich_inventory_local.py --db 260304/server_display/inventory.sqlite --apply

# Voir les conflits
cat enrichment_conflicts.json | python -m json.tool
```

### Donnees enrichies

| Colonne | Description |
|---------|-------------|
| `cas_validated` | **Resultat de la passe d'enrichissement**, pas une validation du CAS (voir ci-dessous) |
| `pubchem_cid` | PubChem Compound ID |
| `inchikey` | Cle InChI (identifiant unique structure) |
| `chebi_id` | ChEBI ID (entites biologiques) |
| `chembl_id` | ChEMBL ID (molecules bioactives) |
| `enrichment_source` | Sources utilisees (ex: "pubchem_local,chebi") |

### Ce que `cas_validated` signifie reellement

Mesure du 2026-08-09 sur les 2568 lignes vivantes. La correspondance est **totale, sans une
seule exception** :

| `cas_validated` | `cas_confidence` | `enrichment_source` | Lignes |
|---|---|---|---|
| `1` | `1.0` | `pubchem_local` | 1440 |
| `-1` | `0.0` | *(vide)* | 77 |
| `0` | `NULL` ou `0.5` | *(vide)* | 909 |

Les trois colonnes encodent donc **le meme et unique fait** : l'issue de la passe
`pubchem_local` du 2026-03-02 (les 1440 lignes a `1` portent toutes cette
`enrichment_date`). `cas_confidence` est meme la plus fine des trois — elle distingue un
niveau `0.5` sur 196 lignes que `cas_validated` ecrase en `0`.

Consequence a retenir : **`-1` ne veut pas dire « CAS invalide »**, mais « la passe
d'enrichissement n'a rien donne sur cette ligne ». Sur les 77 lignes concernees, 27 n'ont
aucun CAS, 27 ont un CAS mal ecrit, et **23 ont un CAS parfaitement valide — dont 16
portent un `pubchem_cid`** obtenu par un autre outil. Un `-1` n'accuse pas la donnee, il
constate un echec de traitement.

Pour connaitre la validite reelle d'un CAS, ne pas lire cette colonne : la recalculer avec
`validate_cas_checksum` (`server_display/app/utils.py`). C'est ce que fait
`tools/audit/audit_cas_quality.py`, qui compte 350 lignes en desaccord avec la colonne.

## Enrichissement H/P Statements

Pipeline pour enrichir les donnees GHS (Hazard/Precautionary statements).

### Etape 1: Extraire H/P depuis SDS validees

```bash
# Extrait H/P de Section 2 des SDS PDF
tools/.venv/Scripts/python tools/enrich/enrich_from_sds.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS

# Options
tools/.venv/Scripts/python tools/enrich/enrich_from_sds.py --db 260304/server_display/inventory.sqlite --dry-run  # Voir sans modifier
tools/.venv/Scripts/python tools/enrich/enrich_from_sds.py --db 260304/server_display/inventory.sqlite --force    # Re-extraire meme si H existe
```

### Etape 2: Completer via PubChem API

```bash
# Enrichit les produits sans H statements depuis PubChem GHS
tools/.venv/Scripts/python tools/enrich/enrich_inventory_pubchem.py --db 260304/server_display/inventory.sqlite

# Options
tools/.venv/Scripts/python tools/enrich/enrich_inventory_pubchem.py --db 260304/server_display/inventory.sqlite --limit 100  # Limiter
tools/.venv/Scripts/python tools/enrich/enrich_inventory_pubchem.py --db 260304/server_display/inventory.sqlite --force      # Re-enrichir tout
```

### Statistiques actuelles (2026-03-04)

| Metrique | Valeur | Couverture |
|----------|--------|------------|
| Total produits | 2411 | 100% |
| Avec SDS | 1520 | 63% |
| SDS validees | 856 | 36% |
| CAS valides | 1378 | 57% |
| **H/P statements** | **1309** | **54%** |

> La ligne « CAS valides » compte en realite `cas_validated = 1`, c'est-a-dire les lignes
> **enrichies** par la passe du 2026-03-02, pas les CAS valides. Recalcul du 2026-08-09 sur
> les 2568 lignes vivantes (`tools/audit/audit_cas_quality.py`) : **1758 CAS reellement valides**
> (format + cle de controle), soit **68 %** et non 57 % ; 783 lignes sans CAS ni
> placeholder exploitable (30 %) ; 27 lignes au CAS mal ecrit ou a cle fausse.

**Produits sans H/P (1102):**
- Polymeres (pas de CID PubChem)
- Melanges industriels
- Produits sans classification GHS
- CAS invalides ou manquants

## Bases chimiques locales

**Emplacement:** `tools/opendata/` (~63 Go au total, hors git)

### Structure

```
tools/opendata/
├── CID-*.gz                      # PubChem : fichiers bruts compresses
├── pubchem_local.sqlite          # PubChem : base SQLite importee (~15 Go)
├── chembl/                       # ChEMBL v36 (2.8M molecules)
│   ├── chembl_36_sqlite.tar.gz   # Archive originale (5.3 GB)
│   └── chembl_36/chembl_36_sqlite/
│       └── chembl_36.db          # SQLite pret a l'emploi (28 GB)
├── chebi/                        # ChEBI (195k entites biologiques)
│   ├── compounds.tsv             # Metadonnees (46 MB)
│   ├── database_accession.tsv    # Mappings CAS (15 MB)
│   └── names.tsv                 # Noms chimiques (63 MB)
├── unichem/                      # UniChem (cross-referencing)
│   ├── src1src22.txt             # PubChem <-> ChEMBL (61 MB)
│   └── src1src7.txt              # PubChem <-> ChEBI (1.1 MB)
└── download_databases.py         # Script de telechargement
```

### Telechargement et mise a jour

```bash
# Verifier le statut
tools/.venv/Scripts/python tools/opendata/download_databases.py --check

# Telecharger toutes les bases (~7 GB download, ~35 GB extracted)
tools/.venv/Scripts/python tools/opendata/download_databases.py

# Telecharger une base specifique
tools/.venv/Scripts/python tools/opendata/download_databases.py --chembl-only   # ChEMBL v36 (6 GB)
tools/.venv/Scripts/python tools/opendata/download_databases.py --chebi-only    # ChEBI (150 MB)
tools/.venv/Scripts/python tools/opendata/download_databases.py --unichem-only  # UniChem mappings (25 MB)

# Extraire ChEMBL SQLite apres telechargement
cd chembl && tar -xzvf chembl_36_sqlite.tar.gz
```

### Statistiques des bases

| Base | Molecules | Taille | Source |
|------|-----------|--------|--------|
| PubChem | 100M+ | ~15 GB | ftp.ncbi.nlm.nih.gov |
| ChEMBL v36 | 2.8M | 28 GB | ftp.ebi.ac.uk |
| ChEBI | 195k | 1.2 GB | ftp.ebi.ac.uk |
| UniChem | mappings | 85 MB | ftp.ebi.ac.uk |

### URLs de telechargement

- **ChEMBL:** https://ftp.ebi.ac.uk/pub/databases/chembl/ChEMBLdb/latest/
- **ChEBI:** https://ftp.ebi.ac.uk/pub/databases/chebi/
- **UniChem:** https://ftp.ebi.ac.uk/pub/databases/chembl/UniChem/data/wholeSourceMapping/
- **PubChem:** https://ftp.ncbi.nlm.nih.gov/pubchem/Compound/Extras/

## Utilisation des bases locales

### ChEMBL

```python
import sqlite3

# Connexion
conn = sqlite3.connect('tools/opendata/chembl/chembl_36/chembl_36_sqlite/chembl_36.db')

# Recherche par CAS
cur = conn.execute('''
    SELECT md.chembl_id, md.pref_name, ms.synonyms
    FROM molecule_synonyms ms
    JOIN molecule_dictionary md ON ms.molregno = md.molregno
    WHERE ms.synonyms = ?
''', ('50-78-2',))  # Aspirine

# Tables principales
# - molecule_dictionary: 2.8M molecules (chembl_id, pref_name, molregno)
# - molecule_synonyms: 133k synonymes (incluant CAS)
# - compound_structures: SMILES, InChI, InChIKey
# - drug_mechanism: mecanismes d'action
```

### ChEBI

```python
import csv

# Mappings CAS depuis database_accession.tsv
with open('tools/opendata/chebi/database_accession.tsv') as f:
    reader = csv.DictReader(f, delimiter='\t')
    cas_mappings = {
        row['accession_number']: row['compound_id']
        for row in reader
        if row['type'] == 'CAS'
    }

# Exemple: CAS 50-78-2 -> CHEBI:15365 (Aspirine)
```

### UniChem (Cross-referencing)

```python
# Format: CHEMBL_ID <TAB> PubChem_CID
# src1src22.txt: PubChem <-> ChEMBL
# src1src7.txt: PubChem <-> ChEBI

with open('tools/opendata/unichem/src1src22.txt') as f:
    next(f)  # Skip header
    for line in f:
        chembl_id, pubchem_cid = line.strip().split('\t')
        # CHEMBL3989852 -> 134129865
```

## Colonnes d'enrichissement (schema)

```sql
-- Identifiants externes
inchikey TEXT,              -- Cle InChI (identifiant structure)
pubchem_cid INTEGER,        -- PubChem Compound ID
chembl_id TEXT,             -- ChEMBL ID
chebi_id TEXT,              -- ChEBI ID

-- Issue de la passe d'enrichissement pubchem_local (PAS la validite du CAS)
cas_validated INTEGER DEFAULT 0,  -- 1=enrichi, -1=echec, 0=non traite
cas_confidence REAL,              -- 1.0 / 0.5 / 0.0 seulement : un drapeau, pas un score

-- Validation SDS
sds_validated INTEGER DEFAULT 0,  -- 0=non verifie, 1=correspond, -1=mismatch
sds_mismatch_reason TEXT,         -- ex: "name_mismatch", "file_not_found"

-- Enrichissement
enrichment_source TEXT,           -- ex: "pubchem_local,chebi"
enrichment_date TEXT,             -- Date ISO
ghs_source TEXT                   -- "sds_validated" ou "pubchem"
```
