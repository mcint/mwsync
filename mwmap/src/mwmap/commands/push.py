"""Implementation of `mwmap push`.

Submits the pending commit staged by `mwmap commit` for each paired page to its
MediaWiki page (mirrors `git push`: you push what you committed, not the working
tree). The edit is guarded by the staged `base_revid`, so an upstream change
since that base is rejected as an edit conflict (resolve with `pull`, re-`commit`,
then retry). Creation uses title + createonly. Each confirmed write is recorded
before cache/config changes; a shared pending commit clears after all selected
deliveries complete. Legacy staging retains its existing per-page behavior.

The login/CSRF/edit primitives are copied from legacy mwsync.py (see
docs/mwmap-migration-2026.md); credentials come from the environment, never config.

Typical call stack:
  run_push() -> select_targets() -> remote.login() once per remote
             -> _push_multi_target() -> receipt -> exact revision -> cache/config
             -> pending.complete_target() (legacy targets use sync.push_mapping)
"""

from __future__ import annotations

import argparse
import os
import sys

from mwmap import pending
from mwmap.commands.selection import select_targets
from mwmap.core.mediawiki import MediaWikiEditConflict, MediaWikiError
from mwmap.core.misc import die
from mwmap.sync import push_mapping, remote_for_mapping
from mwmap.workspace import (
    cache_page_rev,
    load_workspace_config,
    save_workspace_config,
    update_cache_base,
)

USER_ENV = "MWMAP_MW_USER"
PASSWORD_ENV = "MWMAP_MW_PASSWORD"


def run_push(args: argparse.Namespace) -> int:
    """Publish staged commits to MediaWiki (run `commit` first)."""
    config = load_workspace_config(args.root)
    targets = select_targets(config, args)
    if not targets:
        print("no page mappings to push")
        return 0

    plan = []  # (target, meta, body)
    for target in targets:
        record = target.record
        label = f"{record.get('remote')}:{record.get('remote_path')}"
        staged = pending.read_target(args.root, target.mapping, target.upstream, record)
        if staged is None:
            print(f"{label}: nothing to push (no pending commit; run 'mwmap commit' first)")
            continue
        meta, body, _path = staged
        plan.append((target, meta, body))

    if not plan:
        return 0

    if getattr(args, "dry_run", False):
        for target, meta, body in plan:
            record = target.record
            label = f"{record.get('remote')}:{record.get('remote_path')}"
            print(
                f"would {'create' if meta.get('state') == 'not_created' else 'push'} "
                f"{label} (page {record.get('pageid')}, base "
                f"{meta.get('base_revid')}, {len(body)} chars): {meta.get('summary')}"
            )
        return 0

    if getattr(args, "upstream", None) is None and any(
        "upstreams" in target.mapping for target, _meta, _body in plan
    ):
        names = ", ".join(
            f"{target.record['remote']}:{target.record['remote_path']}" for target, _, _ in plan
        )
        try:
            confirmed = input(f"Push to {names}? [y/N] ").strip().lower() in {"y", "yes"}
        except (EOFError, KeyboardInterrupt):
            confirmed = False
        if not confirmed:
            die("push cancelled; use --upstream NAME to select a target explicitly")

    username = os.environ.get(USER_ENV, "")
    password = os.environ.get(PASSWORD_ENV, "")
    if any(not meta.get("receipt") for _, meta, _ in plan) and (not username or not password):
        die(f"push requires credentials; set {USER_ENV} and {PASSWORD_ENV}")

    remotes: dict = {}
    logged_in: set[str] = set()
    failures = 0
    for target, meta, body in plan:
        mapping, record = target.mapping, target.record
        label = f"{record.get('remote')}:{record.get('remote_path')}"
        remote = remote_for_mapping(config, record, remotes)
        if not meta.get("receipt") and remote.name not in logged_in:
            try:
                remote.login(username, password)
            except MediaWikiError as exc:
                die(f"login to remote {remote.name!r} failed: {exc}")
            logged_in.add(remote.name)
        try:
            if "upstreams" in mapping and pending.load(args.root, mapping) is not None:
                new_revid = _push_multi_target(args.root, target, remote, meta, body)
            else:
                new_revid = push_mapping(
                    args.root, remote, record, body, meta.get("summary", ""), meta.get("base_revid")
                )
            record["base_revid"] = new_revid
            save_workspace_config(args.root, config)
            pending.complete_target(args.root, mapping, target.upstream, record)
        except MediaWikiEditConflict as exc:
            commands = (
                f"mwmap fetch {mapping['local_path']} --upstream {target.upstream}; "
                f"mwmap merge {mapping['local_path']} --upstream {target.upstream}"
            )
            print(
                f"{label}: {exc}; run '{commands}', "
                "re-commit, then retry (pending commit kept)",
                file=sys.stderr,
            )
            failures += 1
            continue
        except (MediaWikiError, OSError) as exc:
            print(f"{label}: push failed: {exc}", file=sys.stderr)
            failures += 1
            continue
        print(f"{label}: pushed rev {new_revid}")

    return 1 if failures else 0


def _push_multi_target(root, target, remote, meta, body) -> int:
    """Publish once, persist a receipt, then reconcile the exact saved revision."""
    record = target.record
    receipt = meta.get("receipt")
    if receipt is None:
        if meta.get("state") == "not_created":
            receipt = remote.create_page(meta["title"], body, meta.get("summary", ""))
        else:
            revid = remote.push_page(
                meta["pageid"], body, meta.get("base_revid"), meta.get("summary", "")
            )
            receipt = {"pageid": meta["pageid"], "revid": revid, "title": meta["title"]}
        if not isinstance(receipt, dict) or any(
            type(receipt.get(key)) is not int or receipt[key] <= 0 for key in ("pageid", "revid")
        ):
            raise MediaWikiError("remote did not confirm valid page/revision identity")
        pending.record_receipt(root, target.mapping, target.upstream, receipt)

    # Test/custom remotes may expose only current-by-ID; never cache a different revision.
    if hasattr(remote, "fetch_revision"):
        content, metadata = remote.fetch_revision(receipt["revid"])
    else:
        content, metadata = remote.fetch_page_by_id(receipt["pageid"])
    if any(str(metadata.get(key)) != str(receipt[key]) for key in ("pageid", "revid")):
        raise MediaWikiError("saved revision was not returned; receipt kept for retry")
    cache_page_rev(root, record["remote"], content, metadata)
    update_cache_base(root, record["remote"], receipt["pageid"], receipt["revid"])
    record.update(pageid=receipt["pageid"], base_revid=receipt["revid"], state="tracked")
    record["remote_path"] = metadata.get("title") or meta["title"]
    return receipt["revid"]
