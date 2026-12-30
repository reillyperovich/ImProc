# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_get_bioformats.py -- the command that fetches, checks and installs Bio-Formats (lmproc.tools.get_bioformats),
the pin it goes by (lmproc.bf.BIOFORMATS), and the WARNING of a run with another release.

What is tested (offline: a small stand-in takes the place of the file, and a function that of the server)
    * the file is installed only when its size and SHA-256 are the fixed ones: one other byte, a shorter and a longer answer
      are refused with both values, nothing is left behind, and a file that was there before stays;
    * a broken connection is tried again, an answer such as 404 is not, and the message says what to do;
    * a second call fetches nothing; --from-file, --to and --check, with their exit codes and messages;
    * lmproc/bf.py finds the installed file before any jar of bftools; the environment variable wins, and the command says so;
    * a run with another file gives a WARNING, a run with the tested file none;
    * the pin is complete, and the documents and the conda file name the same release and SHA-256;
    * when Bio-Formats is installed in this environment, it is the tested file.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_get_bioformats.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from lmproc import bf  # noqa: E402
from lmproc.tools import get_bioformats as gb  # noqa: E402

PIN = dict(bf.BIOFORMATS)                                         # before any test replaces it


def stand_in_jar(version="1.2.3") -> bytes:
    """A small jar whose manifest states `version`."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("META-INF/MANIFEST.MF", f"Manifest-Version: 1.0\r\nImplementation-Version: {version}\r\n")
        z.writestr("filler", os.urandom(3000))
    return out.getvalue()

REPO_OF_LMPROC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(gb.__file__))))


class GetCase(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.jar = stand_in_jar()
        self.asked = []                                           # the addresses that were fetched
        self.answers = []                                         # what the server gives, one for each request; then self.jar
        self.prefix = os.path.join(self.root, "env")
        os.makedirs(self.prefix)
        env = {k: v for k, v in os.environ.items() if k not in ("LMPROC_BF_JAR", "CONDA_PREFIX")}
        for patcher in (mock.patch.dict(bf.BIOFORMATS, {"bytes": len(self.jar), "sha256": hashlib.sha256(self.jar).hexdigest()}),
                        mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sys, "prefix", self.prefix),
                        mock.patch.object(gb, "open_url", self.serve), mock.patch.object(gb.time, "sleep", lambda s: None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.target = bf.bioformats_jar_target()

    def serve(self, url):
        self.asked.append(url)
        answer = self.answers.pop(0) if self.answers else self.jar
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(answer)

    def call(self, *argv):
        """(exit code, what was printed)"""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gb.main(list(argv))
        return code, out.getvalue()

    def files(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.root).replace(os.sep, "/")
                      for d, _, fs in os.walk(self.root) for f in fs)


class Install(GetCase):

    def test_the_file_is_fetched_checked_and_found_by_lmproc(self):
        code, text = self.call()
        self.assertEqual((code, self.asked), (0, [PIN["url"]]), text)
        self.assertEqual(self.files(), [f"env/share/bioformats-{PIN['version']}/bioformats_package.jar"])       # no part of it
        self.assertEqual(os.path.normcase(bf.find_bioformats_jar()), os.path.normcase(self.target))
        code, text = self.call()                                                              # again: nothing is fetched
        self.assertEqual((code, len(self.asked)), (0, 1))
        self.assertIn("is there already", text)

    def test_any_other_file_is_refused(self):
        other = bytearray(self.jar)
        other[-1] ^= 1
        for answer, words in ((bytes(other), ("its SHA-256 is", hashlib.sha256(other).hexdigest(), bf.BIOFORMATS["sha256"])),
                              (self.jar[:-1], (f"it has {len(self.jar) - 1:,} bytes, not {len(self.jar):,}",)),
                              (self.jar + b"\0", (f"it is larger than {len(self.jar):,} bytes",)),
                              (b"", ("it has 0 bytes",))):
            with self.subTest(words[0]):
                self.asked.clear()
                self.answers = [answer] * gb.TRIES
                code, text = self.call()
                self.assertEqual((code, len(self.asked), self.files()), (1, gb.TRIES, []), text)
                for word in (*words, PIN["url"], "--from-file"):
                    self.assertIn(word, text)

    def test_a_file_that_is_there_stays_when_the_new_one_does_not_come(self):
        os.makedirs(os.path.dirname(self.target))
        with open(self.target, "wb") as f:
            f.write(b"another")
        self.answers = [b"not a jar"] * gb.TRIES
        self.assertEqual(self.call()[0], 1)
        with open(self.target, "rb") as f:
            self.assertEqual(f.read(), b"another")
        self.assertEqual(self.call()[0], 0)                                                   # now it comes
        self.assertTrue(gb.is_tested(self.target))
        self.assertEqual(len(self.files()), 1)

    def test_a_lost_connection_is_tried_again(self):
        self.answers = [urllib.error.URLError("timed out"), ConnectionResetError(104, "Connection reset by peer"), self.jar[:100]]
        code, text = self.call()
        self.assertEqual((code, len(self.asked)), (0, 4), text)
        for word in ("timed out", "Connection reset by peer", "it has 100 bytes"):
            self.assertIn(word, text)
        os.remove(self.target)
        self.answers = [http.client.IncompleteRead(b""), http.client.BadStatusLine("rubbish\r\n")]     # a proxy between
        code, text = self.call()
        self.assertEqual((code, len(self.asked)), (0, 7), text)
        self.assertIn("BadStatusLine: rubbish; trying again", text)

    def test_a_full_disk_is_not_a_lost_connection(self):
        class Full(io.BytesIO):
            def write(self, part):
                raise OSError(28, "No space left on device")

        with self.assertRaises(OSError) as err:
            gb.copy_checked(io.BytesIO(self.jar), Full())
        self.assertTrue(err.exception.filename)                                               # so install() stops at once
        with mock.patch.object(gb, "copy_checked", side_effect=err.exception):
            code, text = self.call()
        self.assertEqual((code, len(self.asked), self.files()), (1, 1, []), text)
        for word in ("cannot write", "No space left", "free some space"):
            self.assertIn(word, text)

    def test_a_folder_name_that_the_output_cannot_show(self):
        folder = os.path.join(self.root, "\u0392\u03b1\u03c3\u03af\u03bb\u03b7\u03c2")                # Greek letters; code page 1252
        raw = io.BytesIO()
        out = io.TextIOWrapper(raw, encoding="cp1252")
        with mock.patch.object(sys, "stdout", out):
            self.assertEqual(gb.main(["--to", folder, "--identical-bytes"]), 0)
            out.flush()
        self.assertIn(b"OK: ", raw.getvalue())
        self.assertIn(rb"\u0392", raw.getvalue())

    def test_an_answer_that_will_not_change_is_not_asked_for_again(self):
        self.answers = [urllib.error.HTTPError(PIN["url"], 404, "Not Found", {}, None)]
        code, text = self.call()
        self.assertEqual((code, len(self.asked), self.files()), (1, 1, []), text)
        self.assertIn("the server answers 404 Not Found", text)
        self.asked.clear()
        self.answers = [urllib.error.HTTPError(PIN["url"], 503, "Service Unavailable", {}, None)]
        self.assertEqual((self.call()[0], len(self.asked)), (0, 2))

    def test_a_copy_from_another_computer(self):
        copy = os.path.join(self.root, "copy.jar")
        with open(copy, "wb") as f:
            f.write(self.jar)
        self.assertEqual((self.call("--from-file", copy)[0], self.asked, gb.is_tested(self.target)), (0, [], True))
        os.remove(self.target)
        with open(copy, "ab") as f:
            f.write(b"x")
        code, text = self.call("--from-file", copy)
        self.assertEqual((code, self.files()), (1, ["copy.jar"]), text)
        self.assertIn(f"{copy} is not the file of Bio-Formats {PIN['version']}", text)
        code, text = self.call("--from-file", copy + "x")                                     # it is not there
        self.assertEqual(code, 1)
        self.assertIn(f"cannot read {copy}x: ", text)
        self.assertNotIn("--to <folder>", text)

    def test_another_folder(self):
        folder = os.path.join(self.root, "other place")
        code, text = self.call("--to", folder)
        jar = os.path.join(folder, "bioformats_package.jar")
        self.assertEqual((code, self.files()), (0, ["other place/bioformats_package.jar"]), text)
        self.assertIn(f"export LMPROC_BF_JAR='{jar}'", text)
        self.assertIn(f'$env:LMPROC_BF_JAR = "{jar}"', text)
        with mock.patch.dict(os.environ, {"LMPROC_BF_JAR": jar}):
            self.assertNotIn("LMPROC_BF_JAR", self.call("--to", folder)[1])                   # set already
            self.assertEqual(self.call("--check")[0], 0)
            text = self.call()[1]
        self.assertIn(f"LMPROC_BF_JAR is set to {jar} and wins", text)

    def test_a_folder_inside_the_code_is_refused(self):
        """Known issue 449: README.md says that the lmproc tools refuse an output folder inside the repository."""
        folder = os.path.join(REPO_OF_LMPROC, "a new folder")
        with contextlib.redirect_stderr(io.StringIO()) as said:
            code, _ = self.call("--to", folder)
        self.assertEqual((code, self.asked, os.path.exists(folder)), (2, [], False))
        self.assertIn("inside the code repository", said.getvalue())

    def test_a_folder_that_cannot_be_written_to(self):
        with open(os.path.join(self.prefix, "share"), "wb"):                                  # a file where the folder goes
            pass
        code, text = self.call()
        self.assertEqual((code, self.asked), (1, []), text)
        self.assertIn("--to <folder>", text)

    def test_wrong_command_lines(self):
        for argv in (["--check", "--from-file", "x"], ["--check", "--to", "x"], ["x"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as end:
                gb.main(argv)
            self.assertEqual(end.exception.code, 2, argv)


class Check(GetCase):

    def test_none_another_and_the_tested_one(self):
        code, text = self.call("--check")
        self.assertEqual(code, 1)
        for word in ("a run finds no Bio-Formats", gb.__name__, PIN["url"], bf.BIOFORMATS["sha256"]):
            self.assertIn(word, text)
        old = os.path.join(self.prefix, "bin", "bioformats_package.jar")                      # where bftools has it
        os.makedirs(os.path.dirname(old))
        with open(old, "wb") as f:
            f.write(stand_in_jar("8.0.0"))
        code, text = self.call("--check")
        self.assertEqual(code, 1)
        self.assertIn(f"NOT THE TESTED FILE: a run uses {old} (named by the environment), Bio-Formats 8.0.0, SHA-256 "
                      f"{bf.jar_sha256(old)}", text)
        self.assertEqual(self.asked, [])
        self.call()
        code, text = self.call("--check")
        self.assertEqual(code, 0)
        self.assertIn(f"OK: a run uses {self.target}", text)
        self.assertTrue(os.path.isfile(old))                                                  # it stays, and is not used

    def test_a_file_that_is_no_jar(self):
        path = os.path.join(self.root, "x.jar")
        with open(path, "wb") as f:
            f.write(b"text")
        self.assertEqual((gb.jar_version(path), gb.jar_version(path + "x")), ("unknown", "unknown"))


class WarningOfARun(unittest.TestCase):

    def test_what_it_says(self):
        tested = dict(bioformats=PIN["version"], bioformats_jar="a.jar", bioformats_jar_sha256=PIN["sha256"])
        self.assertEqual(bf.not_the_tested_bioformats(tested), "")
        self.assertEqual(bf.not_the_tested_bioformats({}), "")
        with mock.patch.dict(os.environ, {"LMPROC_BF_JAR": ""}):
            old = bf.not_the_tested_bioformats(dict(tested, bioformats="8.0.0", bioformats_jar_sha256="0" * 64))
            self.assertIn("reads the files with Bio-Formats 8.0.0 (a.jar)", old)
            self.assertIn(f"tested with {PIN['version']}", old)
            self.assertIn(f"`{bf.GET_BIOFORMATS}`", old)
            self.assertNotIn("LMPROC_BF_JAR", old)
        with mock.patch.dict(os.environ, {"LMPROC_BF_JAR": "a.jar"}):
            self.assertIn("LMPROC_BF_JAR is set", bf.not_the_tested_bioformats(dict(tested, bioformats="8.0.0",
                                                                                   bioformats_jar_sha256="0" * 64)))
        self.assertIn("another SHA-256", bf.not_the_tested_bioformats(dict(tested, bioformats_jar_sha256="0" * 64)))
        self.assertIn("could not be checked", bf.not_the_tested_bioformats(dict(tested, bioformats_jar=None,
                                                                                bioformats_jar_sha256=None)))
        self.assertIn("with Bio-Formats 8.0.0 (a file that Java does not name)", bf.not_the_tested_bioformats(
            dict(bioformats="8.0.0", bioformats_jar=None, bioformats_jar_sha256=None)))

    def test_a_java_that_other_code_started(self):
        """The record names the jar that decodes, not the one that a search finds now (a process of its own: one Java each)."""
        try:
            import jpype  # noqa: F401
            jar, jvm = bf.find_bioformats_jar(), bf.find_jvm()
        except (ImportError, OSError) as err:
            self.skipTest(f"needs Java and Bio-Formats: {err}")
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        copy = shutil.copy(jar, os.path.join(folder, "copy.jar"))
        code = ("import json, sys, jpype; jpype.startJVM(sys.argv[1], '-Xmx256m', classpath=[sys.argv[2]]); "
                "from lmproc import bf; print(json.dumps(bf.bf_version()))")
        done = subprocess.run([sys.executable, "-c", code, jvm, copy], cwd=REPO, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.splitlines()[-1])
        self.assertEqual(os.path.realpath(got["bioformats_jar"]), os.path.realpath(copy))
        self.assertEqual(got["bioformats_jar_sha256"], bf.jar_sha256(jar))
        self.assertIsNone(got["jvm"])


class ThePin(unittest.TestCase):

    def test_it_is_complete_and_the_first_place_to_look(self):
        self.assertRegex(PIN["sha256"], "^[0-9a-f]{64}$")
        self.assertRegex(PIN["version"], r"^\d+\.\d+\.\d+$")
        self.assertGreater(PIN["bytes"], 10 ** 7)
        self.assertEqual(PIN["url"], "https://github.com/ome/bioformats/releases/download/"
                                     f"v{PIN['version']}/bioformats_package.jar")
        self.assertEqual(bf._JAR_PATHS[0], f"share/bioformats-{PIN['version']}/bioformats_package.jar")
        self.assertEqual(bf.GET_BIOFORMATS, f"python -m {gb.__name__}")

    def test_the_documents_name_the_same_release(self):
        for name in ("environment-lmproc.yml", "README.md", "THIRD_PARTY_NOTICES.md", os.path.join("docs", "INSTALL.md")):
            with open(os.path.join(REPO, name), encoding="utf8") as fh:
                text = fh.read()
            with self.subTest(name):
                words = [f"Bio-Formats {PIN['version']}", bf.GET_BIOFORMATS]
                if name in ("THIRD_PARTY_NOTICES.md", os.path.join("docs", "INSTALL.md")):
                    words.append(PIN["sha256"])
                flat = re.sub(r"\s*\n(# +)?\s*", " ", text)
                self.assertEqual([w for w in words if w not in flat], [], f"not in {name}")

    def test_an_installed_file_is_the_tested_one(self):
        path = os.path.join(sys.prefix, *bf._JAR_PATHS[0].split("/"))
        if not os.path.isfile(path):
            self.skipTest(f"no {path}: {bf.GET_BIOFORMATS}")
        self.assertTrue(gb.is_tested(path))
        self.assertEqual(gb.jar_version(path), PIN["version"])


if __name__ == "__main__":
    unittest.main()
