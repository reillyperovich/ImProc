# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_resources.py -- the configuration templates and the Dragonfly export macro are found both in a
clone and in an installed package (improc.resources, `python -m improc templates`, pyproject.toml).

Covered (offline, standard library only; synthetic folders under a temporary directory)
    * in this clone every listed template is found, and it is the repository copy;
    * order of the lookup: the repository copy wins over the installed copy; the installed copy is used when the
      repository has none; neither gives None, and require() names both places looked at;
    * paths outside config/ or macros/, and paths with '..', are refused;
    * copy_template: bytes copied unchanged; an existing destination is never overwritten (the existing file
      keeps its bytes); a destination inside the code folder is refused; a folder destination keeps the
      template's name; an unknown name is a KeyError;
    * `python -m improc templates`: --list exits 0 and names every template with an existing file; a copy exits
      0; a refused copy and an incomplete command line exit 2 and write nothing;
    * pyproject.toml ships what the lookup needs: package-dir maps improc._config to config/ and improc._macros to
      macros/, the two are listed packages, and every file of config/ that ends in .yaml and every listed
      template is matched by the package-data patterns. A wheel built from this tree therefore holds them.
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import fnmatch
import glob
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import resources as rs  # noqa: E402

try:
    import tomllib
except ImportError:                                  # pragma: no cover (Python < 3.11)
    tomllib = None


def run_cli(args, cwd, cfg_dir):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["IMPROC_CONFIG_DIR"] = str(cfg_dir)
    return subprocess.run([sys.executable, "-m", "improc", *args], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=120)


class FakeLayout:
    """A repository folder and an installed-package folder under tmp, swapped into improc.resources."""

    def __init__(self, tmp):
        self.repo = Path(tmp, "repo")
        self.pkg = Path(tmp, "site", "improc")
        self.patch = mock.patch.multiple(rs, REPO_ROOT=str(self.repo),
                                         PACKAGED={"config": str(self.pkg / "_config"),
                                                   "macros": str(self.pkg / "_macros")})

    def put(self, where, rel, text):
        top, rest = rel.split("/", 1)
        base = self.repo / top if where == "repo" else self.pkg / f"_{top}"
        p = base / rest
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf8")
        return str(p)


class TestLookup(unittest.TestCase):
    def test_every_template_is_found_in_this_clone(self):
        for name, (rel, _) in rs.TEMPLATES.items():
            p = rs.find(rel)
            self.assertIsNotNone(p, name)
            self.assertEqual(os.path.normcase(p), os.path.normcase(str(ROOT.joinpath(*rel.split("/")))), name)

    def test_repository_copy_wins_installed_copy_is_the_fallback(self):
        rel = "config/lmproc/pipeline.example.yaml"
        with tempfile.TemporaryDirectory() as tmp:
            lay = FakeLayout(tmp)
            with lay.patch:
                self.assertIsNone(rs.find(rel))
                inst = lay.put("installed", rel, "installed: 1\n")
                self.assertEqual(rs.find(rel), inst)
                repo = lay.put("repo", rel, "repo: 1\n")
                self.assertEqual(rs.find(rel), repo)
                self.assertEqual(rs.require(rel), repo)

    def test_missing_everywhere_names_both_places(self):
        rel = "macros/emproc/dragonfly_export_session.py"
        with tempfile.TemporaryDirectory() as tmp:
            lay = FakeLayout(tmp)
            with lay.patch:
                with self.assertRaises(FileNotFoundError) as cm:
                    rs.require(rel)
                msg = str(cm.exception)
                self.assertIn(str(lay.repo), msg)
                self.assertIn(str(lay.pkg / "_macros"), msg)

    def test_paths_outside_config_and_macros_are_refused(self):
        for bad in ("lmproc/cli.py", "config", "config/../lmproc/cli.py", "../config/x.yaml", "docs/INSTALL.md"):
            with self.assertRaises(ValueError, msg=bad):
                rs.find(bad)
        # backslashes are accepted as separators
        self.assertIsNotNone(rs.find("config\\lmproc\\pipeline.example.yaml"))


