# CLAUDE.md

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv`. Voir `../tools/README.md`.

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview
Serveur web d'inventaire chimique (FastAPI + SQLite) : recherche, saisie et modification des
flacons, recapitulatif ICPE, stock par produit, impression d'etiquettes et de QR d'armoires,
metriques d'usage, acces MCP en lecture seule.

**Gestion automatique du CAS :** CAS verifie par checksum a la saisie, FDS reliee
automatiquement par CAS (`_sds_for_cas`), creation a partir d'un modele (nom, CAS) existant
(`/api/suggest`). L'enrichissement GHS (pictogrammes, phrases H/P) depuis le CAS se fait par
les outils de `../tools/enrich/`.

## Colonnes de l'inventaire (notes)

- `place` : emplacement pour le recapitulatif ICPE (SMPC/Galvano, Sol-gel, Chips).

> **Une ligne ne veut pas dire la meme chose selon l'emplacement.** Depuis le recomptage du
> 2026-08-07, `galvano` est compte **au flacon** : 478 lignes pour ~320 produits, soit 1,5
> ligne par produit. Les autres emplacements restent proches d'une ligne par produit (solgel
> 1,14 · SMPC 1,05 · chips 1,04). Consequence : les compteurs de l'UI et le « N lignes » du
> selecteur de modele ne sont **pas comparables** d'un emplacement a l'autre tant que les
> autres n'ont pas ete recomptes de la meme facon. Import fait par
> `scripts/import_place_csv.py` (voir plus bas).
- `code_produit` : code interne de l'Excel SMPC (ex: LC416, B2). Depuis le 2026-09-30, aligne
  ligne a ligne sur l'Excel par `tools/enrich/sync_smpc_xlsx.py` (voir `docs/server-operation.md`,
  « Mise a jour SMPC »). Hors SMPC (galvano, solgel…), des codes poses en fevrier par
  correspondance de CAS subsistent et ne sont pas fiables.
- `hint` : notes/indices (texte libre, colonne optionnelle via toggle).
- `storage` : conditions de stockage (texte libre, colonne optionnelle via toggle).
- `reference_person` : personne(s) de reference (texte libre). Colonne DB ajoutee via `ALTER TABLE` (script `scripts/add_ref_project_columns.py`).
- `project_name` : nom de projet (texte libre). Meme provenance que `reference_person`.

## Server Display (this directory)

> **CONVENTION — chemins relatifs (reverse-proxy).** L'app est servie en prod sous
> le sous-chemin nginx `http://<serveur>/inventory/`. Tous les chemins du front-end
> (HTML `href`/`src`, `fetch(...)`, `img.src`) ET les URLs renvoyees par le backend
> (ex. `sds_url` dans `app/routes/search.py`) doivent etre **relatifs** (sans `/`
> initial). Un chemin absolu casse l'acces via le proxy. Voir
> `docs/server-operation.md` (Option 3).

**Fichiers principaux:**
- `app/`: **FastAPI server (recommande)** - async, meilleures performances
- `run.py`: Point d'entree FastAPI avec arguments CLI
- `server.py`: Serveur legacy (ThreadingHTTPServer)
- `static/app.js`: Frontend affichage (recherche, tri, rendu tableau)
- `static/edit.js`: Frontend edition (modal, auth, CRUD)
- `inventory.sqlite`: Base de donnees inventory (source de verite pour le serveur)
- `inventory.csv`: CSV source pour migration (~2400 lignes)

**Installation FastAPI:**
```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements-server.txt
```

**Lancer le serveur FastAPI (recommande):**
```powershell
# Lancement standard (lecture publique + edition ouverte)
.\venv\Scripts\python run.py --db inventory.sqlite

# Production (4 workers)
.\venv\Scripts\python run.py --db inventory.sqlite --workers 4

# Ou directement avec uvicorn
.\venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
```

**Lancer le serveur legacy (deprecated — reference/backup uniquement, prod = run.py):**
```powershell
python server.py --db inventory.sqlite --edit-password "test123"
```

