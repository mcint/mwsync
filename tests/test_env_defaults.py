import os
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MWSYNC = ROOT / "mwsync.py"
ENV_NAMES = ("MWSYNC_CONFIG", "MWSYNC_API_BASE")
OTHER_API = "https://wiki.example.org/w/api.php"


def run_mwsync(cwd, *args, **env):
    """Run mwsync.py in cwd with only the named MWSYNC_* defaults set."""
    full_env = {k: v for k, v in os.environ.items() if k not in ENV_NAMES}
    full_env.update(env)
    return subprocess.run(
        [sys.executable, str(MWSYNC), *args],
        cwd=cwd,
        env=full_env,
        text=True,
        capture_output=True,
        check=False,
    )


def read_api_base(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))["wiki"]["api_base"]


def resolved_api_base(config, **env):
    """Return mwsync.get_api_base(config) as seen by a fresh interpreter."""
    code = f"import mwsync; print(mwsync.get_api_base({config!r}))"
    full_env = {k: v for k, v in os.environ.items() if k not in ENV_NAMES}
    full_env.update(env)
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        env=full_env,
        text=True,
        capture_output=True,
        check=True,
    )
    return result.stdout.strip()


def test_init_without_env_keeps_builtin_defaults(tmp_path):
    # Guard the unconfigured behavior: with no MWSYNC_* defaults in the
    # environment, init still writes mwsync.yaml in the working directory and
    # still targets Electowiki.
    result = run_mwsync(tmp_path, "init")

    assert result.returncode == 0, result.stderr
    assert read_api_base(tmp_path / "mwsync.yaml") == "https://electowiki.org/w/api.php"


def test_init_uses_api_base_from_environment(tmp_path):
    # A directory-scoped environment (direnv) should be able to choose which
    # wiki a new working directory targets, so init records MWSYNC_API_BASE
    # in the config it creates.
    result = run_mwsync(tmp_path, "init", MWSYNC_API_BASE=OTHER_API)

    assert result.returncode == 0, result.stderr
    assert read_api_base(tmp_path / "mwsync.yaml") == OTHER_API


def test_config_api_base_wins_over_environment():
    # The environment supplies a default, not an override: a working directory
    # whose mwsync.yaml already names a wiki must keep talking to that wiki
    # even when MWSYNC_API_BASE says otherwise, or pushes could go astray.
    config = {"wiki": {"api_base": "https://electowiki.org/w/api.php"}}

    assert resolved_api_base(config, MWSYNC_API_BASE=OTHER_API) == (
        "https://electowiki.org/w/api.php"
    )


def test_environment_api_base_fills_in_when_config_omits_it():
    # A config with no wiki.api_base falls back to the default; that default
    # should be the MWSYNC_API_BASE value when one is set.
    config = {"wiki": {"articles": {}}}

    assert resolved_api_base(config, MWSYNC_API_BASE=OTHER_API) == OTHER_API


def test_config_path_from_environment(tmp_path):
    # MWSYNC_CONFIG replaces the built-in "mwsync.yaml" default so a directory
    # environment can name its config file once instead of on every command.
    result = run_mwsync(tmp_path, "init", MWSYNC_CONFIG="electo.yaml")

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "electo.yaml").exists()
    assert not (tmp_path / "mwsync.yaml").exists()


def test_config_flag_wins_over_environment(tmp_path):
    # Precedence is built-in default < environment < command line: an explicit
    # --config must beat MWSYNC_CONFIG.
    result = run_mwsync(
        tmp_path, "--config", "flag.yaml", "init", MWSYNC_CONFIG="env.yaml"
    )

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "flag.yaml").exists()
    assert not (tmp_path / "env.yaml").exists()


def test_empty_environment_values_are_ignored(tmp_path):
    # direnv and shells often export empty strings; an empty MWSYNC_* value
    # should behave like an unset one rather than produce an empty path or URL.
    result = run_mwsync(tmp_path, "init", MWSYNC_CONFIG="", MWSYNC_API_BASE="")

    assert result.returncode == 0, result.stderr
    assert read_api_base(tmp_path / "mwsync.yaml") == "https://electowiki.org/w/api.php"
