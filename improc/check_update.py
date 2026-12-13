# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.check_update -- `python -m improc check-update`: is there a newer release? Only when the user asks.

Purpose
    Tell a user who asks whether a newer release of ImProc exists. Nothing else in the toolkit calls this module:
    no run, no step and no import of lmproc, emproc or improc (tests/improc/test_check_update.py checks it), so a
    run never touches the network because of it and never behaves differently because the network answered.
What it sends
    One HTTPS GET request to the public release list of the project on GitHub
    (https://api.github.com/repos/reillyperovich/ImProc/releases/latest), with the headers Accept and
    User-Agent "improc-check-update". Nothing else: no installed version, install id, provenance record, path,
    host name or user name. GitHub sees the request itself (the address it comes from), as for any web page.
What it prints
    installed <version>, latest <version>, changelog <address of CHANGELOG.md at the latest release>, then one
    line: "up to date", "a newer release exists" or "this installation is newer than the latest release".
Exit code
    0 up to date (or newer: a development or unreleased version); 1 a newer release exists; 2 the check could not
    be made: no connection, a timeout (--timeout, default 10 s), an HTTP error such as a rate limit, an answer that
    is not a release, or a version that cannot be compared. The reason is printed; nothing is written.
Versions
    Compared by their release numbers (1.2.0 < 1.10.0); a pre-release (1.2.0rc1, 1.2.0.dev3) comes before its
    release, a post-release (1.2.0.post1) after it. A leading "v" of the release tag is ignored.
Standard library only (urllib.request, json, re). Documentation: docs/PROVENANCE.md, "Nothing leaves the machine".
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import http.client
import json
import math
import re
import sys
import urllib.error
import urllib.request

from improc import __version__
from improc.provenance import REPOSITORY

RELEASES_API = "https://api.github.com/repos/reillyperovich/ImProc/releases/latest"
USER_AGENT = "improc-check-update"          # generic: no version and no identifier of the installation
DEFAULT_TIMEOUT = 10.0                      # seconds, for the connection and for each read
MAX_ANSWER_BYTES = 1 << 20                  # a release answer is a few kB; more is not a release answer

UP_TO_DATE, NEWER_EXISTS, NOT_CHECKED = 0, 1, 2

# PEP 440 subset: release numbers, optional pre-release (a, b, rc), post-release and development release
_VERSION = re.compile(r"^v?(\d+(?:\.\d+)*)(?:[-_.]?(a|b|rc)(\d*))?(?:[-_.]?post(\d*))?(?:[-_.]?dev(\d*))?$",
                      re.IGNORECASE)
_PRE_RANK = {"a": 0, "b": 1, "rc": 2}


class CheckError(Exception):
    """The check could not be made (exit code 2); the message says why."""


def version_key(text: str) -> tuple:
    """A sortable key of a version such as "1.2.0", "v1.2.0", "1.2.0rc1", "1.2.0.post1" or "1.2.0.dev3".
    Raises CheckError for anything else."""
    m = _VERSION.match(str(text).strip())
    if not m:
        raise CheckError(f"cannot compare the version {str(text)[:40]!r}")
    release = [int(x) for x in m.group(1).split(".")]
    while len(release) > 1 and release[-1] == 0:                   # 1.2 == 1.2.0
        release.pop()
    pre, pre_n, post_n, dev_n = m.group(2), m.group(3), m.group(4), m.group(5)
    # order within one release: .devN < aN < bN < rcN < final < .postN (a dev release of a pre-release sorts
    # just before that pre-release)
    if pre:
        stage = (1, _PRE_RANK[pre.lower()], int(pre_n or 0))
    elif dev_n is not None and post_n is None:
        stage = (0, 0, 0)
    else:
        stage = (2, 0, 0)
    post = int(post_n or 0) if post_n is not None else -1
    dev = int(dev_n or 0) if dev_n is not None else float("inf")
    return (tuple(release), stage, post, dev)


def fetch_latest(timeout: float = DEFAULT_TIMEOUT, opener=None) -> dict:
    """The answer of the release list for the latest release, as a dict. `opener` (tests) stands in for
    urllib.request.urlopen. Raises CheckError when there is no usable answer."""
    req = urllib.request.Request(RELEASES_API, headers={"Accept": "application/vnd.github+json",
                                                         "User-Agent": USER_AGENT}, method="GET")
    try:
        with (opener or urllib.request.urlopen)(req, timeout=timeout) as resp:
            body = resp.read(MAX_ANSWER_BYTES + 1)
    except urllib.error.HTTPError as err:
        hint = " (the address allows a limited number of requests per hour; try later)" if err.code in (403, 429) \
            else ""
        raise CheckError(f"the release list answered HTTP {err.code} {err.reason}{hint}") from None
    except urllib.error.URLError as err:
        raise CheckError(f"no connection to the release list: {err.reason}") from None
    except TimeoutError:
        raise CheckError(f"no answer from the release list within {timeout:g} s") from None
    except (OSError, http.client.HTTPException) as err:
        raise CheckError(f"the connection to the release list failed: {type(err).__name__}: {err}") from None
    if len(body) > MAX_ANSWER_BYTES:
        raise CheckError("the answer of the release list is too large to be a release")
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise CheckError("the answer of the release list is not JSON") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("tag_name"), str) or not doc["tag_name"].strip():
        raise CheckError("the answer of the release list names no release (no tag_name)")
    return doc


def check(installed: str = __version__, timeout: float = DEFAULT_TIMEOUT, opener=None, out=None) -> int:
    """Print installed, latest and the changelog address; return the exit code (module header)."""
    out = out or sys.stdout
    try:
        mine = version_key(installed)
        doc = fetch_latest(timeout, opener)
        tag = doc["tag_name"].strip()
        latest = version_key(tag)
    except CheckError as err:
        print(f"python -m improc check-update: the check could not be made: {err}", file=sys.stderr)
        return NOT_CHECKED
    shown = tag[1:] if tag[:1] in "vV" else tag                     # the tag passed version_key: digits and dots
    print(f"installed {installed}", file=out)
    print(f"latest    {shown}", file=out)
    print(f"changelog {REPOSITORY}/blob/{tag}/CHANGELOG.md", file=out)
    if latest > mine:
        print("a newer release exists", file=out)
        return NEWER_EXISTS
    print("up to date" if latest == mine else "this installation is newer than the latest release", file=out)
    return UP_TO_DATE


def main(timeout: float = DEFAULT_TIMEOUT) -> int:
    """`python -m improc check-update [--timeout S]`; returns the exit code."""
    if not (isinstance(timeout, (int, float)) and math.isfinite(timeout) and timeout > 0):   # also refuses nan, inf
        print("python -m improc check-update: --timeout must be a positive number of seconds", file=sys.stderr)
        return NOT_CHECKED
    return check(timeout=timeout)
