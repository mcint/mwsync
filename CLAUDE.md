# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repository scope

This repository holds two generations of the same tool, both usable today:

- **Legacy, established:** `mwsync.py` plus its sister scripts (`ledecopy.py`, `catmgr.py`, `rcmgr.py`, `wikimgr.py`) at the repo root, documented in `docs/` and tested by `tests/`.
- **Next generation:** `mwmap/`, imported as a subtree on the `mwmap` branch (not yet merged to `main`; `docs/repository-merge.md` is the import record). It carries its own `mwmap/CLAUDE.md`, `mwmap/AGENTS.md`, and `mwmap/tests/` — read `mwmap/CLAUDE.md` before working under `mwmap/`. Its design documents now live in the root `docs/`.

`mwmap` was always meant as "mwsync next generation", and this branch is now the development authority for both sides — no new implementation commits belong in the standalone pre-merge checkout. `tasks.org` at the repo root is the shared locked roadmap (task IDs locked 2026-08-13; it moved up out of `mwmap/` on 2026-08-17, so older references to `mwmap/tasks.org` mean this file). The naming cutover, where the next-generation tool takes over the `mwsync` name, is task `t0007`; until then legacy commands and state formats stay supported.

The merge is still in progress. `docs/` absorbed the `mwmap` design documents on 2026-08-27 (`tasks.org` task `t0012`), leaving `mwmap/docs/` holding only `preview.md` and `testing.md` until `t0012.3` and `t0012.4` resolve their name collisions with the root copies. `tests/` and `mwmap/tests/` and the per-level `CLAUDE.md` / `AGENTS.md` / `GEMINI.md` files are still parallel trees; consolidating those is `t0001.10`, not done. Don't cross-wire them ad hoc.

Both tools can edit the same `.mw` working files but keep independent sync state (`mwsync.yaml` + `_cache/` versus `_mwmap/mwmap.yaml` + `_mwmap/cache/`). Neither may silently rewrite the other's config or cache. Read `docs/coexistence.md` before switching tools on a shared file.

## Checks

```bash
pytest -q                                  # both suites from the root: 51 pass, 11 expected failures
pytest -q tests                            # legacy suite only (13 passing)
pytest -q mwmap/tests                      # next-generation suite (38 passing, 11 failing)
ruff check --no-cache .                    # enforced lint baseline
python3 -m py_compile mwsync.py ledecopy.py
python3 mwsync.py --help && python3 mwmap/mwmap.py --help
```

Those 11 failures are intentional TDD specifications for `tasks.org` task `t0002` (multi-upstream). Do not "fix" them by deleting, skipping, or hiding them behind a narrower test run; report them as the known baseline, separately from any new failure. `.github/workflows/checks.yml` encodes exactly that: lint, both `--help` entry points, the legacy suite, the next-generation suite with the `t0002` specs deselected, then a non-blocking step that displays the failing specs.

`pytest.ini` pins `testpaths` on purpose. The checkout contains local-only symlinks kept out of git via `.git/info/exclude` — `mwmap2/` (the standalone pre-merge `mwmap` checkout, archive reference only), `mwsync-electowiki/` (a live working directory holding real article content), and `feb2026/`. Do not collect, lint, or edit through them.

## mwsync.py (legacy CLI)

`mwsync.py` is a single-file Python 3 CLI that syncs individual MediaWiki articles between a local `.mw` working copy and a remote wiki (default: electowiki). Command shape and refs are deliberately git-like (`fetch` / `merge` / `commit` / `push` / `diff` / `log` / `show` / `checkout`).

There is no build system. Commands run against the script directly:

