# Cartographie du processus — Gestion d'inventaire chimique

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv` ;
> celles du pipeline OCR (`main.py`, `INBOX/`, `DONE/`...) depuis `tools/ocr_pipeline/`. Voir `../../tools/README.md`.

| Champ | Valeur |
|-------|--------|
| **Intitulé** | Gestion de l'inventaire des produits chimiques |
| **Pilote** | Responsable du laboratoire |
| **Finalité** | Maintenir un inventaire exhaustif, validé et traçable des produits chimiques du laboratoire |
| **Domaine d'application** | Tous les produits chimiques présents dans les locaux de recherche |
| **Parties prenantes** | Chercheurs, techniciens, responsable sécurité, auditeur qualité |
| **Date de mise en production** | Février 2026 |

---

## 1. Diagramme de flux

```
                    ┌─────────────┐
                    │  PHOTO DU   │  Entrée : image d'étiquette
                    │  PRODUIT    │  (smartphone, scanner)
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │   INBOX/    │  Répertoire de dépôt
                    └──────┬──────┘
                           │
              ┌────────────▼────────────┐
              │  BOUCLE 1 : INGESTION   │
              │                         │
              │  1. Calcul SHA256       │◄── Contrôle : intégrité
              │  2. Vérif. doublon      │◄── Contrôle : déduplication
              │  3. Génération ID       │    (YYYYMMDD_HHMMSS_hash8)
              │  4. Déplacement         │
              └────────────┬────────────┘
                           │
                    ┌──────▼──────┐
                    │  PROCESS/   │  Statut : pending → processing
                    └──────┬──────┘
                           │
              ┌────────────▼────────────┐
              │  BOUCLE 2 : TRAITEMENT  │
              │                         │
              │  5. OCR (LM Studio)     │◄── Extraction texte
              │     Statut : ocr_done   │
              │                         │
              │  6. Structuration LLM   │◄── JSON structuré
              │     Statut : structured │
              │                         │
              │  7. Validation PubChem  │◄── Contrôle : CAS checksum
              │     Statut : validated  │    + vérif. API PubChem
              │                         │
              │  8. Scoring qualité     │◄── Contrôle : data_quality
              │     Statut : completed  │    (HIGH/MEDIUM/LOW)
              └────────┬────────┬───────┘
                       │        │
              ┌────────▼──┐ ┌──▼────────┐
              │   DONE/   │ │  ERROR/   │  Non-conformité
              │  (succès) │ │  (échec)  │  isolée
              └────────┬──┘ └───────────┘
                       │
              ┌────────▼────────────────┐
              │  ENRICHISSEMENT CONTINU  │
              │                         │
              │  9. FDS (download auto) │◄── Fisher Scientific
              │  10. H/P depuis FDS     │◄── Section 2 des PDF
              │  11. PubChem GHS        │◄── API PubChem
              │  12. Bases locales      │◄── ChEMBL, ChEBI, UniChem
              │  13. Hints/Stockage LLM │◄── Génération automatique
              └────────┬────────────────┘
                       │
              ┌────────▼────────────────┐
              │    SORTIE                │
              │                         │
              │  inventory.sqlite       │  Base de référence
              │  inventory.csv          │  Export structuré
              │  Serveur web (FastAPI)  │  Consultation/édition
              └─────────────────────────┘
