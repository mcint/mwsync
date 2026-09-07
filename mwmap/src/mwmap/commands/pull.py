"""Implementation of `mwmap pull` — fetch then merge (mirrors `git pull`).

`pull` deliberately takes no `--upstream`: it stays on each mapping's primary
upstream, so a routine catch-up cannot quietly advance some other target's
base. Use `fetch --upstream` plus `merge --upstream` to move one explicitly.

Typical call stack:
  run_pull() -> select_targets() -> fetch.fetch_selected() -> merge.merge_selected()
"""

from __future__ import annotations

import argparse

from mwmap.commands.fetch import fetch_selected
from mwmap.commands.merge import merge_selected
from mwmap.commands.selection import select_targets
from mwmap.workspace import load_workspace_config


def run_pull(args: argparse.Namespace) -> int:
    """Fetch upstream for paired pages, then merge it into the working files."""
    config = load_workspace_config(args.root)
    targets = select_targets(config, args)
    if not targets:
        print("no page mappings to pull")
        return 0
    fetch_selected(args.root, config, targets)
    return merge_selected(args.root, config, targets)
