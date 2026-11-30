#!/usr/bin/env python3
"""Remplace les lignes d'un emplacement par le contenu d'un CSV de recomptage.

Deux particularites commandent ce script.

1. **Le CSV compte les produits, pas les flacons.** La colonne `exemplaires totaux`
   porte le nombre d'individus : une ligne a 4 exemplaires doit produire 4 lignes en
   base. Une case vide vaut zero exemplaire (produit connu, plus de stock) : la ligne
   n'est pas importee, mais elle est listee nominativement dans le rapport.

2. **Le CSV est pauvre, la base est riche.** Le fichier n'a que nom, CAS, masse et
   volume, la ou les lignes remplacees portent phrases H/P, pictogrammes, FDS et
   identifiants PubChem. L'enrichissement est donc recupere *avant* suppression, par
   appariement sur le CAS puis sur le nom, en cherchant dans TOUTE la base : un produit
   d'un emplacement peut deja etre enrichi sous un autre.

Usage :
    venv\\Scripts\\python scripts/import_place_csv.py \\
        --csv "../place/galvano/Inventaire galvano capucine justine 260807.csv" \\
        --place galvano --dry-run
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# Colonnes fournies par le CSV : elles ne doivent jamais venir de l'appariement.
CSV_COLUMNS = ["cas_numbers", "product_name_complete", "mass (g)", "volume (l)"]
COUNT_COLUMN = "exemplaires totaux"

# Colonnes jamais reprises d'une autre ligne. `original_image` et `processed_at`
# designent une photo et un passage de pipeline precis : les cloner serait faux.
NOT_COPIED = {"unique_id", "original_image", "processed_at", "place", "version", "deleted_at"}

# Meme critere de richesse que le selecteur de modele (app/routes/suggest.py) : a CAS
# egal on retient la ligne la mieux documentee, la plus recente en cas d'egalite.
SAFETY_FIELDS = ["pictograms", "hazard_statements", "precautionary_statements", "sds_path"]

AUDIT_ACTOR = "script:import_place_csv"


def clean(value: str | None) -> str:
    """Compresse les blancs. Le CSV contient des noms a saut de ligne interne
    (« Magnesium\\nchips, 6-35 mesh ») qu'un simple strip() laisserait passer."""
    return re.sub(r"\s+", " ", (value or "").strip())


def norm_name(value: str | None) -> str:
    return clean(value).lower()


