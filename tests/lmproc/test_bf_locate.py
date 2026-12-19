# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_bf_locate.py -- where lmproc/bf.py takes the Bio-Formats jar and the JVM from (known issue 36).

What is tested (offline; no Java is started; every folder and file is an empty file made in a temporary folder)
    find_bioformats_jar() and find_jvm() take a file named by LMPROC_BF_JAR / LMPROC_JVM, else only a fixed place
    inside the environment that runs Python (sys.prefix), else (JVM only) JPype's default:
    * Windows conda layout (<root>/envs/<env>/python.exe): the jar of ANOTHER environment under the folder above
      the interpreter, under a drive-like root, in CONDA_PREFIX or in sys.base_prefix is never taken; with no jar
      in the running environment the search fails and its message names the activated environment's jar as not used;
    * POSIX layout (<prefix>/bin/python): bin/ is found; a jar deeper in the prefix is not (no recursive search);
    * the order of _JAR_PATHS (bin/, Library/bin/, share/bftools*/), sorted matches of the wildcard, a prefix whose
      name holds glob characters;
    * no pattern holds '**' and glob.glob is never called with recursive=True;
    * an environment variable that names no file is an error, an empty one counts as unset, one that names a file
      wins over the running environment.
How to run (repository root, environment-lmproc.yml; needs only numpy, which lmproc/bf.py imports)
    python -m unittest discover -s tests/lmproc -p test_bf_locate.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import glob
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from lmproc import bf  # noqa: E402

JAR = "bioformats_package.jar"
VARS = ("LMPROC_BF_JAR", "LMPROC_JVM", "CONDA_PREFIX")


def touch(*parts) -> str:
    """Create an empty file (and its folders) and return its path."""
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb"):
        pass
    return path


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


