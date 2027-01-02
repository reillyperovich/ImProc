# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/tools/test_published_promises_install.py -- sentences of README.md and docs/INSTALL.md on the installation, and of the documents on
the configuration templates, that had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (offline; nothing is installed, and nothing is written into the clone)
    TestCommandNames      README.md, "Running on your own files": `lmproc`, `vemproc` and `semproc` in place of `python -m ...`
    TestCoreOnly          docs/INSTALL.md, "Extras": what works with the packages of the core alone. A child process hides every other
                          package, whether it is installed or not
    TestArchives          docs/INSTALL.md: what the source archive and the wheel hold. Both are built from a copy of the repository with
                          the setuptools of this environment (77 or later; skipped without it)
    TestTemplates         docs/emproc/vem/WORKFLOW.md, section 2: a comment for every key; and no template holds a key that no code reads
    TestLockFiles         README.md and docs/INSTALL.md: how the lock files are made up
How to run (repository root, either environment)
    python -m unittest discover -s tests/tools -t . -p test_published_promises_install.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import ast
import csv
import importlib.metadata
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def there(*modules) -> bool:
    return all(importlib.util.find_spec(m) is not None for m in modules)


def document(name: str) -> str:
    """The text of a document with every run of blanks as one, so that a sentence is found across its lines."""
    return " ".join((ROOT / name).read_text(encoding="utf-8").split())


class WithFolder(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name).resolve()

    def child(self, code: str, *args, cwd=None):
        """Run Python code in a process of its own, outside the clone; what it prints last is JSON."""
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", COLUMNS="100", MPLBACKEND="Agg",
                   IMPROC_CONFIG_DIR=str(self.tmp / "improc_config"))
        env.pop("PYTHONSAFEPATH", None)
        r = subprocess.run([sys.executable, "-c", code, *map(str, args)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, cwd=str(cwd or self.tmp), timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])


# What both children below need: run a command as Python runs it, and keep its exit code and its text.
RUN = '''
import contextlib, importlib, io, json, runpy, sys

def kept(call, argv):
    """(exit code, standard output, error output) of a command."""
    out, err, sys.argv = io.StringIO(), io.StringIO(), argv
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = call()
    except SystemExit as end:                                   # as Python ends: None is 0, a text is 1
        code = end.code if isinstance(end.code, int) else 0 if end.code is None else 1
        if isinstance(end.code, str):
            err.write(end.code)
    except BaseException as err_:
        code = f"{type(err_).__name__}: {err_}"
    return [code or 0, out.getvalue(), err.getvalue()]

def as_module(name, *args):
    """python -m <name> <args>"""
    def start():
        runpy.run_module(name, run_name="__main__", alter_sys=True)         # it ends with sys.exit(); without that the exit code is 0
    return kept(start, [name, *args])
'''


