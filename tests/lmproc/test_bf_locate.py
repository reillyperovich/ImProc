# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_bf_locate.py -- where lmproc/bf.py takes the Bio-Formats jar and the JVM from (known issue 36).

What is tested (offline; no Java is started; every folder and file is an empty file made in a temporary folder)
    find_bioformats_jar() and find_jvm() take a file named by LMPROC_BF_JAR / LMPROC_JVM, else only a fixed place
    inside the environment that runs Python (sys.prefix), else (JVM only) JPype's default unless it lies inside
    another conda environment:
    * Windows conda layout (<root>/envs/<env>/python.exe): the jar of ANOTHER environment under the folder above
      the interpreter, under a drive-like root, in CONDA_PREFIX or in sys.base_prefix is never taken; with no jar
      in the running environment the search fails and its message names the activated environment's jar as not used;
    * POSIX layout (<prefix>/bin/python): bin/ is found; a jar deeper in the prefix is not (no recursive search);
      a virtual environment does not take the jar of its base installation;
    * the order of _JAR_PATHS (bin/, Library/bin/, share/bftools*/) and of _JVM_PATHS (current and pre-2022 openjdk
      layouts), sorted matches of the wildcard, a prefix whose name holds glob characters;
    * JPype's default JVM (JAVA_HOME, emulated by a fake jpype module): refused when it lies inside another conda
      environment (an activated one, or the base installation of a virtual environment), used when it lies inside
      the running environment or outside every conda environment (a system Java);
    * the same refusal with the real JPype and a real JAVA_HOME (needs JPype; no Java is started), also when
      JAVA_HOME is a symbolic link into the other environment (skipped where links cannot be made);
    * a JVM outside the running environment is never used silently: locate_jvm() says which step found the JVM,
      and start_jvm() prints a note to stderr before JPype starts it unless LMPROC_JVM names it or it lies inside
      the running environment;
    * no pattern holds '**' and glob.glob is never called with recursive=True;
    * an environment variable that names no file (or a folder) is an error, an empty one counts as unset, one that
      names a file wins over the running environment;
    * `python -m lmproc` and `python -m lmproc verify` end with exit code 2 ("could not start") when LMPROC_BF_JAR
      or LMPROC_JVM names no file (needs JPype; the JVM is not started: JPype's start is replaced).
How to run (repository root, environment-lmproc.yml; lmproc/bf.py needs only numpy, the command-line tests JPype)
    python -m unittest discover -s tests/lmproc -p test_bf_locate.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import glob
import io
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)

from lmproc import bf  # noqa: E402

JAR = "bioformats_package.jar"
VARS = ("LMPROC_BF_JAR", "LMPROC_JVM", "CONDA_PREFIX", "JAVA_HOME")
# Where a JDK keeps its JVM library, relative to its home folder (JAVA_HOME): JDK 9 and later on Windows, Linux and
# macOS, and JDK 8 on Linux x86-64. The fake jpype below returns the first that exists, as JPype does with JAVA_HOME.
JDK_JVM = ("bin/server/jvm.dll", "lib/server/libjvm.so", "lib/server/libjvm.dylib", "jre/lib/amd64/server/libjvm.so")


