# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.resources -- where the configuration templates and the Dragonfly export macro are found.

Purpose
    A pipeline run needs two folders besides the code: `config/` (the configuration templates that a user
    copies, and the LmProc analysis/FLIM parameter blocks) and `macros/` (the Dragonfly export macro that
    vEmProc `session-read` reuses). In the repository they are top-level folders. A wheel installation has
    no repository, so pyproject.toml ships a copy of both inside this package, as `improc/_config/` and
    `improc/_macros/` (`package-dir` mapping; the repository folders stay the only copy under version
    control). This module returns the file to use:

        1. the repository copy, `<folder that holds improc/>/<relative path>` (a clone, an editable
           installation, an unpacked source archive). It wins whenever it exists, so a clone always uses
           its own, possibly edited, files;
        2. otherwise the copy installed with the package (`improc/_config/...`, `improc/_macros/...`).

Inputs
    Relative paths written with forward slashes from the repository root, beginning with `config/` or
    `macros/`, for example `config/lmproc/pipeline.example.yaml`.
Outputs
    find(rel)            absolute path of the file, or None
    require(rel)         absolute path, or FileNotFoundError naming both places looked at
    template_names()     names accepted by copy_template, in TEMPLATES order
    inside_code(path)    True if path lies in the folder that holds improc/
    copy_template(n, d)  writes a copy of template `n` to file `d` (never over an existing file, never
                         inside the code folder)
Parameters
    none; nothing here reads the environment or opens a network connection (standard library only).
Command line
    python -m improc templates --list
    python -m improc templates <name> --out <file outside the installation>
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import os
import shutil

PACKAGE_DIR = os.path.dirname(os.path.abspath(__file__))          # .../improc
REPO_ROOT = os.path.dirname(PACKAGE_DIR)                          # the folder that holds improc/
# repository folder -> folder of the installed copy inside this package (see pyproject.toml, package-dir)
PACKAGED = {"config": os.path.join(PACKAGE_DIR, "_config"), "macros": os.path.join(PACKAGE_DIR, "_macros")}

# Name -> (relative path, what it is). The four run templates first, then the two LmProc parameter blocks, then
# the Dragonfly export macro, which a vEmProc user copies to the Dragonfly workstation.
TEMPLATES = {
    "lmproc":          ("config/lmproc/pipeline.example.yaml", "LmProc run configuration (python -m lmproc, lmproc)"),
    "lmproc-qc":       ("config/lmproc/qc/qc.example.yaml", "LmProc quality control (python -m lmproc.qc)"),
    "vemproc":         ("config/emproc/vem/pipeline.example.yaml", "vEmProc run configuration (python -m emproc.vem, vemproc)"),
    "semproc":         ("config/emproc/sem/pipeline.example.yaml", "SEmProc run configuration (python -m emproc.sem, semproc)"),
    "lmproc-analysis": ("config/lmproc/blocks/analysis.yaml", "LmProc analysis parameters (documented block; key 'analysis')"),
    "lmproc-flim":     ("config/lmproc/blocks/flim.yaml", "LmProc FLIM parameters (documented block; key 'flim')"),
    "dragonfly-macro": ("macros/emproc/dragonfly_export_session.py",
                        "vEmProc: Dragonfly export macro, run inside Dragonfly (see its header)"),
}


def _split(rel: str) -> tuple[str, str]:
    """('config' or 'macros', rest) of a repository-relative path; ValueError for anything else."""
    parts = [p for p in str(rel).replace("\\", "/").split("/") if p not in ("", ".")]
    if len(parts) < 2 or parts[0] not in PACKAGED or ".." in parts:
        raise ValueError(f"not a path under config/ or macros/: {rel!r}")
    return parts[0], "/".join(parts[1:])


def candidates(rel: str) -> list[str]:
    """The two places looked at for `rel`, in order: repository copy, installed copy."""
    top, rest = _split(rel)
    return [os.path.join(REPO_ROOT, top, *rest.split("/")), os.path.join(PACKAGED[top], *rest.split("/"))]


def find(rel: str) -> str | None:
    """Absolute path of the repository copy of `rel` if it exists, else of the installed copy, else None."""
    for p in candidates(rel):
        if os.path.isfile(p):
            return p
    return None


def require(rel: str) -> str:
    """As find(), but a missing file is a FileNotFoundError that names both places looked at."""
    p = find(rel)
    if p is None:
        repo, installed = candidates(rel)
        raise FileNotFoundError(f"{rel} was found neither in the repository ({repo}) nor in the "
                                f"installed package ({installed}); the installation is incomplete")
    return p


def template_names() -> list[str]:
    return list(TEMPLATES)


def inside_code(path: str) -> bool:
    """True if `path` lies in the folder that holds improc/ (the repository root of a clone, or the
    site-packages folder of an installation). A filled-in configuration names data folders, and must not
    land where it could be committed or be removed with the installation."""
    p, r = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(REPO_ROOT))
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def copy_template(name: str, dest: str) -> str:
    """Copy template `name` to the file `dest` and return the absolute destination. `dest` may be an
    existing folder; the file then keeps the template's own name.
    Refusals (nothing written): KeyError for an unknown name; ValueError when `dest` lies inside the code
    (inside_code); FileExistsError when `dest` exists, because a filled-in configuration is never
    overwritten. The destination folder is created if needed. The bytes are copied unchanged."""
    rel = TEMPLATES[name][0]
    src = require(rel)
    dest = os.path.abspath(dest)
    if os.path.isdir(dest):
        dest = os.path.join(dest, os.path.basename(rel))
    if inside_code(dest):
        raise ValueError(f"{dest} is inside the code folder {REPO_ROOT}; keep configurations outside it")
    if os.path.exists(dest):
        raise FileExistsError(f"{dest} exists; choose another file name (an existing file is never overwritten)")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(src, "rb") as fin, open(dest, "xb") as fout:     # "x": fails rather than overwrite
        shutil.copyfileobj(fin, fout)
    return dest
