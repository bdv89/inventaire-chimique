# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Chemical inventory web server (FastAPI + SQLite) for the lab: search, create/edit bottles,
ICPE summary, stock per product, label and cabinet-QR printing, usage metrics, read-only MCP.
CAS numbers are handled automatically: checksum-validated on entry, the matching SDS is linked
by CAS, and creation starts from an existing (name, CAS) template.

> **Depuis le 2026-09-30, ce depot ne contient plus que le serveur.** Les outils
> ponctuels (audits, enrichissement, telechargement SDS) sont dans `../tools/`
> (depot git separe, venv `tools/.venv`, `--db` obligatoire) — voir
> `../tools/README.md`. Dans ce fichier et dans `docs/`, les commandes d'outils se
> lancent depuis `04_picture_to_CAS/`.

**Core Scripts (serveur):**

| Script | Description |
|--------|-------------|
| `server_display/backup_db.py` | **Reliable DB backup** (VACUUM INTO + integrity + offsite copy + retention) |
| `server_display/run.py` | FastAPI server entry point |
| `server_display/server.py` | Legacy ThreadingHTTPServer |

**Outils (`../tools/`):**

| Script | Description |
|--------|-------------|
| `sds/find_sds-master/find_sds/find_sds.py` | SDS downloader (ChemBlink, 2015-2018) |
| `sds/download_sds_browser.py` | **Playwright SDS downloader (Fisher, 2025)** - Recommended |
| `audit/audit_sds_age.py` | Extract SDS revision dates, identify outdated files |
| `audit/audit_cas_quality.py` | **CAS discordance audit — read-only.** Broken CAS, several products under one CAS, missing pictograms, `cas_validated` drift |
| `enrich/apply_cas_repairs.py` | Applies CAS repairs (auto-detected, or `--fix ROWID:CAS`). Dry-run by default |
| `enrich/apply_picto_propagation.py` | Copies GHS pictograms from a twin bottle of the same CAS. Dry-run by default |
| `lib/safe_write.py` | Shared write guard for the two above: mandatory backup, `edit_log`, FTS rebuild |
| `enrich/enrich_inventory_pubchem.py` | Enrich SQLite with PubChem GHS data |
| `enrich/enrich_from_sds.py` | Extract H/P from SDS PDFs |
| `enrich/generate_hints_llm.py` | Generate hint/storage from H/P codes via LLM |

**Directories:**

| Directory | Purpose |
|-----------|---------|
| `server_display/SDS/` | Production SDS files |
| `server_display/SDSMAJ/` | Staging for SDS updates |

## Quick Start

```bash
# Start server (FastAPI) - lecture protegee optionnelle (ecriture toujours ouverte)
cd server_display && venv/bin/python run.py --db inventory.sqlite \
    --read-password "lecteur" --rate-limit 60

# Start server (acces public en lecture, ecriture ouverte)
cd server_display && venv/bin/python run.py --db inventory.sqlite

# Auto-start server at Windows login (see docs/server-operation.md)
# Scheduled task "InventoryServer" runs server_display/start_server.bat

# Reliable DB backup (local + offsite copy to network share) - see docs/server-operation.md
cd server_display && venv/Scripts/python backup_db.py --keep-local 14 --keep-remote 30
# Scheduled task "InventoryBackup" runs it twice daily, independent of web traffic

# Outils : depuis 04_picture_to_CAS/, avec tools/.venv
# Download missing SDS (Playwright - recommended for fresh SDS)
tools/.venv/Scripts/python tools/sds/download_sds_browser.py --db 260304/server_display/inventory.sqlite --outdated-only --source fisher --sds-dir 260304/server_display/SDSMAJ

# Enrich H/P from SDS (--sds-dir defaults to SDS/ next to the db)
tools/.venv/Scripts/python tools/enrich/enrich_from_sds.py --db 260304/server_display/inventory.sqlite

# Audit SDS age
tools/.venv/Scripts/python tools/audit/audit_sds_age.py --db 260304/server_display/inventory.sqlite

# Generate hints from H/P codes (LLM)
tools/.venv/Scripts/python tools/enrich/generate_hints_llm.py --db 260304/server_display/inventory.sqlite
```