def read_csv(path: Path, encoding: str) -> tuple[list[dict], str, int]:
    """Retourne (lignes nommees, sha256, nombre de lignes lues)."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()

    with path.open(encoding=encoding, newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))

    if not rows:
        raise SystemExit(f"CSV vide : {path}")

    missing = [c for c in CSV_COLUMNS + [COUNT_COLUMN] if c not in rows[0]]
    if missing:
        raise SystemExit(f"Colonnes absentes du CSV : {', '.join(missing)}")

    # Les exports Excel trainent des lignes de bourrage entierement vides.
    named = [r for r in rows if (r.get("product_name_complete") or "").strip()]
    return named, digest, len(rows)


def parse_count(value: str | None) -> int | None:
    """Nombre d'exemplaires. None si la case n'est pas un entier exploitable."""
    text = (value or "").strip()
    if not text:
        return 0
    return int(text) if text.isdigit() else None


def build_enrichment_index(conn: sqlite3.Connection) -> dict:
    """Indexe toutes les lignes actives par CAS et par nom normalise."""
    index: dict[tuple[str, str], tuple[tuple[int, int], dict]] = {}

    for row in conn.execute("SELECT rowid, * FROM inventory WHERE deleted_at IS NULL"):
        data = dict(row)
        rank = (
            sum(1 for f in SAFETY_FIELDS if (data.get(f) or "").strip()),
            data["rowid"],
        )

        keys = []
        cas = (data.get("cas_numbers") or "").strip()
        if cas:
            keys.append(("cas", cas))
        name = norm_name(data.get("product_name_complete"))
        if name:
            keys.append(("nom", name))

        for key in keys:
            current = index.get(key)
            if current is None or rank > current[0]:
                index[key] = (rank, data)

    return index


def lookup(index: dict, csv_row: dict) -> tuple[dict | None, str]:
    cas = (csv_row.get("cas_numbers") or "").strip()
    if cas and ("cas", cas) in index:
        return index[("cas", cas)][1], "cas"
    name = norm_name(csv_row.get("product_name_complete"))
    if name and ("nom", name) in index:
        return index[("nom", name)][1], "nom"
    return None, "aucun"


def build_rows(named: list[dict], index: dict, columns: list[str], place: str, stamp: str):
    """Developpe le compteur en lignes de base. Retourne (lignes, statistiques)."""
    enrich_columns = [c for c in columns if c not in CSV_COLUMNS and c not in NOT_COPIED]

    new_rows: list[dict] = []
    stats = {"cas": 0, "nom": 0, "aucun": 0}
    exclus: list[dict] = []
    anomalies: list[dict] = []

    for csv_row in named:
        count = parse_count(csv_row.get(COUNT_COLUMN))

        if count is None:
            anomalies.append(csv_row)
            continue
        if count == 0:
            exclus.append(csv_row)
            continue

        source, how = lookup(index, csv_row)
        stats[how] += count

        for i in range(count):
            row = {c: "" for c in columns}

            if source:
                for col in enrich_columns:
                    value = source.get(col)
                    row[col] = "" if value is None else value

            for col in CSV_COLUMNS:
                row[col] = clean(csv_row.get(col))

            row["place"] = place
            row["processed_at"] = stamp
            row["version"] = 1
            row["deleted_at"] = None

            # La graine porte la position GLOBALE, pas l'index dans le produit : deux
            # lignes du CSV decrivant le meme produit au meme conditionnement
            # produiraient sinon le meme hash, donc un unique_id en double.
            seed = "|".join([row["product_name_complete"], row["cas_numbers"],
                             row["mass (g)"], row["volume (l)"], str(i), str(len(new_rows))])
            short = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:8]
            row["unique_id"] = f"{datetime.now():%Y%m%d_%H%M%S}_{short}"

            new_rows.append(row)

    return new_rows, stats, exclus, anomalies


def write_report(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Remplace les lignes d'un emplacement par un CSV de recomptage."
    )
    parser.add_argument("--csv", required=True, help="CSV source (recomptage terrain)")
    parser.add_argument("--db", default="inventory.sqlite", help="Base inventaire")
    parser.add_argument("--place", required=True, help="Valeur exacte de la colonne place")
    parser.add_argument("--encoding", default="cp1252", help="Encodage du CSV")
    parser.add_argument("--expect-sha256", default="", help="Refuse un CSV different de celui attendu")
    parser.add_argument("--dry-run", action="store_true", help="N'ecrit rien, produit le rapport")
    parser.add_argument("--report", default="", help="Chemin du rapport")
    args = parser.parse_args(argv)

    csv_path = Path(args.csv)
    db_path = Path(args.db)
    if not csv_path.exists():
        raise SystemExit(f"CSV introuvable : {csv_path}")
    if not db_path.exists():
        raise SystemExit(f"Base introuvable : {db_path}")

    report_path = Path(args.report) if args.report else csv_path.with_name(
        csv_path.stem + "_rapport.txt"
    )

    named, digest, total_lines = read_csv(csv_path, args.encoding)

    if args.expect_sha256 and not digest.startswith(args.expect_sha256):
        raise SystemExit(
            f"Le CSV a change depuis l'analyse.\n  attendu : {args.expect_sha256}...\n"
            f"  trouve  : {digest[:32]}...\nRelancer l'analyse avant d'importer."
        )

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    columns = [r[1] for r in conn.execute("PRAGMA table_info(inventory)")]
    stamp = datetime.now().isoformat(timespec="seconds")

    before_total = conn.execute(
        "SELECT COUNT(*) FROM inventory WHERE deleted_at IS NULL"
    ).fetchone()[0]
    before_place = conn.execute(
        "SELECT COUNT(*) FROM inventory WHERE deleted_at IS NULL AND place = ?", (args.place,)
    ).fetchone()[0]

    index = build_enrichment_index(conn)
    new_rows, stats, exclus, anomalies = build_rows(named, index, columns, args.place, stamp)

    # Lignes de l'emplacement qui n'ont aucune contrepartie dans le CSV.
    csv_cas = {(r.get("cas_numbers") or "").strip() for r in named if (r.get("cas_numbers") or "").strip()}
    csv_nom = {norm_name(r.get("product_name_complete")) for r in named}
    orphelines = [
        dict(r) for r in conn.execute(
            "SELECT rowid, * FROM inventory WHERE deleted_at IS NULL AND place = ?", (args.place,)
        )
        if (r["cas_numbers"] or "").strip() not in csv_cas
        and norm_name(r["product_name_complete"]) not in csv_nom
    ]

    report = [
        f"Import emplacement '{args.place}' - {stamp}",
        f"mode                 : {'DRY-RUN (aucune ecriture)' if args.dry_run else 'ECRITURE'}",
        "",
        f"CSV                  : {csv_path}",
        f"  sha256             : {digest}",
        f"  encodage           : {args.encoding}",
        f"  lignes lues        : {total_lines}",
        f"  lignes de bourrage : {total_lines - len(named)} (ni nom ni CAS, ignorees)",
        f"  lignes nommees     : {len(named)}",
        "",
        f"Flacons a creer      : {len(new_rows)}",
        f"  enrichis par CAS   : {stats['cas']}",
        f"  enrichis par nom   : {stats['nom']}",
        f"  sans enrichissement: {stats['aucun']}",
        "",
        f"Compteurs            : total actif {before_total} -> {before_total - before_place + len(new_rows)}",
        f"                       '{args.place}' {before_place} -> {len(new_rows)}",
        "",
        f"--- {len(exclus)} produits NON importes (case exemplaires vide = plus de stock) ---",
        "    A RELIRE : ces produits sortent de l'inventaire.",
    ]
    for r in sorted(exclus, key=lambda r: (r.get("product_name_complete") or "").lower()):
        cas = (r.get("cas_numbers") or "").strip() or "-"
        mass = (r.get("mass (g)") or "").strip() or "-"
        vol = (r.get("volume (l)") or "").strip() or "-"
        report.append(f"    {(r.get('product_name_complete') or '')[:52]:52s} CAS {cas:14s} m={mass:>8s} v={vol:>6s}")

    report += ["", f"--- {len(orphelines)} lignes '{args.place}' sans contrepartie dans le CSV (soft-delete) ---"]
    for d in orphelines:
        report.append(f"    rowid {d['rowid']:5d}  {(d['product_name_complete'] or '(sans nom)')[:52]:52s} {d['cas_numbers'] or '-'}")

    if anomalies:
        report += ["", f"--- {len(anomalies)} lignes a compteur illisible (ignorees) ---"]
        for r in anomalies:
            report.append(f"    {(r.get('product_name_complete') or '')[:52]:52s} '{r.get(COUNT_COLUMN)}'")

    if args.dry_run:
        report += ["", "Aucune ecriture effectuee."]
        write_report(report_path, report)
        print("\n".join(report))
        print(f"\nRapport ecrit : {report_path}")
        conn.close()
        return 0

    # --- Ecriture -----------------------------------------------------------
    conn.close()

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backup_db import run_backup, DEFAULT_REMOTE_DIR

    code = run_backup(
        db=db_path,
        local_dir=db_path.parent / "backups",
        remote_dir=Path(DEFAULT_REMOTE_DIR),
        keep_local=14,
        keep_remote=30,
        logfile=db_path.parent / "backups" / "backup.log",
    )
    if code == 1:
        raise SystemExit("Snapshot prealable impossible : import annule.")
    report += ["", f"Sauvegarde prealable : code {code} ({'complete' if code == 0 else 'locale seule, copie hors-machine en echec'})"]

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    deleted = [r[0] for r in conn.execute(
        "SELECT rowid FROM inventory WHERE deleted_at IS NULL AND place = ?", (args.place,)
    )]
    conn.execute(
        "UPDATE inventory SET deleted_at = ? WHERE deleted_at IS NULL AND place = ?",
        (stamp, args.place),
    )
    for rowid in deleted:
        conn.execute(
            "INSERT INTO edit_log (inventory_rowid, action, field_changes, user_ip) VALUES (?, ?, ?, ?)",
            (rowid, "delete", json.dumps({"deleted_at": stamp, "raison": f"import {csv_path.name}"}), AUDIT_ACTOR),
        )

    col_list = ", ".join(f'"{c}"' for c in columns)
    placeholders = ", ".join(["?"] * len(columns))
    for row in new_rows:
        cursor = conn.execute(
            f"INSERT INTO inventory ({col_list}) VALUES ({placeholders})",
            [row[c] for c in columns],
        )
        conn.execute(
            "INSERT INTO edit_log (inventory_rowid, action, field_changes, user_ip) VALUES (?, ?, ?, ?)",
            (cursor.lastrowid, "create",
             json.dumps({"source": csv_path.name, "unique_id": row["unique_id"]}, ensure_ascii=False),
             AUDIT_ACTOR),
        )

    # Index en contenu externe : une reconstruction globale est plus simple et plus sure
    # qu'une synchronisation ligne a ligne apres un import en masse.
    conn.execute("INSERT INTO inventory_fts(inventory_fts) VALUES('rebuild')")
    conn.commit()

    after_total = conn.execute("SELECT COUNT(*) FROM inventory WHERE deleted_at IS NULL").fetchone()[0]
    after_place = conn.execute(
        "SELECT COUNT(*) FROM inventory WHERE deleted_at IS NULL AND place = ?", (args.place,)
    ).fetchone()[0]
    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    conn.execute("INSERT INTO inventory_fts(inventory_fts) VALUES('integrity-check')")
    conn.close()

    report += [
        "",
        f"Lignes soft-deletees : {len(deleted)}",
        f"Lignes creees        : {len(new_rows)}",
        f"Verification         : total actif {after_total}, '{args.place}' {after_place}",
        f"                       PRAGMA integrity_check : {integrity}",
        f"                       FTS integrity-check : ok",
    ]
    write_report(report_path, report)
    print("\n".join(report[-8:]))
    print(f"\nRapport ecrit : {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
