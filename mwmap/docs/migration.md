# Migration: `mwmap migrate`

`mwmap migrate` brings a working directory forward to what the current
`mwmap` expects. It is the single command that carries *eventually
disposable* code: everything reachable from `migrate` exists only to move
existing workspaces forward, and is expected to be deleted once no
workspace still needs it.

That definition is deliberately the same one legacy `mwsync.py migrate`
already uses (see [`../../docs/migrate.md`](../../docs/migrate.md)). The
two commands do different work on different state, but they answer the
same question: *what does this directory need in order to be current?*

## Scope

| | Legacy (`mwsync.py`) | Next generation (`mwmap.py`) |
| :--- | :--- | :--- |
| Durable configuration | `mwsync.yaml` | `_mwmap/mwmap.yaml` |
| Runtime/cache directory | `_cache/` | `_mwmap/cache/` |
| Mapping model | 1:1 page-to-file | multi-format mapping (page, tree, wiki) |
| Page identity | title-derived article key | stable MediaWiki `pageid` |

`mwmap migrate` **writes only `_mwmap/`**. It may *read* legacy
`mwsync.yaml` and `_cache/` state, but never modifies or removes it; see
[`../../docs/coexistence.md`](../../docs/coexistence.md).

## Command surface

```bash
mwmap migrate PATH            # migrate one local path
mwmap migrate                 # migrate the sole candidate; refuse multiple candidates
mwmap migrate --all           # explicitly migrate every candidate
mwmap migrate PATH --dry-run  # report what would change; write nothing
mwmap migrate --all --yes     # apply all risky findings without prompting
```

Migration is article-at-a-time by default. The no-argument form is a
convenience only when exactly one existing `mwmap` local path needs a
required migration; it refuses to choose among multiple paths. Bulk work
always requires `--all`.

Importing an article that exists only in legacy `mwsync` state is optional
onboarding, not a required repair. Such an import is considered only when
the user names `PATH` or passes `--all`; bare `migrate` never imports every
legacy article implicitly.

`migrate` is idempotent. Running it twice is a no-op on the second run,
and running it against a workspace still in active legacy use is safe.

## Relationship to `fsck`

`fsck` detects required repairs; `migrate` fixes them. Required migrations
share detectors with `fsck` rather than implementing the checks twice:

- `mwmap fsck` runs each required migration's `detect()` and reports its
  findings as warnings, alongside its own cache-integrity checks.
- `mwmap migrate` runs required detectors for the selected path or paths,
  then `apply()` for each finding.
- Import detectors are opt-in. `fsck` does not report an unmapped legacy
  `mwsync.yaml` article as a defect, and `migrate` runs import detectors
  only for an explicit `PATH` or `--all` selection.

A migration therefore only ever describes its condition once. `fsck`
never repairs, and no other subcommand may quietly fix a required legacy
shape; they fail and name `mwmap migrate` as the remedy. Optional import
detectors may instead be reused by informational commands without turning
intentional coexistence into a failed integrity check.

## The migrations package

Each migration is one datestamped module:

```
mwmap/src/mwmap/migrations/
    __init__.py                          # discovery, ordering, runner
    m20260813_single_to_multi_upstream.py
    m20260827_import_legacy_mwsync.py
```

