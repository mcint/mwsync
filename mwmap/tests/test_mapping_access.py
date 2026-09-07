"""Offline t0002.1 specifications for workspace.iter_mapping_upstreams(mapping).

The proposed helper yields (upstream_name, mutable_record) pairs for either
schema. Reads preserve the mapping; record edits remain in its original shape
until explicitly saved. Malformed upstream containers or records raise
ValueError so callers can report them without silently selecting another shape.
"""

from copy import deepcopy

import pytest
import yaml

from mwmap import workspace


def _page_mapping(schema):
    """Build equivalent legacy and multi-upstream page mappings."""
    source = {
        "remote": "electowiki",
        "pageid": 2598,
        "remote_path": "California",
        "base_revid": 16692,
    }
    mapping = {
        "type": "page",
        "local_path": "California.mw",
        "format": "mw",
        "note": "preserve this user field",
    }
    if schema == "legacy":
        return {**mapping, **source}
    return {
        **mapping,
        "primary_upstream": "electowiki",
        "upstreams": {
            "electowiki": source,
            "crostini": {
                "remote": "crostini",
                "pageid": 42,
                "remote_path": "California",
                "base_revid": 73,
                "state": "tracked",
            },
        },
    }


def _config(mapping):
    """Wrap a page mapping in a workspace with two declared remotes."""
    return {
        "remotes": {
            "electowiki": {
                "type": "mediawiki",
                "location": "https://electowiki.org/w/",
            },
            "crostini": {
                "type": "mediawiki",
                "location": "http://penguin.linux.test/mediawiki",
            },
        },
        "mappings": [mapping],
    }


@pytest.mark.parametrize("schema", ["legacy", "multi"])
def test_reading_upstreams_preserves_mapping_and_config(tmp_path, schema):
    # Both schemas expose their recorded upstreams without rewriting in-memory or on-disk config.
    mapping = _page_mapping(schema)
    config = _config(mapping)
    workspace.save_workspace_config(tmp_path, config)
    before = deepcopy(config)
    config_path = workspace.config_path(tmp_path)
    original_bytes = config_path.read_bytes()

    entries = list(workspace.iter_mapping_upstreams(mapping))
    upstreams = dict(entries)

    expected_names = {"electowiki"} if schema == "legacy" else {"electowiki", "crostini"}
    assert set(upstreams) == expected_names
    assert len(entries) == len(expected_names)
    source = upstreams["electowiki"]
    assert source["remote"] == "electowiki"
    assert source["pageid"] == 2598
    assert source["remote_path"] == "California"
    assert source["base_revid"] == 16692
    if schema == "multi":
        assert upstreams["crostini"] == before["mappings"][0]["upstreams"]["crostini"]
    assert config == before
    assert config_path.read_bytes() == original_bytes


@pytest.mark.parametrize("schema", ["legacy", "multi"])
def test_upstream_update_preserves_schema_and_other_records(tmp_path, schema):
    # Editing an exposed base updates its original record; other upstreams and fields survive saving.
    mapping = _page_mapping(schema)
    config = _config(mapping)
    workspace.save_workspace_config(tmp_path, config)
    config_path = workspace.config_path(tmp_path)
    original_bytes = config_path.read_bytes()
    expected = deepcopy(config)
    selected = "electowiki" if schema == "legacy" else "crostini"
    expected_mapping = expected["mappings"][0]
    expected_record = (
        expected_mapping if schema == "legacy" else expected_mapping["upstreams"][selected]
    )
    expected_record["base_revid"] = 20000

    upstreams = dict(workspace.iter_mapping_upstreams(mapping))
    upstreams[selected]["base_revid"] = 20000

    assert config == expected
    assert config_path.read_bytes() == original_bytes
    workspace.save_workspace_config(tmp_path, config)
    assert yaml.safe_load(config_path.read_text(encoding="utf-8")) == expected


def test_not_created_upstream_preserves_null_identity():
    # A declared missing page remains visible without inventing a page ID or revision base.
    mapping = _page_mapping("multi")
    mapping["upstreams"]["crostini"].update(
        pageid=None, base_revid=None, state="not_created"
    )
    before = deepcopy(mapping)

    upstreams = dict(workspace.iter_mapping_upstreams(mapping))

    assert set(upstreams) == {"electowiki", "crostini"}
    assert upstreams["crostini"] == {
        "remote": "crostini",
        "remote_path": "California",
        "pageid": None,
        "base_revid": None,
        "state": "not_created",
    }
    assert mapping == before


@pytest.mark.parametrize(
    "invalid_upstreams",
    [None, [], "electowiki", {}, {"electowiki": None}, {"electowiki": []}],
    ids=["null", "list", "string", "empty-map", "null-record", "list-record"],
)
def test_malformed_upstreams_never_fall_back_to_legacy(invalid_upstreams):
    # Presence of malformed upstreams must fail explicitly even when usable legacy fields remain.
    mapping = _page_mapping("legacy")
    mapping["upstreams"] = deepcopy(invalid_upstreams)
    before = deepcopy(mapping)

    with pytest.raises(ValueError, match="upstream"):
        list(workspace.iter_mapping_upstreams(mapping))

    assert mapping == before