**Mise a jour d'un emplacement depuis un CSV de recomptage (`scripts/import_place_csv.py`) :**

```powershell
# Toujours en dry-run d'abord : le rapport liste nominativement ce qui sort de l'inventaire
.\venv\Scripts\python scripts\import_place_csv.py --csv "..\place\galvano\...csv" `
    --db inventory.sqlite --place galvano --expect-sha256 e33d9bb2 --dry-run
```

Deux pieges que le script traite et qu'il ne faut pas refaire a la main :

- **Le CSV compte les produits, pas les flacons.** La colonne `exemplaires totaux` porte le
  nombre d'individus : une ligne a 4 exemplaires doit produire 4 lignes. Une case **vide**
  vaut zero (produit connu, plus de stock) : la ligne n'est pas importee mais elle est
  listee dans le rapport, parce que c'est une sortie d'inventaire qu'un humain doit relire.
- **Le CSV est pauvre, la base est riche.** Cinq colonnes contre les phrases H/P,
  pictogrammes, FDS et identifiants PubChem des lignes remplacees. Le script reconstruit un
  index d'enrichissement **avant** la suppression (CAS puis nom, sur toute la base — un
  produit galvano peut deja etre enrichi sous solgel) et le reinjecte. Sur galvano :
  336 lignes sur 478 ont recupere un enrichissement.

Autres points : encodage **cp1252** (pas UTF-8), suppression en **soft-delete** uniquement,
sauvegarde `backup_db.py` obligatoire avant ecriture, journal `edit_log` alimente, et
reindexation FTS par `INSERT INTO inventory_fts(inventory_fts) VALUES('rebuild')` — l'index
est en contenu externe, une reconstruction globale est plus sure qu'une synchronisation
ligne a ligne apres un import en masse. `--expect-sha256` refuse un CSV different de celui
analyse : le fichier galvano a ete corrige en cours d'analyse, divisant le total par deux.

**Migration CSV -> SQLite:**
```powershell
# IMPORTANT: depuis server_display/, utiliser le CSV local
python scripts/migrate_csv_to_sqlite.py --csv inventory.csv --db inventory.sqlite
```

> **Securite (prod intranet <serveur>) :** transport en **HTTP assume** (pas de TLS, aligne IT),
> lecture **publique** et **ecriture ouverte** (creation/modif/suppression/upload sans mot de passe,
> choix metier intranet). Garde-fous : rate-limit, journal d'audit `edit_log`, soft-delete, backups.
> Details et risques acceptes dans `docs/server-operation.md` (section « Decisions de deploiement »).

**Arguments serveur:**
| Argument | Default | Description |
|----------|---------|-------------|
| `--db` | inventory.sqlite | Base de donnees |
| `--edit-password` | (vide) | Sans effet : edition ouverte (voir note securite ci-dessus) |
| `--backup-dir` | backups | **Sans effet** depuis le 2026-08-07 |
| `--backup-keep` | 7 | **Sans effet** depuis le 2026-08-07 |

> **Les sauvegardes n'appartiennent qu'a `backup_db.py`** (tache planifiee
> `InventoryBackup`, 12:30 et 19:00, 14 copies locales / 30 hors-machine). Le serveur
> n'ecrit plus rien dans `backups/` : `ensure_daily_backup`, qui copiait la base **a
> chaud** a la premiere ecriture de la journee, a ete retiree le 2026-08-07 — copie
> incoherente possible en mode WAL, declenchement dependant du trafic, et surtout une
> retention de 7 qui rognait celle de 14 du script fiable (constate : 14 sauvegardes
> locales tombees a 6 en un declenchement). Detail dans `docs/server-operation.md`.

**API endpoints edition (ouverts, rate-limite 10/min/IP):**
- `GET /api/edit-enabled` - Renvoie toujours `true` (edition ouverte)
- `GET /api/inventory/<rowid>` - Recupere une ligne
- `PUT /api/inventory/<rowid>` - Modifie une ligne
- `POST /api/inventory` - Cree une ligne
- `DELETE /api/inventory/<rowid>` - Supprime une ligne

**Export pour LLM:**
- `GET /api/export?q=<filtre>&format=<txt|json>` - Exporte les noms de produits
- Bouton "Exporter" dans l'interface (bleu)
- Format TXT: un nom par ligne (ideal pour prompt LLM)
- Format JSON: structure complete avec product_name, chemical_name, cas, iupac

**Selecteur de modele a la creation (`GET /api/suggest`, `app/routes/suggest.py`) :**

Le bouton `+` n'ouvre plus le formulaire vierge mais un **selecteur en deux panneaux** :
candidats a gauche, fiche du candidat retenu a droite. On choisit un flacon deja
inventorie, on le reprend, il ne reste que la quantite a saisir. « Fiche vierge »
conserve l'ancien comportement.

Ce ne sont pas des suggestions de saisie au fil de la frappe : c'est un **clonage**.
Quatre decisions structurent le tout, et defaire l'une casse le raisonnement des autres.

- **L'unite proposee est le couple (nom, CAS), pas le CAS.** Le meme CAS sous deux
  noms donne deux modeles, parce que ce qu'on clone est un contenant, pas une
  molecule — « Ethanol absolu » et « Ethanol technique » partagent `64-17-5` et rien
  d'autre. Mesure a l'origine de ce choix : sur les CAS presents au moins deux fois,
  `product_name_complete` diverge sur **266 groupes contre 63 homogenes**. Regrouper
  par CAS seul aurait fusionne des flacons distincts.
- **Les champs securite se deduisent du CAS, pas les champs contenant.** Meme mesure :
  `hazard_statements` est homogene sur **257 groupes et divergent sur 0**, pictogrammes
  254/2, phrases P 314/1, `sds_path` 303/13 — alors que `place` diverge sur 229 groupes
  et `storage`/`hint` sur 315. D'ou la regle de reprise : **tout est copie sauf
  `mass (g)` et `volume (l)`** (constante `NOT_CLONED` dans `edit.js`), et le focus se
  pose sur Masse, seule chose qui reste reellement a saisir.
- **La ligne representative d'un groupe est la mieux remplie, la plus recente a
  egalite.** Sans cette regle, un groupe de 15 lignes peut servir la seule sans
  pictogramme ni FDS. Implementee par `MAX(score * 100000000 + rowid)` : SQLite ramene
  les colonnes de la ligne portant l'unique `max()`, ce qui donne le tri **en une seule
  requete**, sans fonction de fenetrage ni second aller-retour.
- **Source = inventaire local seul.** Ni PubChem, ni `pubchem_cache`, ni reseau : les
  947 CAS distincts deja presents couvrent le cas courant (rachat d'un produit connu,
  ~1,8 ligne par CAS). Consequence assumee : un produit jamais inventorie ne beneficie
  de rien, et les ~737 lignes sans CAS restent trouvables par nom, sans pivot.

**Champ « Nombre d'exemplaires » (creation seulement) :** un flacon = une ligne. Saisir 5
cree **5 lignes distinctes**, chacune modifiable et supprimable seule — jamais une ligne a
masse multipliee, qui ferait compter 1 flacon a la page Stock et interdirait de sortir un
seul exemplaire. C'est la regle deja appliquee par `scripts/import_place_csv.py`
(`exemplaires totaux`, `for i in range(count)`), portee dans l'UI.

Trois points a ne pas defaire :

- **La repetition est faite par le serveur** (`_count` dans le corps du POST), pas par une
  boucle de `fetch`. `POST /api/inventory` est limite a **10 requetes/minute** : boucler
  cote navigateur consommerait la moitie du quota pour 5 flacons, et un 429 laisserait une
  creation **partielle**. Cote serveur, c'est une requete, un seul `commit()`, donc atomique.
- **`MAX_CREATE_COUNT = 20` est valide dans `app/routes/inventory.py`**, pas seulement par
  l'attribut `max` de l'input. L'ecriture etant ouverte sans authentification, un `_count`
  non borne transformerait un POST anonyme en creation massive : c'est le garde-fou du
  dispositif, pas un confort d'ergonomie. Les deux constantes (`edit.js`, `inventory.py`)
  doivent rester alignees.
- **L'input porte l'id `create-count`, hors du schema `field-<cle>`.** `buildForm` et
  `getFormData` iterent tous deux sur `EDITABLE_FIELDS` et nomment les inputs
  `field-<cle>` : ajouter le compteur a cette liste l'enverrait comme **colonne de la table
  `inventory`**. L'id distinct suffit a l'exclure, sans condition a ecrire. Le champ n'est
  rendu que si `currentRowId === null`, donc absent en modification. Il se glisse **juste
  apres Purete** (`COUNT_AFTER`), dans le bloc identite du produit, pour se lire avec Masse
  et Volume — la quantite etant la seule chose qui reste a saisir apres reprise d'un
  modele — et non en fin de formulaire derriere Hint et Storage.

`_count` suit la convention de `_version` : cle meta prefixee `_`, extraite par `pop()`
avant le calcul des colonnes, donc jamais ecrite en base. Elle est en revanche recopiee dans
`edit_log` quand elle depasse 1, pour qu'un lot reste lisible dans l'audit et n'apparaisse
pas comme N creations independantes. Tests : `tests/test_inventory_crud.py`
(`TestCreateMultiple`, 6 cas).

Effet de bord recherche : l'homogeneite des donnees securite progresse **sans mecanisme
de detection de conflit**, chaque clone repartant d'une fiche deja correcte. C'est
pourquoi il n'y a volontairement **ni retro-propagation** (corriger un CAS ne touche pas
les autres lignes du meme CAS — l'ecriture etant ouverte sans auth, une modification en
masse serait difficile a rattraper), **ni resolution de conflit**, **ni modification de
l'edition d'une ligne existante** : le selecteur ne concerne que la creation.

**Fermeture de la modale au clic sur le fond :** `#edit-modal` *est* le fond grise et
`.modal-content` son enfant. Un `click` part vers l'ancetre commun du `mousedown` et du
`mouseup` : une selection de texte commencee dans un champ et relachee hors du cadre
arrivait avec `e.target === modal` et fermait la modale en jetant la saisie (bug signale
« la fenetre d'encodage se ferme tres souvent », corrige le 2026-09-22). Le handler exige
donc que le `mousedown` ait **aussi** eu lieu sur le fond (`pointerDownTarget`). Ne pas
revenir a un simple `e.target === modal`.

Cote requete : `LIKE` echappe (`ESCAPE '\'`, un `%` tape reste un `%`) sur
`product_name_complete`, `cas_numbers`, `code_produit` ; `GROUP BY` nom+CAS ; tri
prefixe puis frequence ; `q` vide renvoie les modeles les plus utilises. Ni FTS ni index
— 2412 lignes ne le justifient pas. Rate-limit 60/min (lecture), pas 10/min qui est
celui de l'ecriture. Tests : `tests/test_suggest.py` (9 cas).

**Mise en page en 5 bandes (`index.html`, `body.app-screen`):**

① `.site-header` identite + navigation entre pages · ② `.controls` agir sur les donnees
(recherche a gauche ; IN/OUT, SDS `+`, `+`, Exporter a droite — le bouton SDS affiche le
compteur de SDS et ouvre l'ajout d'un PDF ; classe `btn-sds`, jamais `upload-btn`, sinon
`upload.js` enverrait aussi le PDF comme video IN/OUT) · ③ `.columns-bar` configurer
l'affichage · ④ `.table-wrap` donnees + tri · ⑤ `.statusbar` compteurs + pagination.

Pleine hauteur : la page ne defile jamais, seul le tableau defile. Trois faits CSS tiennent
cet edifice et ne doivent pas etre depiautes :

- `.table-wrap` doit avoir une **hauteur bornee**. Sans elle, le panneau s'etire sur toute la
  liste, son scrollport ne defile jamais et `position: sticky` sur les `th` **ne s'active
  jamais** (c'etait le cas de l'ancienne UI).
- `body.app-screen .shell` a besoin **a la fois** de `min-width: 0` et d'un `width: 100%`
  explicite : `margin: 0 auto` sur l'axe transversal desactive l'etirement flex.
- `#toggle-row` en media query mobile a besoin de `justify-content: flex-start`. La regle de
  base centre ; des que la rangee deborde, le centrage la pousse hors cadre **des deux
  cotes**, et `scrollLeft` ne pouvant pas etre negatif, les premiers boutons deviennent
  definitivement inatteignables.

`body.app-screen` n'est portee que par `index.html`. `icpe.html`, `stock.html` et
`metrics.html` partagent `styles.css` et gardent un defilement normal.

**Page Stock (`stock.html` + `stock-app.js`, `GET /api/stock`) :**

Une ligne par produit : nombre de flacons, masse totale, volume total, ventilation sur les
quatre emplacements. Repond a « combien en ai-je », ce que la page d'inventaire ne fait pas.

Quatre faits qui tiennent cette page et qu'il ne faut pas defaire :

- **Masse et volume ne s'additionnent jamais.** Les colonnes `mass (g)` et `volume (l)` sont
  mutuellement exclusives (0 ligne sur 2891 porte les deux) et aucune densite n'est stockee.
  D'ou deux totaux separes, et `1,00 kg + 0,50 L` dans une cellule quand un produit melange
  les deux.
- **L'agregation se fait en Python, pas en SQL.** Ces colonnes sont du TEXT contenant des
  coquilles (`100g`, `2 000`, `0,5`, `O.25`) ; `CAST('0,5' AS REAL)` vaut 0.0. On reutilise
  `parse_number` (`app/utils.py`), comme `icpe.py`.
- **Le CAS est valide avant de servir de cle de regroupement** (`normalise_cas`). La colonne
  contient `-`, `/`, `77`, des numeros EC et du texte libre : grouper dessus fusionnerait des
  produits sans rapport. Repli sur le nom pour les ~29 % de lignes sans CAS.
- **Un emplacement inconnu tombe dans « Autre », jamais dans le vide** — contrairement au
  `continue` d'`icpe.py`. Un total qui perd des lignes en silence est pire qu'une colonne
  fourre-tout. La colonne n'apparait que si elle contient quelque chose.

Trois limites sont ecrites **a l'ecran** plutot que tues : masse et volume non additionnables,
comptage `galvano` au flacon (donc non comparable aux autres emplacements), et les 248 flacons
sans quantite. Les fusions de noms sous un meme CAS sont signalees par un badge `+N`.

Contrairement a `icpe.html` et `metrics.html`, cette page charge `theme.js` et suit donc le
mode sombre ; elle n'utilise aucune couleur en dur (`icpe-app.js` pose un `#999` illisible en
sombre — a ne pas reproduire).

