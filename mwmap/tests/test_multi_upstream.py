# Offline compatibility tests for legacy and multi-upstream mappings. Fake
# remotes exercise per-upstream fetch/merge/pull/commit/push/preview state
# without contacting MediaWiki; fsck and status use the same mixed schema.

from argparse import Namespace
from copy import deepcopy
import shutil

import pytest
import yaml

from mwmap import pending, sync, workspace
from mwmap.cli import build_cli_parser
from mwmap.commands.commit import run_commit
from mwmap.commands.fetch import run_fetch
from mwmap.commands.fsck import run_fsck
from mwmap.commands.merge import run_merge
from mwmap.commands.preview import run_preview
from mwmap.commands.pull import run_pull
from mwmap.commands.push import run_push
from mwmap.commands.status import run_status
from mwmap.commands import push as push_command
from mwmap.core.mediawiki import MediaWikiEditConflict, MediaWikiError


def _metadata(name, revid, *, pageid, title):
    return {
        "pageid": pageid,
        "namespace": 0,
        "namespace_name": "main",
        "title": title,
        "revid": revid,
        "parentid": max(0, revid - 1),
        "timestamp": f"2026-08-13T00:{revid % 60:02d}:00Z",
        "contentmodel": "wikitext",
        "redirect": False,
        "remote": name,
    }


def _tracked_upstream(remote, pageid, title, base_revid):
    return {
        "remote": remote,
        "pageid": pageid,
        "remote_path": title,
        "base_revid": base_revid,
        "state": "tracked",
    }


def _multi_mapping(*, mirror_created=True):
    mirror = (
        _tracked_upstream("mirror", 2, "Page", 20)
        if mirror_created
        else {
            "remote": "mirror",
            "pageid": None,
            "remote_path": "Page",
            "base_revid": None,
            "state": "not_created",
        }
    )
    return {
        "type": "page",
        "local_path": "Page.mw",
        "format": "mw",
        "primary_upstream": "primary",
        "upstreams": {
            "primary": _tracked_upstream("primary", 1, "Page", 10),
            "mirror": mirror,
        },
    }


def _legacy_mapping():
    return {
        "type": "page",
        "remote": "legacy",
        "pageid": 3,
        "format": "mw",
        "remote_path": "Legacy",
        "local_path": "Legacy.mw",
        "base_revid": 30,
    }


def _write_workspace(root, *, mirror_created=True, local_text="primary base\n", mixed=False):
    workspace.init_workspace(root)
    workspace.cache_page_rev(
        root,
        "primary",
        "primary base\n",
        _metadata("primary", 10, pageid=1, title="Page"),
    )
    if mirror_created:
        workspace.cache_page_rev(
            root,
            "mirror",
            "mirror base\n",
            _metadata("mirror", 20, pageid=2, title="Page"),
        )
    (root / "Page.mw").write_text(local_text, encoding="utf-8")

    config = {
        "remotes": {
            "primary": {"type": "fake", "location": "memory://primary"},
            "mirror": {"type": "fake", "location": "memory://mirror"},
            "legacy": {"type": "fake", "location": "memory://legacy"},
        },
        "mappings": [_multi_mapping(mirror_created=mirror_created)],
    }
    if mixed:
        (root / "Legacy.mw").write_text("legacy base\n", encoding="utf-8")
        config["mappings"].append(_legacy_mapping())
    workspace.save_workspace_config(root, config)
    return config


def _config(root):
    return yaml.safe_load((root / "_mwmap" / "mwmap.yaml").read_text(encoding="utf-8"))


