"""Backup standalone de l'inventaire chimique (inventory.sqlite).

Contrairement a `ensure_daily_backup` (app/utils.py) qui ne se declenche qu'a
l'occasion d'une ecriture HTTP, ce script est autonome et concu pour tourner
via une tache planifiee Windows, independamment du trafic web.

Il produit un snapshot **coherent** via `VACUUM INTO` (compatible mode WAL,
sans arreter le serveur), verifie son integrite, le copie hors-machine sur un
partage reseau, puis applique la retention en local et en distant.

Usage :
    venv\\Scripts\\python backup_db.py
    venv\\Scripts\\python backup_db.py --keep-local 14 --keep-remote 30

Codes de sortie :
    0  succes complet (local + hors-machine)
    1  echec du snapshot / integrite (rien de fiable produit)
    2  backup local OK mais copie hors-machine echouee (a surveiller)
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

# Partage hors-machine : jamais en dur (depot public). Ordre : variable BACKUP_REMOTE_DIR,
# puis fichier local non versionne `backup_remote_dir.txt` (une ligne) a cote de ce script.
REMOTE_DIR_FILE = Path(__file__).with_name("backup_remote_dir.txt")


def default_remote_dir(env=None, cfg_file: Path = REMOTE_DIR_FILE) -> str:
    """Repertoire hors-machine configure, ou "" si aucun."""
    value = (os.environ if env is None else env).get("BACKUP_REMOTE_DIR", "").strip()
    if value:
        return value
    if cfg_file.exists():
        return cfg_file.read_text(encoding="utf-8").strip()
    return ""


def log(message: str, logfile: Path | None = None) -> None:
    """Log lisible vers stdout + fichier optionnel (append)."""
    line = f"{datetime.now().isoformat(timespec='seconds')} {message}"
    print(line)
    if logfile is not None:
        try:
            logfile.parent.mkdir(parents=True, exist_ok=True)
            with logfile.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass  # le log fichier ne doit jamais faire echouer le backup


def make_snapshot(db_path: Path, dest_path: Path) -> None:
    """Ecrit un snapshot coherent et compacte de `db_path` vers `dest_path`.

    `VACUUM INTO` lit une image transactionnelle coherente meme en mode WAL,
    donc pas besoin de checkpoint manuel ni d'arreter le serveur.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("VACUUM INTO ?", (str(dest_path),))
    finally:
        conn.close()


def verify_integrity(db_path: Path) -> bool:
    """Retourne True si `PRAGMA integrity_check` renvoie 'ok'."""
    conn = sqlite3.connect(db_path)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()
    finally:
        conn.close()
    return bool(result) and result[0] == "ok"


def copy_remote(src_path: Path, remote_dir: Path) -> Path:
    """Copie `src_path` dans `remote_dir`. Leve une exception si injoignable."""
    if not remote_dir.exists():
        raise FileNotFoundError(f"Repertoire distant injoignable : {remote_dir}")
    dest = remote_dir / src_path.name
    shutil.copy2(src_path, dest)
    return dest


def prune(directory: Path, keep: int) -> list[Path]:
    """Conserve les `keep` backups les plus recents, supprime le reste.

    keep <= 0 signifie illimite (aucune suppression). Le tri par nom de fichier
    `inventory_YYYYMMDD_HHMMSS.sqlite` est chronologique.
    """
    if keep <= 0:
        return []
    backups = sorted(directory.glob("inventory_*.sqlite"), reverse=True)
    deleted: list[Path] = []
    for old in backups[keep:]:
        old.unlink()
        deleted.append(old)
    return deleted


def build_push_url(base_url: str, ok: bool, msg: str = "") -> str:
    """Construit l'URL de heartbeat Uptime Kuma (moniteur type Push).

    base_url ex. : http://localhost:3001/api/push/<token>
    """
    query = urlencode({"status": "up" if ok else "down", "msg": msg, "ping": ""})
    sep = "&" if urlsplit(base_url).query else "?"
    return f"{base_url}{sep}{query}"


