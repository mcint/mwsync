# Migration: `migrate`

`migrate` brings a working directory and configuration forward to what current tools expect. It is the single command that carries *eventually disposable* compatibility code: everything reachable from `migrate` exists only to move existing workspaces forward, and is expected to be retired or deleted once no workspace needs it.

Both legacy `mwsync.py` and the next-generation `mwmap.py` use `migrate` for
explicit schema and layout upgrades. The shared design below includes planned
framework work; normal sync commands still perform their usual working-file
and configuration writes.

## Architectural Principles

The migration system across both implementations follows four core rules:

1. **`fsck` detects; `migrate` fixes.** `fsck` is purely diagnostic (like `git fsck` or `brew doctor`); it never modifies working files or configuration. `migrate` is the corresponding mutator. When another command detects a legacy or outdated shape, it fails fast and instructs the user to run `migrate`.
2. **Safe vs. Risky Classifications.**
   - **`safe`**: Pure metadata or configuration additions that touch no working file bodies and make no network calls. Applied automatically without prompting.
   - **`risky`**: Operations that rename/move working files, touch remote APIs, or affect checked-out state. Prompted per finding with full change details (`y`/`N`), unless `--yes` is passed.
3. **Detector Semantics, Not Sequence Semantics.** Migrations inspect the workspace, recognize an obsolete shape via a `detect()` function, and repair it via `apply()`. There is no sequence ledger or load-bearing version number in configuration files. The workspace's own shape is the source of truth.
4. **Staged Retirement (Fixer → Gravestone → Nothing).** Because the installed base of working directories is untracked, older migrations are not deleted abruptly. At sunset, an active fixer's `apply()` logic is retired, leaving behind a diagnostic *gravestone* detector that recognizes the abandoned shape and prints a clear upgrade instruction rather than causing silent corruption.

---

## Scope & Coexistence

| | Legacy (`mwsync.py`) | Next generation (`mwmap.py`) |
| :--- | :--- | :--- |
| Durable configuration | `mwsync.yaml` | `_mwmap/mwmap.yaml` |
| Runtime/cache directory | `_cache/` | `_mwmap/cache/` |
| Mapping model | 1:1 page-to-file | multi-format mapping (page, tree, wiki) |
| Page identity | title-derived article key | stable MediaWiki `pageid` |

During the transition and coexistence period ([`coexistence.md`](coexistence.md)), the two tools maintain strict state separation:
- `mwsync.py migrate` reads and writes `mwsync.yaml` and `_cache/`.
- `mwmap migrate` reads and writes `_mwmap/` state. It may *read* legacy `mwsync.yaml` and `_cache/` (e.g., during article onboarding), but never modifies or deletes legacy files.
- Neither command overwrites working `.mw` files without explicit confirmation.

---

## Legacy Workspace Migration (`mwsync.py migrate`)

`mwsync.py migrate` updates an existing legacy `mwsync` workspace to the current layout. The rationale for choosing explicit migration over permanent compatibility shims is documented in [namespaces.md](namespaces.md).

### Usage

```bash
python3 mwsync.py migrate                # migrate every legacy entry
python3 mwsync.py migrate New_York       # migrate one article
python3 mwsync.py migrate --dry-run      # preview without writing
python3 mwsync.py migrate --yes          # auto-accept risky prompts
```

`migrate` resolves the optional `ARTICLE` argument the same way every other subcommand does (article key or local filename).

### Migration Classes

#### Safe Migrations (Applied without prompting)
Configuration metadata additions that do not alter working-file bodies:
- Add `namespace`, `namespace_name`, and `dbkey` to non-main entries whose `title` resolves cleanly through the cached namespace map (see [namespaces.md](namespaces.md) — *Namespace Metadata Source*). Main-namespace pages may omit these fields; the resolver and `fsck` derive `namespace: 0` and `dbkey` from `title`.

Printed output:
```text
<key>: added namespace metadata (namespace=<id>, dbkey=<dbkey>)
```