**Boutons de visibilite des colonnes (`.stock-columns`) :**

Generes par `renderToggles` dans `stock-app.js` a partir des colonnes calculees — les
colonnes d'emplacement dependant des donnees, les coder en dur dans le HTML les figerait.
Quatre points a ne pas defaire :

- **`Produit` n'a pas de bouton** : c'est la colonne qui identifie la ligne, la masquer
  laisserait une grille de nombres anonymes. `CAS` en a un, lui, contrairement a la page
  d'inventaire qui epingle ses deux colonnes d'identite : ici le CAS est vide sur ~30 % des
  lignes (celles groupees par nom), ce qui en fait un bon candidat au masquage.
- **Seules les colonnes MASQUEES sont memorisees**, pas l'etat complet. Un emplacement qui
  apparaitrait en base s'affiche donc tout seul, sans toucher a la valeur stockee.
- **Masquer la colonne de tri ramene au tri par defaut** (Flacons decroissant), sinon le
  tableau reste trie sur un critere devenu invisible.
- **`.stock-columns` existe parce que `.columns-bar` et `.columns-label` sont scopees a
  `body.app-screen`**, que cette page ne porte pas. Ne pas descoper les regles de
  l'inventaire pour les partager : `.toggle-row` et `.toggle-btn`, elles, sont globales et
  sont reutilisees telles quelles. La rangee est en `justify-content: flex-start` — voir
  plus haut pourquoi le centrage rend les premiers boutons inatteignables au debordement.