```bash
python3 mwsync.py --help                           # usage
python3 mwsync.py status                           # tracked articles + sync state
python3 mwsync.py add Maine                        # register by page name (no fetch)
python3 mwsync.py checkout https://electowiki.org/wiki/Maine  # register + fetch + merge
python3 mwsync.py fetch Maine                      # update _cache only, never local
python3 mwsync.py merge Maine                      # reconcile upstream → local
python3 mwsync.py restore Maine                    # discard local edits back to refs/base
python3 mwsync.py diff Maine                       # upstream vs local (uses git diff --no-index)
python3 mwsync.py commit Maine -m "summary"        # snapshot local edit as pending wiki commit
python3 mwsync.py push Maine                       # publish pending commit, then re-fetch
python3 mwsync.py migrate                          # bring legacy entries/layout forward
python3 mwsync.py fsck                             # check cache + ref consistency
python3 -m py_compile mwsync.py                    # syntax check before commit
```

Push requires `MWSYNC_MW_USER` and `MWSYNC_MW_PASSWORD` (MediaWiki bot credentials) in the environment. Diff/difftool shell out to `git` and `meld` respectively. Only runtime dep beyond the standard library is `PyYAML`.

### Architecture

Read `docs/architecture-mwsync.md` first — it is current and covers the runtime model in detail. `docs/attic/roadmap.md` describes the cache redesign that mainline now implements, and is retained as history rather than guidance (see `docs/attic/README.md`); `docs/legacy.md` describes the older `_cache/server--<Article_Key>.mw` snapshot format that is no longer read as normal state. `docs/fsck.md` and `docs/migrate.md` specify the detect/fix split between those two subcommands.

Things that aren't obvious from one file alone:

- **Three identities per article.** The *article key* (e.g. `New_York`) is the canonical entry name under `wiki.articles` in `mwsync.yaml` and is used to derive every cache path. The *MediaWiki page title* (`New York`) is what API calls use. The *local filename* (`New_York.mw`) is the editable working copy. `resolve_article_entry()` accepts either the key or the local filename and always returns the canonical key — downstream code must use the returned key to build cache paths, never the raw user argument.
- **Per-article cache layout.** Each article owns `_cache/<Article_Key>/` containing `history.jsonl` (chronological revision ledger, oldest → newest), revid-named bodies (`19778.mw`) with metadata sidecars (`19778.json`), pending commit files (`commit.mw`, `commit.json`), unresolved merge state (`merge.json`), and three single-revid ref files under `refs/`: `upstream` (latest fetched), `base` (revision the local file is based on), `last-pushed` (last successful push from this checkout). `latest` is intentionally not a single file — sync code needs those three states separated.
- **Fetch never touches the local working file.** `fetch` writes cache + `refs/upstream` only. `merge` is the sole code path that rewrites `<Article_Key>.mw`. `commit` snapshots the local file as a pending edit. `push` publishes that pending snapshot and re-fetches after a successful edit to resync `refs/upstream` and `refs/base`.
- **Depth is metadata-only by default.** `fetch --depth N` records metadata for N revisions but only guarantees the latest body. Use `--with-bodies` to actually download them. `show`/`diff`/`checkout` will fetch a missing single body on demand by revid.
- **Revision expressions.** `Article@upstream`, `Article@upstream^`, `Article@upstream~5`, `Article@<revid>` resolve via `history.jsonl` + refs. `Article.mw` refers to the local working file. These are parsed in `_resolve_revision_arg()`.
- **MediaWiki Action API, not REST.** All API calls go through `w/api.php` with `action=query|login|edit`. Do not introduce REST endpoints (`/w/rest.php/...`) without a deliberate reason — the Action API choice is documented in `docs/architecture-mwsync.md`.
- **CLI-style error handling.** Config helpers (`load_config`, `save_config`, `get_api_base`) and many resolvers print to stderr and `sys.exit(1)` on failure rather than raising. Treat them as terminal, not library APIs.
- **Atomic writes.** All cache + config writes go through `_atomic_write()` / temp-file + `os.replace()`. Preserve this when adding new write paths.
- **Legacy boundary.** If `_cache/server--<Article_Key>.mw` exists without the new layout, code stops with a migration message (`_check_legacy_cache`). Do not add code that reads the legacy snapshot as normal state.

