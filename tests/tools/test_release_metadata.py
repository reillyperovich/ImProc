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
     version in CITATION.cff;
  4. the commands and sentences of README.md, docs/INSTALL.md and pyproject.toml that name the version to install or to
     cite all name one version, and in a release it is the version of that release. Before the release (a version with
     .dev, a, b or rc) they may still name the last released one. Sentences about the past ("up to 1.4.2") do not count;
  5. the version at the head of the documents of the arms is the version in pyproject.toml.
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


VERSION = r"(\d+\.\d+\.\d+(?:\.?(?:dev|a|b|rc)\d+)?)"            # 1.4.2, 1.5.0.dev0, 1.5.0rc1
# What names the version that a reader shall install or cite: (file, text before the version, text after it). Each must be
# found, so that a sentence written anew is noticed here and not left out without a word.
NAMED = [
    ("README.md", r"improc-microscopy(?:\[\w+\])?==", ""),
    ("README.md", r"git clone --branch v", ""),
    ("README.md", r"\| yes, version ", r" \|"),
    ("README.md", r"For version ", ":"),
    ("README.md", r"\(Version ", r"\)"),
    ("docs/INSTALL.md", r"# Installing ImProc ", "\n"),
    ("docs/INSTALL.md", r"ImProc ", " is on PyPI"),
    ("docs/INSTALL.md", r"GitHub tag `v", "`"),
    ("docs/INSTALL.md", r"clone at `v", "`"),
    ("docs/INSTALL.md", r"git clone --branch v", ""),
    ("docs/INSTALL.md", r"ImProc\.git@v", ""),
    ("docs/INSTALL.md", r"archive/refs/tags/v", r"\.zip"),
    ("docs/INSTALL.md", r"The version printed is `", "`"),
    ("docs/INSTALL.md", r"dist/improc_microscopy-", r"(?:-py3|\.tar\.gz)"),
    ("pyproject.toml", r"reillyperovich/ImProc@v", ""),
]
# The documents of the arms that say which version they describe: (file, text before the version, text after it).
DESCRIBED = [
    ("lmproc/README.md", r"\nVersion ", r"\. "),
    ("emproc/vem/README.md", r"\nVersion ", r"\. "),
    ("docs/lmproc/HANDOVER.md", r"`lmproc` ", ":"),
    ("docs/lmproc/HANDOVER.md", r"`lmproc\.qc` ", ":"),
    ("docs/lmproc/HANDOVER.md", r"Whole repository at ", ","),
    ("docs/emproc/sem/HANDOVER.md", r"Version: emproc\.sem ", r"\."),
    ("docs/emproc/vem/HANDOVER.md", r"`emproc\.vem`, emproc ", r"\)"),
]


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

    def test_the_version_to_install_is_one_and_in_a_release_this_one(self):
        version, found = project_version(), []
        for name, before, after in NAMED:
            text = (ROOT / name).read_text(encoding="utf8")
            here = [(m.group(1), f"{name}:{text.count(chr(10), 0, m.start()) + 1}") for m in re.finditer(before + VERSION + after, text)]
            with self.subTest(file=name, text=before):
                self.assertTrue(here, "not found: if the sentence was written anew, change NAMED in this test")
            found += here
        named = {v: [place for w, place in found if w == v] for v, _ in found}
        self.assertEqual(len(named), 1, f"more than one version to install: {named}")
        if re.fullmatch(r"[\d.]+", version):                  # a release; no .dev, a, b or rc
            self.assertEqual(list(named), [version], f"the release is {version}; these places name another: {named}")

    def test_the_documents_of_the_arms_name_this_version(self):
        for name, before, after in DESCRIBED:
            with self.subTest(file=name, text=before):
                self.assertEqual(re.findall(before + VERSION + after, (ROOT / name).read_text(encoding="utf8")), [project_version()])


if __name__ == "__main__":
    unittest.main()
