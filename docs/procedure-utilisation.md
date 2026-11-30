# Procedures d'utilisation — Inventaire chimique

> Outils : les commandes `tools/...` se lancent depuis `04_picture_to_CAS/` avec `tools/.venv`. Voir `../../tools/README.md`.

> Version : 1.3
> Date : 2026-11-30
> Reference ISO 9001 : 7.2 (Competences), 7.3 (Sensibilisation)

---

## Mode operatoire 1 : Ajout d'un nouveau produit

### Saisie dans l'interface web

1. Ouvrir l'interface web (http://[serveur]:8000)
2. Cliquer le bouton **+** (bleu)
3. **Choisir un produit deja inventorie** dans la liste qui s'ouvre (recherche par nom,
   numero CAS ou code produit), puis **Reprendre cette fiche**. Tout est recopie —
   pictogrammes, phrases H/P, FDS, emplacement — sauf la masse et le volume, propres au
   flacon. Pour un produit jamais inventorie, cliquer **Fiche vierge**.
4. Completer **Masse (g)** ou **Volume (L)** : c'est la seule chose qui reste a saisir.
5. **Nombre d'exemplaires** : pour plusieurs flacons identiques (meme produit, meme
   contenance, meme emplacement), saisir la quantite. Chaque exemplaire devient **une ligne
   distincte**, modifiable et supprimable separement — c'est ce qui permet ensuite d'en
   deplacer un seul ou d'en sortir un seul de l'inventaire. Maximum 20 par creation.
6. Sauvegarder (aucun mot de passe requis). Le message de confirmation indique le nombre de
   lignes creees.

> **Une masse multipliee n'est pas equivalente.** Saisir 5 exemplaires de 1 kg n'est pas la
> meme chose qu'une ligne de 5 kg : la page Stock compte des flacons, et une ligne unique
> compterait pour un seul flacon.

- **FDS et numero CAS** : saisir ou corriger le CAS d'une fiche relie automatiquement la
  FDS de ce CAS si elle existe deja dans le dossier des FDS. Une FDS rattachee a l'ancien
  CAS est retiree de la fiche ; une FDS ajoutee a la main sous le nom du produit est
  conservee.
- **Fermeture de la fenetre** : cliquer sur le fond grise ou appuyer sur `Echap` ferme la
  fenetre **sans enregistrer**. Selectionner du texte dans un champ en glissant la souris
  hors du cadre ne la ferme plus.

---

## Mode operatoire 2 : Consultation et recherche

### Recherche dans l'interface web

1. Ouvrir l'interface web (`http://<serveur>/inventory/` ou `http://[serveur]:8000`)
2. Saisir le terme de recherche dans la barre de recherche :
   - **Par nom** : `acide sulfurique`, `sodium chloride`
   - **Par CAS** : `7664-93-9`
   - **Par phrase H/P** : `H302`, `P280`
   - **Par emplacement** : `SMPC`, `Galvano`
3. Les resultats s'affichent en temps reel (recherche plein-texte FTS5)

**Raccourcis clavier** : la touche `/` place le focus dans la barre de recherche depuis
n'importe ou dans la page ; `Echap` vide la recherche.

### Filtres par colonne

Sous les en-tetes du tableau, chaque colonne affichee a son propre champ de filtre (marque
`…`). On y tape un morceau de texte : seules les lignes dont **cette colonne** contient ce
texte restent affichees (majuscules/minuscules indifferentes).

- Exemples : CAS `64-17`, Emplacement `sol-gel`, Phrases H `H350`, Masse / Volume `500`
- Les filtres se **cumulent** entre eux et avec la barre de recherche : `H350` dans
  Phrases H + `sol` dans Emplacement = produits H350 stockes en Sol-gel
- **Produit / Chimie** filtre aussi sur le nom chimique, la formule, la purete et le code
  produit (ex. `LC416`) ; **Phrases H/P** sur les codes et leur texte
- Un champ rempli est souligne en vert ; `Echap` le vide
- Masquer une colonne (boutons **Colonnes**) desactive son filtre ; il revient quand on la
  reaffiche
- Les filtres ne sont pas memorises : ils sont vides au rechargement de la page

### Organisation de l'ecran

L'ecran est decoupe en cinq bandes, chacune avec une responsabilite, a position fixe :

| Bande | Role |
|-------|------|
| ① Bandeau | Identite et navigation entre les pages (Inventaire / ICPE / Metriques) + bascule clair/sombre |
| ② Controles | Chercher (a gauche) et agir : imports IN/OUT, ajout de SDS, ajout, export (a droite) |
| ③ Colonnes | Configurer l'affichage |
| ④ Tableau | Les donnees et le tri |
| ⑤ Barre d'etat | Compteurs et pagination |

Seul le **tableau** defile ; la page, elle, ne bouge pas. Les en-tetes de colonnes restent
donc visibles en permanence pendant le defilement.

### Pagination

Sous le tableau : boutons **Precedent** / **Suivant**, indicateur `Page X / N`, et un
selecteur **par page** (100, 200 ou 500 lignes). Le compteur de gauche indique la tranche
affichee, par exemple `201–400 / 2412 lignes`.

Changer la recherche, un filtre de colonne, le tri ou la taille de page ramene
automatiquement en page 1.

### Mode sombre

Le bouton 🌙 / ☀ en haut a droite bascule entre theme clair et theme sombre. Le choix est
memorise dans le navigateur. Il ne s'applique qu'a la page Inventaire.

### Affichage des colonnes

La rangee de boutons **Colonnes** permet d'afficher/masquer chaque colonne du tableau.
Seules **Produit / Chimie** et **CAS** restent toujours visibles (pas de bouton).