def touch(*parts) -> str:
    """Create an empty file (and its folders) and return its path."""
    path = os.path.join(*parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb"):
        pass
    return path


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def inside_conda_env(path: str) -> bool:
    """True if `path` or a folder above it holds conda-meta (then the JAVA_HOME tests cannot tell environments apart)."""
    path = os.path.abspath(path)
    while True:
        if os.path.isdir(os.path.join(path, "conda-meta")):
            return True
        if os.path.dirname(path) == path:
            return False
        path = os.path.dirname(path)


def conda_env(*parts) -> str:
    """Create a folder that conda would recognise as an environment (it holds conda-meta) and return its path."""
    path = os.path.join(*parts)
    os.makedirs(os.path.join(path, "conda-meta"), exist_ok=True)
    return path


class LocateCase(unittest.TestCase):
    """A temporary root standing for the root of a drive on Windows and an interpreter whose prefix is set per test."""

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="bf_locate_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in VARS}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        if inside_conda_env(self.root):
            self.skipTest("the temporary folder lies inside a conda environment")
        # A system Java outside every conda environment, and a fake jpype whose default JVM is the one under
        # JAVA_HOME if there is one (as JPype looks there first), else that system Java. No JPype or Java is needed.
        self.system_jvm = touch(self.root, "usr", "lib", "jvm", "java-17", "lib", "server", "libjvm.so")

        def default_jvm():
            home = os.environ.get("JAVA_HOME")
            for rel in JDK_JVM if home else ():
                path = os.path.join(home, *rel.split("/"))      # native separators, as JPype returns the path
                if os.path.isfile(path):
                    return path
            return self.system_jvm

        fake = types.ModuleType("jpype")
        fake.getDefaultJVMPath = default_jvm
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
        prefix = conda_env(self.root, "envs", name)
        self.run_as(prefix, touch(prefix, "python.exe"))
        return prefix


class WindowsCondaLayout(LocateCase):

    def test_jar_of_another_environment_is_not_taken(self):
        """The case of public issue 30: a pip-only environment next to one that has bftools."""
        other = touch(conda_env(self.root, "envs", "other"), "bin", JAR)
        touch(self.root, "envs", "other", "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        self.windows_env("pip-only")
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_bioformats_jar()
        self.assertNotIn(norm(other), norm(str(cm.exception)))     # no CONDA_PREFIX: the other env is not named
        self.assertEqual(bf.find_jvm(), self.system_jvm)            # the other env's JVM is not taken either

    def test_activated_other_environment_is_named_but_not_used(self):
        other_prefix = conda_env(self.root, "envs", "other")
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
        self.assertEqual(bf.find_jvm(), self.system_jvm)            # JAVA_HOME unset: the system Java

    def test_java_home_of_the_activated_other_environment_is_refused(self):
        """conda-forge's openjdk sets JAVA_HOME=%CONDA_PREFIX%\\Library\\lib\\jvm when its environment is activated."""
        other_prefix = conda_env(self.root, "envs", "other")
        other_jvm = touch(other_prefix, "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        self.windows_env("pip-only")
        os.environ["CONDA_PREFIX"] = other_prefix
        os.environ["JAVA_HOME"] = os.path.join(other_prefix, "Library", "lib", "jvm")
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_jvm()
        msg = str(cm.exception)
        self.assertIn(other_jvm, msg)
        self.assertIn("not used", msg)
        self.assertIn("LMPROC_JVM", msg)
        os.environ["LMPROC_JVM"] = other_jvm                         # named on purpose: used
        self.assertEqual(bf.find_jvm(), other_jvm)

    def test_base_prefix_is_not_searched(self):
        base = conda_env(self.root, "base")
        touch(base, "bin", JAR)
        prefix = os.path.join(self.root, "venv")
        self.run_as(prefix, touch(prefix, "Scripts", "python.exe"), base_prefix=base)
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()

    def test_java_home_in_the_base_of_a_virtual_environment_is_refused(self):
        base = conda_env(self.root, "base")
        touch(base, "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        prefix = os.path.join(self.root, "venv")                     # a venv has no conda-meta
        self.run_as(prefix, touch(prefix, "Scripts", "python.exe"), base_prefix=base)
        os.environ["JAVA_HOME"] = os.path.join(base, "Library", "lib", "jvm")
        with self.assertRaises(FileNotFoundError):
            bf.find_jvm()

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
        self.prefix = conda_env(self.root, "envs", "lmproc")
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

    def test_order_of_jvm_places(self):
        """Current openjdk layouts first, then the pre-2022 layouts (JDK in the prefix itself); each one is found."""
        made = [touch(self.prefix, *rel.split("/")) for rel in bf._JVM_PATHS]
        for path in made:
            self.assertEqual(norm(bf.find_jvm()), norm(path))
            os.remove(path)
        self.assertEqual(bf.find_jvm(), self.system_jvm)

    def test_java_home_of_the_activated_other_environment_is_refused(self):
        """conda-forge's openjdk sets JAVA_HOME=$CONDA_PREFIX/lib/jvm when its environment is activated."""
        other_prefix = conda_env(self.root, "envs", "other")
        touch(other_prefix, "lib", "jvm", "lib", "server", "libjvm.so")
        os.environ["CONDA_PREFIX"] = other_prefix
        os.environ["JAVA_HOME"] = os.path.join(other_prefix, "lib", "jvm")
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_jvm()
        self.assertIn(other_prefix, str(cm.exception))

    def test_java_home_inside_the_running_environment_is_used(self):
        """A JDK layout that _JVM_PATHS does not list (JDK 8), inside the running environment: JPype's default."""
        own = touch(self.prefix, "jre", "lib", "amd64", "server", "libjvm.so")
        os.environ["JAVA_HOME"] = self.prefix
        self.assertEqual(norm(bf.find_jvm()), norm(own))

    def test_system_java_is_used(self):
        """A JAVA_HOME outside every conda environment (a system Java, set on purpose) is used."""
        jdk = os.path.join(self.root, "opt", "jdk-17")
        jvm = touch(jdk, "lib", "server", "libjvm.so")
        os.environ["JAVA_HOME"] = jdk
        self.assertEqual(norm(bf.find_jvm()), norm(jvm))

    def test_virtual_environment_does_not_take_the_jar_of_its_base(self):
        base = conda_env(self.root, "base")
        touch(base, "bin", JAR)
        touch(base, "lib", "jvm", "lib", "server", "libjvm.so")
        venv = os.path.join(self.root, "venv")
        self.run_as(venv, touch(venv, "bin", "python"), base_prefix=base)
        with self.assertRaises(FileNotFoundError):
            bf.find_bioformats_jar()
        self.assertEqual(bf.find_jvm(), self.system_jvm)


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
        os.environ["LMPROC_JVM"] = os.path.dirname(self.own_jvm)       # a folder is not a JVM library either
        with self.assertRaises(FileNotFoundError):
            bf.find_jvm()

    def test_empty_variable_counts_as_unset(self):
        os.environ["LMPROC_BF_JAR"] = ""
        os.environ["LMPROC_JVM"] = ""
        self.assertEqual(norm(bf.find_bioformats_jar()), norm(self.own))
        self.assertEqual(norm(bf.find_jvm()), norm(self.own_jvm))


class OutsideJvmIsNotSilent(LocateCase):
    """start_jvm() with a fake JPype whose start raises, so that everything before the start is seen and no Java is
    needed. The jar is in the running environment; the JVM is where each test puts it."""

    class Started(Exception):
        pass

    def setUp(self):
        super().setUp()
        self.prefix = self.windows_env("lmproc")
        self.jar = touch(self.prefix, "bin", JAR)
        self.given = []
        fake = sys.modules["jpype"]
        fake.isJVMStarted = lambda: False

        def start(jvm, *args, **kwargs):
            self.given.append(jvm)
            raise self.Started()

        fake.startJVM = start
        patcher = mock.patch.dict(sys.modules, {"jpype.imports": types.ModuleType("jpype.imports")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("_JVM_STARTED", "_JVM_PATH", "_JAR_PATH", "_JVM_FOUND_BY"):
            patcher = mock.patch.object(bf, name, getattr(bf, name))      # restored after the test
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(bf.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def start(self) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(self.Started):
            bf.start_jvm()
        return err.getvalue()

    def test_system_java_is_named_on_stderr(self):
        self.assertEqual(bf.locate_jvm(), (self.system_jvm, bf.FOUND_BY_JPYPE))
        err = self.start()
        self.assertEqual(self.given, [self.system_jvm])
        self.assertIn(self.system_jvm, err)
        self.assertIn("LMPROC_JVM", err)
        self.assertIn(self.prefix, err)
        self.assertEqual(err.count("\n"), 1)                               # one line

    def test_java_home_outside_every_environment_is_named_on_stderr(self):
        jdk = os.path.join(self.root, "opt", "jdk-17")
        jvm = touch(jdk, "lib", "server", "libjvm.so")
        os.environ["JAVA_HOME"] = jdk
        err = self.start()
        self.assertEqual([norm(p) for p in self.given], [norm(jvm)])
        self.assertIn(self.given[0], err)
        self.assertIn(repr(jdk), err)

    def test_jvm_named_by_lmproc_jvm_gives_no_note(self):
        os.environ["LMPROC_JVM"] = self.system_jvm
        self.assertEqual(bf.locate_jvm(), (self.system_jvm, bf.FOUND_BY_VARIABLE))
        self.assertEqual(self.start(), "")
        self.assertEqual(self.given, [self.system_jvm])

    def test_jvm_of_the_running_environment_gives_no_note(self):
        own = touch(self.prefix, "Library", "lib", "jvm", "bin", "server", "jvm.dll")
        path, found_by = bf.locate_jvm()
        self.assertEqual((norm(path), found_by), (norm(own), bf.FOUND_IN_PREFIX))
        self.assertEqual(self.start(), "")

    def test_ctrl_c_while_java_starts(self):
        """Java ends its virtual machine first, so what start_jvm does next fails; that is a stopped run, no fault."""
        self.start()
        self.sleep.assert_called_once()                       # startJVM itself failed: Java has the time to end the process
        self.assertFalse(bf.jvm_gone())
        fake, runs = sys.modules["jpype"], []
        fake.startJVM = lambda *a, **k: None
        fake.isJVMStarted = lambda: bool(runs)
        with mock.patch.dict(sys.modules, {"loci": None, "loci.common": None}), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(KeyboardInterrupt):
                bf.start_jvm()
            bf._JVM_STARTED = False
            fake.startJVM = lambda *a, **k: runs.append(1)    # Java runs: a jar that is damaged stays an error
            with self.assertRaises(ImportError):
                bf.start_jvm()

    def test_java_home_inside_the_running_environment_gives_no_note(self):
        """Found by JPype (a layout that _JVM_PATHS does not list), but inside sys.prefix: nothing to report."""
        own = touch(self.prefix, "jre", "lib", "amd64", "server", "libjvm.so")
        os.environ["JAVA_HOME"] = self.prefix
        path, found_by = bf.locate_jvm()
        self.assertEqual((norm(path), found_by), (norm(own), bf.FOUND_BY_JPYPE))
        self.assertEqual(self.start(), "")

    def test_jvm_of_another_environment_is_not_started(self):
        other = conda_env(self.root, "envs", "other")
        touch(other, "lib", "jvm", "lib", "server", "libjvm.so")
        os.environ["JAVA_HOME"] = os.path.join(other, "lib", "jvm")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(FileNotFoundError):
            bf.start_jvm()
        self.assertEqual(self.given, [])
        self.assertEqual(err.getvalue(), "")


def _jpype_missing() -> str:
    try:
        import jpype  # noqa: F401
        import jpype.imports  # noqa: F401
        return ""
    except Exception as e:  # noqa: BLE001 - any failure to import JPype = skip
        return f"JPype unavailable: {e}"


# Where the JDK of this platform keeps its JVM library, relative to its home folder (JAVA_HOME).
OWN_JDK_JVM = {"win32": ("bin", "server", "jvm.dll"), "darwin": ("lib", "server", "libjvm.dylib")}.get(
    sys.platform, ("lib", "server", "libjvm.so"))
REAL_PREFIX = sys.prefix                                                    # before any test replaces sys.prefix


def jvm_stand_in(home: str) -> str:
    """A JVM library under the JDK home `home`: a copy of the library of the environment that runs the tests when
    it has one (on Windows JPype reads the header of the file, so an empty file is not accepted), else an empty
    file."""
    path = touch(home, *OWN_JDK_JVM)
    for rel in bf._JVM_PATHS:
        real = os.path.join(REAL_PREFIX, *rel.split("/"))
        if os.path.isfile(real) and os.path.basename(real) == OWN_JDK_JVM[-1]:
            shutil.copyfile(real, path)
            break
    return path


@unittest.skipIf(_jpype_missing(), _jpype_missing())
class RealJPypeJavaHome(unittest.TestCase):
    """The JAVA_HOME case with the real jpype.getDefaultJVMPath() (the tests above emulate it). The JVM library is
    a stand-in (jvm_stand_in); if this JPype does not return that file, the test is skipped, because nothing can
    then be said about the refusal."""

    def setUp(self):
        # the message names the folder as it resolves; a temp folder can be given under a short (8.3) name
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="bf_javahome_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        if inside_conda_env(self.root):
            self.skipTest("the temporary folder lies inside a conda environment")
        env = {k: v for k, v in os.environ.items() if k not in VARS}
        self.prefix = conda_env(self.root, "envs", "lmproc")                # pip-only: no JVM in it
        for patcher in (mock.patch.dict(os.environ, env, clear=True),
                        mock.patch.object(sys, "prefix", self.prefix),
                        mock.patch.object(sys, "base_prefix", self.prefix)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.other = conda_env(self.root, "envs", "other")
        # conda-forge's openjdk: JAVA_HOME is <env>/Library/lib/jvm on Windows, <env>/lib/jvm elsewhere
        self.home = os.path.join(self.other, *(("Library",) if sys.platform == "win32" else ()), "lib", "jvm")
        self.jvm = jvm_stand_in(self.home)

    def jpype_default(self, expected: str | None = None) -> str:
        """What the real JPype takes as its default JVM; skips the test unless it is `expected` (self.jvm)."""
        expected = expected or self.jvm
        import jpype
        try:
            found = jpype.getDefaultJVMPath()
        except Exception as e:  # noqa: BLE001 - JPype did not accept the stand-in file
            self.skipTest(f"JPype did not return the JVM under JAVA_HOME: {e}")
        if not found or norm(os.path.realpath(found)) != norm(os.path.realpath(expected)):
            self.skipTest(f"JPype did not return the JVM under JAVA_HOME but {found!r}")
        return found

    def test_java_home_of_another_environment_is_refused(self):
        os.environ["CONDA_PREFIX"] = self.other
        os.environ["JAVA_HOME"] = self.home
        self.jpype_default()
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_jvm()
        self.assertIn(self.other, str(cm.exception))
        self.assertIn("LMPROC_JVM", str(cm.exception))
        os.environ["LMPROC_JVM"] = self.jvm                                 # named on purpose: used
        self.assertEqual(bf.locate_jvm(), (self.jvm, bf.FOUND_BY_VARIABLE))

    def test_java_home_linked_into_another_environment_is_refused(self):
        link = os.path.join(self.root, "opt", "java")
        os.makedirs(os.path.dirname(link))
        try:
            os.symlink(self.home, link, target_is_directory=True)
        except (OSError, NotImplementedError) as e:
            self.skipTest(f"symbolic links cannot be made here: {e}")
        os.environ["JAVA_HOME"] = link
        self.jpype_default()
        with self.assertRaises(FileNotFoundError) as cm:
            bf.find_jvm()
        self.assertIn("belongs to another conda environment", str(cm.exception))

    def test_java_home_outside_every_environment_is_used_and_reported(self):
        jdk = os.path.join(self.root, "opt", "jdk")
        jvm = jvm_stand_in(jdk)
        os.environ["JAVA_HOME"] = jdk
        found = self.jpype_default(jvm)
        self.assertEqual(bf.locate_jvm(), (found, bf.FOUND_BY_JPYPE))
        note = bf.outside_jvm_notice(found, bf.FOUND_BY_JPYPE)
        self.assertIn(found, note)
        self.assertIn("LMPROC_JVM", note)


@unittest.skipIf(_jpype_missing(), _jpype_missing())
class CommandLineExitCode(unittest.TestCase):
    """A variable that names no file stops `python -m lmproc` and `python -m lmproc verify` with exit code 2 before
    the JVM starts. JPype's own start is replaced (it must never be reached), and JPype is told no JVM runs yet, so
    that the search runs even when an earlier test of this process started the JVM."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bf_cli_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in VARS}
        for patcher in (mock.patch.dict(os.environ, env, clear=True),
                        mock.patch("jpype.isJVMStarted", return_value=False),
                        mock.patch("jpype.startJVM", side_effect=AssertionError("the JVM must not start"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_main(self, main, argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = main(argv)
        return code, err.getvalue()

    def test_lmproc_run_with_lmproc_bf_jar_naming_no_file(self):
        from lmproc import cli
        with open(os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml"), encoding="utf8") as fh:
            cfg = yaml.safe_load(fh)
        os.makedirs(os.path.join(self.tmp, "src"))
        cfg.update(sources=[os.path.join(self.tmp, "src")], output_root=os.path.join(self.tmp, "out"),
                   work_dir=os.path.join(self.tmp, "out", "_pipeline"), config_dir=os.path.join(self.tmp, "sessions"),
                   timezone="Etc/GMT+8")
        config = os.path.join(self.tmp, "pipeline.yaml")
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        os.environ["LMPROC_JVM"] = os.path.abspath(__file__)          # an existing file: the jar is what fails
        os.environ["LMPROC_BF_JAR"] = os.path.join(self.tmp, "nowhere", JAR)
        code, err = self.run_main(cli.main, ["--config", config, "--steps", "catalog"])
        self.assertEqual(code, 2, err)
        self.assertIn("could not start", err)
        self.assertIn("LMPROC_BF_JAR", err)

    def test_lmproc_verify_with_lmproc_jvm_naming_no_file(self):
        from lmproc import cli
        src = touch(self.tmp, "src", "a.lif")
        tif = touch(self.tmp, "converted", "a.ome.tif")
        os.environ["LMPROC_JVM"] = os.path.join(self.tmp, "nowhere", "jvm.dll")
        code, err = self.run_main(cli.main, ["verify", "--source", src, "--series", "0", "--ome-tiff", tif,
                                             "--out", os.path.join(self.tmp, "out")])
        self.assertEqual(code, 2, err)
        self.assertIn("could not start", err)
        self.assertIn("LMPROC_JVM", err)


if __name__ == "__main__":
    unittest.main()