**Densite du tableau — scopee a `#table` :**

`#table { table-layout: fixed }` + une regle `#table th[data-col="..."] { width }` par
colonne. Sans cela, une seule valeur aberrante dans une cellule impose sa largeur aux 200
lignes. Padding, `nowrap`, ellipsis et largeurs sont tous scopes a `#table` (present sur la
seule page inventaire) : `#icpe-table` et les `.daily-table` de `metrics.html` conservent la
regle globale `th, td { padding: 12px 14px }`.

**Une cellule qui contient une LISTE doit etre en `flex-wrap: nowrap`** (`.pictos`,
`.stmts`). Borner une colonne dont le contenu est une liste la fait deborder **en hauteur**,
ce qui annule tout le gain de densite : une seule ligne haute impose sa hauteur a la ligne
entiere.

**Modes de hauteur de ligne :** la classe `.rows-auto` sur `<body>` (bouton
`#row-height-btn`) bascule entre compact (lignes uniformes, ellipsis, puces H/P plafonnees a
3 + compteur `+N`) et hauteur automatique (tout visible). Le plafonnement se fait **en CSS**,
pas dans `app.js` : `renderStatements` rend toutes les puces, ce qui rend la bascule
instantanee et evite de re-rendre le tableau.

**Mode sombre :** `theme.js` (charge de facon synchrone dans le `<head>`, donc sans flash)
bascule `data-theme="dark"` sur `<html>` ; le clair est l'**absence** d'attribut. Il pose
aussi `.theme-switching` pendant deux frames, exploitee par
`:root.theme-switching * { transition: none !important }`. Sans cette coupure, tout element
dont le fond vient d'une variable de theme **reste fige sur l'ancien theme** jusqu'au
rechargement. Verifier le contraste **sur une capture d'ecran** : le DOM ne revele pas ce
defaut.

