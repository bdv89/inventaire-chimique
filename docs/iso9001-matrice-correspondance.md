# Matrice de correspondance ISO 9001:2015

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv` ;
> celles du pipeline OCR (`main.py`, `INBOX/`, `DONE/`...) depuis `tools/ocr_pipeline/`. Voir `../../tools/README.md`.

> Projet : Gestion d'inventaire des produits chimiques
> Date : 2026-04-13

Cette matrice établit la correspondance entre les exigences ISO 9001:2015 et les mécanismes implémentés dans le système.

---

## Chapitres applicables

### 4 — Contexte de l'organisme

| Clause | Exigence | Mécanisme implémenté | Preuve / Enregistrement |
|--------|----------|---------------------|------------------------|
| 4.4 | Approche processus : déterminer les processus, leurs séquences et interactions | Pipeline en 2 boucles avec 7 statuts séquentiels (`pending` → `completed`) | `docs/iso9001-cartographie-processus.md`, `image_registry.status` |
| 4.4.1 | Entrées/sorties, critères, ressources, responsabilités | Entrées : images INBOX/ ; Sorties : `inventory.sqlite` + CSV ; Critères : validation CAS + scoring qualité | Cartographie processus, sections 2-4 |

### 7 — Support

| Clause | Exigence | Mécanisme implémenté | Preuve / Enregistrement |
|--------|----------|---------------------|------------------------|
| 7.1.5 | Ressources pour la surveillance et la mesure | Validation CAS par checksum + API PubChem (source faisant autorité) ; Audit FDS par extraction de dates de révision | `pubchem_cache` (résultats horodatés), `tools/audit/audit_sds_age.py` (rapport daté), `tools/audit/audit_ocr_quality.py` (concordance mesurée) |
| 7.1.6 | Connaissances organisationnelles | Bases locales ChEMBL/ChEBI (~63 Go, `tools/opendata/`) ; Cache PubChem ; FDS archivées | `tools/opendata/`, `pubchem_cache`, `server_display/SDS/` |
| 7.2 | Compétences | Documentation des modes opératoires | `docs/procedure-utilisation.md` |
| 7.5.1 | Informations documentées — généralités | Documentation technique complète (7 documents dans `docs/`) | `docs/`, `CLAUDE.md` |
| 7.5.2 | Création et mise à jour | Documents versionnés dans Git ; Rapport daté horodaté | Historique Git, `audit_evidence_YYYYMMDD.json` |
| 7.5.3 | Maîtrise des informations documentées | Backup quotidien avec rotation (7 jours) ; Soft delete (récupération possible) ; Contrôle d'accès lecture/écriture | `server_display/backups/`, `inventory.deleted_at`, `docs/politique-acces.md` |

### 8 — Réalisation des activités opérationnelles

| Clause | Exigence | Mécanisme implémenté | Preuve / Enregistrement |
|--------|----------|---------------------|------------------------|
| 8.1 | Planification et maîtrise opérationnelles | Pipeline reproductible avec paramètres contrôlés (timeout, modèle, seuils) ; Critères d'acceptation : CAS valide + data_quality | `main.py` (arguments CLI documentés), `compute_data_quality()` |
| 8.5.1 | Maîtrise de la production | Conditions maîtrisées : endpoint LM Studio configuré, modèle OCR versionné, prompts fixes | Configuration CLI (`--api-url`, `--model`, `--timeout`) |
| 8.5.2 | Identification et traçabilité | Identifiant unique horodaté (`YYYYMMDD_HHMMSS_hash8`) ; Identifiants chimiques multiples : CAS, InChIKey, PubChem CID, ChEMBL ID, ChEBI ID | `image_registry.unique_id`, colonnes `cas_numbers`, `inchikey`, `pubchem_cid`, `chembl_id`, `chebi_id` |
| 8.7 | Maîtrise des éléments de sortie non conformes | Isolation des erreurs dans `ERROR/` ; Détection des CAS non conformes par `tools/audit/audit_cas_quality.py` ; correction tracée dans `edit_log` | Dossier `ERROR/`, `image_registry.error_message`, `inventory.edit_log`, rapport `audit_cas_quality_*.txt` |

### 9 — Évaluation des performances

| Clause | Exigence | Mécanisme implémenté | Preuve / Enregistrement |
|--------|----------|---------------------|------------------------|
| 9.1.1 | Surveillance, mesure, analyse — généralités | 7 KPIs définis (validation CAS, couverture H/P, FDS à jour, erreurs, utilisateurs) | `docs/iso9001-cartographie-processus.md` section 4 |
| 9.1.2 | Satisfaction du client | Métriques d'utilisation : requêtes/jour, recherches, accès FDS, IPs uniques | `metrics.sqlite` (4 tables), endpoints `/api/metrics/*` |
| 9.1.3 | Analyse et évaluation | Script d'extraction automatique des indicateurs | `tools/audit/audit_evidence.py` (rapport JSON + texte) |
| 9.3 | Revue de direction | Rapport d'audit complet avec volumétrie, qualité, couverture, activité, backups | `audit_evidence_YYYYMMDD.json` |

### 10 — Amélioration

| Clause | Exigence | Mécanisme implémenté | Preuve / Enregistrement |
|--------|----------|---------------------|------------------------|
| 10.1 | Amélioration — généralités | Enrichissement progressif : OCR → PubChem → FDS → bases locales → LLM | `enrichment_source` (traçabilité des sources), historique Git |
| 10.2 | Non-conformité et action corrective | Analyse des erreurs OCR (`top_errors` dans rapport) ; Retraitement possible (`--force`) ; Audit FDS obsolètes + remplacement automatisé | `tools/audit/audit_evidence.py` section 8, `download_sds_browser.py --outdated-only` |
| 10.3 | Amélioration continue | Évolution documentée : inventaire manuel → OCR automatisé → validation croisée → enrichissement multi-sources | Historique Git, documentation `docs/` |

---

## Synthèse de couverture

| Chapitre ISO | Clauses couvertes | Niveau de maturité |
|-------------|-------------------|-------------------|
| 4 — Contexte | 4.4, 4.4.1 | Solide — processus formalisé et documenté |
| 7 — Support | 7.1.5, 7.1.6, 7.2, 7.5.1-3 | Bon — traçabilité complète, documentation à consolider |
| 8 — Réalisation | 8.1, 8.5.1-2, 8.7 | Solide — pipeline reproductible, NC isolées |
| 9 — Évaluation | 9.1.1-3, 9.3 | Bon — métriques en place, KPIs définis |
| 10 — Amélioration | 10.1-3 | Solide — enrichissement continu démontrable |

---

## Clauses non applicables

| Clause | Raison d'exclusion |
|--------|-------------------|
| 5 — Leadership | Concerne la direction de l'organisme, pas ce processus spécifique |
| 6 — Planification | Gestion des risques et opportunités au niveau organisme |
| 7.3 — Sensibilisation | Couvert au niveau organisme (formation sécurité labo) |
| 7.4 — Communication | Couvert par l'interface web (serveur FastAPI) comme canal de communication |
| 8.2-8.4 | Exigences produits/services et prestataires externes — hors périmètre |
| 8.6 | Libération des produits — le scoring `data_quality` en tient lieu |
| 9.2 — Audit interne | Ce document sert de support à l'audit |