class TestCommandNames(WithFolder):
    CHILD = RUN + '''
name, target, module = sys.argv[1:4]
lines = json.loads(sys.argv[4])
def as_script(*args):
    """What the file that pip makes for an entry point does: import the function and end with what it returns."""
    where, function = target.split(":")
    return kept(lambda: sys.exit(getattr(importlib.import_module(where), function)()), [name, *args])
print(json.dumps([[as_script(*line), as_module(module, *line)] for line in lines]))
'''
    MODULES = {"lmproc": "lmproc", "vemproc": "emproc.vem", "semproc": "emproc.sem"}

    def test_the_three_names_do_what_python_m_does(self):
        """README.md, "Running on your own files": "or from any folder after a pip installation (where `lmproc`, `vemproc` and `semproc`
        also work in place of `python -m lmproc`, `python -m emproc.vem` and `python -m emproc.sem`)". The same text and the same exit
        code for the help, no option at all, an option that does not exist, the version and a configuration that is not there."""
        self.assertIn("(where `lmproc`, `vemproc` and `semproc` also work in place of `python -m lmproc`, `python -m emproc.vem` and "
                      "`python -m emproc.sem`)", document("README.md"))
        scripts = PROJECT["project"]["scripts"]
        self.assertEqual(set(scripts), set(self.MODULES))
        lines = [["--help"], [], ["--no-such-option"], ["--version"], ["--config", str(self.tmp / "not there.yaml"), "--steps", "catalog"]]
        for name, module in self.MODULES.items():
            with self.subTest(name=name):
                for line, (script, dash_m) in zip(lines, self.child(self.CHILD, name, scripts[name], module, json.dumps(lines))):
                    self.assertEqual(script, dash_m, f"{name} {line} and python -m {module} {line}")
                    if line != ["--version"]:                   # lmproc has no such option
                        self.assertEqual(script[0], 0 if line == ["--help"] else 2, f"{name} {line}: {script}")
                    self.assertTrue((script[1] + script[2]).strip(), f"{name} {line} says nothing")

    @unittest.skipUnless(there("numpy", "tifffile", "yaml", "pandas"), "the packages of SEmProc are not here")
    def test_semproc_makes_the_same_catalogue(self):
        """The same sentence, for a run: `semproc` and `python -m emproc.sem` make the same tables of the same made-up micrographs."""
        code = RUN + '''
from pathlib import Path
from emproc.sem import synthetic
top, target = Path(sys.argv[1]), sys.argv[2]
synthetic.build_tree(top / "src")
cfg = synthetic.write_config(top / "cfg.yaml", [top / "src"], top / "work")
args, said = ["--config", str(cfg), "--steps", "catalog", "--identical-bytes"], []
where, function = target.split(":")
for call in (lambda: kept(lambda: sys.exit(getattr(importlib.import_module(where), function)()), ["semproc", *args]),
             lambda: as_module("emproc.sem", *args)):
    code = call()[0]
    said.append([code, {p.name: p.read_bytes().hex() for p in sorted((top / "work" / "catalog").iterdir())}])
    (top / "work").rename(top / f"work_{len(said)}")
print(json.dumps(said))
'''
        script, dash_m = self.child(code, self.tmp, PROJECT["project"]["scripts"]["semproc"])
        self.assertEqual((script[0], dash_m[0]), (0, 0))
        self.assertIn("micrographs.csv", script[1])
        self.assertEqual(script[1], dash_m[1])