## CLI Arguments Reference

### server (run.py / server.py)

| Argument | Default | Description |
|----------|---------|-------------|
| `--db` | inventory.sqlite | Inventory database path |
| `--host` | 0.0.0.0 | Server host |
| `--port` | 8000 | Server port |
| `--sds-root` | server_display/ | SDS files root directory |
| `--metrics-db` | server_display/metrics.sqlite | Metrics database |
| `--edit-password` | (empty) | No effect: editing is open (see server_display security note) |
| `--read-password` | (empty) | Password for reading (empty = public access) |
| `--rate-limit` | 60 | Rate limit: requests/minute per IP |
| `--backup-dir` | server_display/backups | **No effect** since 2026-08-07 — backups belong to `backup_db.py` alone |
| `--backup-keep` | 7 | **No effect** since 2026-08-07 — see `docs/server-operation.md` |
| `--workers` | 1 | Uvicorn workers (FastAPI only) |
| `--reload` | false | Auto-reload for dev (FastAPI only) |

## Database Schema

### server_display/inventory.sqlite

| Table | Purpose |
|-------|---------|
| `inventory` | Main inventory data + enrichment columns |
| `inventory_fts` | FTS5 full-text search index |
| `edit_log` | Audit log for modifications |

**Key columns:**

```sql
-- Identifiers
inchikey TEXT, pubchem_cid INTEGER, chembl_id TEXT, chebi_id TEXT

-- Validation
-- Last written 2026-10-04: records the outcome of the pubchem_local enrichment pass,
-- NOT whether the CAS is valid. Written by ../tools/opendata/enrich_inventory_local.py.
-- 1=enriched, -1=pass failed, 0=not processed / CAS not in local PubChem.
-- For real CAS validity run tools/audit/audit_cas_quality.py. See docs/database-enrichment.md.
cas_validated INTEGER DEFAULT 0,
sds_validated INTEGER DEFAULT 0,    -- 0=unchecked, 1=valid, -1=mismatch

-- Enrichment
enrichment_source TEXT,             -- e.g., "pubchem_local,chebi"
ghs_source TEXT,                    -- "sds_validated" or "pubchem"

-- User columns
hint TEXT, storage TEXT, place TEXT, code_produit TEXT,
reference_person TEXT, project_name TEXT
```

## Key Technical Details

**CAS handling (server):**
- Entry: CAS checked by checksum (`validate_cas_checksum`, `app/utils.py`)
- SDS: writing a CAS links `SDS/<cas>-SDS.pdf` when it exists (`_sds_for_cas`, `app/routes/inventory.py`)
- Creation: template picker by (name, CAS), `GET /api/suggest`

**PubChem Integration:**
- Free API, no key required (5 req/s rate limit)
- CAS lookup: PUG View -> Synonyms -> xrefs/RN
- Results cached in SQLite

**H/P Enrichment (two sources):**
1. **SDS PDFs** (`tools/enrich/enrich_from_sds.py`): Extracts H/P from Section 2
2. **PubChem** (`tools/enrich/enrich_inventory_pubchem.py`): API-based GHS data

## UI Design System

**Layout — five bands (`index.html`, `body.app-screen`):**

① `.site-header` identity + page navigation · ② `.controls` act on the data (search left,
IN/OUT/SDS/add/export right) · ③ `.columns-bar` configure the display · ④ `.table-wrap` data +
sorting · ⑤ `.statusbar` counters + pagination.

The SDS upload button (`label.btn-sds#stats-sds`, count + `+`) lives in ②, not ⑤: in the
status bar it looked like the non-clickable counters. It uses its **own** class `btn-sds`,
never `upload-btn`: `upload.js` binds the IN/OUT *video* upload to every `.upload-btn input`,
so a SDS PDF would also be sent as a video.