**Pagination :** `state.offset` + `renderPagination` dans `app.js`. Le backend implementait
deja `offset` et renvoyait `total` (`app/routes/search.py`) ; seul le front manquait. Les
controles sont cibles **par classe, jamais par id**, avec un gestionnaire commun — ajouter un
second pager au-dessus du tableau ne coute que du HTML.

**Palette de couleurs (static/styles.css):**
| Variable | Clair | Sombre | Usage |
|----------|-------|--------|-------|
| `--bg-1` | `#FFFFFF` | `#17191b` | Fond principal |
| `--bg-2` | `#F2F0E5` | `#22262a` | Fond secondaire |
| `--ink` | `#000000` | `#e8e6df` | Texte principal |
| `--muted` | `#6F6E69` | `#9a9c96` | Texte secondaire |
| `--accent` | `#879A39` | `#a3b356` | Vert (elements non-cliquables) |
| `--accent-2` | `#32373c` | `#4a5157` | Charbon (boutons toggle actifs, OUT) |
| `--blue` | `#4385BE` | `#5b9fd4` | Bleu (boutons actifs: +, Exporter, IN, liens SDS) |
| `--line` | `#D1CFC6` | `#34383c` | Bordures |
| `--card` | `#FFFFFF` | `#22262a` | Panneaux |

