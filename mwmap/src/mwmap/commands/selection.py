"""Shared PATH and `--upstream` selection for the page-scoped commands.

`workspace.select_mapping_upstreams` raises `ValueError` when a selection names
no single upstream; this module turns those into CLI exits. Commands resolve
every target here before building a remote or writing anything, so a rejected
selection leaves the cache, the working files, and `mwmap.yaml` untouched.

Typical call stack:
  commands.<verb>.run_*() -> select_targets() -> workspace.select_mapping_upstreams()
"""

from __future__ import annotations

import argparse
from typing import Any, NamedTuple

from mwmap.core.misc import die
from mwmap.workspace import iter_page_mappings, select_mapping_upstreams


class Target(NamedTuple):
    """One unit of work: a mapping and the upstream a command acts on.

    `mapping` owns the working-tree side (`local_path`, `format`); `record`
    owns the upstream side (`remote`, `remote_path`, `pageid`, `base_revid`)
    and is the object to mutate before saving. For a legacy single-upstream
    mapping the two are the same dictionary.
    """

    mapping: dict[str, Any]
    upstream: str
    record: dict[str, Any]


def select_mappings(config: dict[str, Any], path: str | None) -> list[dict[str, Any]]:
    """Return the page mappings for PATH, or every one when PATH is omitted.

    A named path must match exactly one mapping: no match is a typo, and two
    matches mean commands would act on the same working file twice.
    """
    mappings = iter_page_mappings(config, path)
    if path is None:
        return mappings
    if not mappings:
        die(f"no page mapping for {path}")
    if len(mappings) > 1:
        die(f"{path} is mapped {len(mappings)} times; remove the duplicate from mwmap.yaml")
    return mappings


def select_upstreams(mappings: list[dict[str, Any]], upstream: str | None) -> list[Target]:
    """Pair each mapping with the upstream record to act on, or exit nonzero."""
    targets = []
    for mapping in mappings:
        try:
            selected = select_mapping_upstreams(mapping, upstream)
        except ValueError as exc:
            die(str(exc))
        targets.extend(Target(mapping, name, record) for name, record in selected)
    return targets


def select_targets(config: dict[str, Any], args: argparse.Namespace) -> list[Target]:
    """Resolve PATH and `--upstream` into the units of work a command acts on."""
    mappings = select_mappings(config, getattr(args, "path", None))
    return select_upstreams(mappings, getattr(args, "upstream", None))
