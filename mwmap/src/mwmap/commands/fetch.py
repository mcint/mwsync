"""Implementation of `mwmap fetch`.

Downloads the latest upstream revision for each paired page into the cache,
without touching the working tree (mirrors `git fetch`). `merge` then
integrates what `fetch` brought down; `pull` does both.

Typical call stack:
  run_fetch() -> select_targets() -> fetch_selected() -> sync.fetch_mapping() per target
"""

from __future__ import annotations

import argparse

from mwmap.commands.selection import Target, select_targets
from mwmap.sync import fetch_mapping, remote_for_mapping
from mwmap.workspace import load_workspace_config
from mwmap.core.remote import Remote


def run_fetch(args: argparse.Namespace) -> int:
    """Fetch upstream revisions for all paired pages (or one path) into cache."""
    config = load_workspace_config(args.root)
    targets = select_targets(config, args, all_upstreams=True)
    if not targets:
        print("no page mappings to fetch")
        return 0
    fetch_selected(args.root, config, targets)
    return 0


def fetch_selected(root, config, targets: list[Target]) -> None:
    """Fetch the given targets into cache and report each result."""
    remotes: dict[str, Remote] = {}
    for _mapping, _upstream, record in targets:
        label = f"{record.get('remote')}:{record.get('remote_path')}"
        if record.get("state") == "not_created":
            print(f"{label}: not_created; skipping fetch")
            continue
        remote = remote_for_mapping(config, record, remotes)
        metadata = fetch_mapping(root, remote, record)
        new_revid = metadata.get("revid")
        base_revid = record.get("base_revid")
        if new_revid == base_revid:
            print(f"{label}: up to date (rev {new_revid})")
        else:
            print(f"{label}: fetched rev {new_revid} (base {base_revid})")
