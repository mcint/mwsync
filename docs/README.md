# Documentation Guide

Both implementations share this documentation directory. The established CLI
is `mwsync.py` at the repository root; its next-generation replacement is
`mwmap/mwmap.py`. The latter is intended to take over the `mwsync` name after
the roadmap's explicit cutover.

## Start Here

- [Roadmap](../tasks.org): ordered work and locked task IDs.
- [Coexistence](coexistence.md): shared working files and independent sync state.
- [Migration](migrate.md): current legacy migration and the planned
  next-generation migration framework, in separate sections.
- [Migration assessment](mwmap-migration-2026.md): code reuse and command parity.
- [Testing](testing.md): shared contributor policy, commands, and known failures.
- [Installing](install.md): venv installs, console commands, and per-directory
  environment defaults (direnv).

## Next Generation

- [Architecture](architecture.md): mappings, remote backends, and cache layout.
- [Multi-upstream design](multi-upstream.md): mirror one working file to several wikis.
- [Preview](preview.md): rendering and reconciliation workflow.
- [Git command mapping](git-mapping.md): command vocabulary and planned semantics.
- [Hub format](hub-format.md): proposed content formats and conversion boundaries.

## Established Implementation

The `legacy-` prefix identifies the implementation that currently runs as
root `mwsync.py`; these documents remain relevant during coexistence.

- [Architecture](legacy-architecture.md): supported config and revision cache.
- [fsck](legacy-fsck.md): legacy integrity checks.
- [Preview](legacy-preview.md): established rendering and reconciliation behavior.
- [Namespace handling](namespaces.md) and [Git alignment](git-alignment.md).
- [Obsolete flat cache](legacy-cache-format.md): an older, unsupported storage
  format, retained for migration research.

Companion tools retain their own guides: [ledecopy](ledecopy.md),
[catmgr](catmgr.md), [rcmgr](rcmgr.md), and [title-list cache](list-cache.md).

## Project Records

- [Repository import](repository-merge.md): how both Git histories were preserved.
- [LLM log](llm-log.org): chronological changes.
- [LLM summaries](llm-summary.org): periodically updated assessments.
- [Attic](attic/README.md): superseded designs retained as history.

Run `make -C docs` from the repository root to render Markdown with Pandoc into
`docs/html/`. Generated files are ignored by Git.
Links between rendered guides use `.html`; links to other repository files
and historical documents lead back to their source locations.
