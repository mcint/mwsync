---
title: Installing mwsync into a virtual environment
date: 2026-11-11
kind: spec
tldr: >
  `pyproject.toml` lets `pip` or `uv pip` install the checkout (or a git URL)
  into a venv, giving `mwsync`, `mwmap`, and the companion tools as commands
  without moving any source. `MWSYNC_CONFIG`, `MWSYNC_API_BASE`, and
  `MWMAP_ROOT` supply per-directory defaults, which pairs with direnv. Running
  the scripts straight from a checkout still works and is unchanged.
---

# Installing mwsync into a virtual environment

Running the scripts from a source checkout (`python3 mwsync.py ...`) remains
supported and is still how the repository is developed. This guide covers the
other way to use them: installed into a virtual environment, so the commands
are on `PATH` in whichever directory holds your wiki working files. It is the
first slice of roadmap task `t0010.1`.

## What gets installed

`pyproject.toml` at the repository root describes one distribution, `mwsync`,
that installs the existing files as they are:

| Command | Runs | Source |
| --- | --- | --- |
| `mwsync` | `mwsync.main` | `mwsync.py` |
| `mwmap` | `mwmap.cli.main` | `mwmap/src/mwmap/` |
| `ledecopy` | `ledecopy.main` | `ledecopy.py` |
| `catmgr` | `catmgr.main` | `catmgr.py` |
| `rcmgr` | `rcmgr.main` | `rcmgr.py` |
| `wikimgr` | `wikimgr.main` | `wikimgr.py` |

The command names are the source-checkout script names without `.py`. They are
not a naming decision: `t0007.1` chooses the long-term executable names and
`t0011` decides where the companion tools end up. Help and error text still
says `mwsync.py` and `mwmap.py`.

The only runtime dependency is `PyYAML>=6.0,<7`, the same range as
`requirements-dev.txt`. `git` and `meld` are still found on `PATH` at run time
for `diff` and `difftool`.

## Installing

Any of these work, with `pip install` in place of `uv pip install` if you
prefer:

```bash
uv pip install /path/to/mwsync                 # snapshot of a local checkout
uv pip install --editable /path/to/mwsync      # follow the checkout as it changes
uv pip install git+https://github.com/robla/mwsync          # from git
uv pip install git+https://github.com/robla/mwsync@<ref>    # a branch, tag, or commit
```

An editable install puts the checkout's root and `mwmap/src/` on the
environment's `sys.path`, so pulling or editing the checkout changes the
installed commands immediately. A non-editable install copies the five root
modules and the `mwmap` package into the environment.

### Supported Python

`requires-python` is `>=3.8`. That floor is measured, not assumed: the combined
suite (`pytest -q`, 143 tests) was run on each interpreter on 2026-11-11.

| Python | 3.8 | 3.9 | 3.10 | 3.11 | 3.12 | 3.13 | 3.14 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `pytest -q` | pass | pass | pass | pass | pass | pass | pass |

CI runs only Python 3.11, and `ruff.toml` targets `py311`, so 3.11 is the
version that is checked on every change. The older interpreters pass today but
nothing stops a later change from using newer syntax; re-run the table before
relying on them, and raise the floor in `pyproject.toml` when one stops
passing.

## Per-directory defaults from the environment

Three environment variables supply defaults. An empty value counts as unset.

| Variable | Tool | Replaces the built-in default | Overridden by |
| --- | --- | --- | --- |
| `MWSYNC_CONFIG` | `mwsync` and its companion tools | config path `mwsync.yaml` | `--config` |
| `MWSYNC_API_BASE` | `mwsync` and its companion tools | `https://electowiki.org/w/api.php` | `wiki.api_base` in the config file |
| `MWMAP_ROOT` | `mwmap` | workspace root (the current directory) | `--root` |

Precedence, lowest to highest: built-in default, environment, config file,
command line.

`MWSYNC_API_BASE` is deliberately a default and not an override. `init` writes
it into the new `mwsync.yaml`, and it fills in for a config file that has no
`wiki.api_base`. Once a working directory's config names a wiki, the
environment cannot redirect its fetches and pushes somewhere else.

Limits worth knowing:

- `MWSYNC_CONFIG` only moves the config file. `_cache/` and the `.mw` working
  files stay relative to the current directory, exactly as with `--config`.
- `ledecopy` still writes Electowiki drafts whatever `MWSYNC_API_BASE` says;
  its endpoints are fixed (see [ledecopy](ledecopy.md)).
- `mwmap` has no default wiki: each mapping records its own upstream, so there
  is no API-base variable for it.
- The values are read when the program starts.

Credentials are unchanged: `MWSYNC_MW_USER` / `MWSYNC_MW_PASSWORD` for
`mwsync push`, and `MWMAP_MW_USER` / `MWMAP_MW_PASSWORD` for `mwmap push`.

## Using it with direnv

[direnv](https://direnv.net/) loads a directory's `.envrc` when you `cd` into
it, which makes a wiki working directory self-describing: its own venv, its
own wiki default, its own credentials. `extras/envrc.example` is a starting
point:

```bash
cd ~/wikis/electowiki
cp /path/to/mwsync/extras/envrc.example .envrc
$EDITOR .envrc                # choose the wiki default, if not Electowiki
direnv allow                  # creates .venv on first load
uv pip install --editable /path/to/mwsync
mwsync init
```

`uv pip install` targets the venv that `.envrc` activates, because the example
exports `VIRTUAL_ENV`. Keep bot passwords out of `.envrc` if the directory is
shared or version-controlled: the example sources an optional, untracked
`.envrc.local` for them.

## Checking an install

```bash
mwsync --help && mwmap --help
python -c "import mwsync; print(mwsync.__file__)"   # checkout path if editable
```

No test in the suite builds or installs the package; the install paths above
(local, editable, and git URL) were exercised by hand in scratch venvs.