| Bouton | Colonne | Contenu | Par defaut |
|--------|---------|---------|------------|
| **Emplacement** | `place` | Emplacement de stockage | Affichee |
| **Masse / Volume** | `mass (g)` / `volume (l)` | Quantite | Affichee |
| **Pictogrammes** | `pictograms` | Pictogrammes GHS | Affichee |
| **Phrases H** | `hazard_statements_text` | Phrases de danger en clair | Masquee |
| **Phrases P** | `precautionary_statements_text` | Conseils de prudence en clair | Masquee |
| **Référent** | `reference_person` | Personne(s) de reference | **Masquee** |
| **Projet** | `project_name` | Nom de projet | **Masquee** |
| **Hint** | `hint` | Notes et indices | Masquee |
| **Storage** | `storage` | Conditions de stockage | Masquee |

Un clic affiche/masque la colonne. L'etat des toggles est memorise dans le navigateur
(localStorage), donc conserve d'une visite a l'autre.

> **Référent et Projet sont masquees par defaut** depuis aout 2026 : ces deux colonnes ne
> sont renseignees sur aucune ligne de la base. Leurs boutons restent disponibles — un clic
> suffit a les faire reapparaitre le jour ou elles seront remplies.

### Lignes compactes ou hauteur automatique

A droite de la rangee **Colonnes**, le bouton **↕ Hauteur auto** bascule entre deux modes :

- **Compact** (defaut) : toutes les lignes ont la meme hauteur, le texte trop long est
  tronque par des points de suspension et les listes de phrases H/P sont reduites aux trois
  premiers codes suivis d'un compteur `+N`. C'est le mode pour **balayer** beaucoup de
  lignes — environ 14 tiennent a l'ecran.
- **Hauteur auto** : chaque ligne s'etire pour montrer l'integralite de son contenu, tous
  les codes H et P compris. C'est le mode pour **lire** une fiche en detail.

Dans les deux modes, survoler une cellule tronquee en affiche le contenu complet, et
survoler un code H ou P en affiche la phrase en clair. Le choix de mode est memorise.

### Consultation d'une FDS

- Cliquer le lien **SDS** dans la colonne correspondante
- Le PDF s'ouvre dans un nouvel onglet
- Les FDS sont stockees dans `server_display/SDS/`

### Ajout d'une FDS

- Cliquer le bouton bleu **SDS … +** dans la rangee d'actions, entre **⬆ OUT** et **+**
  (le nombre affiche est le total de FDS de l'inventaire)
- Choisir le fichier PDF ; une notification confirme l'envoi

### Export des donnees

- Cliquer le bouton **Exporter** (bleu)
- Formats disponibles : TXT (un nom par ligne) ou JSON (structure complete)
- L'export respecte la barre de recherche en cours, mais **pas** les filtres par colonne

---

## Mode operatoire 3 : Edition d'une fiche

### Prerequis

- L'edition est ouverte : aucun mot de passe requis (intranet)

### Procedure

1. Cliquer sur la ligne du produit a modifier
2. Une fenetre modale s'ouvre avec les champs editables
3. Modifier les champs souhaites :
   - `place` : emplacement (SMPC, Galvano, Sol-gel, Chips)
   - `code_produit` : code interne
   - `hint` : notes libres
   - `storage` : conditions de stockage
   - Autres champs chimiques si correction necessaire
4. Cliquer **Sauvegarder**
5. La modification est enregistree avec :
   - Horodatage automatique
   - Adresse IP de l'editeur
   - Detail des changements (ancien/nouveau) en JSON

### Controles automatiques

- **Versioning optimiste** : si un autre utilisateur a modifie la fiche entre-temps, la sauvegarde est refusee (message d'erreur)
- **Backup automatique** : un backup de la base est cree avant la premiere edition du jour

### Suppression

1. Cliquer sur la ligne du produit
2. Cliquer **Supprimer** dans la modale
3. Confirmer la suppression
4. Le produit est marque comme supprime (soft delete) mais reste recuperable

---

## Mode operatoire 4 : Audit et rapports

### Rapport d'evidence ISO 9001

```bash
tools/.venv/Scripts/python tools/audit/audit_evidence.py --inventory-db 260304/server_display/inventory.sqlite
```
Genere un rapport complet : volumetrie, qualite, couverture, activite, backups.

### Test des sauvegardes

```bash
tools/.venv/Scripts/python tools/audit/test_backup_restore.py --production-db 260304/server_display/inventory.sqlite
```
Verifie l'integrite de tous les backups et simule une restauration.

### Audit age des FDS

```bash
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS
```

---

## Contacts et responsabilites

| Role | Responsabilite |
|------|----------------|
| Utilisateur labo | Saisie des flacons, consultation, edition fiches |
| Responsable inventaire | Audit qualite, renouvellement FDS |
| Administrateur systeme | Configuration serveur, mots de passe, backups |

---

## Historique des revisions

| Version | Date | Modification |
|---------|------|-------------|
| 1.0 | 2026-04-13 | Creation initiale pour audit ISO 9001 |
| 1.1 | 2026-06-19 | Edition ouverte sans mot de passe (suppression des etapes de saisie) |
| 1.2 | 2026-09-22 | Filtres par colonne sous les en-tetes du tableau ; bouton d'ajout de FDS deplace dans la rangee d'actions ; FDS reliee automatiquement a la saisie du CAS ; fermeture intempestive de la fenetre de saisie corrigee |
| 1.3 | 2026-11-30 | Retrait de la saisie par photo (pipeline OCR sorti du depot) : la saisie se fait dans l'interface web, CAS verifie et FDS reliee automatiquement |