def push_heartbeat(base_url: str | None, ok: bool, msg: str = "", timeout: int = 5) -> bool:
    """Envoie le heartbeat a Uptime Kuma. No-op si base_url vide.

    Un echec de heartbeat ne doit jamais faire echouer le backup : on avale
    l'erreur et on retourne False.
    """
    if not base_url:
        return False
    try:
        with urlopen(build_push_url(base_url, ok, msg), timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (URLError, OSError):
        return False


def run_backup(
    db: Path,
    local_dir: Path,
    remote_dir: Path | None,
    keep_local: int,
    keep_remote: int,
    logfile: Path | None = None,
) -> int:
    """Orchestre snapshot -> verif -> copie hors-machine -> retention.

    Retourne un code de sortie (voir docstring module).
    """
    db = Path(db)
    local_dir = Path(local_dir)
    remote_dir = Path(remote_dir) if remote_dir else None

    if not db.exists():
        log(f"ERREUR base introuvable : {db}", logfile)
        return 1

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    snapshot = local_dir / f"inventory_{stamp}.sqlite"

    # 1. Snapshot coherent
    try:
        make_snapshot(db, snapshot)
    except sqlite3.Error as exc:
        log(f"ERREUR snapshot VACUUM INTO : {exc}", logfile)
        return 1

    # 2. Verification d'integrite ; on jette une copie corrompue
    if not verify_integrity(snapshot):
        log(f"ERREUR integrity_check != ok : {snapshot} (copie supprimee)", logfile)
        snapshot.unlink(missing_ok=True)
        return 1

    size_kb = snapshot.stat().st_size // 1024
    log(f"OK backup local {snapshot.name} ({size_kb} Ko) integrity_check: ok", logfile)

    # 3. Retention locale
    for old in prune(local_dir, keep_local):
        log(f"purge local : {old.name}", logfile)

    # 4. Copie hors-machine (l'echec ici n'invalide pas le backup local)
    remote_ok = False
    if remote_dir is None:
        log("ECHEC copie hors-machine : non configuree (BACKUP_REMOTE_DIR ou backup_remote_dir.txt)", logfile)
        return 2
    try:
        remote_dest = copy_remote(snapshot, remote_dir)
        remote_ok = True
        log(f"OK copie hors-machine {remote_dest}", logfile)
        for old in prune(remote_dir, keep_remote):
            log(f"purge distant : {old.name}", logfile)
    except OSError as exc:
        log(f"ECHEC copie hors-machine ({remote_dir}) : {exc}", logfile)

    return 0 if remote_ok else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backup coherent de inventory.sqlite (local + hors-machine).")
    parser.add_argument("--db", default="inventory.sqlite", help="Base a sauvegarder")
    parser.add_argument("--local-dir", default="backups", help="Repertoire backups local")
    parser.add_argument("--remote-dir", default=default_remote_dir(), help="Repertoire hors-machine (partage reseau)")
    parser.add_argument("--keep-local", type=int, default=14, help="Nb de backups locaux a conserver (0 = illimite)")
    parser.add_argument("--keep-remote", type=int, default=30, help="Nb de backups distants a conserver (0 = illimite)")
    parser.add_argument(
        "--heartbeat-url",
        default=os.environ.get("HEARTBEAT_URL", ""),
        help="URL Push Uptime Kuma pour alerte (vide = desactive). Ex: http://localhost:3001/api/push/<token>",
    )
    args = parser.parse_args(argv)

    logfile = Path(args.local_dir) / "backup.log"
    code = run_backup(
        db=Path(args.db),
        local_dir=Path(args.local_dir),
        remote_dir=Path(args.remote_dir) if args.remote_dir else None,
        keep_local=args.keep_local,
        keep_remote=args.keep_remote,
        logfile=logfile,
    )

    # Alerte Uptime Kuma : up si succes complet, down sinon
    if args.heartbeat_url:
        msg = {0: "OK", 1: "echec snapshot/integrite", 2: "copie hors-machine echouee"}.get(code, "erreur")
        sent = push_heartbeat(args.heartbeat_url, ok=(code == 0), msg=msg)
        log(f"heartbeat Uptime Kuma {'envoye' if sent else 'ECHEC/ignore'} (status={'up' if code == 0 else 'down'})", logfile)

    return code


if __name__ == "__main__":
    sys.exit(main())