class LocateCase(unittest.TestCase):
    """A temporary root standing for the root of a drive on Windows and an interpreter whose prefix is set per test."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="bf_locate_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in VARS}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # A fake jpype whose default JVM path is a sentinel, so that find_jvm() never needs JPype or Java.
        fake = types.ModuleType("jpype")
        fake.getDefaultJVMPath = lambda: "JPYPE-DEFAULT"
        patcher = mock.patch.dict(sys.modules, {"jpype": fake})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_as(self, prefix: str, executable: str, base_prefix: str | None = None):
        """Patch sys so that Python appears to run from `prefix` (interpreter `executable`)."""
        for name, value in (("prefix", prefix), ("executable", executable),
                            ("base_prefix", base_prefix or prefix)):
            patcher = mock.patch.object(sys, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def windows_env(self, name: str) -> str:
        """<root>/envs/<name> with python.exe at its root, as conda lays out an environment on Windows."""
        prefix = os.path.join(self.root, "envs", name)
        self.run_as(prefix, touch(prefix, "python.exe"))
        return prefix


class WindowsCondaLayout(LocateCase):

    def test_jar_of_another_environment_is_not_taken(self):
        """The case of public issue 30: a pip-only environment next to one that has bftools."""
        other = touch(self.root, "envs", "other", "bin", JAR)
        touch(self.root, "envs", "other", "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        touch(self.root, "deep", "under", "the", "drive", JAR)       # found by '**' from the drive root up to 1.2.0
        self.windows_env("pip-only")
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_bioformats_jar()
        self.assertNotIn(norm(other), norm(str(cm.exception)))     # no CONDA_PREFIX: the other env is not named
        self.assertEqual(bf.find_jvm(), "JPYPE-DEFAULT")            # the other env's JVM is not taken either

    def test_activated_other_environment_is_named_but_not_used(self):
        other_prefix = os.path.join(self.root, "envs", "other")
        other = touch(other_prefix, "bin", JAR)
        touch(other_prefix, "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        self.windows_env("pip-only")
        os.environ["CONDA_PREFIX"] = other_prefix
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_bioformats_jar()
        msg = str(cm.exception)
        self.assertIn("not used", msg)
        self.assertIn(os.path.normpath(other), msg)
        self.assertIn("LMPROC_BF_JAR", msg)
        self.assertEqual(bf.find_jvm(), "JPYPE-DEFAULT")

    def test_base_prefix_is_not_searched(self):
        base = os.path.join(self.root, "base")
        touch(base, "bin", JAR)
        prefix = os.path.join(self.root, "venv")
        self.run_as(prefix, touch(prefix, "Scripts", "python.exe"), base_prefix=base)
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()

    def test_own_environment_wins_over_every_other(self):
        touch(self.root, "envs", "other", "bin", JAR)
        prefix = self.windows_env("lmproc")
        own = touch(prefix, "bin", JAR)
        jvm = touch(prefix, "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        os.environ["CONDA_PREFIX"] = os.path.join(self.root, "envs", "other")
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(own))
        self.assertEqual(norm(bf.find_jvm()), norm(jvm))

    def test_environment_at_a_drive_root_does_not_search_the_drive(self):
        """An environment made directly under the drive (<drive>\\myenv): the folder above python.exe is the drive."""
        touch(self.root, "somewhere", "else", "bin", JAR)
        self.run_as(os.path.join(self.root, "myenv"), touch(self.root, "myenv", "python.exe"))
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()


class PosixLayout(LocateCase):

    def setUp(self):
        super().setUp()
        self.prefix = os.path.join(self.root, "envs", "lmproc")
        self.run_as(self.prefix, touch(self.prefix, "bin", "python"))

    def test_bin_is_found(self):
        own = touch(self.prefix, "bin", JAR)
        jvm = touch(self.prefix, "lib", "jvm", "lib", "server", "libjvm.so")
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(own))
        self.assertEqual(norm(bf.find_jvm()), norm(jvm))

    def test_jar_deeper_in_the_prefix_is_not_found(self):
        touch(self.prefix, "opt", "somewhere", JAR)
        touch(self.prefix, "lib", "python3.11", "site-packages", "x", JAR)
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()

    def test_order_of_places(self):
        share_b = touch(self.prefix, "share", "bftools-8.1.0", JAR)
        share_a = touch(self.prefix, "share", "bftools-8.0.0", JAR)
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(share_a))      # sorted, not listing order
        self.assertNotEqual(norm(share_a), norm(share_b))
        library = touch(self.prefix, "Library", "bin", JAR)
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(library))
        own = touch(self.prefix, "bin", JAR)
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(own))

    def test_a_folder_is_not_a_jar(self):
        os.makedirs(os.path.join(self.prefix, "bin", JAR))
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()


class GlobSafety(LocateCase):

    def test_no_recursive_pattern(self):
        for pat in bf._JAR_PATHS + bf._JVM_PATHS:
            self.assertNotIn("**", pat)
            self.assertFalse(os.path.isabs(pat), pat)

    def test_glob_never_recursive(self):
        calls = []
        real = glob.glob

        def spy(pattern, *args, **kwargs):
            calls.append(kwargs.get("recursive", False))
            return real(pattern, *args, **kwargs)

        prefix = self.windows_env("lmproc")
        os.environ["CONDA_PREFIX"] = os.path.join(self.root, "envs", "other")
        touch(self.root, "envs", "other", "bin", JAR)
        with mock.patch.object(bf.glob, "glob", side_effect=spy):
            with self.assertRaises(FileNotFoundError):
                bf.find_bioformats_jar()
            bf.find_jvm()
            touch(prefix, "bin", JAR)
            bf.find_bioformats_jar()
        self.assertTrue(calls)
        self.assertNotIn(True, calls)

    def test_prefix_with_glob_characters(self):
        prefix = os.path.join(self.root, "envs", "lm[1]")
        self.run_as(prefix, touch(prefix, "python.exe"))
        own = touch(prefix, "bin", JAR)
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(own))


class EnvironmentVariables(LocateCase):

    def setUp(self):
        super().setUp()
        self.prefix = self.windows_env("lmproc")
        self.own = touch(self.prefix, "bin", JAR)
        self.own_jvm = touch(self.prefix, "Library", "lib", "jvm", "bin", "server", "jvm.dll")

    def test_variable_naming_a_file_wins(self):
        chosen = touch(self.root, "elsewhere", "bf-8.0.0", JAR)
        chosen_jvm = touch(self.root, "elsewhere", "jdk", "jvm.dll")
        os.environ["LMPROC_BF_JAR"] = chosen
        os.environ["LMPROC_JVM"] = chosen_jvm
        self.assertEqual(bf.find_bioformats_jar(), chosen)
        self.assertEqual(bf.find_jvm(), chosen_jvm)

    def test_variable_naming_no_file_is_an_error(self):
        missing = os.path.join(self.root, "nowhere", JAR)
        os.environ["LMPROC_BF_JAR"] = missing
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_bioformats_jar()
        self.assertIn("LMPROC_BF_JAR", str(cm.exception))
        self.assertIn(repr(missing), str(cm.exception))
        os.environ["LMPROC_BF_JAR"] = os.path.dirname(self.own)            # a folder is not a file either
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()
        os.environ["LMPROC_JVM"] = os.path.join(self.root, "nowhere", "jvm.dll")
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_jvm()
        self.assertIn("LMPROC_JVM", str(cm.exception))

    def test_empty_variable_counts_as_unset(self):
        os.environ["LMPROC_BF_JAR"] = ""
        os.environ["LMPROC_JVM"] = ""
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(self.own))
        self.assertEqual(norm(bf.find_jvm()), norm(self.own_jvm))


if __name__ == "__main__":
    unittest.main()
