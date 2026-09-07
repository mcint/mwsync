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
from collections import Counter
from typing import Any, NamedTuple

from mwmap.core.misc import die
from mwmap.workspace import iter_mapping_upstreams, iter_page_mappings, select_mapping_upstreams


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


def reject_duplicate_paths(mappings: list[dict[str, Any]]) -> None:
    """Refuse a run that would act on one working file through two mappings.

    Two mappings for one `local_path` are a configuration mistake, not a way to
    track two upstreams — that is what an `upstreams` dictionary is for. Acting
    on both would fetch, merge, or push the same file twice, with whichever
    mapping ran last silently winning.
    """
    counts = Counter(mapping.get("local_path") for mapping in mappings)
    for local_path, count in counts.items():
        if count > 1:
            die(f"{local_path} is mapped {count} times; remove the duplicate from mwmap.yaml")


def select_mappings(config: dict[str, Any], path: str | None) -> list[dict[str, Any]]:
    """Return the page mappings for PATH, or every one when PATH is omitted.

    A named path must match exactly one mapping: no match is a typo, and two
    matches are the duplicate above. A workspace-wide read is left alone, so
    `status` can still list a duplicate rather than only refusing to run.
    """
    mappings = iter_page_mappings(config, path)
    if path is None:
        return mappings
    if not mappings:
        die(f"no page mapping for {path}")
    reject_duplicate_paths(mappings)
    return mappings


def select_upstreams(
    mappings: list[dict[str, Any]], upstream: str | None, *, all_upstreams: bool = False
) -> list[Target]:
    """Resolve explicit names, or each mapping's primary (all entries for fetch)."""
    targets = []
    for mapping in mappings:
        try:
            selected = (
                iter_mapping_upstreams(mapping)
                if all_upstreams and upstream is None
                else select_mapping_upstreams(mapping, upstream)
            )
        except ValueError as exc:
            die(str(exc))
        targets.extend(Target(mapping, name, record) for name, record in selected)
    return targets


def select_targets(
    config: dict[str, Any], args: argparse.Namespace, *, all_upstreams: bool = False
) -> list[Target]:
    """Resolve PATH and `--upstream` into the units of work a command acts on.

    Commands that reach a remote or write come through here, so a workspace-wide
    run is checked for duplicate paths too: without a PATH to narrow it, nothing
    else would catch the double write.
    """
    path = getattr(args, "path", None)
    mappings = select_mappings(config, path)
    if path is None:
        reject_duplicate_paths(mappings)
    return select_upstreams(
        mappings, getattr(args, "upstream", None), all_upstreams=all_upstreams
    )
