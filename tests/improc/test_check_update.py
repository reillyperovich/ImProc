# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_check_update.py -- `python -m improc check-update` (improc/check_update.py; since 1.2.0).

What is tested (offline: a stand-in answers instead of the release list; no request leaves the machine)
    * exit codes: 0 up to date (also when the installation is newer), 1 a newer release exists, 2 the check could
      not be made: no connection, a timeout, an HTTP error (a rate limit with its hint), an answer that is not JSON,
      not an object, names no release, is too large, or holds a version that cannot be compared; a --timeout of 0,
      below 0, nan or inf;
    * what is printed: installed and latest version and the address of the changelog at the latest release;
    * what is sent: one GET to the release list, with the headers Accept and User-Agent only, no body, and no
      version or identifier of the installation;
    * the order of versions (release numbers, pre-, post- and development releases, a leading "v");
    * the module imports the standard library and improc only;
    * no pipeline command line imports the module: none of the toolkit's command-line modules, started with --help
      in a fresh interpreter, loads it, and no code of lmproc/, emproc/, improc/, tools/ or paper/ other than
      improc/cli.py (in its check-update branch) names it (docstrings aside).
How to run (repository root, either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import check_update as cu  # noqa: E402
from improc import cli  # noqa: E402
from improc import provenance as pv  # noqa: E402


class Answer:
    """Stand-in for the response of urllib.request.urlopen."""

    def __init__(self, body: bytes):
        self.body = body

    def read(self, n=-1):
        return self.body if n is None or n < 0 else self.body[:n]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Opener:
    """Stand-in for urllib.request.urlopen: records every request and answers with `answer`, or raises it."""

    def __init__(self, answer):
        self.answer, self.requests = answer, []

    def __call__(self, req, timeout=None):
        self.requests.append((req, timeout))
        if isinstance(answer := self.answer, BaseException):
            raise answer
        return Answer(answer if isinstance(answer, bytes) else json.dumps(answer).encode("utf-8"))


def run_check(answer, installed="1.2.0"):
    """check() with a stand-in; returns (exit code, stdout, stderr, opener)."""
    op, out, err = Opener(answer), io.StringIO(), io.StringIO()
    with contextlib.redirect_stderr(err):
        code = cu.check(installed=installed, timeout=3, opener=op, out=out)
    return code, out.getvalue(), err.getvalue(), op


class TestExitCodes(unittest.TestCase):
    def test_a_newer_release_exists(self):
        code, out, _err, _op = run_check({"tag_name": "v1.3.0", "html_url": "x"})
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["installed 1.2.0", "latest    1.3.0",
                                            f"changelog {pv.REPOSITORY}/blob/v1.3.0/CHANGELOG.md",
                                            "a newer release exists"])

    def test_up_to_date(self):
        code, out, _err, _op = run_check({"tag_name": "v1.2.0"})
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[-1], "up to date")

    def test_an_installation_newer_than_the_latest_release(self):
        for installed in ("1.3.0", "1.2.1.dev4", "1.2.0.post1"):
            code, out, _err, _op = run_check({"tag_name": "v1.2.0"}, installed=installed)
            self.assertEqual(code, 0, installed)
            self.assertEqual(out.splitlines()[-1], "this installation is newer than the latest release", installed)

    def test_a_pre_release_installed_and_its_release_published(self):
        code, _out, _err, _op = run_check({"tag_name": "v1.2.0"}, installed="1.2.0rc1")
        self.assertEqual(code, 1)

    def test_the_check_could_not_be_made(self):
        cases = {
            "HTTP 403": urllib.error.HTTPError(cu.RELEASES_API, 403, "rate limit exceeded", {}, None),
            "HTTP 404": urllib.error.HTTPError(cu.RELEASES_API, 404, "Not Found", {}, None),
            "no connection": urllib.error.URLError("Name or service not known"),
            "within 3 s": TimeoutError("timed out"),
            "connection to the release list failed": ConnectionResetError("reset"),
            "not JSON": b"<html>proxy page</html>",
            "names no release": {"message": "Not Found"},
            "names no release ": ["v1.3.0"],
            "names no release  ": {"tag_name": ""},
            "cannot compare": {"tag_name": "nightly"},
            "too large": b" " * (cu.MAX_ANSWER_BYTES + 1),
        }
        for why, answer in cases.items():
            code, out, err, _op = run_check(answer)
            self.assertEqual(code, 2, why)
            self.assertIn(why.strip(), err, why)
            self.assertEqual(out, "", why)                      # nothing is claimed when the check failed
        _code, _out, err, _op = run_check(cases["HTTP 403"])
        self.assertIn("limited number of requests", err)

    def test_an_installed_version_that_cannot_be_compared_sends_nothing(self):
        code, _out, err, op = run_check({"tag_name": "v1.3.0"}, installed="unknown")
        self.assertEqual(code, 2)
        self.assertIn("cannot compare", err)
        self.assertEqual(op.requests, [])


