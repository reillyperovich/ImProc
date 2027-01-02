# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_numbers_in_texts.py -- the numbers of known issues and of UPGRADING entries lead somewhere.

A line of run.log, a message or a text that says "known issue 93" or "UPGRADING, entry 110" is of use only when there is such an entry.
Checked in the code, the configuration templates and the documents:
    * every known issue that is named has an entry in KNOWN_ISSUES.md, unless the text names the release that it belongs to;
    * every entry of docs/UPGRADING.md that is named is there;
    * the tables of docs/UPGRADING.md and its entries hold the same numbers, and every link inside the document has its heading.

Run from the root:
    python -m unittest discover -s tests/tools -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import glob
import os
import re
import unicodedata
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIST = r"((?:\d+(?:, | and | to |, and )?)+)(?!\.\d)"
ISSUE = re.compile(r"(?:KNOWN_ISSUES(?:\.md)?(?:\]\([^)]*\))?,?|[Kk]nown issues?)[ \n#]*" + LIST)
ENTRY = re.compile(r"UPGRADING(?:\.md)?(?:\]\([^)]*\))?,? entr(?:y|ies) " + LIST)
OF_A_RELEASE = re.compile(r"\s*(?:of|in) \d+\.\d+\.\d+")


def text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf8") as fh:
        return fh.read()


def files():
    for folder in ("lmproc", "emproc", "improc", "tools", "config", "docs"):
        for end in ("py", "md", "yaml", "yml"):
            yield from glob.glob(os.path.join(ROOT, folder, "**", "*." + end), recursive=True)
    yield from glob.glob(os.path.join(ROOT, "*.md"))


def named(pattern, content):
    """The numbers that `content` names, without those of another release."""
    # a sentence can go on in the next line of a docstring, a comment or a text in quotation marks
    content = re.sub(r"\n\s*(?:# ?|f?\")?", " ", content)
    for m in pattern.finditer(content):
        if not OF_A_RELEASE.match(content, m.end()):
            yield from (int(n) for n in re.findall(r"\d+", m[1]))


def slug(heading):
    """The anchor that GitHub makes of a heading."""
    return "".join(c for c in heading.lower().replace("`", "") if c in " -_" or unicodedata.category(c)[0] in "LN").replace(" ", "-")


class NumbersInTexts(unittest.TestCase):
    def missing(self, pattern, known):
        return {os.path.relpath(f, ROOT): gone for f in files()
                if (gone := sorted(set(named(pattern, text(os.path.relpath(f, ROOT)))) - known))}

    def test_known_issues(self):
        entries = {int(n) for n in re.findall(r"(?m)^(?:#### |- \*\*)(\d+)\.", text("KNOWN_ISSUES.md"))}
        entries |= {int(n) for n in re.findall(r"\*\*(\d+)\.?\*\*", text("KNOWN_ISSUES.md"))}      # several numbers in one line
        self.assertGreater(len(entries), 100)
        self.assertEqual(self.missing(ISSUE, entries), {})

    def test_entries_of_upgrading(self):
        up = text("docs", "UPGRADING.md")
        entries = {int(n) for n in re.findall(r"(?m)^### (\d+)\. ", up)}
        self.assertGreater(len(entries), 80)
        self.assertEqual(self.missing(ENTRY, entries), {})
        rows = [int(n) for n in re.findall(r"(?m)^\| (\d+) \|", up)]
        self.assertEqual(sorted(rows), sorted(entries))
        anchors = {slug(h) for h in re.findall(r"(?m)^#+ (.*)$", up)}
        self.assertEqual([a for a in re.findall(r"\]\(#([^)]*)\)", up) if a not in anchors], [])


if __name__ == "__main__":
    unittest.main()