class _FakeRemote:
    def __init__(self, name, server, calls):
        self.name = name
        self.server = server
        self.calls = calls

    def fetch_page_by_id(self, pageid):
        self.calls.append((self.name, "fetch", pageid))
        return self.server["content"], _metadata(
            self.name,
            self.server["revid"],
            pageid=self.server["pageid"],
            title=self.server["title"],
        )

    def preview_wikitext(self, title, wikitext):
        self.calls.append((self.name, "preview", title, wikitext))
        return {"text": f"<p>{self.name} preview</p>", "displaytitle": title}

    def login(self, username, password):
        self.calls.append((self.name, "login", username))

    def push_page(self, pageid, text, baserevid, summary):
        self.calls.append((self.name, "push", pageid, baserevid, text, summary))
        assert int(baserevid) == int(self.server["revid"])
        self.server["revid"] += 1
        self.server["content"] = text
        return self.server["revid"]

    def create_page(self, title, text, summary):
        self.calls.append((self.name, "create", title, text, summary))
        self.server.update({"pageid": 22, "revid": 1, "title": title, "content": text})
        return _metadata(self.name, 1, pageid=22, title=title)


def _install_remotes(monkeypatch, servers):
    calls = []

    def build(name, _definition):
        return _FakeRemote(name, servers[name], calls)

    monkeypatch.setattr(sync, "build_remote", build)
    return calls


def _servers():
    return {
        "primary": {"pageid": 1, "revid": 11, "title": "Page", "content": "primary new\n"},
        "mirror": {"pageid": 2, "revid": 21, "title": "Page", "content": "mirror new\n"},
        "legacy": {"pageid": 3, "revid": 31, "title": "Legacy", "content": "legacy new\n"},
    }


def _commit_args(root, **kwargs):
    return Namespace(
        root=root,
        path="Page.mw",
        message=kwargs.get("message", "mirror edit"),
        amend=False,
        allow_empty=False,
    )


def _push_args(root, upstream):
    return Namespace(root=root, path="Page.mw", upstream=upstream, dry_run=False)


def _credentials(monkeypatch):
    monkeypatch.setenv("MWMAP_MW_USER", "bot")
    monkeypatch.setenv("MWMAP_MW_PASSWORD", "pw")


def test_cli_accepts_multi_upstream_selectors_and_status_path():
    # Ensures public CLI syntax exposes targeted fetch/push and per-article status.
    parser = build_cli_parser()

    fetch = parser.parse_args(["fetch", "Page.mw", "--upstream", "mirror"])
    push = parser.parse_args(["push", "Page.mw", "--upstream", "mirror"])
    status = parser.parse_args(["status", "Page.mw"])

    assert fetch.upstream == "mirror"
    assert push.upstream == "mirror"
    assert status.path == "Page.mw"


def test_status_reports_migrated_upstreams_and_legacy_mapping(tmp_path, capsys):
    # Verifies migrated and legacy mappings remain readable side-by-side during rollout.
    _write_workspace(tmp_path, mixed=True)

    assert run_status(Namespace(root=tmp_path, path=None)) == 0

    output = capsys.readouterr().out
    assert "primary:Page" in output
    assert "mirror:Page" in output
    assert "tracked" in output
    assert "legacy:Legacy" in output


def test_fetch_defaults_to_all_tracked_upstreams(tmp_path, monkeypatch):
    # Verifies fetch updates every tracked upstream cache without advancing either base.
    _write_workspace(tmp_path)
    calls = _install_remotes(monkeypatch, _servers())

    assert run_fetch(Namespace(root=tmp_path, path="Page.mw", upstream=None)) == 0

    assert ("primary", "fetch", 1) in calls
    assert ("mirror", "fetch", 2) in calls
    mapping = _config(tmp_path)["mappings"][0]
    assert mapping["upstreams"]["primary"]["base_revid"] == 10
    assert mapping["upstreams"]["mirror"]["base_revid"] == 20