class TestWhatIsSent(unittest.TestCase):
    def setUp(self):
        # an install id of its own in a temporary folder, so the check can show it is not sent (the user's folder
        # is not touched)
        self.tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: self.tmp.name})
        self._env.start()
        pv._install_cache.clear()
        self.install_id = pv.install_id()

    def tearDown(self):
        self._env.stop()
        pv._install_cache.clear()
        self.tmp.cleanup()

    def test_one_get_with_two_headers_and_no_identifier(self):
        self.assertTrue(self.install_id)
        _code, _out, _err, op = run_check({"tag_name": "v1.2.0"}, installed="1.2.0")
        self.assertEqual(len(op.requests), 1)
        req, timeout = op.requests[0]
        self.assertEqual(req.full_url, cu.RELEASES_API)
        self.assertTrue(req.full_url.startswith("https://api.github.com/repos/reillyperovich/ImProc/"))
        self.assertEqual(req.get_method(), "GET")
        self.assertIsNone(req.data)
        self.assertEqual(timeout, 3)
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(set(headers), {"accept", "user-agent"})
        self.assertEqual(headers["user-agent"], "improc-check-update")
        sent = req.full_url + json.dumps(headers)
        for private in ("1.2.0", self.install_id, os.path.expanduser("~"), self.tmp.name):
            self.assertNotIn(private, sent)


class TestVersionOrder(unittest.TestCase):
    def test_order(self):
        ordered = ["0.9", "1.0.0.dev1", "1.0.0a1", "1.0.0b2", "1.0.0rc1.dev1", "1.0.0rc1", "1.0.0", "1.0.0.post1",
                   "1.0.1", "1.2.0", "1.10.0", "2"]
        keys = [cu.version_key(v) for v in ordered]
        self.assertEqual(keys, sorted(keys))
        self.assertEqual(len(set(keys)), len(keys))
        self.assertEqual(cu.version_key("v1.2"), cu.version_key("1.2.0"))
        self.assertEqual(cu.version_key("V1.2.0"), cu.version_key("1.2.0"))

    def test_refused(self):
        for text in ("", "latest", "1.2.0-beta", "1..2", "1.2.0+local", "x1.2"):
            with self.assertRaises(cu.CheckError, msg=text):
                cu.version_key(text)


class TestCommandLine(unittest.TestCase):
    def run_cli(self, argv, opener):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cu.urllib.request, "urlopen", opener), mock.patch.dict(os.environ), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)
            code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_command(self):
        op = Opener({"tag_name": "v999.0.0"})
        code, out, _err = self.run_cli(["check-update", "--timeout", "5"], op)
        self.assertEqual(code, 1)
        self.assertIn("latest    999.0.0", out)
        self.assertEqual(op.requests[0][1], 5.0)

    def test_timeout_must_be_positive(self):
        for value in ("0", "-1", "nan", "inf"):
            op = Opener({"tag_name": "v999.0.0"})
            code, _out, err = self.run_cli(["check-update", "--timeout", value], op)
            self.assertEqual(code, 2, value)
            self.assertIn("--timeout", err)
            self.assertEqual(op.requests, [])

    def test_the_switch_of_every_command_line(self):
        op = Opener({"tag_name": "v0.1.0"})
        code, _out, _err = self.run_cli(["check-update", "--identical-bytes"], op)
        self.assertEqual(code, 0)
        with mock.patch.dict(os.environ, {pv.ENV_IDENTICAL_BYTES: "yes"}), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["check-update"]), 2)