`--blue` sur fond blanc ne donne que **3.93:1**, sous le minimum WCAG AA de 4.5:1 pour du
texte. L'utiliser en *fond* (avec texte clair) ou en bordure ; `.pager-btn` emploie un
`#2f6291` plus sombre pour son libelle.

**Boutons toggle (visibilite colonnes):**

Dans la bande ③, une rangee de boutons permet d'afficher/masquer les colonnes. Les boutons
sont **generes dynamiquement** dans `app.js` (`initToggleButtons`) a partir de `viewColumns` :
chaque colonne presente dans l'objet `columnVisibility` obtient un bouton. Les colonnes
d'identite `product_name_complete` et `cas_numbers` sont volontairement absentes de
`columnVisibility` : elles n'ont pas de bouton et restent **toujours visibles**.

| Bouton | Colonne DB | Defaut | Description |
|--------|------------|--------|-------------|
| `Emplacement` | place | visible | Emplacement |
| `Masse / Volume` | mass_volume (virtuel) | visible | Masse / volume |
| `Pictogrammes` | pictograms | visible | Pictogrammes GHS |
| `Phrases H` | hazard_statements_text | masquee | Phrases de danger GHS |
| `Phrases P` | precautionary_statements_text | masquee | Conseils de prudence GHS |
| `Référent` | reference_person | **masquee** | Personne(s) de reference — vide sur les 2412 lignes |
| `Projet` | project_name | **masquee** | Nom de projet — vide sur les 2412 lignes |
| `Hint` | hint | masquee | Notes/indices (texte libre) |
| `Storage` | storage | masquee | Conditions de stockage (texte libre) |

