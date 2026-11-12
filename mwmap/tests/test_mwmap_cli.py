import os
import subprocess
import sys
from pathlib import Path

import yaml


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MWMAP = PROJECT_ROOT / "mwmap.py"


def run_mwmap(*args, cwd=PROJECT_ROOT, **env):
    full_env = {k: v for k, v in os.environ.items() if k != "MWMAP_ROOT"}
    full_env.update(env)
    return subprocess.run(
        [sys.executable, str(MWMAP), *args],
        cwd=cwd,
        env=full_env,
        capture_output=True,
        text=True,
    )


def test_help_lists_first_version_commands():
    # Documents the first CLI surface users should see before any workspace exists.
    result = run_mwmap("--help")

    assert result.returncode == 0, result.stderr
    help_text = result.stdout.lower()
    assert "usage:" in help_text
    assert "init" in help_text
    assert "clone" in help_text
    assert "remote" in help_text
    assert "status" in help_text


def test_init_creates_empty_workspace_config(tmp_path):
    # Verifies init creates the durable config file and disposable cache directory.
    result = run_mwmap("--root", str(tmp_path), "init")

    assert result.returncode == 0, result.stderr
    config_path = tmp_path / "_mwmap" / "mwmap.yaml"
    assert config_path.exists()
    assert (tmp_path / "_mwmap" / "cache").is_dir()
    assert yaml.safe_load(config_path.read_text()) == {
        "version": 1,
        "remotes": {},
        "mappings": [],
    }
    assert "initialized" in result.stdout.lower()


def test_remote_add_and_status_report_configured_remote(tmp_path):
    # Verifies a remote can be stored in config and then reported by status.
    init_result = run_mwmap("--root", str(tmp_path), "init")
    assert init_result.returncode == 0, init_result.stderr

    add_result = run_mwmap(
        "--root",
        str(tmp_path),
        "remote",
        "add",
        "electowiki",
        "mediawiki",
        "https://electowiki.org/w/",
    )

    assert add_result.returncode == 0, add_result.stderr
    config = yaml.safe_load((tmp_path / "_mwmap" / "mwmap.yaml").read_text())
    assert config["remotes"]["electowiki"] == {
        "type": "mediawiki",
        "location": "https://electowiki.org/w/",
    }

    status_result = run_mwmap("--root", str(tmp_path), "status")
    assert status_result.returncode == 0, status_result.stderr
    status_text = status_result.stdout.lower()
    assert "electowiki" in status_text
    assert "mediawiki" in status_text
    assert "0 mappings" in status_text


def test_root_defaults_to_mwmap_root_environment(tmp_path):
    # A directory-scoped environment (direnv) should be able to name the
    # workspace once: with MWMAP_ROOT set and no --root, commands act on that
    # workspace even when run from a different directory.
    workspace = tmp_path / "wiki"
    elsewhere = tmp_path / "elsewhere"
    workspace.mkdir()
    elsewhere.mkdir()

    result = run_mwmap("init", cwd=elsewhere, MWMAP_ROOT=str(workspace))

    assert result.returncode == 0, result.stderr
    assert (workspace / "_mwmap" / "mwmap.yaml").exists()
    assert not (elsewhere / "_mwmap").exists()


def test_root_flag_wins_over_mwmap_root_environment(tmp_path):
    # Precedence is current directory < MWMAP_ROOT < --root, so an explicit
    # flag must beat the environment default.
    from_env = tmp_path / "from-env"
    from_flag = tmp_path / "from-flag"
    from_env.mkdir()
    from_flag.mkdir()

    result = run_mwmap("--root", str(from_flag), "init", MWMAP_ROOT=str(from_env))

    assert result.returncode == 0, result.stderr
    assert (from_flag / "_mwmap" / "mwmap.yaml").exists()
    assert not (from_env / "_mwmap").exists()


def test_empty_mwmap_root_means_current_directory(tmp_path):
    # Shells often export empty strings; an empty MWMAP_ROOT should behave
    # like an unset one and fall back to the current directory.
    result = run_mwmap("init", cwd=tmp_path, MWMAP_ROOT="")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "_mwmap" / "mwmap.yaml").exists()