class TestNothingElseCallsIt(unittest.TestCase):
    """No run, step or import of the toolkit loads improc.check_update."""

    COMMAND_LINES = ["lmproc", "lmproc.verify_cli", "lmproc.qc", "emproc", "emproc.sem", "emproc.vem", "improc",
                     "lmproc.tools.check_sources", "lmproc.tools.crosscheck_lif", "lmproc.tools.pixel_size_agreement", "lmproc.tools.qa_full_run"]

    def test_the_module_uses_the_standard_library_and_improc_only(self):
        tree = ast.parse((ROOT / "improc" / "check_update.py").read_text(encoding="utf-8"))
        top = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        top |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertEqual({m for m in top if m not in sys.stdlib_module_names}, {"improc"})

    @staticmethod
    def code_naming_the_module(path: Path) -> list[str]:
        """Every import, name, attribute or string (docstrings left out) of `path` that names check_update."""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                      if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                      and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
        found = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                found += [a.name for a in n.names if "check_update" in a.name]
            elif isinstance(n, ast.ImportFrom):
                found += [f"{n.module}.{a.name}" for a in n.names if "check_update" in f"{n.module}.{a.name}"]
            elif isinstance(n, ast.Name) and "check_update" in n.id:
                found.append(n.id)
            elif isinstance(n, ast.Attribute) and "check_update" in n.attr:
                found.append(n.attr)
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and "check_update" in n.value \
                    and id(n) not in docstrings:          # e.g. importlib.import_module("improc.check_update")
                found.append(n.value[:60])
        return found

    def test_only_the_command_names_the_module(self):
        named = []
        for pkg in ("lmproc", "emproc", "improc", "tools", "paper"):     # the toolkit, its tools and evidence scripts
            for f in sorted((ROOT / pkg).rglob("*.py")):
                if f.name != "check_update.py" and self.code_naming_the_module(f):
                    named.append(f.relative_to(ROOT).as_posix())
        self.assertEqual(named, ["improc/cli.py"])
        src = (ROOT / "improc" / "cli.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        top_level = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        self.assertFalse([n for n in top_level if "check_update" in ast.dump(n)])   # imported inside the branch only

    def test_no_command_line_loads_it(self):
        # each command line with --help, in a fresh interpreter; the modules it loaded are listed afterwards
        code = textwrap.dedent("""
            import json, runpy, sys
            mod = sys.argv[1]
            sys.argv = [mod, "--help"]
            try:
                runpy.run_module(mod, run_name="__main__", alter_sys=True)
            except SystemExit:
                pass
            except ImportError as err:
                print(json.dumps({"skipped": str(err), "name": err.name}))
                raise SystemExit(0)
            print(json.dumps({"loaded": sorted(m for m in sys.modules if m.startswith("improc"))}))
            """)
        env = dict(os.environ, PYTHONPATH=str(ROOT), MPLBACKEND="Agg")
        env.pop("PYTHONSAFEPATH", None)
        checked, skipped = [], []
        for mod in self.COMMAND_LINES:
            r = subprocess.run([sys.executable, "-c", code, mod], capture_output=True, text=True, env=env,
                               cwd=str(ROOT), timeout=300)
            last = [ln for ln in r.stdout.splitlines() if ln.startswith("{")][-1:]
            self.assertTrue(last, f"{mod}: {r.stdout[-500:]} {r.stderr[-500:]}")
            doc = json.loads(last[0])
            if "skipped" in doc:                                 # an arm whose packages this environment lacks
                self.assertNotIn(str(doc["name"]).split(".")[0], ("lmproc", "emproc", "improc"), f"{mod}: {doc}")
                skipped.append(mod)
                continue
            self.assertNotIn("improc.check_update", doc["loaded"], mod)
            checked.append(mod)
        self.assertIn("improc", checked)
        self.assertIn("lmproc", checked)


if __name__ == "__main__":
    unittest.main()
