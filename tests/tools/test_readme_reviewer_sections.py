# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_readme_reviewer_sections.py -- the README answers what a reviewer of the software asks, and its
table of dependencies cannot drift from the environment files.

Checked
    * the README has, each under its own heading: the systems and versions tested, the dependencies, how to
      install, a demonstration (the quick start), how to run on one's own files, the licence and how to cite;
    * the table under "Dependencies" lists exactly the packages that environment-lmproc.yml and
      environment-emproc.yml pin, at the pinned versions, with "(pip)" exactly where the environment file installs
      the package with pip, and "—" where an environment does not hold it;
    * every pinned version is the version that each lock file of that environment records (Windows lock files:
      name=version=build, and name==version after the line "# pip"; Linux explicit lock files: the file name of each
      package address, name-version-build, and the pip line of their header). A package pinned under pip that pip
      found already installed is recorded by its conda package instead, named python-<name> where conda-forge
      names it so (the Python package tzdata is conda's python-tzdata; conda's tzdata is the IANA database), and
      a package pinned from conda-forge may be recorded among the pip packages (requests in the Windows lock file
      of lmproc);
    * the README names the workflow that measures the installation and quick-start times, and that workflow exists.
Inputs
    the repository files only; nothing is written.
How to run (repository root)
    python -m unittest discover -s tests/tools -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
README = ROOT / "README.md"
ARMS = ("lmproc", "emproc")
HEADINGS = ("Systems and versions tested", "Dependencies", "Installing", "A demonstration: the quick start",
            "Running on your own files", "Licence", "How to cite")
NOT_HELD = "—"