@unittest.skipUnless(there("numpy", "pandas", "yaml", "tifffile", "PIL", "matplotlib", "packaging"), "not every package of the core is here")
class TestCoreOnly(WithFolder):
    CHILD = RUN + '''
import importlib.machinery, importlib.metadata as md, os, re, sysconfig, tomllib
from pathlib import Path
from packaging.requirements import Requirement
root, top = Path(sys.argv[1]), Path(sys.argv[2])
project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))

def norm(name):
    return re.sub(r"[-_.]+", "-", name).lower()

# The core is what pip installs without an extra: the dependencies, and what they need themselves.
core, todo = set(), [Requirement(x) for x in project["project"]["dependencies"]]
while todo:
    r = todo.pop()
    if norm(r.name) in core or (r.marker and not r.marker.evaluate({"extra": ""})):
        continue
    core.add(norm(r.name))
    try:
        todo += [Requirement(x) for x in md.requires(r.name) or []]
    except md.PackageNotFoundError:                             # pypdf and liffile are not in environment-emproc.yml
        pass
shown = {m for m, dists in md.packages_distributions().items() if {norm(d) for d in dists} & core}
shown |= {"improc", "lmproc", "emproc", "__main__"} | set(sys.stdlib_module_names)
python = [Path(sysconfig.get_path(k)).resolve() for k in ("stdlib", "platstdlib")]
installed = [Path(sysconfig.get_path(k)).resolve() for k in ("purelib", "platlib")]

def of_python(name):
    """Python has a few modules of its own that are in no list, such as the one with its build settings; packages lie in other folders."""
    spec = importlib.machinery.PathFinder.find_spec(name)
    if spec is None or not spec.origin or not os.path.isfile(spec.origin):
        return False
    place = Path(spec.origin).resolve()
    return any(place.is_relative_to(p) for p in python) and not any(place.is_relative_to(p) for p in installed)

class Hide:
    asked = set()
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in shown and not of_python(name.split(".")[0]):
            self.asked.add(name.split(".")[0])
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

for m in [m for m in sys.modules if m.split(".")[0] not in shown and not of_python(m.split(".")[0])]:
    del sys.modules[m]
if sys.argv[3] == "core":
    sys.meta_path.insert(0, Hide())
answer = {"core": sorted(core), "failed": [], "codes": {}, "hidden": []}

if sys.argv[3] == "core":
    for m in ("scipy", "skimage", "zstandard", "requests", "jpype", "phasorpy", "imagecodecs"):       # the extras are out of reach
        try:
            importlib.import_module(m)
        except ModuleNotFoundError:
            answer["hidden"].append(m)
    packages = [p for p in project["tool"]["setuptools"]["packages"] if not p.startswith("improc._")]
    for p in packages:
        try:
            importlib.import_module(p)
        except Exception as err:
            answer["failed"].append(f"import {p}: {type(err).__name__}: {err}")
    commands = [[p] for p in packages if (root / p.replace(".", "/") / "__main__.py").is_file()]
    commands += [[f"{p}.{f.stem}"] for p in packages if p.endswith(".tools") for f in sorted((root / p.replace(".", "/")).glob("*.py"))
                 if f.stem != "__init__"]
    commands += [["improc", c] for c in re.search(r"\\{([a-z,-]+)\\}", as_module("improc", "--help")[1]).group(1).split(",")]
    commands += [["lmproc.qc", x.split()[0]] for x in as_module("lmproc.qc", "--list-steps")[1].splitlines() if x.strip()]
    for c in commands:
        code, out, err = as_module(*c, "--help")
        answer["codes"][" ".join(c)] = [code, len(out.split()), err[-300:]]

from emproc.sem import synthetic
if not (top / "src").exists():
    synthetic.build_tree(top / "src")
    synthetic.write_config(top / "cfg.yaml", [top / "src"], top / "work")
answer["sem"] = as_module("emproc.sem", "--config", str(top / "cfg.yaml"), "--steps", "all", "--identical-bytes")
answer["asked"] = sorted(Hide.asked)
print(json.dumps(answer))
'''

    def test_the_core_is_enough(self):
        """docs/INSTALL.md, "Extras": "The core (`pip install improc-microscopy`) installs numpy, pandas, PyYAML, tifffile, Pillow, matplotlib,
        liffile and pypdf. That is enough to import every package, print the help of every command and run SEmProc completely." The run of
        SEmProc makes the same files as one for which every installed package is there."""
        text = document("docs/INSTALL.md")
        self.assertIn("That is enough to import every package, print the help of every command and run SEmProc completely.", text)
        named = re.search(r"The core \(`pip install improc-microscopy`\) installs (.+?)\. That is enough", text).group(1)
        needed = [re.match(r"[\w.-]+", d).group(0) for d in PROJECT["project"]["dependencies"] if "sys_platform" not in d]
        self.assertEqual(sorted(re.split(r", | and ", named), key=str.lower), sorted(needed, key=str.lower))

        got = self.child(self.CHILD, ROOT, self.tmp, "core")
        self.assertEqual(got["hidden"], ["scipy", "skimage", "zstandard", "requests", "jpype", "phasorpy", "imagecodecs"])
        self.assertEqual(got["failed"], [])
        self.assertEqual({c: x for c, x in got["codes"].items() if x[0] != 0 or x[1] < 10}, {})
        self.assertLessEqual({"lmproc", "lmproc.qc", "emproc", "emproc.vem", "emproc.sem", "improc", "improc verify", "improc quickstart",
                              "lmproc.tools.get_bioformats", "lmproc.qc intensity-metrics", "lmproc.qc flim-flags"}, set(got["codes"]))
        self.assertEqual(got["sem"][0], 0, got["sem"])
        os.replace(self.tmp / "work", self.tmp / "work_core")
        full = self.child(self.CHILD, ROOT, self.tmp, "all")
        self.assertEqual(full["sem"][0], 0, full["sem"])

        def files(folder):                                      # run_info.json names the packages; the manifest names the run
            return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*"))
                    if p.is_file() and p.name not in ("run_info.json", "improc_manifest.json")}
        core, every = files(self.tmp / "work_core"), files(self.tmp / "work")
        self.assertEqual({n.split("/")[0] for n in core}, {"catalog", "convert", "render", "analyse", "report"})
        self.assertGreaterEqual(sum(n.endswith(".ome.tif") for n in core), 6)
        self.assertEqual(sorted(core), sorted(every))
        self.assertEqual([n for n in core if core[n] != every[n] and not n.startswith("convert/")], [])
        import tifffile                                         # with imagecodecs, tifffile packs the same picture into other bytes
        for n in core:
            if n.endswith(".ome.tif"):
                with tifffile.TiffFile(self.tmp / "work_core" / n) as a, tifffile.TiffFile(self.tmp / "work" / n) as b:
                    self.assertTrue((a.asarray() == b.asarray()).all(), n)
                    self.assertEqual(a.ome_metadata, b.ome_metadata, n)
        tables = []
        for made in (core, every):                              # so the SHA-256 of these files differs, and nothing else does
            tables.append(list(csv.DictReader(io.StringIO(made["convert/conversion.csv"].decode("utf-8-sig")))))
            self.assertTrue(all(row.pop("out_sha256") for row in tables[-1]))
        self.assertEqual(*tables)