```

---

## 2. Description des étapes

### Boucle 1 — Ingestion

| Étape | Entrée | Traitement | Sortie | Contrôle |
|-------|--------|------------|--------|----------|
| 1. Hash SHA256 | Image brute | Calcul de l'empreinte cryptographique | Hash unique | Intégrité vérifiable |
| 2. Déduplication | Hash | Comparaison avec `image_registry.image_hash` | Doublon détecté ou nouveau | Aucun doublon en base |
| 3. ID unique | Horodatage + hash | Format `YYYYMMDD_HHMMSS_hash8` | Identifiant traçable | Unicité garantie (PK) |
| 4. Classement | Image acceptée | Déplacement INBOX → PROCESS | Image en attente | Statut = `pending` |

### Boucle 2 — Traitement

| Étape | Entrée | Traitement | Sortie | Contrôle |
|-------|--------|------------|--------|----------|
| 5. OCR | Image dans PROCESS/ | Reconnaissance via modèle de vision (LM Studio) | Texte brut | Cache dans `ocr_results` |
| 6. Structuration | Texte brut | Extraction JSON (CAS, nom, H/P, pictogrammes) | JSON structuré | Cache dans `structured_results` |
| 7. Validation | JSON + CAS | Checksum CAS + recherche PubChem (3 niveaux) | Données enrichies | cache PubChem (`cas_validated` n'est plus alimentée depuis le 2026-03-02) |
| 8. Scoring | Données complètes | Évaluation `data_quality` (HIGH/MEDIUM/LOW) | Score qualité | Basé sur validation + structuration |

### Enrichissement continu

| Étape | Source | Méthode | Données ajoutées |
|-------|--------|---------|-----------------|
| 9. FDS | Fisher Scientific | Playwright (headless browser) | PDF FDS liée au CAS |
| 10. H/P depuis FDS | PDF Section 2 | Extraction regex multi-format | `hazard_statements_text`, `precautionary_statements_text` |
| 11. PubChem GHS | API PubChem | REST + cache SQLite | Pictogrammes, H/P, signal words |
| 12. Bases locales | ChEMBL, ChEBI (~35 GB) | Requêtes SQLite locales | InChIKey, ChEMBL ID, ChEBI ID |
| 13. Hints/Stockage | Codes H/P | LLM (génération) | `hint`, `storage` |

---

## 3. Points de contrôle qualité

| Point de contrôle | Étape | Mécanisme | Critère d'acceptation |
|-------------------|-------|-----------|----------------------|
| **Intégrité** | Ingestion | SHA256 | Hash calculé et stocké |
| **Unicité** | Ingestion | Recherche doublon par hash | Aucun doublon accepté |
| **Format CAS** | Validation | Checksum modulo 10 | Dernier chiffre = Σ(digit × position) mod 10 |
| **Existence CAS** | Validation | API PubChem (3 niveaux) | CAS retrouvé dans PubChem |
| **Qualité données** | Scoring | `compute_data_quality()` | HIGH si LLM + PubChem validé |
| **Âge FDS** | Audit FDS | `tools/audit/audit_sds_age.py` | < 5 ans = conforme |
| **Traçabilité éditions** | Exploitation | `edit_log` (JSON diff + IP + timestamp) | Toute modification tracée |
| **Sauvegarde** | Exploitation | Backup quotidien + rotation (7 jours) | Backup créé avant chaque édition |

---

## 4. Indicateurs de performance (KPI)

| # | Indicateur | Source de données | Formule | Cible | Fréquence | Chapitre ISO |
|---|-----------|-------------------|---------|-------|-----------|-------------|
| 1 | Taux de validation CAS | `tools/audit/audit_cas_quality.py` (recalcul format + clé de contrôle) | `valides / total × 100` | > 90% | Mensuelle | 8.5.2 |
| 2 | Taux de FDS à jour | `inventory.sds_age_status` | `current / (current + outdated) × 100` | > 80% | Trimestrielle | 7.5.3 |
| 3 | Couverture H/P | `inventory.hazard_statements` | `non-vides / total × 100` | > 80% | Mensuelle | 8.1 |
| 4 | Couverture pictogrammes | `inventory.pictograms` | `non-vides / total × 100` | > 70% | Mensuelle | 8.1 |

> **Indicateur 1 — ne pas lire `inventory.cas_validated`.** Cette colonne n'enregistre pas
> la validite d'un CAS mais l'issue de la passe d'enrichissement `pubchem_local` du
> 2026-03-02, et plus aucun code du depot ne l'ecrit : elle est figee et vieillit. Relevee
> telle quelle, elle donne 56 % alors que le taux reel de CAS valides est de **68 %**
> (1758 / 2568 au 2026-08-09). Le releve mensuel doit passer par `tools/audit/audit_cas_quality.py`,
> qui recalcule format et cle de controle a chaque execution. Detail et mesures :
> `docs/database-enrichment.md`, section « Ce que `cas_validated` signifie reellement ».
| 5 | Taux d'erreur pipeline | `image_registry.status` | `error / total × 100` | < 10% | Par campagne | 8.7 |
| 6 | Utilisateurs actifs | `metrics_ips` | IPs uniques/mois | Suivi tendance | Mensuelle | 9.1 |
| 7 | Délai de traitement | `image_registry` | `processed_at - created_at` | < 5 min | Par campagne | 8.1 |

### Extraction des KPI

Les indicateurs sont calculables automatiquement via `tools/audit/audit_evidence.py` :

```bash
tools/.venv/Scripts/python tools/audit/audit_evidence.py --format both --inventory-db 260304/server_display/inventory.sqlite
```

---

## 5. Gestion des non-conformités

| Type | Détection | Traitement | Enregistrement |
|------|-----------|------------|---------------|
| Image non lisible | OCR échoue | Déplacement vers `ERROR/` | `image_registry.error_message` |
| CAS invalide | `tools/audit/audit_cas_quality.py` (format + clé de contrôle) | Correction via `tools/enrich/apply_cas_repairs.py` ou l'UI d'édition | `edit_log` (valeur d'origine conservée) |
| FDS obsolète | `tools/audit/audit_sds_age.py` | Téléchargement FDS récente | `sds_age_status = 'outdated'` |
| Doublon | SHA256 match | Rejet à l'ingestion | Image non importée (log) |
| Incohérence FDS/inventaire | Comparaison H/P | `sds_validated = -1` | `sds_mismatch_reason` en base |

---

## 6. Interactions avec d'autres processus

| Processus lié | Interface | Direction |
|--------------|-----------|-----------|
| **Approvisionnement** | Ajout produit → photo étiquette → INBOX | Entrée |
| **Sécurité laboratoire** | Consultation inventaire + FDS + pictogrammes | Sortie |
| **Réglementation ICPE** | Agrégation par lieu et catégorie de danger | Sortie |
| **Formation** | Accès aux fiches produits et H/P | Sortie |
| **Élimination déchets** | Identification produits par CAS/H/P | Sortie |

---

## 7. Ressources et infrastructure

| Ressource | Description |
|-----------|-------------|
| **Serveur LM Studio** | Modèle de vision pour OCR (endpoint local) |
| **API PubChem** | Validation CAS et enrichissement GHS (gratuit, 5 req/s) |
| **Bases locales** | ChEMBL (~28 GB), ChEBI (~1.2 GB), UniChem |
| **Serveur FastAPI** | Interface web consultation/édition (auth, rate limiting, métriques) |
| **SQLite** | 3 bases : `inventory.sqlite`, `ocr_results.sqlite`, `metrics.sqlite` |
| **Playwright** | Téléchargement automatisé de FDS (Fisher Scientific) |

---

## 8. Historique des révisions

| Version | Date | Modification |
|---------|------|-------------|
| 1.0 | 2026-04-13 | Création initiale pour audit ISO 9001 |