def test_fetch_upstream_limits_network_and_cache_changes(tmp_path, monkeypatch):
    # Verifies --upstream fetch contacts only the selected upstream.
    _write_workspace(tmp_path)
    calls = _install_remotes(monkeypatch, _servers())

    assert run_fetch(Namespace(root=tmp_path, path="Page.mw", upstream="mirror")) == 0

    assert ("mirror", "fetch", 2) in calls
    assert not any(call[0] == "primary" for call in calls)
    assert workspace.load_page_info(tmp_path, "mirror", 2)["current_revid"] == 21
    assert workspace.load_page_info(tmp_path, "primary", 1)["current_revid"] == 10


def test_merge_uses_primary_and_advances_only_its_base(tmp_path):
    # Verifies default merge integrates the primary upstream and leaves mirror state alone.
    _write_workspace(tmp_path)
    workspace.cache_page_rev(
        tmp_path,
        "primary",
        "primary new\n",
        _metadata("primary", 11, pageid=1, title="Page"),
    )
    workspace.cache_page_rev(
        tmp_path,
        "mirror",
        "mirror new\n",
        _metadata("mirror", 21, pageid=2, title="Page"),
    )

    assert run_merge(Namespace(root=tmp_path, path="Page.mw")) == 0

    mapping = _config(tmp_path)["mappings"][0]
    assert (tmp_path / "Page.mw").read_text(encoding="utf-8") == "primary new\n"
    assert mapping["upstreams"]["primary"]["base_revid"] == 11
    assert mapping["upstreams"]["mirror"]["base_revid"] == 20


def test_pull_fetches_and_merges_only_primary_upstream(tmp_path, monkeypatch):
    # Verifies pull is primary fetch plus primary merge, unlike all-upstream fetch.
    _write_workspace(tmp_path)
    calls = _install_remotes(monkeypatch, _servers())

    assert run_pull(Namespace(root=tmp_path, path="Page.mw")) == 0

    assert ("primary", "fetch", 1) in calls
    assert not any(call[0] == "mirror" for call in calls)
    mapping = _config(tmp_path)["mappings"][0]
    assert mapping["upstreams"]["primary"]["base_revid"] == 11
    assert mapping["upstreams"]["mirror"]["base_revid"] == 20


def test_one_commit_can_push_to_each_tracked_upstream(tmp_path, monkeypatch):
    # Verifies pushing one staged body to one upstream does not consume it for the other.
    _write_workspace(tmp_path, local_text="shared edit\n")
    servers = _servers()
    servers["primary"].update({"revid": 10, "content": "primary base\n"})
    servers["mirror"].update({"revid": 20, "content": "mirror base\n"})
    _install_remotes(monkeypatch, servers)
    _credentials(monkeypatch)

    assert run_commit(_commit_args(tmp_path)) == 0
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    after_mirror = _config(tmp_path)["mappings"][0]
    assert servers["mirror"]["content"] == "shared edit\n"
    assert after_mirror["upstreams"]["mirror"]["base_revid"] == 21
    assert after_mirror["upstreams"]["primary"]["base_revid"] == 10

    assert run_push(_push_args(tmp_path, "primary")) == 0
    assert servers["primary"]["content"] == "shared edit\n"
    after_both = _config(tmp_path)["mappings"][0]
    assert after_both["upstreams"]["primary"]["base_revid"] == 11


def test_push_creates_not_created_upstream_by_title(tmp_path, monkeypatch):
    # Verifies first push uses create-by-title and records the resulting page identity.
    _write_workspace(tmp_path, mirror_created=False, local_text="first mirror body\n")
    servers = _servers()
    servers["primary"].update({"revid": 10, "content": "primary base\n"})
    servers["mirror"] = {"pageid": None, "revid": 0, "title": "Page", "content": ""}
    calls = _install_remotes(monkeypatch, servers)
    _credentials(monkeypatch)

    assert run_commit(_commit_args(tmp_path)) == 0
    assert run_push(_push_args(tmp_path, "mirror")) == 0

    assert ("mirror", "create", "Page", "first mirror body\n", "mirror edit") in calls
    upstream = _config(tmp_path)["mappings"][0]["upstreams"]["mirror"]
    assert upstream["state"] == "tracked"
    assert upstream["pageid"] == 22
    assert upstream["base_revid"] == 1
    assert workspace.cached_body_path(tmp_path, "mirror", 22, 1).read_text() == "first mirror body\n"