Full-height layout: the page never scrolls, only the table does. Three CSS facts hold this
together and must not be picked apart:

- `.table-wrap` needs a **bounded height** (`flex: 1` + `min-height: 0` under `app-screen`,
  `max-height: 70vh` otherwise). Without it the panel stretches over the whole list, its
  scrollport never scrolls, and `position: sticky` on `th` **never activates**.
- `body.app-screen .shell` needs **both** `min-width: 0` and an explicit `width: 100%`:
  `margin: 0 auto` on the cross axis disables flex stretching, and the shell would size to
  its content (1225px) instead of the screen.
- `#toggle-row` in the mobile media query needs `justify-content: flex-start`. The base rule
  centres it; once it overflows, centring pushes items off **both** edges and `scrollLeft`
  cannot go negative — the first buttons become permanently unreachable.

`body.app-screen` is carried by `index.html` **only**. `icpe.html`, `stock.html` and
`metrics.html` share `styles.css` and must keep normal scrolling.

**Stock page (`stock.html` + `stock-app.js`, `GET /api/stock`):** one row per product —
bottle count, total mass, total volume, split across the four sites. Mass and volume are
**never** added together: the two columns are mutually exclusive and no density is stored.
Aggregation runs in Python through `parse_number` (the columns are TEXT holding typos that
`CAST` reads wrong), the CAS is validated before it is used as a grouping key, and an
unrecognised place lands in an "Autre" column rather than being dropped. Full rationale:
`server_display/CLAUDE.md`.

**Table density — scoped to `#table`:**

`#table { table-layout: fixed }` plus one `#table th[data-col="..."] { width }` rule per
column. Without it a single bad value in one cell sets the width of all 200 rows.
Cell padding, `nowrap`, ellipsis and column widths are all scoped to `#table` (present on
the inventory page only), so `#icpe-table` and the `.daily-table` of `metrics.html` keep the
global `th, td { padding: 12px 14px }` untouched.

**Per-column filter row:** `#table` has **two** header rows — labels (sort) and a
`.filter-row` of inputs sending `f_<column>` to `/api/search`. On `#table` the whole
`thead` is sticky and its `th` are `position: static`; a per-`th` `sticky; top: 0` would
slide the second row under the first while scrolling. Filter `th` carry **no** `data-col`,
so width rules keep targeting the first row only.

**Cells holding a LIST must be `flex-wrap: nowrap`** (`.pictos`, `.stmts`). Bounding a
column whose content is a list makes it overflow **vertically** instead, which cancels the
whole density gain — one tall row sets the height of its whole row.

**Row height modes:** `.rows-auto` on `<body>` (button `#row-height-btn`) switches between
compact (uniform rows, ellipsis, H/P chips capped at 3 + a `+N` counter) and auto height
(everything visible). The cap is applied **in CSS**, not in `app.js` — `renderStatements`
renders every chip so the switch stays instant and needs no re-render.

**Dark mode:** `theme.js` (loaded synchronously in `<head>`, no flash) toggles
`data-theme="dark"` on `<html>`; light is the *absence* of the attribute. It also sets
`.theme-switching` on `<html>` for two animation frames, which `:root.theme-switching *
{ transition: none !important }` uses to kill transitions during the switch. Without it any
element whose background comes from a theme variable **stays frozen on the previous theme**
until reload. Verify contrast **on a screenshot** — the DOM does not reveal this defect.

**Colors (server_display/static/styles.css):**

| Variable | Light | Dark | Usage |
|----------|-------|------|-------|
| `--bg-1` | `#FFFFFF` | `#17191b` | Primary background |
| `--bg-2` | `#F2F0E5` | `#22262a` | Secondary background |
| `--ink` | `#000000` | `#e8e6df` | Primary text |
| `--muted` | `#6F6E69` | `#9a9c96` | Secondary text |
| `--accent` | `#879A39` | `#a3b356` | Green (non-clickable) |
| `--blue` | `#4385BE` | `#5b9fd4` | Blue (active buttons: +, Export, IN, SDS links) |
| `--accent-2` | `#32373c` | `#4a5157` | Charcoal (OUT button) |
| `--danger` | `#cf2e2e` | `#e5544f` | Red (alerts, delete) |
| `--line` | `#D1CFC6` | `#34383c` | Borders |
| `--card` | `#FFFFFF` | `#22262a` | Panels |

