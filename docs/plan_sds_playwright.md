# Plan de Developpement : SDS Browser Automation

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv`. Voir `../../tools/README.md`.

> **Objectif** : Telecharger des SDS a jour depuis les sites fabricants en utilisant Playwright
> **Date debut** : 2026-03-09
> **Date MAJ** : 2026-03-10
> **Statut** : ✅ OPERATIONNEL - Fisher Scientific fonctionne

## Resume Executif

| Source | Statut | SDS disponibles | Date revision |
|--------|--------|-----------------|---------------|
| **Fisher Scientific** | ✅ **FONCTIONNE** | 41+ par CAS | Decembre 2025 |
| Carl Roth | ⚠️ Limite | Variable | 2025 |
| Sigma-Aldrich | ❌ Bloque | - | - |
| Merck | ⏸️ TODO | - | - |

**Commande rapide :**
```bash
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --sds-dir SDS
```

---

## Contexte

Les sources gratuites (ChemBlink) ne fournissent que des SDS de 2015-2018. Les sites fabricants modernes (Sigma-Aldrich, Merck, Carl Roth) bloquent l'acces automatise classique (curl/requests) mais restent accessibles via un vrai navigateur.

**Mise a jour 2026-03-10:** Fisher Scientific fonctionne et fournit des SDS recentes (decembre 2025).

## Architecture Implementee

```
┌─────────────────────────────────────────────────────────────────┐
│                    download_sds_browser.py                       │
├─────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────┐│
│  │   Fisher    │  │ SigmaAldrich│  │  CarlRoth   │  │  Merck  ││
│  │  (WORKING)  │  │  (blocked)  │  │(time limit) │  │ (TODO)  ││
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └────┬────┘│
│         │                │                │               │     │
│         └────────────────┴────────────────┴───────────────┘     │
│                          │                                      │
│                          ▼                                      │
│              ┌───────────────────────┐                          │
│              │   Playwright Browser  │                          │
│              │   (Chromium headless) │                          │
│              └───────────────────────┘                          │
└─────────────────────────────────────────────────────────────────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  SDS/*.pdf   │
                    └──────────────┘
```

## Phases de Developpement

### Phase 1 : Infrastructure (COMPLETE)

**Objectif** : Mettre en place l'environnement Playwright

**Taches** :
- [x] Installer Playwright dans le venv
- [x] Creer la structure du module `tools/sds/download_sds_browser.py`
- [x] Implementer la classe de base `SDSBrowserDownloader`
- [x] Configurer le navigateur headless avec user-agent realiste
- [x] Ajouter gestion des cookies/consent banners

### Phase 1b : Fisher Scientific Adapter (COMPLETE)

**Objectif** : Adapter fonctionnel pour Fisher Scientific

**Taches** :
- [x] Analyser la structure du site Fisher
- [x] Implementer `FisherScientificAdapter`
- [x] Gerer le formulaire SDS search (`msdsSearchForm`)
- [x] Gerer le telechargement via `/store/msds`
- [x] Tester avec plusieurs CAS

**Resultats tests (2026-03-10):**
| CAS | Produit | Date SDS | Status |
|-----|---------|----------|--------|
| 64-17-5 | Ethanol | 2025-12-18 | CURRENT |
| 67-64-1 | Acetone | 2025-12-22 | CURRENT |
| 7732-18-5 | Water | 2025-12-18 | CURRENT |
| 50-00-0 | Formaldehyde | 2025-12-18 | CURRENT |

**Fichiers** :
```
download_sds_browser.py      # Script principal
requirements-browser.txt     # Dependances Playwright
```

**Installation** :
```bash
# Dans le venv existant
tools/.venv/Scripts/python -m pip install -r tools/requirements.txt
tools/.venv/Scripts/python -m playwright install chromium
```

**Code base** :
```python
from playwright.sync_api import sync_playwright, Page, Browser
import time
import random

class SDSBrowserDownloader:
    def __init__(self, headless: bool = True):
        self.headless = headless
        self.browser: Browser = None
        self.page: Page = None

    def __enter__(self):
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=self.headless)
        self.context = self.browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            viewport={"width": 1920, "height": 1080}
        )
        self.page = self.context.new_page()
        return self

    def __exit__(self, *args):
        self.browser.close()
        self.playwright.stop()

    def random_delay(self, min_sec=1, max_sec=3):
        """Delai aleatoire pour simuler comportement humain"""
        time.sleep(random.uniform(min_sec, max_sec))
```

---

### Phase 2 : Adapter Sigma-Aldrich (BLOQUE)

**Statut** : ❌ Non viable - protection anti-bot trop agressive

**Probleme rencontre** :
- Erreur HTTP/2 protocol error lors de l'acces
- Cloudflare/bot detection active
- Meme avec Playwright headless=false, la page ne charge pas

**Tentatives effectuees** :
- [x] Navigation standard avec Playwright
- [x] User-Agent rotation
- [x] Delais humains

**Conclusion** : Sigma-Aldrich necessite probablement :
- Proxy residentiel rotatif
- Empreinte navigateur avancee (Puppeteer stealth)
- Ou simplement : utiliser Fisher Scientific a la place

---

### Phase 3 : Adapter Merck (TODO - PRIORITE BASSE)

**Statut** : Non implemente (Fisher suffit pour l'instant)

**Analyse du site** :
- URL recherche : `https://www.merckmillipore.com/FR/fr/search/{CAS}`
- SDS accessible via icone document sur la fiche produit
- Format URL SDS : `/ShowDocument-File?ProductSKU=...&DocumentType=MSD`

**Workflow** :
1. Recherche par CAS
2. Selection du produit
3. Acces a la fiche produit
4. Telechargement SDS depuis l'icone document

**Taches** :
- [ ] Implementer `MerckAdapter`
- [ ] Gerer la recherche multi-resultats
- [ ] Parser la fiche produit
- [ ] Telecharger le PDF

---

### Phase 4 : Adapter Carl Roth (IMPLEMENTE - LIMITE)

**Statut** : ⚠️ Implemente mais limite aux heures 18:00-04:00 UTC

**Implementation** :
- [x] `CarlRothAdapter` dans `tools/sds/download_sds_browser.py`
- [x] Verification fenetre horaire (18:00-04:00 UTC)
- [x] Crawl-delay 10s (robots.txt)
- [ ] Tests en conditions reelles (hors fenetre horaire actuellement)

**Analyse du site** :
- robots.txt : Crawl-delay 10s, fenetre 18:00-04:00 UTC
- URL recherche : `https://www.carlroth.com/com/en/search?query={CAS}`
- SDS sur la page produit, section "Documents"

**Note** : Utilisable comme backup de Fisher Scientific la nuit.

---

### Phase 5 : Integration et CLI (COMPLETE)

**Statut** : ✅ Implemente

**Taches** :
- [x] CLI avec argparse (--cas, --db, --source, --limit, etc.)
- [x] Mode batch depuis inventory.sqlite (--outdated-only)
- [x] Comparaison dates (extraction depuis PDF)
- [x] Rapport console (CURRENT/OUTDATED)
- [x] Mode dry-run (--dry-run)

**Usage final** :
```bash
# Un seul CAS
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --sds-dir SDS

# Batch depuis inventaire (SDS obsoletes)
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --db 260304/server_display/inventory.sqlite --outdated-only --limit 50

# Sources specifiques
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --source sigma-aldrich

# Mode debug (navigateur visible)
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --cas 64-17-5 --no-headless

# Dry-run
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --db 260304/server_display/inventory.sqlite --dry-run
```

---

### Phase 6 : Robustesse et anti-detection (PARTIEL)

**Statut** : Partiellement implemente

**Techniques anti-detection implementees** :
- [x] Rotation User-Agent (liste de 4 agents)
- [x] Delais aleatoires entre actions (`random_delay`, `human_delay`)
- [x] Simulation mouvements souris (`random_mouse_move`)
- [x] Detection des captchas (`detect_captcha`)
- [ ] Retry avec backoff exponentiel (a faire si necessaire)

**Gestion d'erreurs implementee** :
- [x] Timeout configurable (30s par defaut)
- [x] Fallback vers source suivante (Fisher -> Carl Roth -> Sigma)
- [x] Messages d'erreur detailles dans SDSResult
- [ ] Retry automatique (non necessaire pour Fisher)

---

## Bilan Final

| Phase | Description | Statut | Notes |
|-------|-------------|--------|-------|
| 1 | Infrastructure Playwright | ✅ COMPLETE | ~2h |
| 1b | Adapter Fisher Scientific | ✅ COMPLETE | ~3h - **FONCTIONNE** |
| 2 | Adapter Sigma-Aldrich | ❌ BLOQUE | Anti-bot trop agressif |
| 3 | Adapter Merck | ⏸️ TODO | Priorite basse |
| 4 | Adapter Carl Roth | ⚠️ LIMITE | 18:00-04:00 UTC |
| 5 | Integration CLI | ✅ COMPLETE | Inclus dans Phase 1 |
| 6 | Robustesse | ✅ PARTIEL | Suffisant pour Fisher |

**Effort reel** : ~5h (vs 11-15h estimes)
**Resultat** : Fisher Scientific suffit pour les besoins actuels

---

## Risques Identifies

| Risque | Impact | Statut |
|--------|--------|--------|
| Sites changent leur structure | Eleve | A surveiller |
| Detection/blocage IP | Moyen | Non observe avec Fisher |
| Captchas | Moyen | Non observe avec Fisher |
| Fisher change son site | Eleve | Plan B: Carl Roth la nuit |

---

## Criteres de Succes - EVALUATION

1. ✅ **Fonctionnel** : Telecharge SDS depuis Fisher (41+ resultats par CAS)
2. ✅ **Respectueux** : Crawl-delay 3s, consent banner gere
3. ✅ **Fiable** : 100% succes sur les tests (6/6 CAS)
4. ✅ **Comparable** : Extraction date revision, flag CURRENT/OUTDATED
5. ✅ **Documenté** : CLAUDE.md mis a jour

---

## Installation

```bash
# Installer Playwright
tools/.venv/Scripts/python -m pip install -r tools/requirements.txt
tools/.venv/Scripts/python -m playwright install chromium

# Installer dependances systeme (WSL/Linux)
sudo apt-get install -y libnss3 libnspr4 libatk1.0-0 libatk-bridge2.0-0 \
    libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 \
    libxfixes3 libxrandr2 libgbm1 libasound2t64
```

---

## Prochaines Etapes (Optionnelles)

1. **Telechargement massif** : Lancer sur les ~300 SDS obsoletes
2. **Script de comparaison** : Comparer SDSMAJ/ vs SDS/ avant remplacement
3. **Adapter Carl Roth** : Pour diversifier les sources (si Fisher bloque)
4. **Monitoring** : Detecter si Fisher change son site

---

## Notes Techniques

### Playwright vs Selenium

| Critere | Playwright | Selenium |
|---------|------------|----------|
| Performance | Meilleure | Correcte |
| API | Moderne, async | Classique |
| Auto-wait | Oui | Manuel |
| Installation | Simple | WebDriver requis |
| Maintenance | Active | Active |

**Choix** : Playwright pour sa simplicite et ses fonctionnalites modernes.

### Headless vs Headed

- **Headless** : Production, plus rapide, pas d'affichage
- **Headed** : Debug, voir ce qui se passe, captchas manuels

### Parallelisation

- **Deconseille** pour un meme site (detection)
- **Possible** entre sites differents (1 browser par site)
- **Rate limit** : Max 1 requete/10s par site