def setuptools_can_build() -> bool:
    try:
        return int(importlib.metadata.version("setuptools").split(".")[0]) >= 77         # the lower limit in pyproject.toml
    except importlib.metadata.PackageNotFoundError:
        return False


@unittest.skipUnless(setuptools_can_build(), "setuptools 77 or later is not here")
class TestArchives(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.TemporaryDirectory()
        cls.addClassCleanup(d.cleanup)
        copy, dist = Path(d.name) / "copy", Path(d.name) / "dist"
        dist.mkdir()
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", "*.egg-info", "build", "dist", ".venv", "venv"))
        code = ("import sys; from setuptools import build_meta as b; to = sys.argv[1]; "              # setuptools changes sys.argv
                "print(b.build_sdist(to), b.build_wheel(to), sep='\\n')")
        r = subprocess.run([sys.executable, "-c", code, str(dist)], cwd=copy, capture_output=True, text=True, errors="replace", timeout=600)
        if r.returncode:
            raise AssertionError("the archives could not be built: " + r.stdout[-2000:] + r.stderr[-3000:])
        source, wheel = (dist / x for x in r.stdout.strip().splitlines()[-2:])
        with tarfile.open(source) as t:                         # every name starts with the folder improc_microscopy-<version>/
            cls.source = {m.name.split("/", 1)[1] for m in t.getmembers() if m.isfile()}
        with zipfile.ZipFile(wheel) as z:
            cls.wheel = {n for n in z.namelist() if not n.endswith("/")}
        cls.copy = {n for p in ROOT.rglob("*") if p.is_file() and "/." not in "/" + (n := p.relative_to(ROOT).as_posix()) and "__pycache__" not in n}

    def code(self) -> set:
        """Every module of the three packages, also in a folder that pyproject.toml forgets."""
        return self.matching(r"(improc|lmproc|emproc)/.+\.py")

    def matching(self, pattern: str) -> set:
        found = {n for n in self.copy if re.fullmatch(pattern, n)}
        self.assertTrue(found, f"the repository holds nothing like {pattern}")
        return found

    def test_the_source_archive(self):
        """docs/INSTALL.md, "Building the wheel and source archive yourself": "The source archive also holds the licence and citation files,
        the documentation text, the conda environment files and the configuration templates; it holds no tests and no figures." """
        self.assertIn("The source archive also holds the licence and citation files, the documentation text, the conda environment files and "
                      "the configuration templates; it holds no tests and no figures.", document("docs/INSTALL.md"))
        for what, names in {"licence and citation": {"LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "CITATION.cff"},
                            "documentation text": self.matching(r"docs/.+\.md") | self.matching(r"[A-Z_]+\.md"),
                            "conda environment files": self.matching(r"environment-.+\.(yml|txt)"),
                            "configuration templates": self.matching(r"config/.+\.yaml"),
                            "code": self.code() | {"pyproject.toml"}}.items():
            self.assertEqual(sorted(names - self.source), [], f"{what}: not in the source archive")
        tests = {n for n in self.source if n.startswith("tests/") or re.search(r"(^|/)(test_[^/]*\.py|_helpers\.py|synth\.py)$", n)}
        self.assertEqual(sorted(tests), [])
        self.assertEqual(sorted(n for n in self.source if re.search(r"(?i)\.(png|svg|pdf|jpe?g|gif|tiff?|eps)$|(^|/)figures/", n)), [])

    def test_the_wheel(self):
        """docs/INSTALL.md: "The wheel holds only `improc/`, `lmproc/` and `emproc/` (with the README files and the reference tables of
        `lmproc.qc`), and inside `improc/` a copy of `config/` (as `improc/_config/`) and of the Dragonfly export macro with its README (as
        `improc/_macros/`)." And: "Tests, documentation and figures are not installed." """
        text = document("docs/INSTALL.md")
        self.assertIn("The wheel holds only `improc/`, `lmproc/` and `emproc/` (with the README files and the reference tables of `lmproc.qc`), "
                      "and inside `improc/` a copy of `config/` (as `improc/_config/`) and of the Dragonfly export macro with its README (as "
                      "`improc/_macros/`).", text)
        self.assertIn("Tests, documentation and figures are not installed.", text)
        want = self.code() | {n for n in self.matching(r"(lmproc|emproc)/(.+/)?README\.md") if n.count("/") < 3}
        want |= self.matching(r"lmproc/qc/references/.+")
        want |= {"improc/_config/" + n.split("/", 1)[1] for n in self.matching(r"config/.+\.yaml")}
        want |= {"improc/_macros/" + n.split("/", 1)[1] for n in self.matching(r"macros/emproc/.+\.(py|md)")}
        got = {n for n in self.wheel if ".dist-info/" not in n}
        self.assertEqual(sorted(got), sorted(want))


@unittest.skipUnless(there("yaml"), "PyYAML is not here")
class TestTemplates(unittest.TestCase):
    CODE = {"config/lmproc/pipeline.example.yaml": "lmproc", "config/lmproc/blocks/analysis.yaml": "lmproc",
            "config/lmproc/blocks/flim.yaml": "lmproc", "config/lmproc/qc/qc.example.yaml": "lmproc/qc",
            "config/emproc/vem/pipeline.example.yaml": "emproc/vem", "config/emproc/sem/pipeline.example.yaml": "emproc/sem"}
    # Below these headings the names are chosen by the person who fills the template in: names of pictures, wavelengths.
    NAMES = ("render.merges.", "flim.delta_seed_ns.", "averages.family_names.", "averages.family_short_names.")

    @staticmethod
    def keys(text: str) -> list:
        """(name with its headings, line) of every key, the headings included; lines are counted from 0."""
        import yaml

        def below(node, above=""):
            if isinstance(node, yaml.MappingNode):
                for key, value in node.value:
                    yield above + str(key.value), key.start_mark.line
                    yield from below(value, f"{above}{key.value}.")
        return list(below(yaml.compose(text)))

    @staticmethod
    def without_a_comment(text: str, keys: list) -> list:
        """The keys that no comment explains: none on the line, none directly above it (for the first key below a heading: none above the
        heading), and none that names the key."""
        lines = text.splitlines()
        comments = [m.group(1) if (m := re.search(r"(?:^|\s)#+\s*(.*)$", x)) else "" for x in lines]

        def says(text):                                         # two words at least: a line of dashes explains nothing
            return len(re.findall(r"[A-Za-z]{2,}", text)) >= 2

        def above(i):
            """The whole comment that ends in the line above line i."""
            j = i
            while j > 0 and lines[j - 1].lstrip().startswith("#"):
                j -= 1
            return " ".join(comments[j:i])

        def explained(name, i):
            first = i
            while first > 0 and re.fullmatch(r"\s*[\w-]+:\s*", lines[first - 1]):
                first -= 1                                      # the heading directly above
            return says(comments[i]) or says(above(i)) or says(above(first)) \
                or any(re.search(rf"\b{re.escape(name.rsplit('.', 1)[-1])}\b", c) for c in comments)
        return [name for name, i in keys if not explained(name, i)]

    def test_a_comment_for_every_key_of_vemproc(self):
        """docs/emproc/vem/WORKFLOW.md, section 2: "It has one section per step; every key is explained by a comment in the template." Also the
        optional keys, which stand in the template as comments themselves: the line above each of them is text."""
        self.assertIn("It has one section per step; every key is explained by a comment in the template.", document("docs/emproc/vem/WORKFLOW.md"))
        text = (ROOT / "config/emproc/vem/pipeline.example.yaml").read_text(encoding="utf-8")
        keys = self.keys(text)
        self.assertGreater(len(keys), 35)
        self.assertEqual(self.without_a_comment(text, keys), [])
        tree = ast.parse((ROOT / "emproc/vem/config.py").read_text(encoding="utf-8"))
        table = next(n.value for n in tree.body if isinstance(n, ast.AnnAssign) and n.target.id == "STEP_KEYS")
        lines = text.splitlines()
        for step, kinds in ast.literal_eval(table).items():
            start = next(i for i, x in enumerate(lines) if x.startswith(step + ":"))
            end = next((i for i in range(start + 1, len(lines)) if re.match(r"[a-z]", lines[i])), len(lines))
            for key in {**kinds["required"], **kinds["optional"]}:
                if f"{step}.{key}" in dict(keys):
                    continue
                at = [i for i in range(start, end) if re.match(rf"\s*# {key}:", lines[i])]
                self.assertEqual(len(at), 1, f"{step}.{key} is not in its section of the template")
                self.assertRegex(lines[at[0] - 1], r"^\s*# .*[a-z]{2,} .*[a-z]{2,}", f"{step}.{key} has no text above it")

    def test_a_comment_for_every_key_of_lmproc(self):
        """docs/lmproc/WORKFLOW.md, section 2: "Every key is explained by a comment in the template". The merges have one comment together."""
        self.assertIn("Every key is explained by a comment in the template", document("docs/lmproc/WORKFLOW.md"))
        text = (ROOT / "config/lmproc/pipeline.example.yaml").read_text(encoding="utf-8")
        keys = self.keys(text)
        self.assertGreater(len(keys), 60)
        self.assertEqual([k for k in self.without_a_comment(text, keys) if not k.startswith(self.NAMES)], [])

    def test_every_key_is_one_that_the_code_reads(self):
        """docs/lmproc/WORKFLOW.md, section 2: "Every key is explained by a comment in the template; the values shown are the defaults of the
        code." A key that no code knows would be explained for nothing: each name is a text in the code of its command."""
        self.assertIn("Every key is explained by a comment in the template; the values shown are the defaults of the code.",
                      document("docs/lmproc/WORKFLOW.md"))
        self.assertEqual(sorted(self.CODE), sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "config").rglob("*.yaml")))
        for template, code in self.CODE.items():
            words = {n.value for p in (ROOT / code).rglob("*.py") for n in ast.walk(ast.parse(p.read_text(encoding="utf-8")))
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            keys = [k for k, _line in self.keys((ROOT / template).read_text(encoding="utf-8")) if not k.startswith(self.NAMES)]
            self.assertGreater(len(keys), 15, template)
            self.assertEqual([k for k in keys if k.rsplit(".", 1)[-1] not in words], [], template)


class TestLockFiles(unittest.TestCase):
    def test_every_package_once_with_its_build(self):
        """README.md, "Dependencies": "Every package and build of each environment is recorded in its lock file". And docs/INSTALL.md: "On Windows,
        cut the lock file in two at its line `# pip`: the conda packages above it into `conda.txt`, the packages below it into `pip.txt`
        (the file of emproc has no second part)"."""
        self.assertIn("Every package and build of each environment is recorded in its lock file", document("README.md"))
        text = document("docs/INSTALL.md")
        self.assertIn("On Windows, cut the lock file in two at its line `# pip`: the conda packages above it into `conda.txt`, the packages below it "
                      "into `pip.txt` (the file of emproc has no second part).", text)
        for arm in ("lmproc", "emproc"):
            for lock in (f"environment-{arm}.lock.txt", f"environment-{arm}.linux-64.lock.txt"):
                with self.subTest(lock=lock):
                    lines = [x.strip() for x in (ROOT / lock).read_text(encoding="utf-8").splitlines()]
                    linux = "@EXPLICIT" in lines
                    self.assertEqual(linux, "linux" in lock)
                    cut = lines.index("# pip") if "# pip" in lines else len(lines)
                    self.assertEqual(lines.count("# pip"), 1 if lock == "environment-lmproc.lock.txt" else 0)
                    conda, pip = ([x for x in part if x and x[0] not in "#@"] for part in (lines[:cut], lines[cut:]))
                    shape = (r"https://conda\.anaconda\.org/[\w-]+/(?:linux-64|noarch)/([\w.\-]+)-[^-/]+-[^-/]+\.(?:conda|tar\.bz2)#[0-9a-f]{32}" if linux
                             else r"([\w.\-]+)=[^=\s]+=[^=\s]+")
                    found = [re.fullmatch(shape, x) for x in conda] + [re.fullmatch(r"([\w.\-]+)==[^=\s]+", x) for x in pip]
                    self.assertEqual([x for x, m in zip(conda + pip, found) if m is None], [], "a line without its version or its build")
                    names = [re.sub(r"[-_.]+", "-", m.group(1)).lower() for m in found]
                    self.assertEqual(sorted({n for n in names if names.count(n) > 1}), [], "a package that is named twice")


if __name__ == "__main__":
    unittest.main()
