"""Durable staged edits for multi-upstream mappings; legacy edits stay readable.

commit -> stage; push -> read_target -> record_receipt -> complete_target.
A receipt is saved before cache/config updates so a retry can finish local
bookkeeping without publishing the same edit twice.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from mwmap.core.misc import atomic_write_text, die
from mwmap.workspace import (
    clear_pending_commit,
    pending_commit_body_path,
    read_pending_commit,
    title_key_for_title,
)


def snapshot_path(root: Path, mapping: dict) -> Path:
    """Identify a working path without depending on a remote page ID."""
    local = mapping["local_path"]
    digest = hashlib.sha256(local.encode("utf-8")).hexdigest()
    name = title_key_for_title(local)[:64]
    return root / "_mwmap" / "pending" / f"{name}--{digest}.json"


def load(root: Path, mapping: dict) -> dict | None:
    """Read one atomic body/metadata snapshot, rejecting incomplete state."""
    path = snapshot_path(root, mapping)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        die(f"cannot read pending commit {path}: {exc}")
    if (
        not isinstance(data, dict)
        or data.get("local_path") != mapping["local_path"]
        or not isinstance(data.get("text"), str)
        or not isinstance(data.get("summary"), str)
        or not isinstance(data.get("targets"), dict)
        or not data["targets"]
        or any(
            not isinstance(record, dict)
            or not isinstance(record.get("remote"), str)
            or not isinstance(record.get("remote_path"), str)
            for record in data["targets"].values()
        )
    ):
        die(f"invalid pending commit: {path}")
    return data


def save(root: Path, mapping: dict, snapshot: dict) -> None:
    """Replace body, target bases, and delivery progress together."""
    atomic_write_text(snapshot_path(root, mapping), json.dumps(snapshot, indent=2) + "\n")


def stage(root: Path, mapping: dict, text: str, summary: str, created_at: str, targets) -> None:
    """Freeze a body and the explicitly selected or current upstream identities."""
    records = {
        name: {
            "remote": record["remote"],
            "pageid": record.get("pageid"),
            "remote_path": record["remote_path"],
            "base_revid": record.get("base_revid"),
            "state": record.get("state", "tracked"),
        }
        for name, record in targets
    }
    save(root, mapping, {
        "local_path": mapping["local_path"], "text": text, "summary": summary,
        "created_at": created_at, "targets": records,
    })


def read_target(root: Path, mapping: dict, name: str, record: dict):
    """Return (metadata, body, storage path) for an outstanding target, or None."""
    snapshot = load(root, mapping) if "upstreams" in mapping else None
    if snapshot is not None:
        target = snapshot["targets"].get(name)
        if target is None or target.get("done"):
            return None
        receipt = target.get("receipt") or {}
        allowed_ids = [target.get("pageid")]
        if receipt:
            allowed_ids.append(receipt["pageid"])
        if (
            record.get("remote") != target.get("remote")
            or record.get("pageid") not in allowed_ids
            or (target.get("state") == "not_created"
                and not receipt and record.get("remote_path") != target.get("remote_path"))
        ):
            die(f"{mapping['local_path']}: upstream {name!r} changed since commit; re-commit")
        meta = {**target, "summary": snapshot["summary"], "title": target["remote_path"]}
        return meta, snapshot["text"], snapshot_path(root, mapping)
    # A mapping may have been migrated after a legacy commit was staged.
    if record.get("pageid") is None:
        return None
    meta = read_pending_commit(root, record["remote"], record["pageid"])
    if meta is None:
        return None
    path = pending_commit_body_path(root, record["remote"], record["pageid"])
    return meta, path.read_text(encoding="utf-8"), path


def record_receipt(root: Path, mapping: dict, name: str, metadata: dict) -> None:
    """Persist confirmed remote identity before touching disposable cache state."""
    snapshot = load(root, mapping)
    snapshot["targets"][name]["receipt"] = metadata
    save(root, mapping, snapshot)


def complete_target(root: Path, mapping: dict, name: str, record: dict) -> None:
    """Consume only this delivery; remove the snapshot after every target is done."""
    snapshot = load(root, mapping) if "upstreams" in mapping else None
    if snapshot is None:
        clear_pending_commit(root, record["remote"], record["pageid"])
        return
    if name not in snapshot["targets"]:
        return
    snapshot["targets"][name]["done"] = True
    save(root, mapping, snapshot)
    if all(target.get("done") for target in snapshot["targets"].values()):
        snapshot_path(root, mapping).unlink()
