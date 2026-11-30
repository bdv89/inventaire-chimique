"""Tests pour backup_db.py (stdlib unittest, pas de dependance externe).

Lancer depuis server_display/ :
    venv\\Scripts\\python -m unittest tests.test_backup_db -v
"""

import sqlite3
import sys
import unittest
from pathlib import Path

# Rendre backup_db importable (il vit dans server_display/, parent de tests/)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import backup_db  # noqa: E402


def _make_db(path: Path, rows: int = 5) -> None:
    """Cree une petite base en mode WAL avec `rows` lignes."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE inventory (rowid INTEGER PRIMARY KEY, name TEXT)")
    conn.executemany(
        "INSERT INTO inventory (name) VALUES (?)",
        [(f"produit_{i}",) for i in range(rows)],
    )
    conn.commit()
    conn.close()


def _count(path: Path) -> int:
    conn = sqlite3.connect(path)
    try:
        return conn.execute("SELECT COUNT(*) FROM inventory").fetchone()[0]
    finally:
        conn.close()


class TestMakeSnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        self.db = self.tmp / "src.sqlite"
        _make_db(self.db, rows=7)

    def test_snapshot_is_consistent_copy(self):
        dest = self.tmp / "snap.sqlite"
        backup_db.make_snapshot(self.db, dest)
        self.assertTrue(dest.exists())
        self.assertEqual(_count(dest), 7)

    def test_snapshot_passes_integrity_check(self):
        dest = self.tmp / "snap.sqlite"
        backup_db.make_snapshot(self.db, dest)
        self.assertTrue(backup_db.verify_integrity(dest))


class TestCopyRemote(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))

    def test_copies_file_into_remote_dir(self):
        src = self.tmp / "inventory_20260101_120000.sqlite"
        src.write_bytes(b"hello")
        remote = self.tmp / "remote"
        remote.mkdir()
        out = backup_db.copy_remote(src, remote)
        self.assertTrue(out.exists())
        self.assertEqual(out.read_bytes(), b"hello")

    def test_raises_when_remote_unreachable(self):
        src = self.tmp / "inventory_20260101_120000.sqlite"
        src.write_bytes(b"hello")
        bogus = self.tmp / "does" / "not" / "exist"
        with self.assertRaises(Exception):
            backup_db.copy_remote(src, bogus)


class TestPrune(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))

    def test_keeps_n_most_recent(self):
        names = [
            "inventory_20260101_000000.sqlite",
            "inventory_20260102_000000.sqlite",
            "inventory_20260103_000000.sqlite",
            "inventory_20260104_000000.sqlite",
        ]
        for n in names:
            (self.tmp / n).write_bytes(b"x")
        deleted = backup_db.prune(self.tmp, keep=2)
        remaining = sorted(p.name for p in self.tmp.glob("inventory_*.sqlite"))
        self.assertEqual(
            remaining,
            ["inventory_20260103_000000.sqlite", "inventory_20260104_000000.sqlite"],
        )
        self.assertEqual(len(deleted), 2)

    def test_keep_zero_means_unlimited(self):
        for i in range(3):
            (self.tmp / f"inventory_2026010{i}_000000.sqlite").write_bytes(b"x")
        deleted = backup_db.prune(self.tmp, keep=0)
        self.assertEqual(deleted, [])
        self.assertEqual(len(list(self.tmp.glob("inventory_*.sqlite"))), 3)


class TestHeartbeatUrl(unittest.TestCase):
    BASE = "http://localhost:3001/api/push/TOKEN"

    def test_ok_pushes_status_up(self):
        url = backup_db.build_push_url(self.BASE, ok=True, msg="OK")
        self.assertIn("status=up", url)
        self.assertTrue(url.startswith(self.BASE + "?"))

    def test_failure_pushes_status_down(self):
        url = backup_db.build_push_url(self.BASE, ok=False, msg="snapshot failed")
        self.assertIn("status=down", url)

    def test_message_is_url_encoded(self):
        url = backup_db.build_push_url(self.BASE, ok=False, msg="offsite copy failed")
        self.assertNotIn(" ", url)
        self.assertIn("msg=offsite", url)

    def test_push_heartbeat_noop_when_url_empty(self):
        # URL vide/None => pas de push, retourne False sans lever
        self.assertFalse(backup_db.push_heartbeat("", ok=True, msg="OK"))
        self.assertFalse(backup_db.push_heartbeat(None, ok=True, msg="OK"))


class TestRunBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        self.db = self.tmp / "inventory.sqlite"
        _make_db(self.db, rows=4)
        self.local = self.tmp / "backups"
        self.remote = self.tmp / "remote"
        self.remote.mkdir()

    def test_end_to_end_creates_local_and_remote(self):
        code = backup_db.run_backup(
            db=self.db,
            local_dir=self.local,
            remote_dir=self.remote,
            keep_local=14,
            keep_remote=30,
        )
        self.assertEqual(code, 0)
        local_files = list(self.local.glob("inventory_*.sqlite"))
        remote_files = list(self.remote.glob("inventory_*.sqlite"))
        self.assertEqual(len(local_files), 1)
        self.assertEqual(len(remote_files), 1)
        self.assertEqual(_count(local_files[0]), 4)

    def test_remote_unreachable_keeps_local_and_returns_nonzero(self):
        bogus = self.tmp / "no" / "such" / "share"
        code = backup_db.run_backup(
            db=self.db,
            local_dir=self.local,
            remote_dir=bogus,
            keep_local=14,
            keep_remote=30,
        )
        self.assertNotEqual(code, 0)
        # Le backup local doit exister malgre l'echec offsite
        self.assertEqual(len(list(self.local.glob("inventory_*.sqlite"))), 1)


class TestRemoteDirConfig(unittest.TestCase):
    """Le partage hors-machine n'est plus en dur dans le code (depot public) : il vient de
    BACKUP_REMOTE_DIR ou du fichier local non versionne backup_remote_dir.txt."""

    def setUp(self):
        self.tmp = Path(self.enterContext(__import__("tempfile").TemporaryDirectory()))
        self.cfg = self.tmp / "backup_remote_dir.txt"

    def test_env_wins(self):
        self.cfg.write_text("from-file", encoding="utf-8")
        env = {"BACKUP_REMOTE_DIR": "from-env"}
        self.assertEqual(backup_db.default_remote_dir(env, self.cfg), "from-env")

    def test_file_used_when_no_env(self):
        self.cfg.write_text("  \\\\host\\share\n", encoding="utf-8")
        self.assertEqual(backup_db.default_remote_dir({}, self.cfg), "\\\\host\\share")

    def test_empty_when_nothing_configured(self):
        self.assertEqual(backup_db.default_remote_dir({}, self.cfg), "")

    def test_unconfigured_remote_keeps_local_and_returns_2(self):
        db = self.tmp / "inventory.sqlite"
        _make_db(db, rows=2)
        local = self.tmp / "backups"
        code = backup_db.run_backup(db=db, local_dir=local, remote_dir=None, keep_local=14, keep_remote=30)
        self.assertEqual(code, 2)
        self.assertEqual(len(list(local.glob("inventory_*.sqlite"))), 1)
        # Rien ne doit etre copie dans le repertoire courant (Path("") == ".")
        self.assertEqual(list(Path(".").glob("inventory_2*.sqlite")), [])


if __name__ == "__main__":
    unittest.main()