class TestCopy(unittest.TestCase):
    def test_copy_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, (rel, _) in rs.TEMPLATES.items():
                dest = rs.copy_template(name, os.path.join(tmp, "out", name + os.path.splitext(rel)[1]))
                self.assertEqual(Path(dest).read_bytes(), Path(rs.find(rel)).read_bytes(), name)

    def test_existing_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "mine.yaml")
            Path(dest).write_text("filled in: keep me\n", encoding="utf8")
            with self.assertRaises(FileExistsError):
                rs.copy_template("lmproc", dest)
            self.assertEqual(Path(dest).read_text(encoding="utf8"), "filled in: keep me\n")

    def test_folder_destination_keeps_the_template_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = rs.copy_template("semproc", tmp)
            self.assertEqual(os.path.basename(dest), "pipeline.example.yaml")
            with self.assertRaises(FileExistsError):          # second copy into the same folder
                rs.copy_template("semproc", tmp)

    def test_destination_inside_the_code_folder_is_refused(self):
        dest = ROOT / "config" / "lmproc" / "my_run.yaml"
        with self.assertRaises(ValueError):
            rs.copy_template("lmproc", str(dest))
        self.assertFalse(dest.exists())
        self.assertTrue(rs.inside_code(str(ROOT)))
        self.assertTrue(rs.inside_code(str(ROOT / "anything" / "x.yaml")))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(rs.inside_code(tmp))

    def test_unknown_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(KeyError):
                rs.copy_template("no-such-template", os.path.join(tmp, "x.yaml"))


class TestCommandLine(unittest.TestCase):
    def test_list_names_every_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run_cli(["templates", "--list"], tmp, tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            for name in rs.TEMPLATES:
                self.assertIn(name, r.stdout)
            self.assertNotIn("MISSING", r.stdout)

    def test_copy_then_refuse_a_second_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "runs", "lm.yaml")
            r = run_cli(["templates", "lmproc", "--out", dest], tmp, tmp)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("placeholder", r.stdout)
            first = Path(dest).read_bytes()
            r = run_cli(["templates", "lmproc", "--out", dest], tmp, tmp)
            self.assertEqual(r.returncode, 2)
            self.assertIn("refused", r.stderr)
            self.assertEqual(Path(dest).read_bytes(), first)

    def test_incomplete_or_wrong_command_line_is_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in (["templates"], ["templates", "lmproc"], ["templates", "--out", tmp],
                         ["templates", "nonesuch", "--out", tmp]):
                r = run_cli(args, tmp, tmp)
                self.assertEqual(r.returncode, 2, args)
            self.assertEqual(os.listdir(tmp), [])              # nothing written (IMPROC_CONFIG_DIR untouched too)


@unittest.skipIf(tomllib is None, "tomllib needs Python 3.11")
class TestPackaging(unittest.TestCase):
    """pyproject.toml must put config/ and macros/ into the wheel, where improc.resources looks for them."""

    @classmethod
    def setUpClass(cls):
        with open(ROOT / "pyproject.toml", "rb") as fh:
            cls.st = tomllib.load(fh)["tool"]["setuptools"]

    def test_mapping_and_packages(self):
        self.assertEqual(self.st["package-dir"], {"improc._config": "config", "improc._macros": "macros"})
        for pkg in ("improc", "improc._config", "improc._macros"):
            self.assertIn(pkg, self.st["packages"])
        self.assertEqual(os.path.normcase(rs.PACKAGED["config"]), os.path.normcase(str(ROOT / "improc" / "_config")))
        self.assertEqual(os.path.normcase(rs.PACKAGED["macros"]), os.path.normcase(str(ROOT / "improc" / "_macros")))

    def shipped(self, top, rest):
        pats = self.st["package-data"].get(f"improc._{top}", [])
        return any(fnmatch.fnmatch(rest, p) or fnmatch.fnmatch(rest, p.replace("**/", "")) for p in pats)

    def test_every_yaml_of_config_and_every_template_is_package_data(self):
        cfg = [Path(p).relative_to(ROOT / "config").as_posix()
               for p in glob.glob(str(ROOT / "config" / "**" / "*.yaml"), recursive=True)]
        self.assertGreaterEqual(len(cfg), 6)
        for rest in cfg:
            self.assertTrue(self.shipped("config", rest), rest)
        for name, (rel, _) in rs.TEMPLATES.items():
            top, rest = rel.split("/", 1)
            self.assertTrue(self.shipped(top, rest), name)

    def test_nothing_named_improc_underscore_is_committed(self):
        # The installed copies are made by the build; a committed improc/_config/ would shadow nothing in a
        # clone but would be a second, drifting copy of the templates.
        self.assertFalse((ROOT / "improc" / "_config").exists())
        self.assertFalse((ROOT / "improc" / "_macros").exists())


if __name__ == "__main__":
    unittest.main()