def test_preview_defaults_to_primary_upstream(tmp_path, monkeypatch):
    # Verifies preview renders a migrated mapping through its primary wiki parser.
    _write_workspace(tmp_path, local_text="preview me\n")
    calls = _install_remotes(monkeypatch, _servers())
    args = Namespace(
        root=tmp_path,
        path="Page.mw",
        output="preview.html",
        open=False,
        link=True,
    )

    assert run_preview(args) == 0

    assert ("primary", "preview", "Page", "preview me\n") in calls
    assert "primary preview" in (tmp_path / "preview.html").read_text(encoding="utf-8")


def test_fsck_accepts_tracked_and_not_created_upstreams(tmp_path, capsys):
    # Verifies fsck checks tracked cache state while allowing a declared missing target.
    _write_workspace(tmp_path, mirror_created=False)

    assert run_fsck(Namespace(root=tmp_path)) == 0
    assert "fsck: ok" in capsys.readouterr().out


def test_staged_creation_survives_cache_removal(tmp_path, monkeypatch):
    # One durable body survives cache deletion and later local edits, even without a remote page ID.
    config = _write_workspace(tmp_path, mirror_created=False, local_text="staged body\n")
    mapping = config["mappings"][0]
    _credentials(monkeypatch)
    servers = _servers()
    calls = _install_remotes(monkeypatch, servers)
    assert run_commit(_commit_args(tmp_path)) == 0
    snapshot = pending.load(tmp_path, mapping)
    assert snapshot["text"] == "staged body\n"
    assert snapshot["targets"]["mirror"]["pageid"] is None
    assert len(list((tmp_path / "_mwmap" / "pending").glob("*.json"))) == 1
    shutil.rmtree(tmp_path / "_mwmap" / "cache")
    (tmp_path / "Page.mw").write_text("later local edit\n")
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    assert ("mirror", "create", "Page", "staged body\n", "mirror edit") in calls
    assert (tmp_path / "Page.mw").read_text() == "later local edit\n"
    assert pending.load(tmp_path, mapping)["targets"]["mirror"]["done"] is True
    assert not pending.load(tmp_path, mapping)["targets"]["primary"].get("done")


def test_creation_refusal_preserves_config_and_staged_edit(tmp_path, monkeypatch):
    # A page-created-elsewhere refusal must not consume the edit or invent remote identity.
    config = _write_workspace(tmp_path, mirror_created=False, local_text="staged\n")
    mapping = config["mappings"][0]
    _install_remotes(monkeypatch, _servers())
    _credentials(monkeypatch)
    assert run_commit(_commit_args(tmp_path)) == 0
    before = pending.snapshot_path(tmp_path, mapping).read_bytes()
    config_before = workspace.config_path(tmp_path).read_bytes()

    def reject(self, title, text, summary):
        raise MediaWikiError("articleexists")

    monkeypatch.setattr(_FakeRemote, "create_page", reject)
    assert run_push(_push_args(tmp_path, "mirror")) == 1
    assert workspace.config_path(tmp_path).read_bytes() == config_before
    assert pending.snapshot_path(tmp_path, mapping).read_bytes() == before
    assert not workspace.page_cache_dir(tmp_path, "mirror", None).exists()


