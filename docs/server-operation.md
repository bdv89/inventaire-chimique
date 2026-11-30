# Server Operation

Documentation pour l'operation du serveur d'inventaire chimique.

## FastAPI Server (Recommande)

Le serveur FastAPI (`server_display/app/`) offre de meilleures performances que le serveur legacy.

### Structure

```
server_display/
├── app/
│   ├── __init__.py
│   ├── config.py          # Settings Pydantic
│   ├── dependencies.py    # get_db(), check_auth()
│   ├── main.py            # FastAPI app + lifespan
│   ├── utils.py           # safe_path, validate_cas, etc.
│   └── routes/
│       ├── export.py      # GET /api/export
│       ├── files.py       # GET /sds/*, POST /api/upload*
│       ├── icpe.py        # GET /api/icpe-summary*
│       ├── inventory.py   # CRUD /api/inventory
│       ├── metrics.py     # GET /api/metrics/*
│       ├── search.py      # GET /api/search, /api/columns
│       └── suggest.py     # GET /api/suggest (selecteur de modele)
├── run.py                 # Point d'entree CLI
├── requirements-server.txt
└── venv/                  # Environnement virtuel
```

### Installation

```powershell
cd server_display
python -m venv venv
.\venv\Scripts\pip install -r requirements-server.txt
```

### Lancer le serveur

```powershell
cd server_display

# Mode lecture seule
.\venv\Scripts\python run.py --db inventory.sqlite

# Mode edition (avec mot de passe)
.\venv\Scripts\python run.py --db inventory.sqlite --edit-password "test123"

# Production (4 workers)
.\venv\Scripts\python run.py --db inventory.sqlite --workers 4

# Developpement (auto-reload)
.\venv\Scripts\python run.py --db inventory.sqlite --reload
```

**Ou directement avec uvicorn:**
```powershell
cd server_display
.\venv\Scripts\uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## Securite

### Decisions de deploiement (intranet <serveur>)

> **Transport : HTTP assume (pas de TLS).** L'inventaire est servi en HTTP derriere
> nginx, aligne sur la pratique IT (les autres sites intranet ne sont pas en HTTPS et
> il n'y a pas de PKI interne deployee). Si un jour le TLS devient acceptable, la voie
> propre est un certificat emis par la CA d'entreprise (AD CS), automatiquement approuve
> sur le domaine — pas un certificat auto-signe maison.

> **Lecture publique assumee.** `--read-password` est volontairement non defini : la
> recherche, les colonnes, l'export et les fichiers SDS sont accessibles **sans
> authentification** sur l'intranet.

> **Ecriture ouverte (sans mot de passe).** Par choix metier, la creation, la modification,
> la suppression de lignes et l'upload de SDS/videos se font **sans authentification** :
> n'importe quel poste de l'intranet peut ecrire. `--edit-password` n'est plus requis et
> `GET /api/edit-enabled` renvoie toujours `true`. **Risque accepte** (intranet de confiance).
> Garde-fous conserves :
> - **Rate-limit** 10 req/min/IP sur create/update/delete (anti-spam) ;
> - **Journal d'audit** (`edit_log`) : chaque ecriture est tracee avec l'IP ;
> - **Soft-delete** : les suppressions sont marquees, pas effacees ;
> - **Backups quotidiens** automatiques avant ecriture (`backups/`, rotation 7 j).
>
> Pour re-verrouiller l'edition plus tard : restaurer `Depends(check_auth)` sur les routes
> d'ecriture (`app/routes/inventory.py`, `app/routes/files.py`) et faire renvoyer
> `settings.editing_enabled` a `/api/edit-enabled`. La fonction `check_auth` est conservee
> dans `app/dependencies.py`.

### Lancement securise (recommande)

```powershell
cd server_display

# Intranet avec protection lecture + edition
.\venv\Scripts\python run.py --db inventory.sqlite \
    --read-password "lecteur123" \
    --edit-password "editeur456" \
    --rate-limit 60
