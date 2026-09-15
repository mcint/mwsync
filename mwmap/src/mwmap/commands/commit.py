"""Implementation of `mwmap commit`.

Stages a pending edit for each changed working file (mirrors the legacy
`mwsync.py commit`, adapted to pageid-keyed cache dirs; see
docs/mwmap-migration-2026.md). `commit` records *what* to upload and the edit
summary; `push` later submits it. This is the Git-like split the user wanted:
edit -> commit -> push, rather than pushing the working tree directly.

Multi-upstream mappings stage one atomic JSON snapshot under `_mwmap/pending/`.
Legacy mappings retain `commit.mw` + `commit.json` in their page cache.
Re-running merge/pull does not auto-update a pending commit; re-commit after resolving.

Typical call stack:
  run_commit() -> _build_candidates() -> pending.stage() (or legacy write_pending_commit)
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import subprocess
import sys
import tempfile

from mwmap import pending
from mwmap.commands.selection import reject_duplicate_paths, select_mappings
from mwmap.core.misc import die
from mwmap.core.textmerge import has_conflict_markers
from mwmap.workspace import (
    cached_body_path,
    iter_mapping_upstreams,
    load_workspace_config,
    read_pending_commit,
    write_pending_commit,
)


def run_commit(args: argparse.Namespace) -> int:
    """Stage pending edits for changed working files (run `push` to publish)."""
    config = load_workspace_config(args.root)
    mappings = select_mappings(config, getattr(args, "path", None))
    reject_duplicate_paths(mappings)
    if not mappings:
        print("no page mappings to commit")
        return 0

    candidates, failures = _build_candidates(args, mappings)
    if not candidates:
        return 1 if failures else 0

    summary = _resolve_summary(args, candidates)
    if not summary:
        die("empty edit summary; aborting commit")

    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for mapping, text, existing in candidates:
        if "upstreams" in mapping:
            pending.stage(args.root, mapping, text, summary, now, _commit_targets(args, mapping))
            verb = "amended" if existing else "committed"
            print(f"{mapping['local_path']}: {verb} ({len(text)} chars)")
            continue
        meta = {
            "remote": mapping["remote"],
            "pageid": mapping["pageid"],
            "title": mapping.get("remote_path"),
            "local_path": mapping["local_path"],
            "base_revid": mapping.get("base_revid"),
            "summary": summary,
            "created_at": now,
        }
        write_pending_commit(args.root, mapping["remote"], mapping["pageid"], meta, text)
        verb = "amended" if existing else "committed"
        label = f"{mapping['remote']}:{mapping.get('remote_path')}"
        print(f"{label}: {verb} ({len(text)} chars, base {mapping.get('base_revid')})")
    print("Run 'mwmap push' to publish.")
    return 1 if failures else 0


def _build_candidates(args, mappings):
    """Return (committable [(mapping, text, existing_pending)], failure_count)."""
    candidates = []
    failures = 0
    for mapping in mappings:
        label = mapping["local_path"]
        target = args.root / mapping["local_path"]
        if not target.exists():
            print(f"{label}: no working file at {mapping['local_path']}; skipping")
            continue
        text = target.read_text(encoding="utf-8")
        if has_conflict_markers(text):
            print(
                f"{label}: unresolved conflict markers in {mapping['local_path']}; "
                "resolve before committing",
                file=sys.stderr,
            )
            failures += 1
            continue
        targets = _commit_targets(args, mapping)
        if "upstreams" in mapping:
            existing = pending.load(args.root, mapping)
            if existing is None and any(
                pending.read_target(args.root, mapping, name, record)
                for name, record in iter_mapping_upstreams(mapping)
            ):
                die(f"{mapping['local_path']}: publish the legacy pending edit before re-committing")
            if existing and any(
                t.get("receipt") and not t.get("done") for t in existing["targets"].values()
            ):
                die(f"{mapping['local_path']}: retry push to finish recording the saved edit before amending")
        else:
            existing = read_pending_commit(args.root, mapping["remote"], mapping["pageid"])
        if existing and not getattr(args, "amend", False):
            print(
                f"{label}: a pending commit already exists; run 'mwmap push' "
                "or 'mwmap commit --amend' to replace it",
                file=sys.stderr,
            )
            failures += 1
            continue
        if not getattr(args, "allow_empty", False) and all(
            _matches_base(args.root, record, text) for _name, record in targets
        ):
            print(f"{mapping['local_path']}: nothing to commit (matches all target bases)")
            continue
        candidates.append((mapping, text, existing))
    return candidates, failures


def _commit_targets(args, mapping):
    """Resolve commit delivery intent without mutating the mapping."""
    try:
        targets = iter_mapping_upstreams(mapping)
    except ValueError as exc:
        die(str(exc))
    requested = getattr(args, "upstream", None)
    if requested:
        unknown = set(requested) - {name for name, _record in targets}
        if unknown:
            die(f"{mapping['local_path']}: unknown upstreams: {', '.join(sorted(unknown))}")
        targets = [(name, record) for name, record in targets if name in requested]
    return targets


def _matches_base(root, record, text):
    """Treat an uncreated target or an absent cached base as needing a commit."""
    if record.get("state") == "not_created":
        return False
    path = cached_body_path(root, record["remote"], record["pageid"], record.get("base_revid"))
    return path.exists() and path.read_text(encoding="utf-8") == text


def _resolve_summary(args, candidates):
    """Return the edit summary from -m, or prompt an editor for a single page."""
    summary = getattr(args, "message", None)
    if summary:
        return summary.strip()
    if len(candidates) > 1:
        die("committing multiple pages requires -m/--message")
    mapping, _text, existing = candidates[0]
    default = str(existing.get("summary", "")) if existing else ""
    return _prompt_summary(mapping, default)


def _prompt_summary(mapping, default=""):
    """Open $VISUAL/$EDITOR for an edit summary (copied from mwsync _edit_summary)."""
    comment = (
        f"\n# Edit summary for committing {mapping['local_path']}.\n"
        "# Lines starting with '#' are stripped; an empty summary aborts the commit.\n"
    )
    fd, tmp_path = tempfile.mkstemp(suffix=".mwmap-summary.txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(default + comment)
        editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
        subprocess.run([editor, tmp_path])
        with open(tmp_path, "r", encoding="utf-8") as handle:
            raw = handle.read()
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
    lines = [line for line in raw.splitlines() if not line.startswith("#")]
    return "\n".join(lines).strip()