@pytest.mark.parametrize("failure", ["cache", "config", "fetch"])
def test_creation_receipt_allows_retry_without_second_create(tmp_path, monkeypatch, failure):
    # After a confirmed save, local/fetch failure keeps a receipt so retry cannot create the page again.
    config = _write_workspace(tmp_path, mirror_created=False, local_text="staged\n")
    mapping = config["mappings"][0]
    calls = _install_remotes(monkeypatch, _servers())
    _credentials(monkeypatch)
    assert run_commit(_commit_args(tmp_path)) == 0

    def fail(*args, **kwargs):
        raise OSError("simulated local failure")

    with monkeypatch.context() as patch:
        if failure == "fetch":
            patch.setattr(_FakeRemote, "fetch_page_by_id", fail)
        else:
            function = "cache_page_rev" if failure == "cache" else "save_workspace_config"
            patch.setattr(push_command, function, fail)
        assert run_push(_push_args(tmp_path, "mirror")) == 1
    assert pending.load(tmp_path, mapping)["targets"]["mirror"]["receipt"]["pageid"] == 22
    assert _config(tmp_path)["mappings"][0]["upstreams"]["mirror"]["pageid"] is None
    monkeypatch.delenv("MWMAP_MW_USER")
    monkeypatch.delenv("MWMAP_MW_PASSWORD")
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    assert len([call for call in calls if call[1] == "create"]) == 1
    assert _config(tmp_path)["mappings"][0]["upstreams"]["mirror"]["state"] == "tracked"


def test_completed_delivery_is_not_repeated_and_last_delivery_clears_snapshot(tmp_path, monkeypatch):
    # Pushing one target twice is a no-op; the shared body remains until the other target succeeds.
    config = _write_workspace(tmp_path, local_text="shared\n")
    mapping = config["mappings"][0]
    servers = _servers()
    servers["primary"]["revid"] = 10
    servers["mirror"]["revid"] = 20
    calls = _install_remotes(monkeypatch, servers)
    _credentials(monkeypatch)
    assert run_commit(_commit_args(tmp_path)) == 0
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    assert pending.load(tmp_path, mapping) is not None
    before = list(calls)
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    assert calls == before
    assert run_push(_push_args(tmp_path, "primary")) == 0
    assert pending.load(tmp_path, mapping) is None


def test_commit_can_limit_delivery_intent_to_one_target(tmp_path, monkeypatch):
    # An explicitly selected commit target controls retention and prevents accidental delivery elsewhere.
    config = _write_workspace(tmp_path, mirror_created=False, local_text="one target\n")
    args = build_cli_parser().parse_args(["commit", "Page.mw", "--upstream", "mirror", "-m", "create"])
    args.root = tmp_path
    assert run_commit(args) == 0
    assert set(pending.load(tmp_path, config["mappings"][0])["targets"]) == {"mirror"}
    calls = _install_remotes(monkeypatch, _servers())
    _credentials(monkeypatch)
    assert run_push(_push_args(tmp_path, "primary")) == 0
    assert calls == []
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    assert pending.load(tmp_path, config["mappings"][0]) is None


def test_multi_commit_amend_is_explicit_and_atomic(tmp_path):
    # Re-commit preserves the old snapshot unless --amend explicitly replaces body and target bases.
    config = _write_workspace(tmp_path, local_text="first\n")
    mapping = config["mappings"][0]
    assert run_commit(_commit_args(tmp_path)) == 0
    before = deepcopy(pending.load(tmp_path, mapping))
    (tmp_path / "Page.mw").write_text("second\n")
    assert run_commit(_commit_args(tmp_path)) == 1
    assert pending.load(tmp_path, mapping) == before
    args = _commit_args(tmp_path)
    args.amend = True
    assert run_commit(args) == 0
    assert pending.load(tmp_path, mapping)["text"] == "second\n"