The datestamp is the date the migration was written. It fixes a
deterministic run order and makes the retirement question ("how old is
this?") readable from the filename.

### Module contract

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

`ctx` carries the workspace root, the loaded config, and the resolved
flags. A `Finding` carries the migration `ID`, a human-readable
description printed under `--dry-run` and in prompts, and whatever
payload `apply()` needs. Findings name a `local_path` where one applies,
so `migrate PATH` can filter them.

`KIND` distinguishes a required repair to existing `mwmap` state from an
optional import of state owned by another tool. Discovery and ordering are
shared, but only `required` findings contribute migration warnings to
`fsck`.

Splitting `detect()` from `apply()` is what makes `--dry-run` free and
what lets `fsck` reuse the same code.

### Ordering rule

**Every migration emits the current schema.** A migration may never
write a shape that an earlier-dated migration exists to repair.

Without this rule, date ordering breaks: `m20260827_import_legacy_mwsync`
is newer than `m20260813_single_to_multi_upstream`, so if the importer
wrote pre-`upstreams:` entries, the upgrade would already have run past
them.

As a guard, the runner re-runs `detect()` after a completed pass, scoped
to the same selection the pass used. A finding still reported for a
selected path is a bug in one of the migrations; report it and exit
non-zero rather than looping. Findings for paths the selection excluded,
and import findings when the run did not opt into them, are expected and
are not re-checked.

## Detector semantics, not sequence semantics

Migrations are *detector-based*: each one inspects the workspace,
recognizes a shape, and repairs it. They are not an ordered chain applied
against a recorded position, as in a database migration framework.

This is the property that makes the files deletable. Each migration is
self-guarding, so removing one changes nothing for any workspace that
does not match its detector. A sequence-based design would trade that
away for ordering guarantees this project does not need.

Two consequences follow, and both are load-bearing:

- **No applied-migration ledger.** `mwmap.yaml` must not record which
  migration IDs have run. The workspace's own shape is the state;
  a second, divergent copy of it would break deletion — a recorded ID
  whose module no longer exists is unresolvable.
- **No version-keyed dispatch.** `migrate` already strips the historical
  top-level `version` key, on the grounds that the current schema is
  self-describing. Migrations must not reintroduce a version number that
  code branches on.

### Advisory breadcrumb

Distinct from the above, `mwmap` should stamp `last_written_by:
mwm/<version>` into `mwmap.yaml` on write. It is advisory only: useful in
a bug report to answer "what wrote this?", and safe precisely because no
code path ever reads it to make a decision. Adding a *load-bearing*
version key remains rejected.

## Risk classes

Following legacy `migrate`'s split:

- **`safe`** — metadata-only changes that touch no file on disk and no
  remote. Applied without prompting. One line printed per finding.
- **`risky`** — anything that moves or claims working files, or that
  depends on a network lookup. Prompted per finding with the full set of
  changes shown, `y`/`N`, unless `--yes` is given. Declining leaves the
  workspace unchanged for that finding; it remains detectable on a
  future run.

Non-TTY input without `--yes` skips risky findings rather than assuming
consent.

## Retirement

The installed base is unknown — `mwsync` is published under an MIT
license and has no telemetry and no version stamp in its config — so
"everyone has migrated" is not observable. Retirement is therefore two
stages, and `SUNSET` marks the first, not deletion:

```
fixer  ──SUNSET──>  gravestone  ──much later, or never──>  nothing
```

At `SUNSET`, delete the migration's `apply()`, its tests, and its
documentation, and keep a minimal detector that recognizes the abandoned
shape and refuses with an instruction:

> this workspace predates mwm 0.4; run `mwm 0.3 migrate` first, then upgrade.

The gravestone is cheap to carry indefinitely and is the difference
between a stranger getting a clear instruction and getting silent
corruption. Legacy `mwsync.py` uses this pattern already for the
pre-redesign `_cache/server--<key>.mw` layout.

## Migration catalog

### `m20260813_single_to_multi_upstream` — safe

Rewrites a page mapping that still carries top-level `remote`, `pageid`,
`remote_path`, and `base_revid` into the `primary_upstream` +
`upstreams:` schema described in
[`multi-upstream.md`](multi-upstream.md). Also drops the historical
top-level `version` key. This is the behavior `mwmap migrate` has today,
restated as a migration module.

### `m20260827_import_legacy_mwsync` — risky

Creates `mwmap` mappings from legacy `mwsync` state, so that a user with
an established `mwsync` working directory does not retype it. This
replaces the manual procedure below and implements root `tasks.org` task
`t0004.1`.

**Detects:** an article in `mwsync.yaml` whose `local` working file has
no corresponding `page` mapping in `mwmap.yaml`.

**Applies:** derives one page mapping — reading the local path, title,
and incorporated base revision from `mwsync.yaml`, the per-article
`_cache/<Article_Key>/` sidecars, and `refs/base`.

**Pageid resolution.** Legacy state records no MediaWiki `pageid`, and it
cannot be derived locally. Resolve it from the recorded base revid
through the API, falling back to title lookup only when the revid query
fails, and report which path was used. This network dependency is why
the migration is `risky`.

**Constraints:**

- Never writes `mwsync.yaml` or `_cache/`. A user who runs this migration
  must still be able to use legacy `mwsync.py` afterward.
- Never overwrites a working file. Import records a mapping for content
  that already exists locally; it does not fetch or rewrite bodies.
- Re-runnable. Articles already mapped are not findings.
- Records `base_revid` from legacy `refs/base`, not `refs/upstream`, so
  the imported mapping describes what is actually incorporated into the
  working file.
- Refuses an article with pending `commit.json` / `commit.mw` state or a
  `merge.json` operation. Finish or abandon that legacy operation before
  importing so the new mapping cannot silently omit staged or conflicted
  state.
- Requires a readable `refs/base` that points into `history.jsonl`, with
  its corresponding revision body present. It also requires the local
  working file and an otherwise clean article-scoped `mwsync.py fsck`
  result. A failed prerequisite leaves `_mwmap/` unchanged for that
  article.
- Does not reconcile an article that already has an `mwmap` mapping.
  Detecting and resolving cross-tool base drift is separate work under
  `tasks.org` `t0004.2` and `t0004.3`.

**Prerequisite.** The importer expects legacy state already at current
`mwsync` shape. For a colon-bearing article key, missing namespace
metadata, or an obsolete namespace-aware local path, it stops and names
`mwsync.py migrate ARTICLE` as the fix. The user then runs `mwsync.py fsck
ARTICLE` before retrying the import.

The flat `_cache/server--<key>.mw` snapshot is different: legacy
`mwsync.py migrate` does **not** convert it. The importer stops and explains
that the user must preserve the snapshot separately if wanted, remove it,
run `mwsync.py fetch ARTICLE` to populate the current per-article cache,
and verify that state with `mwsync.py fsck ARTICLE`. The importer never
guesses a base revision from the flat snapshot or the working file.

## Interim manual procedure

Until `m20260827_import_legacy_mwsync` lands, mapping an existing
`mwsync` directory is manual:

1. **Initialize**: `mwmap init` creates `_mwmap/`.
2. **Register remotes**: `mwmap remote add` defines the wikis previously
   managed by `mwsync`. The working tree is the `--root` directory itself
   and is not registered.
3. **Define mappings**: add entries to `_mwmap/mwmap.yaml` by hand that
   replicate the `wiki.articles` entries in `mwsync.yaml`.
4. **Verify**: `mwmap status` and `mwmap fsck`.

## Exit status

- `0` — every finding in the selected scope was applied, or the selection
  had nothing to apply. Findings outside the selection do not affect the
  status.
- `1` — nothing in scope could be applied, or something in scope failed: a
  risky finding the user declined, a failed write, a prerequisite not met,
  a finding still reported for a selected path after a completed pass, or
  bare `migrate` refusing to choose among multiple candidates. That
  refusal names the candidates and points at `migrate PATH` or `--all`,
  and writes nothing.

`mwmap` has a single error status; `core.misc.die` exits `1`. Do not
introduce a second failure code for migrate without changing that
convention deliberately.

## Relationship to legacy `mwsync.py migrate`

Legacy `migrate` is **not** obsoleted by the naming cutover
(`tasks.org` `t0007`). It remains the tool that brings an old `mwsync`
directory to current `mwsync` shape, which is the precondition the
importer above depends on. Retiring it is a separate decision that
requires answering how long legacy working directories are supported at
all — see Open questions.

## Open questions

Tentative; not yet decided, and nothing here should be treated as
settled architecture.

- **State directory name.** `_mwmap/` has no rationale once the command
  is no longer named `mwmap`. Reusing `_mwsync/` is rejected — it
  recouples durable state to a command name. `_mw/` (holding
  `mwmap.yaml` and `cache/`) is the leading candidate; the file name
  `mwmap.yaml` is kept regardless, because it describes the artifact
  rather than the tool. Any rename is itself a migration under this
  framework, plus a read fallback on the old path.
- **Command names.** `mws` / `mwm` are currently local shell aliases. If
  they become the shipped names, `t0007.1`'s recommendation changes.
- **Legacy end of life.** Whether legacy `mwsync.py` is eventually
  deleted or kept indefinitely under a legacy name. This decides whether
  `m20260827_import_legacy_mwsync` is genuinely disposable code or a
  permanent coexistence bridge.
