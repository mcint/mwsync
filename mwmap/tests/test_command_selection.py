"""Offline t0002.2 specifications for path and upstream selection.

The proposed workspace.select_mapping_upstreams(mapping, upstream=None) helper
returns named mutable records, using the legacy remote or primary_upstream as
the default. Selection errors raise ValueError; command handlers report them
as nonzero CLI exits before contacting a remote or modifying workspace files.
"""

from argparse import Namespace
from copy import deepcopy

import pytest

from mwmap import sync, workspace
from mwmap.cli import build_cli_parser
from mwmap.commands.fetch import run_fetch
from mwmap.commands.merge import run_merge
from mwmap.commands.preview import run_preview
from mwmap.commands.pull import run_pull
from mwmap.commands.push import run_push
from mwmap.commands.status import run_status


UPSTREAM_COMMANDS = ["fetch", "merge", "preview", "push"]
PATH_COMMANDS = ["fetch", "merge", "preview", "pull", "push", "status"]
HANDLERS = {
    "fetch": run_fetch,
    "merge": run_merge,
    "preview": run_preview,
    "pull": run_pull,
    "push": run_push,
    "status": run_status,
}


def _mapping(schema, path="Page.mw"):
    """Make a legacy page or a page with two upstreams."""
    mapping = {"type": "page", "local_path": path, "format": "mw"}
    source = {
        "remote": "source",
        "remote_path": "Page",
        "pageid": 1,
        "base_revid": 10,
        "state": "tracked",
    }
    if schema == "legacy":
        source.pop("state")
        return {**mapping, **source}
    return {
        **mapping,
        "primary_upstream": "source",
        # Put the mirror first so a default cannot accidentally mean first item.
        "upstreams": {
            "mirror": {
                "remote": "mirror",
                "remote_path": "Page",
                "pageid": 2,
                "base_revid": 20,
                "state": "tracked",
            },
            "source": source,
        },
    }


def _write_workspace(root, mappings):
    """Create only local config and working files for command selection."""
    config = {
        "remotes": {
            name: {"type": "fake", "location": f"memory://{name}"}
            for name in ("source", "mirror")
        },
        "mappings": mappings,
    }
    workspace.save_workspace_config(root, config)
    for mapping in mappings:
        (root / mapping["local_path"]).write_text("local edit\n", encoding="utf-8")


