# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
LmProc runs from an installed package, without a clone (ImProc 1.0.1; KNOWN_ISSUES 16 of 1.0.0).

The test builds the layout that a wheel installation has, in a temporary folder: the packages lmproc, emproc and
improc, plus improc/_config/ and improc/_macros/ filled exactly as pyproject.toml's package-dir and package-data
say. Python is then started with only that folder on its path and in a working folder outside the repository, so
nothing can be read from the clone. Checked:
    * `python -m improc templates lmproc --out <file>` writes the installed template;
    * `python -m lmproc --config <that copy, unfilled>` stops with exit code 2 naming the placeholders (1.0.0
      stopped because the template was missing);
    * a filled copy passes the configuration check; the allowed keys equal those of the clone;
    * the analysis settings read the installed parameter block (`_block_file`), with the same values as the clone;
    * the clone still uses its own template and block file (repository copy first).
No Java is started: the configuration is checked before the JVM.

    python -m unittest discover -s tests/lmproc -p test_installed_layout.py -v      (repository root)
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import fnmatch
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from lmproc import analysis as an  # noqa: E402
from lmproc import cli  # noqa: E402

try:
    import tomllib
except ImportError:                                  # pragma: no cover (Python < 3.11)
    tomllib = None


def build_installed_layout(site: str) -> None:
    """Copy the packages and the package data that pyproject.toml declares into `site`, as a wheel would."""
    with open(os.path.join(REPO, "pyproject.toml"), "rb") as fh:
        st = tomllib.load(fh)["tool"]["setuptools"]
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
    for top in ("improc", "lmproc", "emproc"):
        shutil.copytree(os.path.join(REPO, top), os.path.join(site, top), ignore=ignore)
    for pkg, src in st["package-dir"].items():
        dst = os.path.join(site, *pkg.split("."))
        pats = st["package-data"][pkg]
        for f in glob.glob(os.path.join(REPO, src, "**", "*"), recursive=True):
            rel = os.path.relpath(f, os.path.join(REPO, src)).replace(os.sep, "/")
            if os.path.isfile(f) and "__pycache__" not in rel and any(fnmatch.fnmatch(rel, p) for p in pats):
                os.makedirs(os.path.dirname(os.path.join(dst, rel)), exist_ok=True)
                shutil.copyfile(f, os.path.join(dst, rel))


def run_installed(site, cwd, args, cfg_dir):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONSAFEPATH")}
    env.update(PYTHONPATH=site, IMPROC_CONFIG_DIR=cfg_dir, MPLBACKEND="Agg")
    return subprocess.run([sys.executable, *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)


@unittest.skipIf(tomllib is None, "tomllib needs Python 3.11")
class TestInstalledLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="improc_site_")
        cls.site = os.path.join(cls.tmp, "site-packages")
        cls.work = os.path.join(cls.tmp, "work")
        cls.cfgdir = os.path.join(cls.tmp, "improc_config")
        os.makedirs(cls.work)
        build_installed_layout(cls.site)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_layout_has_no_repository_folders(self):
        for top in ("config", "macros", "tests", "docs"):
            self.assertFalse(os.path.exists(os.path.join(self.site, top)), top)
        self.assertTrue(os.path.isfile(os.path.join(self.site, "improc", "_config", "lmproc", "pipeline.example.yaml")))

    def test_unfilled_template_is_refused_for_its_placeholders_not_for_a_missing_template(self):
        dest = os.path.join(self.work, "unfilled.yaml")
        r = run_installed(self.site, self.work, ["-m", "improc", "templates", "lmproc", "--out", dest], self.cfgdir)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(dest, "rb") as a, open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), "rb") as b:
            self.assertEqual(a.read(), b.read())
        r = run_installed(self.site, self.work, ["-m", "lmproc", "--config", dest, "--steps", "catalog"], self.cfgdir)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("placeholder", r.stderr)
        self.assertNotIn("found neither", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_filled_configuration_passes_and_settings_come_from_the_installed_block(self):
        code = (
            "import json, os, sys, yaml\n"
            "from lmproc import cli, analysis as an\n"
            "site = sys.argv[1]; tmp = sys.argv[2]\n"
            "repo = os.path.dirname(os.path.dirname(os.path.abspath(cli.__file__)))\n"
            "t = cli.template_path(repo)\n"
            "c = yaml.safe_load(open(t, encoding='utf8'))\n"
            "c.update(sources=[os.path.join(tmp, 'src')], output_root=os.path.join(tmp, 'out'),\n"
            "         work_dir=os.path.join(tmp, 'out', '_pipeline'), config_dir=os.path.join(tmp, 'sessions'),\n"
            "         timezone='Etc/GMT+8')\n"
            "p = os.path.join(tmp, 'filled.yaml'); yaml.safe_dump(c, open(p, 'w', encoding='utf8'))\n"
            "cli.load_config(p, repo)\n"
            "s = an.settings({}, repo)\n"
            "print(json.dumps(dict(repo=repo, template=t, block=s.pop('_block_file', None),\n"
            "                      settings=s, keys=sorted(cli.allowed_keys(repo)))))\n")
        r = run_installed(self.site, self.work, ["-c", code, self.site, self.work], self.cfgdir)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        inst = os.path.join(self.site, "improc", "_config", "lmproc")
        self.assertEqual(os.path.normcase(got["repo"]), os.path.normcase(self.site))
        self.assertEqual(os.path.normcase(got["template"]), os.path.normcase(os.path.join(inst, "pipeline.example.yaml")))
        self.assertEqual(os.path.normcase(got["block"]), os.path.normcase(os.path.join(inst, "blocks", "analysis.yaml")))
        clone = an.settings({}, REPO)
        clone.pop("_block_file", None)
        self.assertEqual(got["settings"], json.loads(json.dumps(clone)))
        self.assertEqual(got["keys"], sorted(cli.allowed_keys(REPO)))

    def test_the_clone_uses_its_own_files(self):
        self.assertEqual(os.path.normcase(cli.template_path(REPO)),
                         os.path.normcase(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")))
        self.assertEqual(os.path.normcase(an.settings({}, REPO)["_block_file"]),
                         os.path.normcase(os.path.join(REPO, "config", "lmproc", "blocks", "analysis.yaml")))

    def test_a_named_block_file_is_never_replaced_by_the_installed_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):  # up to 1.4.0 the defaults were used without a word (KNOWN_ISSUES 183)
                an.settings({"analysis_config": "elsewhere/my_block.yaml"}, tmp)


if __name__ == "__main__":
    unittest.main()
