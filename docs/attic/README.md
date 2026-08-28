# Attic

Superseded design documents, kept as a record rather than as guidance.

Nothing here describes how the tools currently work. These files are
retained because they record decisions and reasoning that the live
documents assume but do not restate — read them for history, not for
instructions. Current specifications live one directory up in `docs/`.

Path references *inside* these files predate the move and are not
rewritten; `docs/mwsync-ng-CLAUDE.md` in the prose means the copy now
sitting beside it here. Leaving the bodies untouched keeps them usable as
a record of what was actually written at the time.

This directory is tracked in git, unlike the local-only `cruft/`
directory, which is excluded through `.git/info/exclude` and is not part
of the repository.

## Contents

- `mwsync-ng.md` — the merged June 2026 next-generation plan, combining
  the three model proposals below with Rob's answers to the open
  questions. Overtaken by the actual `mwmap` subtree import on
  2026-08-13; the roadmap that replaced it is `tasks.org`.
- `mwsync-ng-CHATGPT.md` — ChatGPT's architecture proposal for the
  next-generation tool.
- `mwsync-ng-CLAUDE.md` — Claude's strategy note on migrating `mwmap`
  into the next-generation `mwsync`. Written while `mwmap` was a separate
  repository reached through an untracked symlink, and it still describes
  that arrangement, which no longer exists.
- `mwsync-ng-GEMINI.md` — Gemini's legacy-to-`mwmap` migration guide. A
  near-duplicate of the original `mwmap/docs/migration.md` draft, both of
  which are superseded by the current `mwmap/docs/migration.md`.
- `roadmap.md` — the `mwsync.py` cache redesign: the move from flat
  `_cache/server--<Article_Key>.mw` snapshots to per-article directories
  with revid-named revision files. Mainline implements this, so it reads
  as a description of current behavior rather than a plan; the
  authoritative account is `docs/architecture-mwsync.md`.