def _snapshot(root):
    """Record directory entries and file bytes to detect side effects."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


def _reject_remote_access(monkeypatch):
    """Require selection errors to be detected before constructing a remote."""
    def forbidden(*args, **kwargs):
        pytest.fail("invalid selection reached remote construction")

    monkeypatch.setattr(sync, "build_remote", forbidden)


def _args(root, path, upstream=None):
    """Build command arguments without depending on unfinished parser support."""
    return Namespace(
        root=root, path=path, upstream=upstream,
        output="preview.html", link=True, open=False, dry_run=False,
    )


@pytest.mark.parametrize("command", UPSTREAM_COMMANDS)
def test_cli_parses_explicit_and_default_upstream_selection(command):
    # Every targeted verb accepts PATH plus --upstream, leaving omitted upstream selection to the handler.
    parser = build_cli_parser()

    explicit = parser.parse_args([command, "Page.mw", "--upstream", "mirror"])
    default = parser.parse_args([command, "Page.mw"])

    assert explicit.path == default.path == "Page.mw"
    assert explicit.upstream == "mirror"
    assert default.upstream is None


def test_cli_status_accepts_optional_local_path():
    # Status can inspect one file or the workspace through the public parser.
    parser = build_cli_parser()

    assert parser.parse_args(["status", "Page.mw"]).path == "Page.mw"
    assert parser.parse_args(["status"]).path is None


@pytest.mark.parametrize("schema", ["legacy", "multi"])
def test_default_upstream_selection_uses_recorded_primary(schema):
    # Default selection uses the legacy remote or recorded primary, regardless of upstream order.
    mapping = _mapping(schema)
    before = deepcopy(mapping)

    selected = list(workspace.select_mapping_upstreams(mapping))

    assert len(selected) == 1
    name, record = selected[0]
    assert name == "source"
    assert record["remote"] == "source"
    assert record["base_revid"] == 10
    assert mapping == before


@pytest.mark.parametrize("schema", ["legacy", "multi"])
def test_explicit_upstream_selection_preserves_primary_and_record_updates(schema):
    # Explicit selection returns the requested mutable record without changing the configured primary.
    mapping = _mapping(schema)
    name = "source" if schema == "legacy" else "mirror"
    expected = deepcopy(mapping)
    expected_record = expected if schema == "legacy" else expected["upstreams"][name]
    expected_record["base_revid"] = 99

    selected = list(workspace.select_mapping_upstreams(mapping, upstream=name))

    assert len(selected) == 1
    assert selected[0][0] == name
    selected[0][1]["base_revid"] = 99
    assert mapping == expected


@pytest.mark.parametrize("primary", [None, "missing"], ids=["ambiguous", "unknown-primary"])
def test_invalid_default_requires_explicit_upstream_selection(primary):
    # A missing or stale primary among multiple upstreams must not silently choose the first entry.
    mapping = _mapping("multi")
    if primary is None:
        del mapping["primary_upstream"]
    else:
        mapping["primary_upstream"] = primary
    before = deepcopy(mapping)

    with pytest.raises(ValueError, match="[Pp]age.mw"):
        list(workspace.select_mapping_upstreams(mapping))

    assert mapping == before


@pytest.mark.parametrize("schema", ["legacy", "multi"])
def test_unknown_upstream_never_falls_back_to_default(schema):
    # A misspelled explicit upstream must produce a useful error even when a valid default exists.
    mapping = _mapping(schema)
    before = deepcopy(mapping)

    with pytest.raises(ValueError, match="typo"):
        list(workspace.select_mapping_upstreams(mapping, upstream="typo"))

    assert mapping == before


@pytest.mark.parametrize("command", PATH_COMMANDS)
@pytest.mark.parametrize("problem", ["missing", "duplicate"])
def test_command_rejects_invalid_path_before_work(tmp_path, monkeypatch, capsys, command, problem):
    # Missing and duplicate path matches must fail with a path-specific diagnostic before any work.
    mappings = [_mapping("legacy")]
    if problem == "duplicate":
        mappings.append(deepcopy(mappings[0]))
    _write_workspace(tmp_path, mappings)
    path = "Missing.mw" if problem == "missing" else "Page.mw"
    before = _snapshot(tmp_path)
    _reject_remote_access(monkeypatch)

    with pytest.raises(SystemExit) as error:
        HANDLERS[command](_args(tmp_path, path))

    assert error.value.code != 0
    captured = capsys.readouterr()
    assert path in captured.err + captured.out
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize("command", ["fetch", "merge", "preview", "pull", "push"])
def test_workspace_wide_command_rejects_duplicate_paths(tmp_path, monkeypatch, capsys, command):
    # Without a PATH to narrow the run, two mappings for one file would sync it twice.
    mapping = _mapping("legacy")
    _write_workspace(tmp_path, [mapping, deepcopy(mapping)])
    before = _snapshot(tmp_path)
    _reject_remote_access(monkeypatch)

    with pytest.raises(SystemExit) as error:
        HANDLERS[command](_args(tmp_path, None))

    assert error.value.code != 0
    captured = capsys.readouterr()
    assert "Page.mw" in captured.err + captured.out
    assert _snapshot(tmp_path) == before


def test_status_lists_duplicate_paths_instead_of_refusing(tmp_path, capsys):
    # status is how the duplicate becomes visible, so it reports both rather than exiting.
    mapping = _mapping("legacy")
    _write_workspace(tmp_path, [mapping, deepcopy(mapping)])

    assert run_status(_args(tmp_path, None)) == 0

    assert capsys.readouterr().out.count("Page.mw <- ") == 2


@pytest.mark.parametrize("command", UPSTREAM_COMMANDS)
@pytest.mark.parametrize("schema", ["legacy", "multi"])
def test_command_rejects_unknown_upstream_before_work(tmp_path, monkeypatch, capsys, command, schema):
    # Handlers must reject an unknown upstream before cache, working-file, preview, or remote changes.
    _write_workspace(tmp_path, [_mapping(schema)])
    before = _snapshot(tmp_path)
    _reject_remote_access(monkeypatch)

    with pytest.raises(SystemExit) as error:
        HANDLERS[command](_args(tmp_path, "Page.mw", upstream="typo"))

    assert error.value.code != 0
    captured = capsys.readouterr()
    assert "typo" in captured.err + captured.out
    assert _snapshot(tmp_path) == before


def test_status_path_reports_only_selected_mapping(tmp_path, capsys):
    # Status PATH must hide unrelated mappings and leave workspace files unchanged.
    _write_workspace(tmp_path, [_mapping("legacy"), _mapping("legacy", "Other.mw")])
    before = _snapshot(tmp_path)

    assert run_status(_args(tmp_path, "Page.mw")) == 0

    output = capsys.readouterr().out
    assert "Page.mw" in output
    assert "Other.mw" not in output
    assert _snapshot(tmp_path) == before


def test_merge_explicit_upstream_changes_only_selected_base(tmp_path):
    # Merge --upstream mirror must use the mirror's cached body and preserve the primary base and cache.
    mapping = _mapping("multi")
    _write_workspace(tmp_path, [mapping])
    for name, record in mapping["upstreams"].items():
        for revid, body in (
            (record["base_revid"], "local edit\n"),
            (record["base_revid"] + 1, f"{name} update\n"),
        ):
            workspace.cache_page_rev(
                tmp_path, name, body,
                {"pageid": record["pageid"], "title": "Page", "revid": revid},
            )
    source_cache = workspace.remote_cache_dir(tmp_path, "source")
    before = _snapshot(source_cache)

    assert run_merge(_args(tmp_path, "Page.mw", upstream="mirror")) == 0

    updated = workspace.load_workspace_config(tmp_path)["mappings"][0]
    assert (tmp_path / "Page.mw").read_text(encoding="utf-8") == "mirror update\n"
    assert updated["primary_upstream"] == "source"
    assert updated["upstreams"]["mirror"]["base_revid"] == 21
    assert updated["upstreams"]["source"]["base_revid"] == 10
    assert _snapshot(source_cache) == before


def test_preview_explicit_upstream_renders_only_selected_remote(tmp_path, monkeypatch):
    # Preview --upstream mirror must render through that wiki without changing primary or revision state.
    _write_workspace(tmp_path, [_mapping("multi")])
    calls = []
    config_path = workspace.config_path(tmp_path)
    original_bytes = config_path.read_bytes()

    def build_remote(name, definition):
        def render(title, text):
            calls.append((name, title, text))
            return {"text": f"<p>{name} rendered</p>", "displaytitle": title}

        return Namespace(name=name, preview_wikitext=render)

    monkeypatch.setattr(sync, "build_remote", build_remote)

    assert run_preview(_args(tmp_path, "Page.mw", upstream="mirror")) == 0

    assert calls == [("mirror", "Page", "local edit\n")]
    assert "mirror rendered" in (tmp_path / "preview.html").read_text(encoding="utf-8")
    assert config_path.read_bytes() == original_bytes
    assert (tmp_path / "Page.mw").read_text(encoding="utf-8") == "local edit\n"