```

### Protection de la lecture (--read-password)

Par defaut, l'inventaire est accessible publiquement en lecture. Pour restreindre l'acces:

```powershell
# Lecture protegee par mot de passe
.\venv\Scripts\python run.py --db inventory.sqlite --read-password "secret"
```

**Endpoints proteges:**
- `GET /api/search` - Recherche
- `GET /api/suggest` - Selecteur de modele (expose les memes donnees que la recherche)
- `GET /api/columns` - Liste des colonnes
- `GET /api/export` - Export
- `GET /sds/*` - Fichiers SDS

**Authentification:** HTTP Basic Auth (username ignore, seul le password compte)

```bash
# Sans auth -> 401 Unauthorized
curl http://localhost:8000/api/search?q=ethanol

# Avec auth -> 200 OK
curl -u ":secret" http://localhost:8000/api/search?q=ethanol
```

### Rate Limiting (--rate-limit)

Protection contre les abus et attaques par force brute.

```powershell
# 60 requetes/minute par IP (defaut)
.\venv\Scripts\python run.py --db inventory.sqlite --rate-limit 60

# 120 requetes/minute pour usage intensif
.\venv\Scripts\python run.py --db inventory.sqlite --rate-limit 120
```

**Comportement:**
- Limite par adresse IP
- Reponse 429 Too Many Requests si depassement
- Headers `X-RateLimit-*` inclus dans les reponses

### HTTPS (certificat SSL)

Pour un deploiement securise, deux options:

**Option 1: Certificat auto-signe (intranet)**

```bash
# Generer certificat (valide 1 an)
openssl req -x509 -newkey rsa:4096 -keyout key.pem -out cert.pem -days 365 -nodes \
    -subj "/CN=inventory.local"

# Lancer avec SSL
cd server_display
.\venv\Scripts\uvicorn app.main:app \
    --host 0.0.0.0 --port 8000 \
    --ssl-keyfile key.pem --ssl-certfile cert.pem
```

**Option 2: Reverse proxy nginx (production)**

```nginx
server {
    listen 443 ssl;
    server_name inventory.example.com;

    ssl_certificate /etc/ssl/certs/inventory.crt;
    ssl_certificate_key /etc/ssl/private/inventory.key;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

**Option 3: Reverse proxy nginx sur un sous-chemin (deploiement actuel)**

En production, l'inventaire est servi derriere nginx sous le sous-chemin
`http://<serveur>/inventory/` (pas a la racine d'un domaine dedie). Config
correspondante dans `C:\nginx\conf\services.conf` :

```nginx
location /inventory/ {
    proxy_pass http://inventory/;   # upstream "inventory" = 127.0.0.1:8000
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}
```

> **CONVENTION CRITIQUE — chemins relatifs obligatoires.**
> L'app etant servie sous `/inventory/` (et non `/`), **tous les chemins du
> front-end ET les URLs renvoyees par le backend doivent etre relatifs**
> (sans `/` initial), sinon le proxy sous-chemin casse.
> - HTML : `href="styles.css"`, `href="./"`, `src="app.js"`, `href="favicon.svg"`
> - JS  : `fetch("api/search")`, `fetch("data/...")`, `img.src = "pictograms/..."`
> - Backend : `sds_url = f"sds/{rel}"` dans `app/routes/search.py` (PAS `/sds/{rel}`)
>
> Un chemin absolu (`/styles.css`, `/api/...`) se resout contre la racine du
> proxy (`http://<serveur>/styles.css`) au lieu de `http://<serveur>/inventory/...`
> => CSS/JS/SDS en 404 et liens de nav renvoyant vers le dashboard. Les chemins
> relatifs marchent **a la fois** en acces direct (`:8000`) et derriere le proxy.

### Headers de securite

Les headers suivants sont automatiquement ajoutes a toutes les reponses:

| Header | Valeur | Protection |
|--------|--------|------------|
| `X-Content-Type-Options` | `nosniff` | MIME sniffing |
| `X-Frame-Options` | `DENY` | Clickjacking |
| `X-XSS-Protection` | `1; mode=block` | XSS reflecte |

### Variables d'environnement

Alternative aux arguments CLI:

```powershell
$env:EDIT_PASSWORD = "editeur456"
$env:READ_PASSWORD = "lecteur123"
$env:RATE_LIMIT = "60"

.\venv\Scripts\python run.py --db inventory.sqlite
```

### Arguments FastAPI (run.py)

| Argument | Default | Description |
|----------|---------|-------------|
| `--db` | inventory.sqlite | Inventory database path |
| `--host` | 0.0.0.0 | Server host |
| `--port` | 8000 | Server port |
| `--sds-root` | server_display/ | SDS files root directory |
| `--metrics-db` | server_display/metrics.sqlite | Metrics database path |
| `--edit-password` | (vide) | Mot de passe pour edition |
| `--read-password` | (vide) | Mot de passe pour lecture (vide = acces public) |
| `--rate-limit` | 60 | Limite requetes/minute par IP |
| `--backup-dir` | server_display/backups | **Sans effet** depuis 2026-08-07 (voir Sauvegarde) |
| `--backup-keep` | 7 | **Sans effet** depuis 2026-08-07 (voir Sauvegarde) |
| `--workers` | 1 | Nombre de workers uvicorn |
| `--reload` | false | Auto-reload pour dev |

### Benchmark (single worker, WSL -> Windows)

| Endpoint | Requests | Concurrency | Throughput | P50 | P95 |
|----------|----------|-------------|------------|-----|-----|
| /api/search | 500 | 50 | 238 req/s | 1119ms | 2012ms |
| /api/columns | 500 | 50 | 560 req/s | 434ms | 807ms |
| /api/search | 1000 | 100 | 249 req/s | 2082ms | 3923ms |

*Note: Latence inclut le reseau WSL/Windows. 0 erreurs sur tous les tests.*

## Demarrage automatique au login Windows

Le serveur peut demarrer automatiquement a l'ouverture de session grace au Planificateur de taches Windows.

### Script de lancement

Fichier `server_display/start_server.bat` :

```bat
@echo off
cd /d <racine>\260304\server_display
.\venv\Scripts\python run.py --db inventory.sqlite --port 8000 --edit-password "test123"
```

### Enregistrer la tache planifiee (PowerShell admin)

```powershell
$action = New-ScheduledTaskAction -Execute "<racine>\260304\server_display\start_server.bat" -WorkingDirectory "<racine>\260304\server_display"
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "InventoryServer" -Action $action -Trigger $trigger -Settings $settings -Description "Chemical inventory FastAPI server"
```

### Gestion

```powershell
# Tester manuellement
Start-ScheduledTask -TaskName "InventoryServer"

# Voir la tache dans le GUI
taskschd.msc

# Supprimer la tache
Unregister-ScheduledTask -TaskName "InventoryServer" -Confirm:$false
```

**Comportement :** 3 tentatives de redemarrage automatique en cas de crash (intervalle 1 min).

## Monitoring avec Uptime Kuma

Dashboard de monitoring pour surveiller les serveurs Python (et autres).

- **Emplacement :** `<racine-outils>\uptime-kuma\`
- **Port :** 3001 (`http://localhost:3001`)
- **Version :** 2.2.1 (Node.js)

### Lancement manuel

```powershell
cd <racine-outils>\uptime-kuma
node server\server.js
```

### Demarrage automatique au login

Script `<racine-outils>\uptime-kuma\start_uptime_kuma.bat` + tache planifiee "UptimeKuma".

Enregistrement (PowerShell admin) :

```powershell
$action = New-ScheduledTaskAction -Execute "<racine-outils>\uptime-kuma\start_uptime_kuma.bat" -WorkingDirectory "<racine-outils>\uptime-kuma"
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName "UptimeKuma" -Action $action -Trigger $trigger -Settings $settings -Description "Uptime Kuma monitoring dashboard"
```

### Configuration

1. Ouvrir `http://localhost:3001` (premier lancement = creation compte admin)
2. Ajouter un moniteur par serveur : Type HTTP, URL `http://localhost:8000`, Intervalle 60s

### Gestion

```powershell
# Tester manuellement
Start-ScheduledTask -TaskName "UptimeKuma"

# Supprimer
Unregister-ScheduledTask -TaskName "UptimeKuma" -Confirm:$false
```

## Legacy Server (server.py)

> ⚠️ **Deprecated.** `server.py` (ThreadingHTTPServer) est conserve comme
> reference/backup uniquement. La production utilise le serveur FastAPI
> (`run.py`, voir plus haut). N'utiliser que pour comparaison/depannage.

Arguments identiques au FastAPI server, utilise ThreadingHTTPServer.

```bash
cd server_display && python server.py --db inventory.sqlite
```

## Workflow SDS + Server

Quand `inventory.csv` est modifie manuellement, utiliser cette sequence:

```bash
# 1. Telecharger SDS manquantes
python tools/sds/find_sds-master/find_sds/find_sds.py --inventory server_display/inventory.csv --cas-column cas_numbers --download-path server_display/SDS --pool-size 5

# 2. Lier SDS au CSV
python server_display/scripts/link_sds_to_inventory.py --inventory server_display/inventory.csv --sds-dir server_display/SDS

# 3. Migrer vers SQLite
python server_display/scripts/migrate_csv_to_sqlite.py --csv server_display/inventory.csv --db server_display/inventory.sqlite

# 4. Auditer et valider SDS
tools/.venv/Scripts/python tools/opendata/audit_sds.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS --apply

# 5. Enrichir H/P
tools/.venv/Scripts/python tools/enrich/enrich_from_sds.py --db 260304/server_display/inventory.sqlite --sds-dir 260304/server_display/SDS
tools/.venv/Scripts/python tools/enrich/enrich_inventory_pubchem.py --db 260304/server_display/inventory.sqlite

# 6. Lancer serveur (FastAPI)
cd ../server_display && venv/Scripts/python run.py --db inventory.sqlite
```

**IMPORTANT - Chemins de migration:**
```powershell
# Depuis server_display/ (recommande):
cd server_display
python scripts/migrate_csv_to_sqlite.py --csv inventory.csv --db inventory.sqlite

# Le CSV source est server_display/inventory.csv (~2400 lignes)
# NE PAS utiliser le inventory.csv a la racine du projet
```

**PowerShell launchers:**
```powershell
powershell -ExecutionPolicy Bypass -File .\run_server_display_with_sds.ps1
powershell -ExecutionPolicy Bypass -File .\start_server_display_0_0_0_0_8000.ps1
```

## Server Metrics

Le serveur collecte des metriques d'utilisation persistantes dans `server_display/metrics.sqlite`.

**Pages disponibles:**
- `/metrics.html` : Dashboard detaille des metriques
- `/icpe.html` : Recapitulatif ICPE + resume des metriques

**Metriques collectees:**
- Hits par endpoint (/, /api/search, /sds, /icpe.html, etc.)
- Termes de recherche (normalises, avec compteur)
- SDS consultes (par numero CAS)
- IPs uniques (par jour)

### API endpoints metriques

| Endpoint | Description |
|----------|-------------|
| `GET /api/metrics/summary` | Stats globales (totaux, IPs uniques) |
| `GET /api/metrics/daily?start=YYYY-MM-DD&end=YYYY-MM-DD` | Stats par jour |
| `GET /api/metrics/top-searches?limit=20` | Top recherches |
| `GET /api/metrics/top-sds?limit=20` | Top SDS consultes |

### Schema metrics.sqlite

```sql
metrics_daily (date, endpoint, count)        -- Hits par endpoint par jour
metrics_searches (date, query, count)        -- Recherches par jour
metrics_sds (date, cas_number, count)        -- SDS consultes par jour
metrics_ips (date, ip, first_seen)           -- IPs uniques par jour
```

## Inventory Editing

L'edition en ligne est **ouverte** : aucune authentification n'est requise (choix metier
intranet, voir « Decisions de deploiement »). Le serveur se lance sans `--edit-password`.

```powershell
# Depuis server_display/
.\venv\Scripts\python run.py --db inventory.sqlite
```

### Fonctionnalites

- Bouton "Modifier" sur chaque ligne (visible si edition activee)
- Bouton "+" pour creer une entree : ouvre un selecteur de modele (reprendre un flacon
  deja inventorie) plutot qu'un formulaire vierge
- Champ "Nombre d'exemplaires" a la creation : N flacons identiques = N lignes
  distinctes, plafonne a 20
- Modal d'edition avec validation CAS
- Saisie ou correction d'un CAS : `sds_path` recalcule cote serveur (voir « SDS Upload »,
  *Liaison FDS a la saisie du CAS*)
- Fermeture au clic sur le fond seulement si le geste a **commence et fini** sur le fond :
  une selection de texte relachee hors du cadre fermait la modale et perdait la saisie
- Soft delete (entrees marquees, pas effacees)
- Gestion de version (conflits d'edition concurrente)
- Audit log de toutes les modifications

### Sauvegarde et restauration

**Un seul mecanisme depuis le 2026-08-07** : `backup_db.py`.

> **Retrait de `ensure_daily_backup` (2026-08-07).** Le serveur copiait aussi
> `inventory.sqlite` dans `backups/` a la premiere ecriture HTTP de la journee
> (`app/utils.py`). Ce mecanisme a ete **supprime**, pour trois raisons cumulees :
> il copiait la base **a chaud** avec `shutil.copy2`, ce qui donne un instantane
> potentiellement incoherent en mode WAL ; il ne se declenchait qu'en cas de trafic
> d'ecriture, donc jamais de facon garantie ; et surtout sa retention de **7**
> s'appliquait au meme dossier que celle de **14** de `backup_db.py`, qu'elle
> rognait a chaque declenchement. Constate en production le 2026-08-07 : le stock
> local est tombe de 14 a 6 sauvegardes en un seul declenchement. Aucune donnee
> perdue (les 30 copies hors-machine couvraient la periode), mais le mecanisme
> detruisait le travail de celui qui fonctionne.
>
> Les arguments `--backup-dir` et `--backup-keep` de `run.py` sont depuis **sans
> effet** : plus rien dans le serveur n'ecrit dans `backups/`. Ce dossier
> n'appartient qu'a `backup_db.py`.

**Backup fiable via `backup_db.py`** : script autonome, lance par
   une tache planifiee **independante du trafic web**. Il produit un snapshot
   **coherent** (`VACUUM INTO`, compatible WAL, sans arreter le serveur), verifie
   son integrite (`PRAGMA integrity_check`), puis le copie **hors-machine** sur le
   partage reseau et applique la retention en local et en distant.

```powershell
# Backup manuel (defaults : backups/ local + partage reseau, 14 local / 30 distant)
# Partage par defaut : variable BACKUP_REMOTE_DIR, sinon fichier local non versionne
# server_display\backup_remote_dir.txt (une ligne). Sans les deux : code de sortie 2.
.\venv\Scripts\python backup_db.py

# Options
.\venv\Scripts\python backup_db.py --keep-local 14 --keep-remote 30 --remote-dir "\\<partage>\<dossier>"
```

| Code de sortie | Signification |
|----------------|---------------|
| `0` | Succes complet (local **et** hors-machine) |
| `1` | Echec snapshot / integrite (rien de fiable produit) |
| `2` | Backup local OK mais copie hors-machine echouee (partage injoignable) |

Journal des operations : `server_display/backups/backup.log`.

#### Alerte en cas d'echec (Uptime Kuma)

Le script peut pousser un **heartbeat** vers Uptime Kuma (voir section Monitoring) via
`--heartbeat-url`. Avantage : Kuma alerte non seulement quand un backup echoue, mais aussi
quand la tache **ne tourne pas du tout** (le mode de panne silencieux d'origine).

- Succes complet (code 0) -> push `status=up`
- Echec (code 1 ou 2) -> push `status=down` avec le motif

Mise en place :

1. Dans Uptime Kuma (`http://localhost:3001`), creer un moniteur **Type : Push**,
   nom `InventoryBackup`. Regler **Heartbeat Interval** a ~64800 s (18 h) pour couvrir
   le plus grand ecart entre deux runs (19h00 -> 12h30 le lendemain) + une marge de retries.
2. Copier l'URL Push fournie (ex. `http://localhost:3001/api/push/<token>`).
3. Attacher une **Notification** au moniteur (email, Telegram, etc. — configuree dans Kuma).
4. Ajouter `--heartbeat-url "<url>"` a la tache planifiee (voir commande ci-dessous).

Test : `.\venv\Scripts\python backup_db.py --heartbeat-url "http://localhost:3001/api/push/<token>"`
puis verifier le passage au vert dans Kuma. L'URL peut aussi etre passee via la variable
d'environnement `HEARTBEAT_URL`.

#### Tache planifiee `InventoryBackup` (PowerShell admin)

Independante du serveur web ; a enregistrer une fois.

```powershell
# Note : ajouter --heartbeat-url "http://localhost:3001/api/push/<token>" a l'-Argument pour l'alerte Uptime Kuma
$action = New-ScheduledTaskAction -Execute "<racine>\260304\server_display\venv\Scripts\python.exe" -Argument "backup_db.py --keep-local 14 --keep-remote 30" -WorkingDirectory "<racine>\260304\server_display"
# Deux sauvegardes par jour (12h30 et 19h00)
$t1 = New-ScheduledTaskTrigger -Daily -At 12:30
$t2 = New-ScheduledTaskTrigger -Daily -At 19:00
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName "InventoryBackup" -Action $action -Trigger $t1,$t2 -Settings $settings -Description "Backup coherent inventory.sqlite (local + hors-machine)"

# Tester / supprimer
Start-ScheduledTask -TaskName "InventoryBackup"
Unregister-ScheduledTask -TaskName "InventoryBackup" -Confirm:$false
```

> **Compte d'execution :** la tache doit tourner sous un compte ayant acces au
> partage hors-machine. Si elle tourne sous un compte different de la
> session interactive, verifier que le lecteur reseau / les droits UNC sont
> resolus (utiliser le chemin UNC complet, pas une lettre de lecteur mappee).

#### Procedure de restauration

> Un backup jamais teste n'est pas un backup : faire un restore a blanc de temps en temps.

1. **Arreter le serveur** : `Stop-ScheduledTask -TaskName "InventoryServer"` (ou fermer le process uvicorn).
2. **Mettre l'actuelle de cote** (au cas ou) :
   `Rename-Item inventory.sqlite inventory.sqlite.avant-restore`
3. **Copier le backup choisi** vers `inventory.sqlite` et **supprimer les residus WAL** :
   ```powershell
   Copy-Item "backups\inventory_YYYYMMDD_HHMMSS.sqlite" inventory.sqlite
   Remove-Item inventory.sqlite-wal, inventory.sqlite-shm -ErrorAction SilentlyContinue
   ```
4. **Verifier l'integrite avant de redemarrer** :
   ```powershell
   .\venv\Scripts\python -c "import sqlite3; c=sqlite3.connect('inventory.sqlite'); print(c.execute('PRAGMA integrity_check').fetchone()[0]); print(c.execute('SELECT COUNT(*) FROM inventory WHERE deleted_at IS NULL').fetchone()[0], 'lignes actives')"
   ```
   Attendu : `ok` + un nombre de lignes coherent.
5. **Redemarrer** : `Start-ScheduledTask -TaskName "InventoryServer"` et verifier le compte de lignes dans l'UI.

En cas de restore depuis le partage reseau : copier d'abord le fichier `.sqlite`
localement, puis suivre les etapes ci-dessus.

### API endpoints edition

| Endpoint | Methode | Description |
|----------|---------|-------------|
| `GET /api/edit-enabled` | GET | Renvoie toujours `true` (edition ouverte) |
| `GET /api/inventory/<rowid>` | GET | Recupere une ligne par rowid |
| `PUT /api/inventory/<rowid>` | PUT | Modifie une ligne (ouvert, rate-limite 10/min) |
| `POST /api/inventory` | POST | Cree une ligne, ou `_count` lignes identiques (ouvert, rate-limite 10/min) |
| `DELETE /api/inventory/<rowid>` | DELETE | Soft-delete une ligne (ouvert, rate-limite 10/min) |

**Creation en lot (`_count`) :** `POST /api/inventory` accepte une cle meta `_count` dans le
corps JSON, sur le modele de `_version` en modification. Elle est extraite avant l'INSERT et
n'est donc jamais ecrite en base.

```json
{ "product_name_complete": "Acetone", "cas_numbers": "67-64-1", "mass (g)": "1000", "_count": 5 }
```

Reponse : `{"success": true, "rowid": 2501, "rowids": [2501, ..., 2505], "created": 5}`.
`rowid` reste le premier identifiant cree, pour compatibilite avec les appelants existants.

- **Un flacon = une ligne.** `_count: 5` cree 5 lignes distinctes, jamais une ligne a masse
  multipliee (elle compterait pour un seul flacon a la page Stock).
- **La repetition est faite par le serveur**, en une requete et un seul `commit()` : donc
  atomique, et ne consommant qu'une unite du rate-limit. Boucler N appels cote client
  epuiserait le quota de 10/min et laisserait une creation partielle derriere un 429.
- **Plafond `MAX_CREATE_COUNT = 20`**, valide dans `app/routes/inventory.py`. L'ecriture
  etant ouverte sans authentification, un `_count` non borne permettrait une insertion
  massive anonyme : c'est un garde-fou de securite, pas une limite d'ergonomie. Hors bornes
  ou non entier : `{"success": false, "error": "..."}`, aucune ligne creee.
- Chaque ligne est journalisee dans `edit_log`, et le lot reste identifiable : `_count` est
  recopie dans `field_changes` des qu'il depasse 1.

### Acces

- Aucune authentification : les ecritures sont ouvertes sur l'intranet (choix metier).
- Garde-fous : rate-limit par IP, journal d'audit `edit_log`, soft-delete, backups quotidiens.

### Schema audit (table edit_log)

```sql
edit_log (
    id INTEGER PRIMARY KEY,
    inventory_rowid INTEGER,     -- Ligne modifiee
    action TEXT,                 -- 'create', 'update', 'delete'
    field_changes TEXT,          -- JSON des changements
    user_ip TEXT,                -- IP du client
    timestamp TEXT               -- Date/heure
)
```

## SDS Upload

Le serveur permet l'upload direct de fichiers SDS (PDF) via l'interface web.

### Fonctionnement

1. Cliquer le bouton bleu "SDS X +" dans la rangee d'actions (entre OUT et `+`)
2. Selectionner un fichier PDF (max 100 MB)
3. Le serveur parse le PDF pour extraire automatiquement:
   - Le numero CAS (depuis Section 1 ou nom de fichier)
   - Le nom du produit (depuis Section 1)
4. Le fichier est sauvegarde dans `server_display/SDS/<CAS>-SDS.pdf`
5. Les produits portant **exactement** ce CAS voient leur `sds_path` mis a jour. Le
   `LIKE %CAS%` de pre-selection est suivi d'un filtre `CAS_RE` (`app/utils.py`) : sans
   lui, une FDS `19-77-9` se reliait aussi aux produits `23519-77-9`.

### Liaison FDS a la saisie du CAS

Le lien FDS affiche vient de `sds_path`, jamais de `cas_numbers`. `_sds_for_cas`
(`app/routes/inventory.py`) le recalcule quand le CAS change (PUT) ou est saisi a la
creation (POST sans `sds_path`) :

- premier CAS au checksum valide dont `SDS/<cas>-SDS.pdf` existe → `sds_path` pointe dessus ;
- sinon, si l'ancien `sds_path` est une FDS **nommee par CAS** d'un autre CAS → vide ;
- une FDS nommee d'apres le produit (liee a la main par l'upload) n'est jamais touchee ;
- `SDS\<cas>-SDS.pdf` et `SDS/<cas>-SDS.pdf` sont le meme fichier : pas de changement journalise.

Un `sds_path` envoye explicitement dans la requete a toujours priorite. Le changement est
journalise dans `edit_log` avec celui du CAS.

### Identification du produit

- **Avec CAS:** Parsing du PDF (Section 1) ou nom de fichier (`<CAS>-SDS.pdf`)
  - Fichier sauvegarde sous `<CAS>-SDS.pdf`
  - Liaison par numero CAS dans l'inventaire
- **Sans CAS:** Utilise le nom du fichier comme identifiant
  - Fichier sauvegarde sous `<NomProduit>-SDS.pdf`
  - Liaison par nom de produit (recherche partielle, insensible a la casse)

### API endpoint

| Endpoint | Methode | Description |
|----------|---------|-------------|
| `POST /api/upload-sds` | POST | Upload SDS PDF avec parsing automatique |

### Reponse JSON

```json
{
  "success": true,
  "filename": "7732-18-5-SDS.pdf",
  "cas_number": "7732-18-5",
  "product_name": "Water",
  "size_mb": 1.5,
  "replaced_existing": false,
  "matched_products": [{"rowid": 42, "product_name": "Eau distillee", "cas_numbers": "7732-18-5"}],
  "products_linked": 1
}
```

**Dependance:** `pdfplumber` requis pour le parsing PDF (optionnel, fallback sur nom de fichier si absent)

## Export for LLM

Le bouton "Exporter" permet d'extraire les noms de produits pour les presenter a un LLM.

### Fonctionnement

1. Cliquer sur le bouton "Exporter" (bleu) dans la barre de controles
2. Un fichier `export_produits.txt` est telecharge
3. Format: un nom de produit par ligne (texte brut)
4. Si un filtre de recherche est actif, seuls les produits filtres sont exportes

### API endpoint

| Endpoint | Methode | Description |
|----------|---------|-------------|
| `GET /api/export?q=<filtre>&format=<txt\|json>` | GET | Exporte les noms de produits |

### Parametres

- `q` : filtre de recherche (optionnel, vide = tout l'inventaire)
- `format` : `txt` (defaut) ou `json`

### Format TXT (defaut)

```
Acide sulfurique 95%
Ethanol absolu
Sodium hydroxide pellets
```

### Format JSON

```json
{
  "products": [
    {
      "name": "Acide sulfurique 95%",
      "product_name": "Acide sulfurique 95%",
      "chemical_name": "Sulfuric acid",
      "cas": "7664-93-9",
      "iupac": "sulfuric acid"
    }
  ],
  "count": 1
}
```

## Mise a jour SMPC depuis une nouvelle version de l'Excel

Les lignes SMPC (`place LIKE 'SMPC%'`) viennent de l'Excel « Inventaire produits
chimiques » de l'unite SMPC. Quand une nouvelle version arrive, **on ne reimporte
pas** : les lignes ont ete enrichies depuis (H/P, pictogrammes, FDS, conseils,
personnes de reference) et un reimport les remplacerait par des lignes nues. On
applique seulement la difference entre l'Excel deja importe et le nouveau, avec
`tools/enrich/sync_smpc_xlsx.py`.

Principe : chaque ligne de base retrouve sa ligne Excel via `unique_id`
(`inv_` + sha256 de `SMPC/<piece>/<armoire>|<nom>|<cas>`, regle de l'import de
fevrier 2026). Ensuite :

| Cas | Effet |
|---|---|
| Meme ligne, quantite/volume/masse change | mise a jour du champ |
| Meme code et meme CAS, emplacement ou nom change | deplacement/renommage **sur la meme ligne** (enrichissement conserve) |
| Nouvelle ligne Excel | creation, enrichie depuis une ligne de meme CAS puis de meme nom |
| Ligne disparue de l'Excel | suppression logique (`deleted_at`, reversible) |
| `code_produit` | realigne sur la ligne Excel correspondante |
| Champ corrige a la main dans l'UI | **jamais ecrase**, liste comme conflit |
| Stock a 0 | conserve (volume/masse 0), comme a l'import initial |

Procedure (depuis `04_picture_to_CAS\`) :

1. Ranger le nouveau fichier dans `260304\place\SMPC\` a cote de l'ancien (ne pas
   ecraser l'ancien : il sert de reference `--old`).
2. Simulation, puis relecture du rapport `tools\reports\sync_smpc_<date>.txt`
   (mises a jour, deplacements, creations, suppressions, conflits) :

   ```
   tools\.venv\Scripts\python tools\enrich\sync_smpc_xlsx.py --db 260304\server_display\inventory.sqlite ^
       --old "260304\place\SMPC\<excel deja importe>.xlsx" ^
       --new "260304\place\SMPC\<nouvel excel>.xlsx"
   ```
3. Si un produit change de nom sous le meme code et le meme CAS alors que ce n'est
   pas la meme substance (CAS recopie a tort dans l'Excel), ajouter
   `--distinct-code <CODE>` : l'ancienne ligne est retiree et la nouvelle creee
   sans CAS ni donnees de securite, a completer a la main.
4. Meme commande avec `--apply` : sauvegarde `backup_db.py` prealable (abandon si
   elle echoue), ecriture en une transaction, tout est trace dans `edit_log`
   (`user_ip = script:sync_smpc_xlsx`).
5. Controle : relancer avec `--old` = `--new` = nouvel Excel doit donner 0 changement.

Historique : mise a jour du 2026-09-30 (Excel du 25.09.2026) — 898 champs (dont
836 `code_produit`), 33 creations, 10 suppressions, 0 conflit. Avant cette date,
`code_produit` avait ete pose par correspondance de CAS, ce qui donnait un seul
code par CAS : 249 codes etaient faux et 587 lignes n'en avaient pas.

## Ajouter une colonne a l'inventaire

Le backend est **schema-dynamique** : chaque route lit les colonnes via
`PRAGMA table_info(inventory)` a chaque requete (`app/utils.py`, `load_columns_async`).
Ajouter une colonne DB la rend donc **automatiquement** lisible (`/api/search`,
`/api/inventory/{id}`) et editable (`POST`/`PUT`), **sans modifier le code serveur ni
redemarrer le serveur**. Il n'y a pas de framework de migration
(`scripts/migrate_csv_to_sqlite.py` est un rebuild complet, pas une migration
incrementale) : les colonnes utilisateur (`hint`, `storage`, ...) sont ajoutees en
`ALTER TABLE` ad-hoc.

### Procedure type (script idempotent)

Le script `scripts/add_ref_project_columns.py` sert de modele. Il :

1. fait une **copie de sauvegarde horodatee** de la base avant toute modification
   (`inventory.pre-refproj-<timestamp>.sqlite`) ;
2. verifie l'existence de chaque colonne (`PRAGMA table_info`) et n'ajoute que les
   manquantes → **idempotent**, re-executable sans erreur ;
3. execute `ALTER TABLE inventory ADD COLUMN "<nom>" TEXT`.

```powershell
# Depuis server_display/
.\venv\Scripts\python scripts\add_ref_project_columns.py --db inventory.sqlite
# Re-execution : colonnes deja presentes -> ignorees (idempotent)
# --no-backup pour sauter la copie de securite (deconseille en prod)
```

Pour d'autres colonnes, dupliquer le script en changeant la liste `NEW_COLUMNS`.

### Ce qui reste manuel apres l'`ALTER TABLE`

- **Frontend** (`static/`) : listes de colonnes codees en dur — ajouter la cle a
  `viewColumns`, `columnLabels`, `columnVisibility` (`app.js`) et a `EDITABLE_FIELDS`
  (`edit.js`) si le champ doit etre editable. Bumper les query-strings `?v=` dans
  `index.html`.
- **Tests** (`tests/conftest.py`) : ajouter la colonne au `CREATE TABLE inventory` de test.
- **FTS** (`inventory_fts`) : *optionnel*. Une table FTS5 ne s'`ALTER` pas ; l'indexer
  necessite de recreer la table virtuelle + repeupler. Le precedent `hint`/`storage` = non
  indexe : la colonne reste recherchable via le fallback LIKE de `app/routes/search.py`
  (qui balaie toutes les colonnes), donc l'indexation FTS n'est requise que pour une
  recherche plein-texte rapide.