`--blue` on white only reaches 3.93:1 — below the WCAG AA 4.5:1 floor for text. Use it as a
*background* (with light text) or as a border; `.pager-btn` uses a darker `#2f6291` for its
label instead.

**Pagination:** `state.offset` + `renderPagination` in `app.js`. The backend already
implemented `offset` and returns `total` (`app/routes/search.py`). Controls are targeted **by
class, never by id**, with one shared handler — adding a second pager above the table costs
HTML only.

**Template picker (creation):** the `+` button opens a two-panel picker — existing
bottles on the left, the selected one's sheet on the right — instead of a blank form.
The unit offered is the *(name, CAS)* pair, not the CAS: the same CAS under two names is
two templates, because what gets cloned is a container, not a molecule. Everything is
copied except `mass (g)` / `volume (l)`. Backed by `GET /api/suggest`
(`app/routes/suggest.py`), inventory data only — no PubChem, no network. Full rationale
and the measurements behind each decision: `server_display/CLAUDE.md`.

**Bulk creation — « Nombre d'exemplaires » (creation only):** one bottle = one row, so 5
creates **5 distinct rows**, never one row with multiplied mass (that would count as a
single bottle on the Stock page). The repetition happens **server-side** via a `_count` key
in the POST body — `POST /api/inventory` is capped at 10 requests/minute, so looping
`fetch` in the browser would burn half the quota on 5 bottles and a 429 would leave a
*partial* creation; server-side it is one request and one `commit()`, hence atomic.
`MAX_CREATE_COUNT = 20` is enforced in `app/routes/inventory.py` — writing is open without
authentication, so an unbounded `_count` would turn an anonymous POST into a mass insert;
the HTML `max` attribute guards nothing. The input's id is `create-count`, deliberately
outside the `field-<key>` scheme, because `getFormData` iterates `EDITABLE_FIELDS` and would
otherwise send the counter as a DB column. Details: `server_display/CLAUDE.md`.

**Toggle buttons (column visibility):**

Buttons are generated dynamically in `app.js` (`initToggleButtons`) from `viewColumns`:
every column listed in the `columnVisibility` object gets a toggle button. The two
identity columns (`product_name_complete`, `cas_numbers`) are intentionally left out of
`columnVisibility`, so they have no button and stay always visible.

| Button | Column | Default | Description |
|--------|--------|---------|-------------|
| `Emplacement` | place | visible | Location |
| `Masse / Volume` | mass_volume | visible | Mass/volume (virtual) |
| `Pictogrammes` | pictograms | visible | GHS pictograms |
| `Phrases H` | hazard_statements_text | hidden | GHS hazard phrases |
| `Phrases P` | precautionary_statements_text | hidden | GHS precautionary phrases |
| `Référent` | reference_person | **hidden** | Reference person(s) — empty on all 2412 rows |
| `Projet` | project_name | **hidden** | Project name — empty on all 2412 rows |
| `Hint` | hint | hidden | Notes (free text) |
| `Storage` | storage | hidden | Storage conditions (free text) |

State persisted in `localStorage` (keys: `columnVisibility`, `theme`, `rowHeight`, plus
`stockColumnVisibility` for the Stock page; the experimental instance suffixes all of them
with `Exp` — prod and exp are served from the same host, so unsuffixed keys would leak
between them). **This is the main promotion trap**: copying `app.js`, `theme.js` or
`stock-app.js` across without stripping the suffix wipes every production user's theme and
column choices. Adding a column to `viewColumns` + `columnVisibility` makes it toggleable
automatically (no HTML change).

The Stock page has its own toggle row (`.stock-columns`, built by `renderToggles`): every
column except `Produit` gets a button, only *hidden* columns are stored, and hiding the
sorted column falls back to the default sort. Details in `server_display/CLAUDE.md`.