Note that `mwmap/` reimplements this model rather than sharing it: stable MediaWiki pageids instead of title-derived article keys, `_mwmap/mwmap.yaml` mappings instead of `refs/` files. Some MediaWiki-facing logic was copied across deliberately — `docs/legacy-code-copy.md` records what and why.

## ledecopy.py

`ledecopy.py` is a sister tool that copies an English Wikipedia article's lede into an `mwsync`-compatible local draft (`{{Wikipedia|...}}` header + cleaned lede + `{{Fromwikipedia|...|oldid=...}}` attribution + categories) and registers the article in `mwsync.yaml` so it is ready for `mwsync.py commit --new`.

```bash
python3 ledecopy.py "New York"
```

Spec: `docs/ledecopy.md`. enwiki and electowiki API endpoints are hardcoded.

Things to know when working on it:

- **Imports from `mwsync.py` directly**, including private-named helpers (`_article_fields_from_title`, `_atomic_write`, `_fetch_page`, plus `load_config` / `save_config` / `minimal_config` / `USER_AGENT`). The spec calls this out as intentional — they share state via `mwsync.yaml` and are not a public/private boundary.
- **No override flag.** Pre-flight refuses if the local `.mw` exists, the article key is already in `mwsync.yaml`, the enwiki source is a redirect, or the electowiki page exists. Adding `--force` is in Future Directions; don't add one without a spec change.
- **Top-of-page template stripper is intentionally narrow.** A small allowlist (`STRIP_EXACT_NAMES` plus `infobox ` and `pp-` prefixes), brace-matched, and stops at the first non-template, non-comment, non-whitespace token. The spec frames this as conservative on purpose — replacing it with a real wikitext parser is in Future Directions.
- **HTML-comment passthrough in the stripper.** Top-of-page `<!-- ... -->` runs are skipped so a comment doesn't block detection of the infobox below it. Preserve this when touching `_strip_top_templates`.
- **Categories come from the full source**, not the stripped lede — they live at the bottom of the wiki source, after the lede split point.

## Wiki-cache companion tools

`catmgr.py`, `rcmgr.py`, and `wikimgr.py` each cache one kind of target-wiki metadata for the single wiki described by the current `mwsync.yaml`. They share that config, `import mwsync` for its helpers, take `--config`, and write under `_cache/` alongside per-article state:

| Tool | Cache | Subcommands | Spec |
| --- | --- | --- | --- |
| `catmgr.py` | `_cache/categories/` | `fetch status list find check seed` | `docs/catmgr.md` (plus `docs/bulk-category.md`) |
| `rcmgr.py` | `_cache/_recent_changes/` (daily `.jsonl` partitions) | `fetch status log summary` | `docs/rcmgr.md` |
| `wikimgr.py` | `_cache/_titles/` (per-namespace `.jsonl`) | `fetch list` | `docs/list-cache.md` |

These are read-only against the wiki — none of them edit pages. `tests/test_rcmgr.py` covers `rcmgr.py`; the other two have no suite yet.

## Conventions

`AGENTS.md` is the source of truth for commit message style, code style, and PR expectations for root-level work; `mwmap/AGENTS.md` governs work under `mwmap/`. Honor them — don't restate them here. Notably at the root: short imperative commit subjects (e.g. `Add fetch dry-run guard - preserve local edits`), 4-space Python indentation, `snake_case`, keep dependencies to stdlib + PyYAML. Commits from a model append an attribution suffix like `(Claude)`.

For root-side changes, at minimum run `python3 -m py_compile mwsync.py ledecopy.py`, the affected test file, and exercise the affected subcommand, ideally with `--dry-run` where supported and in a temp directory rather than a live working copy.

Session activity is logged in `docs/llm-log.org` — one dated line per substantive change, appended under `* LLM log`, ending with an area tag (`:mwsync:`, `:mwmap:`, or `:repo:`). It covers both trees: the separate `mwmap/docs/llm-log.org` was merged into it on 2026-08-17. `docs/llm-summary.org` is a different thing — a periodic current-state assessment of the next-generation implementation — and moved up out of `mwmap/docs/` on 2026-08-27.
