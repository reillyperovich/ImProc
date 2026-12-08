# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_release_metadata.py -- the version and the links that a release publishes on PyPI agree with
each other.

README.md is the project description on PyPI, and PyPI cannot follow a link relative to the repository: such a
link, or a figure given by a relative path, is broken there. README.md therefore links into the repository with
absolute addresses pinned to the release tag, like the links in pyproject.toml. These tests keep that true:
  1. README.md has no relative link or image (a link within the page, "#...", is allowed);
  2. every link of README.md and pyproject.toml into this repository at a fixed ref names the tag v<version>,
     where <version> is the version in pyproject.toml, so the links of a release show that release;
  3. the version in pyproject.toml equals the __version__ of lmproc, lmproc.qc, emproc and improc and the
     version in CITATION.cff.
They read files only (no network, no installation), so they run in either environment.
    python -m unittest discover -s tests/tools -t . -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = "reillyperovich/ImProc"
MD_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)\)")
# A link into this repository at a fixed ref: .../blob/<ref>/..., .../tree/<ref>/... or raw.githubusercontent.../<ref>/...
REF_LINK = re.compile(
    r"https://(?:github\.com/" + re.escape(REPO) + r"/(?:blob|tree)/|raw\.githubusercontent\.com/" + re.escape(REPO) + r"/)"
    r"([^/\s\"')]+)/", re.IGNORECASE)


def project_version() -> str:
    with open(ROOT / "pyproject.toml", "rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def module_version(rel_path: str) -> str:
    text = (ROOT / rel_path).read_text(encoding="utf8")
    return re.search(r'^__version__ = "([^"]+)"', text, flags=re.M).group(1)


class TestReadmeLinksWorkOnPyPI(unittest.TestCase):
    def test_no_relative_link_or_image(self):
        text = (ROOT / "README.md").read_text(encoding="utf8")
        relative = [t for t in MD_LINK.findall(text) if not re.match(r"^(https?:|mailto:|#)", t)]
        self.assertEqual(relative, [], "README.md is the PyPI description: use absolute links pinned to the tag")

    def test_links_name_the_tag_of_this_version(self):
        tag = "v" + project_version()
        for name in ("README.md", "pyproject.toml"):
            refs = REF_LINK.findall((ROOT / name).read_text(encoding="utf8"))
            with self.subTest(file=name):
                self.assertTrue(refs, f"{name}: no link into the repository found; the pattern may be out of date")
                self.assertEqual(sorted(set(refs)), [tag], f"{name}: links must name {tag}")


class TestOneVersionEverywhere(unittest.TestCase):
    def test_versions_equal(self):
        version = project_version()
        for rel in ("lmproc/__init__.py", "lmproc/qc/__init__.py", "emproc/__init__.py", "improc/__init__.py"):
            with self.subTest(module=rel):
                self.assertEqual(module_version(rel), version)
        cff = (ROOT / "CITATION.cff").read_text(encoding="utf8")
        self.assertEqual(re.search(r'^version: "([^"]+)"', cff, flags=re.M).group(1), version)


if __name__ == "__main__":
    unittest.main()
