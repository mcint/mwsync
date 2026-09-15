"""Implementation of `mwmap status`."""

from __future__ import annotations

import argparse

from mwmap import pending
from mwmap.commands.selection import select_mappings
from mwmap.core.misc import die
from mwmap.workspace import (
    iter_mapping_upstreams,
    load_page_info,
    load_workspace_config,
)


def run_status(args: argparse.Namespace) -> int:
    """Print configured remotes and the mappings (or one path's mapping)."""
    config = load_workspace_config(args.root)
    path = getattr(args, "path", None)
    remotes = config.get("remotes") or {}
    mappings = select_mappings(config, path)

    print(f"{len(remotes)} remotes")
    for name, remote in remotes.items():
        print(f"  {name} ({remote.get('type', 'unknown')}): {remote.get('location', '')}")
    print(f"{len(mappings)} mappings")
    for mapping in mappings:
        try:
            upstreams = iter_mapping_upstreams(mapping)
        except ValueError as exc:
            die(str(exc))
        for name, record in upstreams:
            ident = f"{record.get('remote', '?')}:{record.get('remote_path', '?')}"
            pageid = record.get("pageid")
            if pageid is not None:
                ident += f" (page {pageid})"
            if "upstreams" in mapping:
                details = [str(record.get("state", "tracked"))]
                if name == mapping.get("primary_upstream"):
                    details.append("primary")
                details.extend(_revision_status(args.root, record))
                if pending.read_target(args.root, mapping, name, record) is not None:
                    details.append("staged")
                ident += f" [{', '.join(details)}]"
            print(f"  {mapping.get('local_path', '?')} <- {ident}")
    return 0


def _revision_status(root, record) -> list[str]:
    """Describe one upstream's recorded base, fetched revision, and staged edit."""
    if record.get("state") == "not_created":
        return []
    remote, pageid = record.get("remote"), record.get("pageid")
    base = record.get("base_revid")
    details = [f"base {base if base is not None else 'unknown'}"]
    if not isinstance(remote, str) or pageid is None:
        return details
    info = load_page_info(root, remote, pageid) or {}
    current = info.get("current_revid")
    details.append(f"fetched {current}" if current is not None else "not cached")
    return details