**Cache busting:** bump `?v=N` on the changed asset in `index.html`. No restart is needed —
FastAPI re-reads `static/` on every request. `styles.css` is shared by the four pages: when
you touch it, re-check `icpe.html`, `stock.html` and `metrics.html`. All four now request the
same `?v=`; they had drifted (index `v=23`, icpe and metrics `v=16`), which served a stale
cached stylesheet on the secondary pages.

## Experimental instance

UI work happens on a parallel instance, **never** on `260304/server_display` which is
production (NSSM service `InventoryServer`, port 8000, `/inventory/` + `/inventaire/`,
backed up twice a day by the `InventoryBackup` task).

| | Production | Experimental |
|---|---|---|
| Code | `260304/server_display` | `260304-exp/server_display` |
| Port | 8000 | 8002 |
| nginx | `/inventory/`, `/inventaire/` | `/inventory-exp/` |
| Service | NSSM `InventoryServer` | NSSM `InventoryServer-Exp` |
| Database | `inventory.sqlite` | its **own copy** |

The exp instance must have its own copy of the database: writing is open without
authentication, so pointing it at the production database would really modify it. Copy with
`VACUUM INTO` (the technique used by `backup_db.py`) — a plain file copy is inconsistent
while the base is in WAL mode.

Install script: `serveur_automate/deploy/Add-InventoryServerExp-Service.ps1` (elevated).
Note that `nginx -s reload` **fails even when elevated** (the nginx master runs as another
account); applying an `services.conf` change requires `Restart-Service Nginx`, i.e. a 1-2s
outage for every proxied service — always run `nginx -t` first.

## Development Context & Philosophy

### Current Focus
- Chemical inventory server: reliable data, CAS-driven enrichment
- Quality target: 90-95% fidelity; prioritize robustness over automation
- Working mode: Solo, pragmatic; simple solutions over perfect architecture

### Default Approach
- Evolutionary approach: small, working increments
- Simple modules and standalone scripts
- Deterministic and traceable implementations
- Reasonable defaults; minimal configuration
- Clear logging over sophisticated error handling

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

## Version control

Under git since 2026-08-19 — public repo `bdv89/inventaire-chimique`, branch `main`.
Before that the project was versioned by dated directory copies (`260113`, `260125b`,
`260304`…), which is why sibling folders look like near-duplicates.

**Code only.** `.gitignore` keeps the data out, and that separation is deliberate: the
SQLite bases carry the real inventory (`edit_log` records client IP addresses,
`metrics.sqlite` logs requests), the CSVs are inventory exports, `SDS/`+`SDSMAJ/`+
`SDS_archive_*/`+`Chemicals_IN/` are ~261 MB of third-party vendor PDFs, and `DONE/` holds
label photos. Together they are 750 MB against ~2 MB of code. Database safety belongs to
`backup_db.py` (task `InventoryBackup`), never to git.

The repo is **public** since 2026-11-30, after a history rewrite (single squashed commit) that
removed internal infrastructure details. Keep them out: no internal IPs, host names, share
paths or absolute `D:\...` paths in tracked files. The backup share lives in
`BACKUP_REMOTE_DIR` or the untracked `server_display/backup_remote_dir.txt`.

## Documentation

Detailed documentation is available in `docs/`:

| Document | Content |
|----------|---------|
| [sds-automation.md](docs/sds-automation.md) | SDS download scripts, sources, CAS validation |
| [sds-age-management.md](docs/sds-age-management.md) | SDS age audit, renewal workflow |
| [database-enrichment.md](docs/database-enrichment.md) | Local databases (ChEMBL, ChEBI), H/P enrichment |
| [server-operation.md](docs/server-operation.md) | Server setup, API endpoints, editing, metrics |
| [troubleshooting.md](docs/troubleshooting.md) | Common errors and solutions |
| [plan_sds_playwright.md](docs/plan_sds_playwright.md) | Playwright implementation details |
