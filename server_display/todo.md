# TODO — Idées / backlog server_display

> Backlog d'idées pour l'app d'inventaire. Non priorisé.

## Autocomplétion intelligente de la fiche produit

Lors de la création/édition d'une entrée (modal `edit.js`), pré-remplir automatiquement
les champs à partir du CAS (ou du nom) saisi, plutôt que tout taper à la main.

- **Déclencheur** : au blur du champ `cas_numbers` (une validation CAS existe déjà, cf. `EDITABLE_FIELDS` `validate:"cas"`), lancer une recherche.
- **Source** : réutiliser l'intégration PubChem déjà en place dans le pipeline (`main.py` : `get_cas_from_cid`, cache `pubchem_cache`). Idéalement exposer un petit endpoint backend `GET /api/lookup?cas=...` qui renvoie les champs enrichis, pour ne pas réimplémenter PubChem côté front.
- **Champs à proposer** : `iupac_name`, `molecular_formula`, `molecular_weight`, `pictograms`, `hazard_statements` (H), `precautionary_statements` (P), éventuellement `chemical_name`.
- **UX** : proposer les valeurs (pré-remplissage éditable, pas d'écrasement silencieux) ; l'utilisateur garde la main. Indiquer la source (PubChem).
- **À vérifier** : rate-limit PubChem (5 req/s), gestion des CAS inconnus, colonnes DB déjà présentes.

## Bouton « Dupliquer » / « Déplacer » un produit

Ajouter des actions rapides sur une ligne du tableau (à côté du bouton d'édition existant).

- **Dupliquer** : ouvrir le modal de création (`POST /api/inventory`) pré-rempli avec les valeurs de la ligne source (nouveau rowid). Utile pour un produit quasi identique (même chimie, autre lot/emplacement).
- **Déplacer** : cas d'un produit physiquement relocalisé → modifier surtout `place` (et éventuellement `mass (g)` / `volume (l)` si transfert partiel). Deux options à trancher :
  - édition inline/rapide du seul champ `place`, ou
  - réutiliser le flux « Dupliquer » (garder l'ancienne entrée à l'ancien emplacement + nouvelle au nouveau) quand le produit est réparti sur plusieurs lieux.
- **Réutilisation** : s'appuyer sur `EditModal` (`edit.js`) et les endpoints CRUD existants ; le backend est schéma-dynamique, aucun champ à câbler en dur.
- **À clarifier** : « déplacer » = déplacer toute l'entrée (simple update de `place`) ou dupliquer/répartir sur plusieurs emplacements ?
- ~~Comportement souhaité pour la quantité~~ → **tranché (2026-08-19)** : N exemplaires = N lignes distinctes, jamais une ligne à masse multipliée. Implémenté à la création via le champ « Nombre d'exemplaires » (`_count`, cf. `CLAUDE.md`). Reste ouvert : le déclenchement depuis une ligne du tableau.