def norm(name: str) -> str:
    """Package names compare case-insensitively, with '_' and '-' the same (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def environment_pins(arm: str) -> dict:
    """{name: (version, 'conda' | 'pip')} of environment-<arm>.yml (comments ignored)."""
    pins, in_pip = {}, False
    for line in (ROOT / f"environment-{arm}.yml").read_text(encoding="utf-8").splitlines():
        text = line.split("#", 1)[0].rstrip()
        if re.match(r"\s*-\s+pip:\s*$", text):
            in_pip = True
            continue
        m = re.match(r"(\s*)-\s+([A-Za-z0-9_.\-]+)\s*(==|=)\s*(\S+)$", text)
        if m:
            pins[m.group(2)] = (m.group(4), "pip" if in_pip and m.group(3) == "==" else "conda")
    return pins


def readme_sections(text: str) -> dict:
    """{heading: body} of the second-level headings of the README."""
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def dependency_table(body: str) -> dict:
    """{package: {arm: cell}} of the table under "Dependencies"; the package is the first `code` span of a row."""
    rows = {}
    for line in body.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or not cells[0].startswith("`"):
            continue
        name = re.match(r"`([^`]+)`", cells[0]).group(1)
        rows[name] = dict(zip(ARMS, cells[1:]))
    return rows


def lock_versions(path: Path) -> tuple[dict, dict]:
    """({normalised name: version} of the conda packages, the same of the pip packages) of a Windows lock file or a
    Linux explicit lock file."""
    conda, pip = {}, {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("https://"):                       # explicit: .../<name>-<version>-<build>.conda#md5
            stem = line.split("#", 1)[0].rsplit("/", 1)[1]
            stem = re.sub(r"\.(conda|tar\.bz2)$", "", stem)
            name, version, _build = stem.rsplit("-", 2)
            conda[norm(name)] = version
        elif "pip install --no-deps" in line:                 # explicit header: the pip packages, name==version
            for name, version in re.findall(r"([A-Za-z0-9_.\-]+)==(\S+)", line):
                pip[norm(name)] = version
        elif line == "@EXPLICIT":                             # marker line of an explicit lock file
            continue
        elif line and not line.startswith("#"):               # win-64: name=version=build, or name==version
            text = line.split("#", 1)[0].strip()
            if "==" in text:
                name, version = text.split("==", 1)
                pip[norm(name.strip())] = version.strip()
            else:
                name, version = text.split("=")[:2]
                conda[norm(name)] = version.strip()
    return conda, pip


def locked_version(conda: dict, pip: dict, name: str, kind: str):
    """The version a lock file records for a package pinned as `kind` ('conda' or 'pip'), or None."""
    n = norm(name)
    if kind == "conda":
        # The Windows lock file of lmproc records requests (pinned from conda-forge) among the pip packages: the
        # version is what is compared, wherever the record lists it.
        return conda.get(n) or pip.get(n)
    return pip.get(n) or conda.get("python-" + n) or conda.get(n)


class ReviewerSections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = README.read_text(encoding="utf-8")
        cls.sections = readme_sections(cls.text)

    def test_each_question_has_its_own_heading(self):
        for h in HEADINGS:
            self.assertIn(h, self.sections, f"README lacks the heading '## {h}'")
            self.assertTrue(self.sections[h].strip(), f"README section '{h}' is empty")

    def test_dependency_table_equals_the_environment_files(self):
        table = dependency_table(self.sections["Dependencies"])
        pins = {arm: environment_pins(arm) for arm in ARMS}
        self.assertTrue(all(pins.values()), "an environment file pins nothing")
        expected_names = set(pins["lmproc"]) | set(pins["emproc"])
        self.assertEqual(set(table), expected_names, "README table and environment files list other packages")
        for name, cells in table.items():
            for arm in ARMS:
                pin = pins[arm].get(name)
                want = NOT_HELD if pin is None else pin[0] + (" (pip)" if pin[1] == "pip" else "")
                self.assertEqual(cells[arm], want, f"{name} in the {arm} column")

    def test_every_lock_file_holds_the_pinned_versions(self):
        for arm in ARMS:
            pins = environment_pins(arm)
            for lock in (f"environment-{arm}.lock.txt", f"environment-{arm}.linux-64.lock.txt"):
                conda, pip = lock_versions(ROOT / lock)
                self.assertGreater(len(conda), len(pins), f"{lock} was not read")
                for name, (version, kind) in pins.items():
                    self.assertEqual(locked_version(conda, pip, name, kind), version, f"{name} in {lock}")

    def test_timing_workflow_is_named_and_exists(self):
        self.assertIn(".github/workflows/install-time.yml", self.sections["Installing"])
        self.assertTrue((ROOT / ".github" / "workflows" / "install-time.yml").is_file())


class Parsers(unittest.TestCase):
    """The parsers on small synthetic inputs, so that a table the README no longer has cannot pass silently."""

    def test_table_and_lock_lines(self):
        body = "| Package | lmproc environment | emproc environment |\n|---|---|---|\n| `numpy` | 2.4.6 | — |\n"
        self.assertEqual(dependency_table(body), {"numpy": {"lmproc": "2.4.6", "emproc": "—"}})
        self.assertEqual(norm("Scikit_Image"), "scikit-image")

    def test_explicit_lock_name_with_hyphens(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "x.lock.txt"
            p.write_text("# header\n#   python -m pip install --no-deps scikit-image==0.26.0 zarr==3.1.6\n"
                         "https://conda.anaconda.org/conda-forge/noarch/matplotlib-base-3.11.2-pyhd8ed1ab_0.conda#00\n"
                         "https://conda.anaconda.org/conda-forge/linux-64/python-3.11.18-h1_0_cpython.conda#11\n",
                         encoding="utf-8")
            conda, pip = lock_versions(p)
        self.assertEqual(conda["matplotlib-base"], "3.11.2")
        self.assertEqual(conda["python"], "3.11.18")
        self.assertEqual(pip["scikit-image"], "0.26.0")
        conda = {"tzdata": "2026e", "python-tzdata": "2026.6"}
        self.assertEqual(locked_version(conda, {}, "tzdata", "pip"), "2026.6")
        self.assertEqual(locked_version(conda, {}, "tzdata", "conda"), "2026e")


if __name__ == "__main__":
    unittest.main()
