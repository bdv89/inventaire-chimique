# Inventaire chimique

Serveur web d'inventaire des produits chimiques du laboratoire, avec gestion automatique des
numeros CAS.

## Ce que fait l'application

- **Inventaire** : recherche plein texte (nom, CAS, code produit), filtres par colonne,
  pictogrammes GHS et phrases H/P, lien direct vers la FDS.
- **Saisie** : ajout d'un flacon a partir d'un modele deja inventorie (meme nom, meme CAS) :
  seule la masse ou le volume reste a saisir. Plusieurs exemplaires identiques en une fois.
- **Gestion du CAS automatique** :
  - le CAS saisi est verifie par sa somme de controle ;
  - la FDS correspondante (`SDS/<cas>-SDS.pdf`) est reliee automatiquement, et retiree si
    le CAS est corrige ;
  - une FDS deposee depuis l'interface est rangee sous son CAS exact.
- **ICPE** : recapitulatif des quantites par categorie et par site.
- **Stock** : nombre de flacons, masse et volume par produit, reparti par site.
- **Impression** : etiquettes produits et QR codes d'armoires (le QR ouvre l'inventaire filtre
  sur l'armoire).
- **Metriques** : requetes, recherches, FDS consultees, utilisateurs reguliers.
- **Acces MCP** en lecture seule pour les assistants IA (voir plus bas).

## Acces MCP (assistants IA)

Le serveur expose un point [MCP](https://modelcontextprotocol.io) sur `/mcp` (transport HTTP),
en **lecture seule** : un assistant IA peut interroger l'inventaire, jamais le modifier.

| Outil | Ce qu'il renvoie |
|-------|------------------|
| `search` | Recherche dans l'inventaire (nom, CAS, formule), filtre `loc` par emplacement, 200 lignes max |
| `get_by_cas` | Tous les flacons d'un numero CAS exact (ex. `64-17-5`) |
| `stock` | Stock par produit : flacons, masse, volume, repartition par site |
| `suggest` | Modeles existants (nom, CAS) proches d'un texte |

Ajout dans Claude Code :

```
claude mcp add --transport http inventaire http://<serveur>/inventaire/mcp
```

Les outils passent par les memes routes que l'interface : meme limite de debit et, si
`--read-password` est actif, meme mot de passe (en-tete `Authorization` transmis). Pas
d'authentification propre : a reserver au reseau interne. Le recapitulatif ICPE n'est pas
expose. Le bouton « ? » de l'interface affiche la commande avec l'adresse du serveur.

## Demarrer le serveur

```
cd server_display
.\venv\Scripts\python run.py --db inventory.sqlite --port 8000
```

Puis ouvrir `http://<serveur>:8000`. En production, le serveur tourne comme service Windows
(`InventoryServer`) derriere nginx — voir `docs/server-operation.md`.

## Sauvegarde

```
cd server_display
.\venv\Scripts\python backup_db.py --keep-local 14 --keep-remote 30
```

Copie coherente (`VACUUM INTO`), controle d'integrite, copie hors machine et retention. Une
tache planifiee (`InventoryBackup`) la lance deux fois par jour.

## Outils d'enrichissement

Les outils ponctuels (enrichissement GHS depuis le CAS via PubChem et les FDS, audits de
qualite des CAS, telechargement et audit d'age des FDS) vivent dans un depot separe,
`../tools/` — voir `../tools/README.md`.

## Documentation

| Document | Contenu |
|----------|---------|
| [procedure-utilisation.md](docs/procedure-utilisation.md) | Modes operatoires (saisie, recherche, edition, audit) |
| [server-operation.md](docs/server-operation.md) | Installation, API, edition, metriques |
| [politique-acces.md](docs/politique-acces.md) | Acces, mots de passe, journalisation |
| [sds-automation.md](docs/sds-automation.md) | Telechargement des FDS, validation des CAS |
| [sds-age-management.md](docs/sds-age-management.md) | Age des FDS, renouvellement |
| [database-enrichment.md](docs/database-enrichment.md) | Enrichissement H/P et bases locales |
| [troubleshooting.md](docs/troubleshooting.md) | Problemes courants |
