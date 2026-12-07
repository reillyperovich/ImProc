# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.cli -- command line of the shared ImProc tools (`python -m improc`).

Usage (repository root, any ImProc environment)
    python -m improc provenance --show          print the install id, where it is stored, whether
                                                embedding is on, and an example record
    python -m improc provenance --explain       print what the record holds and what it never holds
    python -m improc provenance --reset         issue a new random install id (asks for "yes")
    python -m improc provenance --reset --yes   same, without the question (scripts)
    python -m improc templates --list           list the configuration templates and where each is read from
    python -m improc templates <name> --out <file or folder>
                                                copy a template to start a configuration (improc.resources);
                                                refused if the file exists or lies inside the code folder
    python -m improc --version
Exit code
    0  done; 1  reset not confirmed; 2  wrong command line, or a template copy refused (nothing written)
Nothing here opens a network connection. Documentation: docs/PROVENANCE.md
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from improc import __version__
from improc import provenance as pv
from improc import resources as rs


def build_parser() -> argparse.ArgumentParser:
    """argparse parser of `python -m improc`."""
    ap = argparse.ArgumentParser(prog="python -m improc", description="Shared ImProc tools.")
    ap.add_argument("--version", action="version", version=f"ImProc {__version__}")
    sub = ap.add_subparsers(dest="command")
    p = sub.add_parser("provenance", help="show, explain or reset the provenance install id")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--show", action="store_true", help="print the install record")
    g.add_argument("--reset", action="store_true", help="issue a new random install id")
    g.add_argument("--explain", action="store_true", help="print what is recorded and what is not")
    p.add_argument("--yes", action="store_true", help="with --reset: do not ask for confirmation")
    t = sub.add_parser("templates", help="list the configuration templates, or copy one to start a configuration")
    t.add_argument("name", nargs="?", choices=rs.template_names(), help="template to copy")
    t.add_argument("--out", help="file (or existing folder) to copy the template to; outside the code folder")
    t.add_argument("--list", action="store_true", help="list the templates and where each is read from")
    return ap


def list_templates() -> None:
    """Print every template name, what it is for, and the file it is read from (repository or installed
    copy; the path without the account name, see display_path)."""
    for name, (rel, what) in rs.TEMPLATES.items():
        src = rs.find(rel)
        where = "MISSING (incomplete installation)" if src is None else display_path(src)
        print(f"{name:16s} {what}\n{'':16s} {where}")


def templates(args) -> int:
    """`python -m improc templates`: 0 listed or copied; 2 wrong command line or copy refused."""
    if args.list and not args.name and not args.out:
        list_templates()
        return 0
    if not args.name or not args.out or args.list:
        print("python -m improc templates: give --list, or a template name and --out "
              f"(names: {', '.join(rs.template_names())})", file=sys.stderr)
        return 2
    try:
        dest = rs.copy_template(args.name, args.out)
    except (ValueError, FileExistsError, FileNotFoundError, OSError) as err:
        print(f"python -m improc templates: refused: {err}", file=sys.stderr)
        return 2
    print(f"copied {args.name} template to {display_path(dest)}")
    if dest.endswith(".yaml"):
        print("Fill in every <placeholder> before the first run.")
    return 0


def display_path(path) -> str:
    """`path` written without the account name: relative to $IMPROC_CONFIG_DIR, %LOCALAPPDATA%,
    %APPDATA%, $XDG_CONFIG_HOME or the home folder (~) when it lies inside one of them (the folders
    that provenance.config_dir() uses), else as it is.
    The output of --show is often pasted into bug reports; the path must not reveal who ran it."""
    p = Path(path)
    bases = [(f"%{v}%" if os.name == "nt" else f"${v}", os.environ.get(v)) for v in
             ("IMPROC_CONFIG_DIR", "LOCALAPPDATA", "APPDATA", "XDG_CONFIG_HOME")] + [("~", str(Path.home()))]
    for label, base in bases:
        if not base:
            continue
        try:
            rel = p.resolve().relative_to(Path(base).resolve())
        except (ValueError, OSError):
            continue
        return label + os.sep + str(rel) if str(rel) != "." else label
    return str(p)


def show() -> None:
    """Print the install record (local information only; the path is printed without the account name)."""
    iid = pv.install_id()
    print(f"install_id      {iid if iid else 'UNAVAILABLE (configuration folder not writable)'}")
    print(f"stored in       {display_path(pv.install_id_path())}")
    print(f"embedding       {'on' if pv.embedding_enabled() else 'off (IMPROC_EMBED)'}")
    print(f"schema          {pv.SCHEMA}")
    print("network         none: the provenance record and the install id are never sent anywhere")
    print("example record (arm/step as written by a run; run_id is new for every run):")
    print(json.dumps(pv.record("example", "example"), indent=1, ensure_ascii=False))


def reset(assume_yes: bool) -> int:
    """Replace the install id after confirmation; 0 if replaced, 1 if not confirmed."""
    old = pv.install_id()
    print(f"current install_id {old}")
    print("A new random id will replace it. Outputs written before keep the old id; outputs written "
          "after carry the new one.")
    if not assume_yes:
        try:
            answer = input('type "yes" to continue: ')
        except EOFError:
            answer = ""
        if answer.strip().lower() != "yes":
            print("not reset")
            return 1
    new = pv.reset_install_id()
    print(f"new install_id     {new}")
    return 0


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns the exit code (see the module header)."""
    ap = build_parser()
    try:
        args = ap.parse_args(argv)
    except SystemExit as err:
        return int(err.code or 0)
    if args.command == "templates":
        return templates(args)
    if args.command != "provenance":
        ap.print_usage(sys.stderr)
        return 2
    if args.explain:
        print(pv.EXPLAIN)
        return 0
    if args.show:
        show()
        return 0
    return reset(args.yes)