def test_pending_preview_and_status_use_shared_snapshot(tmp_path, monkeypatch, capsys):
    # Preview uses committed text after further edits, and status reports uncreated targets as staged.
    _write_workspace(tmp_path, mirror_created=False, local_text="committed text\n")
    assert run_commit(_commit_args(tmp_path)) == 0
    (tmp_path / "Page.mw").write_text("later text\n")
    captured = []

    def render(self, title, text):
        captured.append(text)
        return {"text": "<p>rendered</p>", "displaytitle": title}

    _install_remotes(monkeypatch, _servers())
    monkeypatch.setattr(_FakeRemote, "preview_wikitext", render)
    args = Namespace(root=tmp_path, path="Page.mw", upstream="mirror", output="preview.html", open=False, link=True)
    assert run_preview(args) == 0
    assert captured == ["committed text\n"]
    assert run_status(Namespace(root=tmp_path, path="Page.mw")) == 0
    assert "mirror:Page [not_created, staged]" in capsys.readouterr().out


def test_creation_dry_run_never_contacts_remote(tmp_path, monkeypatch):
    # Planning creation needs no credentials, leaves identity unchanged, and never constructs a remote.
    config = _write_workspace(tmp_path, mirror_created=False, local_text="staged\n")
    assert run_commit(_commit_args(tmp_path)) == 0
    calls = _install_remotes(monkeypatch, _servers())
    monkeypatch.delenv("MWMAP_MW_USER", raising=False)
    monkeypatch.delenv("MWMAP_MW_PASSWORD", raising=False)
    args = _push_args(tmp_path, "mirror")
    args.dry_run = True
    assert run_push(args) == 0
    assert calls == []
    assert _config(tmp_path) == config


def test_migrated_legacy_pending_is_preserved_until_published(tmp_path, monkeypatch):
    # Migration must not hide an old staged edit behind a new snapshot, even for another target.
    _write_workspace(tmp_path, local_text="new local edit\n")
    workspace.write_pending_commit(tmp_path, "primary", 1, {
        "title": "Page", "summary": "old edit", "base_revid": 10,
    }, "old staged edit\n")
    args = _commit_args(tmp_path)
    args.upstream = ["mirror"]
    with pytest.raises(SystemExit):
        run_commit(args)
    servers = _servers()
    servers["primary"]["revid"] = 10
    _install_remotes(monkeypatch, servers)
    _credentials(monkeypatch)
    assert run_push(_push_args(tmp_path, "primary")) == 0
    assert servers["primary"]["content"] == "old staged edit\n"
    assert workspace.read_pending_commit(tmp_path, "primary", 1) is None


def test_multi_default_push_requires_confirmation(tmp_path, monkeypatch):
    # Declining an implicit primary target must leave the pending body and both wikis untouched.
    config = _write_workspace(tmp_path, local_text="staged\n")
    assert run_commit(_commit_args(tmp_path)) == 0
    calls = _install_remotes(monkeypatch, _servers())
    monkeypatch.setattr("builtins.input", lambda prompt: "no")
    with pytest.raises(SystemExit):
        run_push(_push_args(tmp_path, None))
    assert calls == []
    assert pending.load(tmp_path, config["mappings"][0])["text"] == "staged\n"


def test_multi_edit_conflict_keeps_other_delivery_available(tmp_path, monkeypatch):
    # A tracked target's conflict must preserve its staged base and must not block delivery to a mirror.
    config = _write_workspace(tmp_path, mirror_created=False, local_text="staged\n")
    mapping = config["mappings"][0]
    assert run_commit(_commit_args(tmp_path)) == 0
    _install_remotes(monkeypatch, _servers())
    _credentials(monkeypatch)

    def reject(self, pageid, text, baserevid, summary):
        raise MediaWikiEditConflict("upstream changed")

    monkeypatch.setattr(_FakeRemote, "push_page", reject)
    assert run_push(_push_args(tmp_path, "primary")) == 1
    assert pending.load(tmp_path, mapping)["targets"]["primary"]["base_revid"] == 10
    assert _config(tmp_path)["mappings"][0]["upstreams"]["primary"]["base_revid"] == 10
    assert run_push(_push_args(tmp_path, "mirror")) == 0
    assert not pending.load(tmp_path, mapping)["targets"]["primary"].get("done")