- **Ajout d'une colonne toggleable :** l'ajouter a `viewColumns` + `columnVisibility` dans `app.js` (aucun bouton a coder en dur dans le HTML), puis lui donner une largeur `#table th[data-col="..."]` dans `styles.css`.
- **Persistance:** `localStorage` — cles `columnVisibility`, `theme`, `rowHeight` (inventaire) et `stockColumnVisibility` (page Stock). L'instance experimentale utilise les memes noms **suffixes `Exp`** : prod et exp sont servies par le meme hote, des cles identiques fuiraient de l'une a l'autre. **C'est le principal piege de la promotion** : copier `app.js`, `theme.js` ou `stock-app.js` sans retirer le suffixe ferait perdre a chaque utilisateur de la production son theme et ses colonnes.
- **Style:** Charbon (#32373c) quand actif, grise quand inactif

**Filtres par colonne (ligne sous les en-tetes):**

- Une 2e ligne `.filter-row` dans le `thead` : un `<input>` par colonne affichee (`renderHeader` dans `app.js`). La saisie met a jour `state.filters` et relance `search()` seul (debounce 120 ms) — jamais `renderHeader()`, qui ferait perdre le focus.
- Envoi : `f_<colonne>=texte` a `GET /api/search`, uniquement pour les colonnes **affichees** (`activeFilters()`) : masquer une colonne desactive son filtre sans l'effacer.
- Backend (`app/routes/search.py`, `build_column_filters`) : `AND (inventory."col" LIKE '%texte%')` par filtre, ajoute aux trois branches (FTS, LIKE, sans `q`). Les noms de colonnes ne passent dans le SQL que s'ils figurent dans `load_columns_async` (liste blanche). Le `total` renvoye tient compte des filtres ; les compteurs globaux (CAS/Risques/SDS) non.
- Colonnes virtuelles (`FILTER_TARGETS`) : `product_name_complete` couvre aussi `chemical_name`, `molecular_formula`, `purity_grade`, `code_produit` ; `mass_volume` = `mass (g)` + `volume (l)` ; Phrases H/P = codes + textes. **Ajouter une colonne affichee qui agrege plusieurs champs = l'ajouter a `FILTER_TARGETS`.**
- CSS : sur `#table`, c'est le `thead` qui est sticky (ses `th` sont `static`), sinon la 2e ligne glisse sous la 1re. Les `th` de filtre n'ont pas de `data-col` (les largeurs viennent de la 1re ligne). Style souligne discret, vert (`--accent`) quand un filtre est actif.
- Non memorises (pas de localStorage) et **non pris en compte par l'export** (`/api/export` ne lit que `q`).
- Tests : `tests/test_search_filters.py`.
- **Cache :** bumper `?v=N` sur l'asset modifie dans `index.html`. Aucun redemarrage necessaire (FastAPI relit `static/` a chaque requete). `styles.css` est partage par les 4 pages : le modifier impose de reverifier `icpe.html`, `stock.html` et `metrics.html`. Les 4 demandent desormais le meme `?v=` — elles etaient desynchronisees (index `v=23`, icpe et metrics `v=16`), ce qui servait une CSS perimee depuis le cache sur les pages secondaires.

## Instance experimentale (refonte d'interface)

Le travail d'interface se fait sur une instance parallele, **jamais** sur ce dossier qui est
la production.

| | Production | Experimentale |
|---|---|---|
| Code | `260304/server_display` | `260304-exp/server_display` |
| Port | 8000 | 8002 |
| nginx | `/inventory/`, `/inventaire/` | `/inventory-exp/` |
| Service NSSM | `InventoryServer` | `InventoryServer-Exp` |
| Base | `inventory.sqlite` | sa **propre copie** |

L'instance exp doit avoir sa propre copie de la base : l'ecriture etant ouverte sans
authentification, la pointer sur la base de prod la modifierait reellement. Copier par
`VACUUM INTO` (technique de `backup_db.py`) — une copie de fichier serait incoherente, la
base etant en mode WAL.

Script d'installation : `serveur_automate/deploy/Add-InventoryServerExp-Service.ps1` (eleve).
Attention : `nginx -s reload` **echoue meme en session elevee** (le maitre nginx tourne sous
un autre compte) ; appliquer une modification de `services.conf` impose
`Restart-Service Nginx`, soit 1 a 2 s de coupure pour tous les services proxifies — toujours
passer `nginx -t` avant.

**Promotion vers la production :** **8 fichiers** de `static/` different (verifie au
2026-09-22 par comparaison binaire) : `index.html`, `styles.css`, `app.js`, `theme.js`,
`stock-app.js`, `stock.html`, `icpe.html`, `metrics.html` (+ `styles.css.orig`, residu qui
n'existe qu'en exp et ne doit pas etre promu). Cette liste disait « seuls 4 » et omettait
les 4 derniers : oublier `stock-app.js` livrerait la CSS ciblant `[data-col="name"]` sans
les `data-col` que ce script pose sur les `td`, et oublier `stock.html`/`icpe.html`/
`metrics.html` les laisserait sur un `styles.css?v=` perime — exactement le bug de
desynchronisation decrit plus haut.

Ces 8 fichiers different pour deux raisons **seulement** : les cles localStorage suffixees
`Exp` (`app.js`, `theme.js`, `stock-app.js`), et du travail d'interface ou l'exp est **en
avance** — Stock en largeur par contenu (`styles.css`, `data-col` des `td` dans
`stock-app.js`), `role="status"` sur `#edit-status` — plus des numeros `?v=` propres a
chaque instance. Les filtres par colonne et le bouton `btn-sds` sont deja des deux cotes.

`app/`, `tests/` et `static/edit.js` sont de nouveau **identiques** (realigne le
2026-09-22 : creation en lot `_count`, filtres `f_*`, liaison FDS au CAS, correspondance
exacte du CAS a l'upload, fermeture de la modale). Ces fichiers etant developpes en prod,
le sens est prod -> exp : les recopier vers l'exp avant toute promotion, et
**redemarrer `InventoryServer-Exp`** (session elevee) — contrairement a `static/`, le code
Python n'est relu qu'au demarrage. Penser aussi a retirer le suffixe `Exp` des cles
localStorage et a reprendre les numeros `?v=` de la prod.

## Development Context & Philosophy

### Current Focus
- Serveur d'inventaire chimique : donnees fiables, enrichissement pilote par le CAS
- Quality target: 90-95% fidelity; prioritize robustness over automation
- Working mode: Solo, pragmatic approach; prefer simple deliverable solutions over perfect architecture

### Default Approach
- Assume evolutionary POC: get end-to-end pipeline working ASAP
- Favor simple modules and standalone scripts; only introduce external frameworks/services when essential
- Prefer deterministic and traceable implementations
- Use reasonable defaults; minimal configuration
- Add clear logging rather than sophisticated error handling

### Solution Hierarchy
1. Remove complexity or unnecessary step
2. Repurpose an existing tool in the stack
3. Minimally modify existing code
4. Add new code (last resort)

### Forbidden Practices
- No premature abstractions or micro-services
- No heavy configuration for stable parameters
- No exotic error handling for rare edge cases
- No premature optimization before clear profiling