#### Risky Migrations (Per-entry prompt; `--yes` skips prompt)
These move or rename files the user might be editing or that contain checked-out state:
- Rename a literal-colon article key (e.g. `Talk:Software` → `Talk__Software`) under `wiki.articles`, and rename the corresponding cache directory (`_cache/Talk:Software/` → `_cache/Talk__Software/`) to match.
- Move a flat working file (`Talk__Software.mw`) into its namespace-aware location (`01ns_Talk/Software.mw`), creating intermediate directories as needed, and update the entry's `local` field.

Prompt format:
```text
<key>: ready to migrate this entry:
  rename key:  Talk:Software -> Talk__Software
  move file:   Talk:Software.mw -> 01ns_Talk/Software.mw
  move cache:  _cache/Talk:Software/ -> _cache/Talk__Software/
Apply? [y/N]
```
Anything other than `y`/`yes` (or non-TTY input without `--yes`) skips that entry.

### Atomicity & Out of Scope
- `mwsync.yaml` is updated atomically (via `_atomic_write` / `save_config`) only after all on-disk file and directory renames for that entry succeed. If a rename fails midway, `migrate` reports partial state and exits non-zero without saving config. Under `--dry-run` nothing is written.
- **Out of scope:** `migrate` does **not** convert flat `_cache/server--<key>.mw` snapshots (from pre-history versions). The legacy snapshot detection in `fsck` stays "report and tell user to re-fetch", per [legacy-cache-format.md](legacy-cache-format.md).

### Exit Status
- `0`: Every legacy entry needing migration was migrated, or nothing needed migration.
- `1`: At least one entry could not be migrated (declined prompt, rename failure, or cache-integrity error).

---

## Next-Generation Migration Framework (`mwmap migrate`)

`mwmap migrate` brings an `mwmap` workspace forward to current next-generation conventions.

**Implementation status:** the current command supports `PATH`, bare
single-candidate migration, and `--all` for upgrading existing mappings.
The detector package, legacy imports, `--dry-run`, and `--yes` described below
are planned work. See [the roadmap](../tasks.org), tasks `t0003` and `t0004`.

### Command Surface

```bash
mwmap migrate PATH            # migrate one local path
mwmap migrate                 # migrate the sole candidate; refuse multiple candidates
mwmap migrate --all           # explicitly migrate every candidate
mwmap migrate PATH --dry-run  # report what would change; write nothing
mwmap migrate --all --yes     # apply all risky findings without prompting
```

- Migration is article-at-a-time by default.
- Bare `migrate` operates only when exactly one existing `mwmap` local path needs a required migration; it refuses to guess among multiple candidates.
- Bulk work across the entire workspace requires `--all`.
- Importing an article that exists only in legacy `mwsync` state is optional onboarding; bare `migrate` never imports legacy articles implicitly without a named `PATH` or `--all`.
- `migrate` is idempotent. Running it twice produces no changes on the second run.

### The Migrations Package

Migrations in `mwmap` are structured as datestamped modules under `mwmap/src/mwmap/migrations/`:

```text
mwmap/src/mwmap/migrations/
    __init__.py                          # discovery, ordering, runner
    m20260813_single_to_multi_upstream.py
    m20260827_import_legacy_mwsync.py
```

#### Module Contract
```python
ID      = "20260827_import_legacy_mwsync"
SUMMARY = "Create mwmap mappings from legacy mwsync.yaml and _cache/"
KIND    = "import"           # "required" | "import"
RISK    = "risky"            # "safe" | "risky"
SUNSET  = "2027-06-01"       # advisory; see Retirement

def detect(ctx) -> list[Finding]:
    """Read-only. Return one Finding per unit of work this migration
    would perform. Must not write, prompt, or mutate ctx."""

def apply(ctx, finding) -> None:
    """Perform exactly one Finding. May write _mwmap/ state."""
```

- `ctx` carries workspace root, loaded config, and resolved flags.
- `Finding` carries migration `ID`, human-readable description (used in `--dry-run` and prompts), and payload. Findings name a `local_path` where applicable so `migrate PATH` can filter them.
- `KIND`: `required` (repairs existing `mwmap` state; contributes warnings to `mwmap fsck`) vs. `import` (optional onboarding from legacy state).
- **Ordering Rule:** Every migration emits the current schema; migrations never write obsolete shapes. The runner re-runs detectors within the selected paths and migration kinds after a completed pass as a bug-check. Findings on unselected articles do not make that pass fail.
- **No Applied-Migration Ledger:** `mwmap.yaml` records no migration IDs. State is self-describing.
- **Advisory Breadcrumb:** An optional non-load-bearing `last_written_by: mwm/<version>` may be stamped into `mwmap.yaml`.

`mwmap fsck` reports required schema repairs, but does not run optional import
detectors or warn merely because a legacy article has not been imported.

### Next-Generation Catalog

#### `m20260813_single_to_multi_upstream` (Safe)
Rewrites legacy single-upstream mappings (carrying top-level `remote`, `pageid`, `remote_path`, `base_revid`) into the `primary_upstream` + `upstreams:` schema defined in [`multi-upstream.md`](multi-upstream.md), and drops any historical top-level `version` key.

#### `m20260827_import_legacy_mwsync` (Risky, `tasks.org` `t0004.1`)
Creates `mwmap` mappings directly from legacy `mwsync.yaml` and `_cache/<Article_Key>/` without manual retyping:
- **Detects:** An article in `mwsync.yaml` whose `local` file has no `page` mapping in `mwmap.yaml`.
- **Applies:** Derives a mapping, reading the local path, title, and base revision from `mwsync.yaml`, revision sidecars, and `refs/base`.
- **Page ID Resolution:** Because legacy state does not store MediaWiki `pageid`, resolves it from the base revision ID via API (falling back to title lookup). This network dependency classifies the migration as `risky`.
- **Safety Constraints:** Never writes to `mwsync.yaml` or `_cache/`; never overwrites working files. Refuses either pending `commit.json` or `commit.mw`, and any `merge.json`. Finish or abandon the legacy operation before importing.
- **Base Prerequisites:** Requires the local working file, an article-scoped clean `mwsync.py fsck ARTICLE` result, and a readable `refs/base` pointing into `history.jsonl` with its revision body present. `fsck` alone does not establish that all required state exists. Import records `refs/base`, never substitutes `refs/upstream`, and leaves `_mwmap/` unchanged for an article whose prerequisites fail. Ordinary uncommitted local edits may remain.
- **Layout Prerequisites:** Requires legacy state to already be in current `mwsync` shape. If it encounters colon keys or missing namespace metadata, it stops and directs the user to run `mwsync.py migrate ARTICLE` first. A flat snapshot without per-article history is refused; preserve it separately if wanted, then remove it and fetch into the current cache. Fetch alone does not establish `refs/base`: reconcile the working file through the legacy workflow before retrying. The importer never infers a base from an unknown working body.

### Interim Manual Procedure
Until `m20260827_import_legacy_mwsync` is deployed:
1. Initialize: `mwmap init` creates `_mwmap/`.
2. Register remotes: `mwmap remote add`.
3. Define mappings: Add entries to `_mwmap/mwmap.yaml` matching `mwsync.yaml`.
4. Verify: Run `mwmap status` and `mwmap fsck`.

### Exit Status
- `0`: Every finding in the selected scope was applied, or nothing was found.
- `1`: A finding could not be applied (declined risky prompt, write failure, unmet prerequisite, or bare `migrate` refusing multiple candidates).

---

## The Long-Term Role of `migrate`

`migrate` is **not** a temporary command that disappears after the `mwmap` $\rightarrow$ `mwsync` naming cutover ([`tasks.org`](../tasks.org) `t0007`). It remains a permanent fixture of the toolchain:

1. **Legacy Support Outlives Cutover:** Published legacy working directories of unknown age will continue to exist in the wild. Retaining `mwsync.py migrate` ensures those workspaces can always be brought forward.
2. **Graceful Evolution of Future Formats:** As the unified tool continues to develop (e.g. potential state directory renames like `_mw/`, or hub-format adapter storage), `migrate` provides the standard, non-destructive mechanism to upgrade on-disk data formats gracefully.
