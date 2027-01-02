# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.bf - thin, explicit bridge to Bio-Formats (Java) through JPype.

WHY BIO-FORMATS
    Bio-Formats (OME; Linkert et al. 2010, J Cell Biol 189:777) is the
    reference open reader for Olympus/Evident cellSens .vsi/.ets and Leica .lif
    files, and its OME-TIFF writer is the reference implementation of the
    OME-TIFF specification. Running it in-process (JPype) instead of the
    `bfconvert` shell wrapper lets the pipeline (i) hash every plane exactly as
    it is decoded, (ii) fill vendor fields that the OME model leaves empty and
    (iii) stream tiles so that RAM use stays bounded on large planes.

WHAT IS GUARANTEED
    * The reader is opened with original-metadata population ON, so every
      vendor key/value Bio-Formats parses is carried into the OME-XML as
      OriginalMetadata annotations (nothing parsed is dropped).
    * Pixel planes are returned as numpy arrays in native byte order with the
      exact dtype of the source; no scaling, no type conversion.

VERSION
    The release of Bio-Formats that this version of ImProc was tested with is
    BIOFORMATS below: its number, the address of its file on the release page
    of Bio-Formats, the size and the SHA-256. No Python or conda package
    holds a release this new, so `python -m lmproc.tools.get_bioformats`
    fetches the file, checks it against BIOFORMATS and puts it into the
    environment, in the same way on Windows, Linux and macOS.
    The Bio-Formats version actually used is returned by `bf_version()` and is
    written into every conversion report and the run manifest, with the path
    of the jar (`bioformats_jar`), its SHA-256 (`bioformats_jar_sha256`), the
    JVM library given to JPype (`jvm`), which step of the lookup below found
    it (`jvm_found_by`) and the home folder of the Java that runs
    (`java_home`). A run with any other file than the tested one is allowed
    and says so in a WARNING (`not_the_tested_bioformats()`).

THE CACHE OF THE IMARIS READER IS SWITCHED OFF (KNOWN_ISSUES 90)
    From 8.1.0 on, the .ims reader of Bio-Formats keeps the last block of
    planes of a Z stack in memory. In every release from 8.1.0 to 9.0.0 that
    cache gives planes of zeros, without an error, when an image of more than
    one Z plane is stored in blocks one plane deep. `Source` sets the size limit of the cache to 0
    (`imaris_cache_off()`), so that every plane is read from the file as in
    8.0.0, and records that it did.

WHERE THE JAR AND THE JVM ARE TAKEN FROM (changed after 1.2.0, KNOWN_ISSUES 36)
    1. The environment variables LMPROC_BF_JAR (bioformats_package.jar) and
       LMPROC_JVM (jvm.dll, libjvm.so or libjvm.dylib). A variable that is set
       but names no file is an error (FileNotFoundError), never passed over.
    2. Otherwise only fixed places inside the environment that runs this
       Python (sys.prefix), listed in _JAR_PATHS and _JVM_PATHS, in that
       order. Nothing outside that environment is searched and no pattern is
       recursive.
    3. For the JVM only: JPype's default (JAVA_HOME, then the system's Java),
       unless that JVM lies inside another conda environment (the nearest
       folder above it that holds `conda-meta` is not sys.prefix), which is
       refused (FileNotFoundError). An activated conda environment with
       openjdk sets JAVA_HOME to its own JVM, so without this check running
       another environment by its path would use that environment's Java.
       The check is made on the path as JPype gives it and on the path with
       symbolic links resolved. A JVM outside every conda environment (a
       system Java; the usual case of a pip installation) is used, but not
       silently: start_jvm() prints one line to stderr that names it and
       LMPROC_JVM, and the run records `jvm_found_by: jpype default`.
    So the jar or JVM of another conda environment is taken only when an
    environment variable of step 1 names it, and a JVM outside sys.prefix
    is never taken without a message unless LMPROC_JVM names it.
    Up to 1.2.0 the search also covered CONDA_PREFIX, sys.base_prefix, the
    interpreter's folder and the folder above it, with a recursive pattern for
    the jar. On Windows conda the folder above python.exe holds the other
    environments, or is a drive root, so the jar of another environment could
    be taken (public issue 30).
"""
from __future__ import annotations

import contextlib
import glob
import hashlib
import os
import signal
import socket
import sys
import threading
import time

import numpy as np

_JVM_STARTED = False

# Bio-Formats FormatTools pixel-type codes -> numpy dtypes.
_PIXEL_TYPES = {
    0: np.int8, 1: np.uint8, 2: np.int16, 3: np.uint16,
    4: np.int32, 5: np.uint32, 6: np.float32, 7: np.float64,
}


# The release of Bio-Formats that this version of ImProc was tested with, as the Open Microscopy Environment publishes it.
# It decides how every vendor file is decoded: change it only on purpose, after comparing the planes, the pixel sizes and the
# metadata of the old and the new release (tools/compare_bioformats.py), and write the reason and every difference into
# CHANGELOG.md.
#   url     the file on the release page https://github.com/ome/bioformats/releases/tag/v<version>
#   bytes, sha256   of that file. The file of the same name on Maven Central holds the same classes in another packing, so it
#           has another SHA-256.
BIOFORMATS = {
    "version": "9.0.0",
    "url": "https://github.com/ome/bioformats/releases/download/v9.0.0/bioformats_package.jar",
    "bytes": 52385751,
    "sha256": "3bcb9913d433d1afe7c5b4954ab709d2f323f2f605982d30987d017e73a6e4fb",
}
GET_BIOFORMATS = "python -m lmproc.tools.get_bioformats"

# Places of the Bio-Formats jar and of the JVM library inside an environment (conda, or a Python virtual environment for
# the first), relative to its prefix, tried in this order; the first that exists is used. Each is a fixed path or a wildcard
# within one folder name; none is recursive ('**' is never used).
# Jar: first the place where lmproc.tools.get_bioformats puts the tested release, on every system. Then those of an
# environment made for ImProc 1.4.2 or earlier: every build of bioconda's `bftools` (noarch, 5.7.1 to 8.0.0) installs
# bin/bioformats_package.jar, on Windows too; Library/bin/ and share/bftools*/ are kept from the search of 1.2.0 for a
# jar placed there by hand. A jar found there is another release than the tested one, and the run says so.
# JVM: conda-forge's `openjdk` installs the JDK under Library/lib/jvm (Windows) or lib/jvm (Linux, macOS), and its
# activation sets JAVA_HOME there; builds made before 2022-07 (openjdk 11 and 17 included) installed it into the
# prefix itself (JAVA_HOME = <prefix>\Library on Windows, <prefix> on Linux and macOS), hence the last three places.
_JAR_PATHS = (f"share/bioformats-{BIOFORMATS['version']}/bioformats_package.jar",
              "bin/bioformats_package.jar",
              "Library/bin/bioformats_package.jar",
              "share/bftools*/bioformats_package.jar")
_JVM_PATHS = ("Library/lib/jvm/bin/server/jvm.dll",
              "lib/jvm/lib/server/libjvm.so",
              "lib/jvm/lib/server/libjvm.dylib",
              "Library/bin/server/jvm.dll",
              "lib/server/libjvm.so",
              "lib/server/libjvm.dylib")
_JVM_PATH = None       # the JVM library and jar that start_jvm gave to JPype; None until it starts the JVM
_JAR_PATH = None
_JVM_FOUND_BY = None   # which step of the lookup gave _JVM_PATH: one of the three values below
FOUND_BY_VARIABLE, FOUND_IN_PREFIX, FOUND_BY_JPYPE = "LMPROC_JVM", "sys.prefix", "jpype default"


def _candidate_prefixes() -> list:
    """The prefixes searched for the jar and the JVM when no environment variable names them: the prefix of the
    environment that runs this Python (sys.prefix), and nothing else.

    Not searched since the fix of KNOWN_ISSUES 36 (all were searched up to 1.2.0):
      * the folder above the interpreter's folder: on Windows conda, python.exe sits at the root of the environment,
        so that folder holds the other environments or is the root of a drive;
      * the interpreter's folder itself (sys.prefix on Windows conda; <prefix>/bin on Linux and macOS);
      * CONDA_PREFIX: the activated environment, which is not the one running when Python is started by its path;
      * sys.base_prefix: for a virtual environment, the installation it was made from.
    A jar or JVM anywhere else is named with LMPROC_BF_JAR / LMPROC_JVM."""
    return [sys.prefix] if sys.prefix else []


def _named_by_env(var: str, what: str):
    """The file named by environment variable `var`; None if the variable is unset or empty. A variable that names no
    file raises FileNotFoundError: that file was asked for, and taking another one instead would be silent."""
    value = os.environ.get(var)
    if not value:
        return None
    if not os.path.isfile(value):
        raise FileNotFoundError(f"{var} is set to {value!r}, which is not a file. Set it to the path of {what}, or "
                                f"unset it to use the one in the environment that runs Python ({sys.prefix}).")
    return value


def _first_in(prefix: str, patterns) -> str | None:
    """The first existing file among `patterns` (relative paths, each a fixed path or a wildcard within one folder
    name) under `prefix`, normalised; None if there is none. The prefix is escaped, so that a folder name holding
    '[', '*' or '?' is taken literally, and the matches of one wildcard are taken in sorted order, so that the
    choice does not depend on the order in which the file system lists them. Never recursive."""
    for pat in patterns:
        for hit in sorted(glob.glob(os.path.join(glob.escape(prefix), pat))):
            if os.path.isfile(hit):
                return os.path.normpath(hit)
    return None


def _first_in_prefixes(patterns) -> str | None:
    """The first existing file among `patterns` in the candidate prefixes (_candidate_prefixes)."""
    for pre in _candidate_prefixes():
        hit = _first_in(pre, patterns)
        if hit:
            return hit
    return None


def _same_folder(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _not_taken_hint(patterns, var: str) -> str:
    """For the error text only: a sentence naming a match in the activated conda environment (CONDA_PREFIX) when
    that is not the environment that runs Python, else ''. Such a file is never used."""
    other = os.environ.get("CONDA_PREFIX")
    if not other or not sys.prefix or _same_folder(other, sys.prefix):
        return ""
    hit = _first_in(other, patterns)
    if not hit:
        return ""
    return (f" The activated conda environment ({other}) has one ({hit}), but it is not the environment that runs "
            f"Python and is not used: set {var} to it, or run the Python of that environment.")


def find_bioformats_jar() -> str:
    """Locate bioformats_package.jar: LMPROC_BF_JAR if set, else a fixed place inside sys.prefix (_JAR_PATHS)."""
    env = _named_by_env("LMPROC_BF_JAR", "bioformats_package.jar")
    if env:
        return env
    hit = _first_in_prefixes(_JAR_PATHS)
    if hit:
        return hit
    raise FileNotFoundError(
        f"bioformats_package.jar not found in the environment that runs Python ({sys.prefix}; looked in "
        f"{', '.join(_JAR_PATHS)}). Fetch Bio-Formats {BIOFORMATS['version']} into this environment with "
        f"`{GET_BIOFORMATS}` (needs the internet once), or set LMPROC_BF_JAR to the jar path."
        + _not_taken_hint(_JAR_PATHS, "LMPROC_BF_JAR"))


def bioformats_jar_target() -> str:
    """Where lmproc.tools.get_bioformats puts the tested release: the first of _JAR_PATHS in the environment that runs
    this Python."""
    return os.path.normpath(os.path.join(sys.prefix, _JAR_PATHS[0]))


def jar_sha256(path: str) -> str:
    """The SHA-256 of a jar, in lower case; read in parts of 1 MiB."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(2 ** 20), b""):
            h.update(part)
    return h.hexdigest()


def not_the_tested_bioformats(versions: dict) -> str:
    """The text of the WARNING for a run whose Bio-Formats is not the tested file (BIOFORMATS), else "". `versions`: the
    record of bf_version(). Another release can decode a file differently, or give it another pixel size."""
    if "bioformats_jar_sha256" not in versions:
        return ""
    have, jar = versions.get("bioformats"), versions.get("bioformats_jar") or "a file that Java does not name"
    if have == BIOFORMATS["version"]:
        if versions["bioformats_jar_sha256"] == BIOFORMATS["sha256"]:
            return ""
        if not versions.get("bioformats_jar"):
            return (f"Java was started by other code, and it does not name its file of Bio-Formats {have}: whether that is the file "
                    "that this version of ImProc was tested with could not be checked")
        return (f"the Bio-Formats file {jar} says that it is release {have}, but it is not the file that this version of ImProc "
                f"was tested with (another SHA-256). `{GET_BIOFORMATS}` fetches that one")
    return (f"this run reads the files with Bio-Formats {have} ({jar}). This version of ImProc was tested with "
            f"{BIOFORMATS['version']}; another release can decode a file, or give its pixel size, differently. "
            f"`{GET_BIOFORMATS}` fetches the tested one into this environment"
            + (" (LMPROC_BF_JAR is set and wins over it)" if os.environ.get("LMPROC_BF_JAR") else ""))


def _conda_env_of(path: str) -> str | None:
    """The conda environment that holds `path`: the nearest folder above it that has a `conda-meta` folder (every
    conda, mamba or micromamba environment has one, the base installation included); None if there is none."""
    folder = os.path.dirname(os.path.abspath(path))
    while True:
        if os.path.isdir(os.path.join(folder, "conda-meta")):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent


def _conda_envs_of(path: str) -> list:
    """The conda environments that hold `path`: the one of the path as written and the one of the path with symbolic
    links resolved (a JAVA_HOME that is a link into another environment belongs to that environment)."""
    owners = []
    for p in (path, os.path.realpath(path)):
        owner = _conda_env_of(p)
        if owner and owner not in owners:
            owners.append(owner)
    return owners


def _is_running_env(folder: str) -> bool:
    """True if `folder` is sys.prefix, as written or with symbolic links resolved."""
    if not sys.prefix:
        return False
    return _same_folder(folder, sys.prefix) or _same_folder(os.path.realpath(folder), os.path.realpath(sys.prefix))


def _inside_running_env(path: str) -> bool:
    """True if `path` lies under sys.prefix (as written or with symbolic links resolved)."""
    if not sys.prefix:
        return False
    for p, pre in ((os.path.abspath(path), os.path.abspath(sys.prefix)),
                   (os.path.realpath(path), os.path.realpath(sys.prefix))):
        p, pre = os.path.normcase(p), os.path.normcase(pre)
        try:
            if os.path.commonpath([p, pre]) == pre:
                return True
        except ValueError:                # other drives on Windows
            pass
    return False


def locate_jvm() -> tuple:
    """(path of the JVM shared library, which step found it): LMPROC_JVM if set (FOUND_BY_VARIABLE), else a fixed
    place inside sys.prefix (_JVM_PATHS, conda's openjdk; FOUND_IN_PREFIX), else JPype's default (JAVA_HOME, then
    the system's Java; FOUND_BY_JPYPE) unless that one lies inside another conda environment, which raises
    FileNotFoundError."""
    env = _named_by_env("LMPROC_JVM", "the JVM library (jvm.dll, libjvm.so or libjvm.dylib)")
    if env:
        return env, FOUND_BY_VARIABLE
    hit = _first_in_prefixes(_JVM_PATHS)
    if hit:
        return hit, FOUND_IN_PREFIX
    import jpype
    default = jpype.getDefaultJVMPath()
    others = [o for o in (_conda_envs_of(default) if default else []) if not _is_running_env(o)]
    if others:
        raise FileNotFoundError(
            f"No JVM in the environment that runs Python ({sys.prefix}; looked in {', '.join(_JVM_PATHS)}), and the "
            f"one JPype would use ({default}; JAVA_HOME={os.environ.get('JAVA_HOME')!r}) belongs to another conda "
            f"environment ({others[0]}), so it is not used. Install openjdk into this environment (conda env file "
            "environment-lmproc.yml) or set LMPROC_JVM to the JVM library.")
    return default, FOUND_BY_JPYPE


def find_jvm() -> str:
    """Locate the JVM shared library (the path of locate_jvm())."""
    return locate_jvm()[0]


def outside_jvm_notice(jvm: str, found_by: str) -> str:
    """The line that start_jvm() prints when the JVM comes from JPype's default and lies outside the environment
    that runs Python (a system Java, or a JAVA_HOME outside every conda environment); '' otherwise. A JVM outside
    sys.prefix is used without this line only when LMPROC_JVM names it."""
    if found_by != FOUND_BY_JPYPE or not jvm or _inside_running_env(jvm):
        return ""
    return (f"lmproc: note: no JVM in the environment that runs Python ({sys.prefix}); using the one JPype finds "
            f"outside it ({jvm}; JAVA_HOME={os.environ.get('JAVA_HOME')!r}). To choose the JVM yourself and to stop "
            "this note, set LMPROC_JVM to the JVM library. The run records it as jvm, with jvm_found_by: "
            f"{FOUND_BY_JPYPE}.")


@contextlib.contextmanager
def ends_after_ctrl_c(limit: float = 5.0):
    """For the main function of a command line: Ctrl+C ends this process `limit` seconds later at the latest, with exit code
    130. Python takes Ctrl+C (start_jvm), and its main thread can do that only when the call that it waits for is over: Java
    can need minutes to open a large file. So a thread that is woken at once says that the run stops, waits, and then ends the
    process as it is, also when the main function has returned by then: at its end Python waits for every thread and worker
    process, which can take minutes or never end. A record, a cache and a table that is written whole take their names only
    when they are complete, and are noted before that (improc.provenance.written_whole). An OME-TIFF takes its name when it is
    complete and is noted before its record gets its name; without a record the next run converts it again. The two tables of
    hashes are appended to, and a part of a row is passed over. A PNG, a figure or another table can be cut short; the step
    that makes it makes it again.

    In an interactive session (python -i, Jupyter) Ctrl+C ends the call and not the session, however long Java needs."""
    pair = None
    if threading.current_thread() is threading.main_thread() and not getattr(sys, "ps1", sys.flags.interactive):
        with contextlib.suppress(OSError):        # on Windows this is a network connection inside the computer, which can be
            pair = socket.socketpair()            # forbidden: then there is no limit
    if pair is None:
        yield
        return
    woken, wake = pair                            # Python writes the number of a signal into `wake` when it arrives
    wake.setblocking(False)

    def say():
        with contextlib.suppress(OSError):
            os.write(2, b"\nlmproc: stopping (Ctrl+C)\n")

    def watch():
        with woken:                               # open to the end: a second Ctrl+C is written too
            got = woken.recv(64)
            while got and signal.SIGINT not in got:
                got = woken.recv(64)
            if got:                               # empty: the main function has returned
                threading.Thread(target=say, daemon=True).start()            # it waits as long as nobody reads a full pipe
                time.sleep(limit)
                end_process(130)
    before = signal.set_wakeup_fd(wake.fileno(), warn_on_full_buffer=False)
    threading.Thread(target=watch, name="lmproc-ctrl-c", daemon=True).start()
    try:
        yield
    finally:
        signal.set_wakeup_fd(before)
        wake.close()


def end_process(code: int) -> None:
    """End this process now, as it is. On Windows os._exit() still runs the code with which each library ends, and that can wait
    for ever for a lock of a thread that is gone; TerminateProcess (os.kill) does not."""
    if os.name == "nt":
        os.kill(os.getpid(), code)
    os._exit(code)


# http and https go to a proxy that is not there. ftp gets no proxy of its own, because Java then connects directly when the
# proxy refuses; it goes with every other connection to a SOCKS proxy that is not there either. The list of computers is an
# empty file, so that no name of a computer is asked for in the network.
NO_NETWORK = [f"-D{p}.{k}" for p in ("http", "https") for k in ("proxyHost=127.0.0.1", "proxyPort=9", "nonProxyHosts=")]
NO_NETWORK += ["-DsocksProxyHost=127.0.0.1", "-DsocksProxyPort=9", "-DsocksNonProxyHosts=", "-Dftp.nonProxyHosts=", f"-Djdk.net.hosts.file={os.devnull}"]


def start_jvm(max_heap: str = "1g") -> None:
    """Start the JVM once per process with Bio-Formats on the classpath.

    -Xrs: Java leaves Ctrl+C and the signals to end a process to Python and to the system. Its own handler ended the process
    at any moment through exit() of the C library: then HDF5 cleans up and calls h5py, which waits for the lock that the main
    thread of Python can hold, and the run never ended (KNOWN_ISSUES 74). See ends_after_ctrl_c.
    NO_NETWORK: the XML of an image file can name an address (<!DOCTYPE ... SYSTEM "http://...">), and the XML parser of
    Bio-Formats asks for it. ImProc makes no network connection: Java is told to go through a proxy at a port of this computer
    where nothing listens, and to look up no name of a computer, so that no request leaves it (since 1.4.1). This does not cover
    file:// with the name of another computer, a shared folder that Windows itself opens. The parser of Bio-Formats 9.0.0 asks for no
    address at all; that of 8.0.0 does (KNOWN_ISSUES 197)."""
    global _JVM_STARTED
    import jpype
    import jpype.imports  # noqa: F401  (enables `from loci... import ...`)
    if jpype.isJVMStarted():
        _JVM_STARTED = True
        return
    global _JVM_PATH, _JAR_PATH, _JVM_FOUND_BY
    (jvm, found_by), jar = locate_jvm(), find_bioformats_jar()
    notice = outside_jvm_notice(jvm, found_by)
    if notice:                            # once per process: the JVM starts once
        print(notice, file=sys.stderr, flush=True)
    jpype.startJVM(jvm, "-Xrs", f"-Xmx{max_heap}", "-Djava.awt.headless=true", *NO_NETWORK, classpath=[jar])
    _JVM_STARTED = True                   # from here on a JVM that does not run was ended (jvm_gone)
    _JVM_PATH, _JAR_PATH, _JVM_FOUND_BY = jvm, jar, found_by
    try:
        from loci.common import DebugTools
        DebugTools.setRootLevel("ERROR")  # Bio-Formats log noise off
    except Exception:
        stop_if_jvm_gone()
        raise


def jvm_gone() -> bool:
    """True when the JVM of this process was started and runs no more. Then every call of Java fails, which says nothing about
    a file, so it is not recorded (KNOWN_ISSUES 73). Up to 1.3.1 every Ctrl+C had this effect; now Java leaves that to Python
    (start_jvm), and this is for a JVM that ends for another reason."""
    if not _JVM_STARTED:
        return False
    import jpype
    return not jpype.isJVMStarted()


def stop_if_jvm_gone() -> None:
    """Raise KeyboardInterrupt when the JVM of this process has ended (jvm_gone): the run stops."""
    if jvm_gone():
        raise KeyboardInterrupt("the Java virtual machine was ended") from None


def jvm_max_heap() -> int:
    """Largest heap the running JVM may use, in bytes (Runtime.maxMemory, set by -Xmx); 0 if no JVM runs in this
    process, so that the caller knows of no limit."""
    try:
        import jpype
        if not jpype.isJVMStarted():
            return 0
        from java.lang import Runtime
        return int(Runtime.getRuntime().maxMemory())
    except Exception:
        return 0


def out_of_java_heap(err) -> bool:
    """True when an error (the exception, or its text) is java.lang.OutOfMemoryError: the Java heap ran out. An array that
    no heap can hold ("Requested array size exceeds VM limit") is not meant: it comes from a wrong number in a file."""
    text = err if isinstance(err, str) else repr(err)
    return "OutOfMemoryError" in text and "exceeds VM limit" not in text


def collect_garbage() -> None:
    """Free what is no longer used: the Python objects first (they hold the Java objects), then System.gc() when a
    JVM runs in this process."""
    import gc
    gc.collect()
    try:
        import jpype
        if jpype.isJVMStarted():
            from java.lang import System
            System.gc()
    except Exception:
        pass


def _jar_of_running_java(java_class) -> str | None:
    """The jar from which Java loaded a class, for a Java that other code started (a notebook, another library): the file that
    find_bioformats_jar() finds need not be the one that decodes. None when Java does not say."""
    try:
        from java.nio.file import Paths
        url = java_class.class_.getProtectionDomain().getCodeSource().getLocation()
        path = str(Paths.get(url.toURI()).toString())
        return path if os.path.isfile(path) else None
    except Exception:
        return None


def bf_version() -> dict:
    """Bio-Formats version and revision, the jar with its SHA-256 and the JVM library given to JPype (`jvm`: None if the JVM was
    started outside start_jvm; the jar is then the one that Java names, or None when it names none), which step of the
    lookup found that JVM (`jvm_found_by`: "LMPROC_JVM", "sys.prefix" or "jpype default"; None with `jvm`) and the running
    Java's version and home folder (system properties java.version and java.home)."""
    start_jvm()
    from loci.formats import FormatTools
    from java.lang import System
    jar = _JAR_PATH or _jar_of_running_java(FormatTools)
    return {"bioformats": str(FormatTools.VERSION),
            "bioformats_revision": str(FormatTools.VCS_REVISION),
            "bioformats_jar": jar,
            "bioformats_jar_sha256": jar_sha256(jar) if jar else None,
            "jvm": _JVM_PATH,
            "jvm_found_by": _JVM_FOUND_BY,
            "java": str(System.getProperty("java.version")),
            "java_home": str(System.getProperty("java.home"))}


def jstr(x):
    """Java -> Python string (None stays None)."""
    return None if x is None else str(x)


def length_um(length):
    """ome.units Length -> float in micrometres. None if absent, and None (uncalibrated) when the unit cannot be
    converted to a length (pixel or reference-frame units, for which value(MICROMETER) returns null): the raw
    number is never taken as micrometres."""
    if length is None:
        return None
    from ome.units import UNITS
    try:
        v = length.value(UNITS.MICROMETER)
    except Exception:
        return None
    return None if v is None else float(v.doubleValue())


# States of the cache of the Imaris reader (imaris_cache_off). A state that starts with IMARIS_CACHE_NOT_OFF makes `convert`
# refuse every series of the file that the second decoder did not compare (lmproc.verify.second_decoder_check).
IMARIS_CACHE_OFF = "switched off by ImProc"
IMARIS_CACHE_NONE = "this reader has none"
IMARIS_CACHE_NOT_OFF = "could not be switched off"


def imaris_cache_off(reader) -> str:
    """Switch off the cache of Bio-Formats' ImarisHDFReader in an open ImageReader, and say what was done: IMARIS_CACHE_OFF,
    IMARIS_CACHE_NONE (another reader, or a release before 8.1.0) or IMARIS_CACHE_NOT_OFF with the reason.

    From 8.1.0 on (pull request 4249 of ome/bioformats) the reader keeps the last block of planes of a Z stack in the field
    `buffer` when that block is smaller than the field `maxBufferSize` (1 GiB). For a Z stack stored in blocks that are one plane
    deep the library returns two-dimensional arrays, which the code that copies a plane out of the cache does not know: it
    returns zeros, without an error (8.1.0 to 9.0.0; KNOWN_ISSUES 90). With a limit of 0 no block is smaller, and the reader
    takes the way without the cache, which is the code of 8.0.0. Both fields are private and there is no setting for it, so
    Java reflection is used; the value is read back."""
    try:
        inner = reader.getReader() if hasattr(reader, "getReader") else reader
        cls = inner.getClass()
        if not str(cls.getName()).endswith("ImarisHDFReader"):
            return IMARIS_CACHE_NONE
        fields = {str(f.getName()): f for f in cls.getDeclaredFields()}
    except Exception as err:
        return f"{IMARIS_CACHE_NOT_OFF}: {type(err).__name__}: {err}"[:300]
    if not {"buffer", "maxBufferSize"} & set(fields):
        return IMARIS_CACHE_NONE
    try:
        limit = fields["maxBufferSize"]
        limit.setAccessible(True)
        limit.setLong(inner, 0)
        if int(limit.getLong(inner)) == 0:
            return IMARIS_CACHE_OFF
        return f"{IMARIS_CACHE_NOT_OFF}: its limit is still {limit.getLong(inner)} bytes"
    except KeyError:
        return f"{IMARIS_CACHE_NOT_OFF}: this release of Bio-Formats has the cache, but not the limit that ImProc sets to 0"
    except Exception as err:
        return f"{IMARIS_CACHE_NOT_OFF}: {type(err).__name__}: {err}"[:300]


class OtherRecording(Exception):
    """Bio-Formats reads another file than the one that was asked for, one of its tiles only, or blocks of it at the wrong place
    (lmproc/czi_names.py, lmproc/czi_tiles.py, lmproc/czi_planes.py)."""


class Source:
    """
    One vendor file opened read-only with Bio-Formats.

    Usage:
        with Source(path) as src:
            for s in range(src.series_count): info = src.series_info(s)
            plane = src.read_plane(s, i)            # whole plane
            tile  = src.read_plane(s, i, x, y, w, h)
    """

    def __init__(self, path: str):
        start_jvm()
        from loci.formats import ImageReader, MetadataTools
        self.path = path
        self.reader = ImageReader()
        self.meta = MetadataTools.createOMEXMLMetadata()
        self.reader.setOriginalMetadataPopulated(True)   # keep ALL vendor keys
        self.reader.setMetadataStore(self.meta)
        self.reader.setFlattenedResolutions(False)       # pyramids -> 1 series
        self.reader.setId(path)
        if str(path).lower().endswith(".czi"):
            from .czi_names import other_recording
            from .czi_planes import wrongly_read
            from .czi_tiles import numbered_otherwise, stored_in_another_size, tiles_left_out
            used, sizes = self.used_files(), []
            for i in range(int(self.reader.getSeriesCount())):
                self.reader.setSeries(i)
                if not self.reader.isThumbnailSeries():               # a picture of the label or of the whole slide
                    sizes.append((int(self.reader.getSizeX()), int(self.reader.getSizeY())))
            self.reader.setSeries(0)
            other = (other_recording(str(path), used) or tiles_left_out(str(path), used, sizes)
                     or stored_in_another_size(str(path), used, int(self.reader.getImageCount()))
                     or numbered_otherwise(str(path), used) or wrongly_read(self.reader, used))
            if other:
                self.close()
                raise OtherRecording(other)
        self.series_count = int(self.reader.getSeriesCount())
        self._second_decode_facts = None
        ims = str(path).lower().endswith(".ims")
        self.imaris_cache = imaris_cache_off(self.reader) if ims else None      # before any plane is read
        self.pixel_sizes_removed = {}                        # {series: {"x": micrometres, ...}} of an .ims whose unit is no length
        self.pixel_size_removed = self._remove_pixel_size() if ims else ""
        self.lif_channels = self._correct_lif_channels() if str(path).lower().endswith(".lif") else {}
        self.czi_pixel_sizes = None
        if str(path).lower().endswith(".czi"):
            from .czi_pixel_size import CziPixelSizes
            self.czi_pixel_sizes = CziPixelSizes(self)           # corrects self.meta
        from .pixel_size_corrections import correct_pixel_sizes
        self.pixel_size_corrections = correct_pixel_sizes(self)  # of an .ims or .nd2; corrects self.meta
        for s in [] if str(path).lower().endswith((".tif", ".tiff")) else range(self.series_count):          # known issue 617
            z = length_um(self.meta.getPixelsPhysicalSizeZ(s))
            self.reader.setSeries(s)
            if z is not None and int(self.reader.getSizeZ()) == 1:
                self.meta.setPixelsPhysicalSizeZ(None, s)
                self.pixel_size_corrections.setdefault(s, {})["Pixels.PhysicalSizeZ(removed)"] = f"{z:g} um: the image has one plane, and a distance between planes does not apply"
        self.reader.setSeries(0)
        self.times_corrected = {}
        if str(path).lower().endswith((".czi", ".lif", ".oif", ".oib", ".oir", ".lsm", ".nd2", ".ims")):
            from .plane_times import correct_times
            self.times_corrected = correct_times(self)           # corrects self.meta
        self.vsi_channels = {}
        if str(path).lower().endswith(".vsi"):
            from .vsi_channels import correct_channels
            self.vsi_channels = correct_channels(self)           # corrects self.meta
        self.light_corrected = {}
        if str(path).lower().endswith((".oir", ".lsm", ".oib", ".oif", ".vsi")):
            from .light_sources import correct_light
            self.light_corrected = correct_light(self)           # corrects self.meta

    def channel_colours(self, s: int) -> list:
        """The display colour that the file states for each channel of series s, (red, green, blue), or None."""
        given = [self.meta.getChannelColor(s, c) for c in range(int(self.meta.getChannelCount(s)))]
        return [None if k is None else (int(k.getRed()), int(k.getGreen()), int(k.getBlue())) for k in given]

    def _remove_pixel_size(self) -> str:
        """Bio-Formats (8.0.0 and 9.0.0) does not look at the unit of an Imaris .ims and gives the size of its pixels in micrometres.
        When the file states a unit that is no length ("Pixel": the image was never calibrated), that number is taken
        out of the metadata, so that no step uses it: no PhysicalSize in the OME-TIFF, no scale bar. Returns the reason,
        or ""."""
        from .verify import ims_extent
        found = ims_extent(self.path)
        if not found.get("no_length_unit"):
            return ""
        for s in range(int(self.meta.getImageCount())):
            for ax in "XYZ":
                size = getattr(self.meta, f"getPixelsPhysicalSize{ax}")(s)
                if size is not None:
                    self.pixel_sizes_removed.setdefault(s, {})[ax.lower()] = length_um(size)
                getattr(self.meta, f"setPixelsPhysicalSize{ax}")(None, s)
        return found["reason"]

    def _correct_lif_channels(self) -> dict:
        """Bio-Formats (8.0.0 and 9.0.0) gives the dyes and the excitation wavelengths of a confocal .lif to other
        channels than the file does, mostly in sequential scans (KNOWN_ISSUES 101). They are put right here, in the
        metadata that every step reads, from the setting that the file holds for each channel (lmproc.lif_channels); where
        the setting does not show which channel is which, or the image cannot be told from others of its name, the values of
        Bio-Formats are taken out. Returns {series: dict(status, reason, changes, dyes)}; `changes` is {OME field: "before ->
        after"}, `dyes` the dye that the setting states for each channel."""
        from . import lif_channels as lc, naming as nm
        from .verify import _open_lif, lif_image_for_series, lif_series_occurrence, lif_tiles
        found, unread = {}, ""
        try:
            with _open_lif(self.path) as lif:
                images, held = list(lif.images), {}         # held: how many series the images of a name are, tiles counted
                for image in images:
                    key = nm.name_key(nm.as_bioformats_spells(image.path))
                    held[key] = held.get(key, 0) + lif_tiles(image)
                for s in range(self.series_count):
                    name, (k, n) = jstr(self.meta.getImageName(s)), lif_series_occurrence(self, s)
                    image, _, why = lif_image_for_series(images, {"name": name}, None, k, n)
                    if image is not None and held[nm.name_key(name)] != n:       # liffile keeps one image of a path
                        image, why = None, (f"liffile finds {held[nm.name_key(name)]} image(s) or tile(s) of the name {name!r}, "
                                            f"Bio-Formats {n}")
                    found[s] = (lc.channel_settings(image.xml_element) if image is not None else
                                dict(status=lc.NOT_CONFIRMED, reason=why, channels=[]))
        except Exception as e:                    # not one name or wavelength of this file can be compared
            unread = f"the setting could not be read with liffile: {type(e).__name__}: {e}"[:300]
        out = {}
        for s in range(self.series_count):
            setting = found.get(s) or dict(status=lc.NOT_CONFIRMED, reason=unread, channels=[])
            changes = self._set_lif_channels(s, setting)             # it can find that the setting is not confirmed
            out[s] = dict(status=setting["status"], reason=setting["reason"], changes=changes,
                          dyes=[c["dye"] for c in setting["channels"]] if setting["status"] == lc.READ else [])
        return out

    def _set_lif_channels(self, s: int, setting: dict) -> dict:
        """Write the names and the excitation wavelengths of lif_channels.corrected into series `s`; what was changed.
        The laser that Bio-Formats links to a channel (LightSourceSettings, with its attenuation) goes with a wavelength
        that was wrong."""
        from ome.units import UNITS
        from ome.units.quantity import Length
        from java.lang import Double
        from . import lif_channels as lc
        m, changes = self.meta, {}
        n = int(m.getChannelCount(s))
        names = [jstr(m.getChannelName(s, c)) for c in range(n)]
        waves = [m.getChannelExcitationWavelength(s, c) for c in range(n)]
        waves = [None if w is None else float(w.value(UNITS.NANOMETER).doubleValue()) for w in waves]
        if setting["status"] == lc.READ and len(setting["channels"]) != n:
            setting.update(status=lc.NOT_CONFIRMED, reason=f"{len(setting['channels'])} channels in the setting, {n} in the image")
        new_names, new_waves = lc.corrected(setting, names, waves)
        for c in range(n):
            if (names[c] or None) != new_names[c]:
                m.setChannelName(new_names[c], s, c)
                changes[f"Channel[{c}].Name(corrected)"] = f"{names[c] or 'none'} -> {new_names[c] or 'none'}"
            was, now = waves[c], new_waves[c]
            if (was is None) != (now is None) or (was is not None and abs(was - now) >= 1):
                m.setChannelExcitationWavelength(None if now is None else Length(Double(now), UNITS.NANOMETER), s, c)
                changes[f"Channel[{c}].ExcitationWavelength(corrected)"] = f"{was or 'none'} -> {now or 'none'} nm"
                channel = m.getRoot().getImage(s).getPixels().getChannel(c)
                laser = channel.getLightSourceSettings()
                if laser is not None:
                    channel.setLightSourceSettings(None)
                    part = laser.getAttenuation()
                    changes[f"Channel[{c}].LightSourceSettings(removed)"] = (
                        f"{jstr(laser.getID())}" + ("" if part is None else f", attenuation {float(part.getValue()):g}"))
        return changes

    # --- context manager -------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self.reader.close()
        except Exception:
            pass

    # --- metadata ----------------------------------------------------------
    def format_name(self) -> str:
        return str(self.reader.getFormat())

    def used_files(self) -> list:
        """Every file on disk the reader needed (e.g. .vsi + all .ets)."""
        return sorted(str(f) for f in self.reader.getUsedFiles(False))

    def second_decode_facts(self) -> dict:
        """What the second decode of an .oir or a .czi needs beside the planes (lmproc.second_decode.source_facts), read once:
        a file can have hundreds of series."""
        if self._second_decode_facts is None:
            from .second_decode import source_facts
            self._second_decode_facts = source_facts(self, os.path.splitext(str(self.path))[1])
        return self._second_decode_facts

    def global_metadata(self) -> dict:
        return {str(k): str(v) for k, v in dict(self.reader.getGlobalMetadata()).items()}

    def series_metadata(self, s: int) -> dict:
        self.reader.setSeries(s)
        return {str(k): str(v) for k, v in dict(self.reader.getSeriesMetadata()).items()}

    def series_info(self, s: int) -> dict:
        r, m = self.reader, self.meta
        r.setSeries(s)
        r.setResolution(0)
        from loci.formats import FormatTools
        nC = int(m.getChannelCount(s)) if m.getImageCount() > s else int(r.getSizeC())
        acq = m.getImageAcquisitionDate(s)
        return {
            "series": s,
            "name": jstr(m.getImageName(s)),
            "size_x": int(r.getSizeX()), "size_y": int(r.getSizeY()),
            "size_z": int(r.getSizeZ()), "size_c": int(r.getSizeC()),
            "size_t": int(r.getSizeT()),
            "image_count": int(r.getImageCount()),
            "rgb_channel_count": int(r.getRGBChannelCount()),
            "is_rgb": bool(r.isRGB()), "interleaved": bool(r.isInterleaved()),
            "little_endian": bool(r.isLittleEndian()),
            "dimension_order": str(r.getDimensionOrder()),
            "pixel_type": str(FormatTools.getPixelTypeString(r.getPixelType())),
            "bits_per_pixel": int(r.getBitsPerPixel()),
            "resolution_count": int(r.getResolutionCount()),
            "physical_size_x_um": length_um(m.getPixelsPhysicalSizeX(s)),
            "physical_size_y_um": length_um(m.getPixelsPhysicalSizeY(s)),
            "physical_size_z_um": length_um(m.getPixelsPhysicalSizeZ(s)),
            "ome_channel_names": [jstr(m.getChannelName(s, c)) for c in range(nC)],
            "acquisition_date": jstr(acq.getValue()) if acq is not None else None,
        }

    def pixel_facts(self, s: int) -> dict:
        """Facts of the OME Pixels element of series `s` beyond sizes and names (compared by the read-backs since
        after 1.1.0; lmproc.verify): dimension_order and significant_bits as the metadata hold them;
        time_increment_s, the time increment in seconds (None if absent or in a unit without a length in seconds);
        units, the unit symbol of each physical size ("x", "y", "z") and of the time increment ("t"), None where
        there is no value. Values come from the metadata, so for a written OME-TIFF they are what its OME-XML
        says."""
        m = self.meta
        from ome.units import UNITS

        def _sym(q):
            return None if q is None else jstr(q.unit().getSymbol())

        sb = m.getPixelsSignificantBits(s)
        ti = m.getPixelsTimeIncrement(s)
        t_s = None
        if ti is not None:
            try:
                v = ti.value(UNITS.SECOND)
                t_s = None if v is None else float(v.doubleValue())
            except Exception:
                t_s = None
        do = m.getPixelsDimensionOrder(s)
        return {"dimension_order": None if do is None else str(do.getValue()),
                "significant_bits": None if sb is None else int(sb.getValue()),
                "time_increment_s": t_s,
                "units": {"x": _sym(m.getPixelsPhysicalSizeX(s)), "y": _sym(m.getPixelsPhysicalSizeY(s)),
                          "z": _sym(m.getPixelsPhysicalSizeZ(s)), "t": _sym(ti)}}

    def zct(self, s: int, i: int):
        """Plane index -> (z, c, t) for the current series."""
        self.reader.setSeries(s)
        z, c, t = self.reader.getZCTCoords(i)
        return int(z), int(c), int(t)

    def plane_index(self, s: int, z: int, c: int, t: int) -> int:
        self.reader.setSeries(s)
        return int(self.reader.getIndex(z, c, t))

    # --- pixels --------------------------------------------------------------
    def read_plane(self, s: int, i: int, x: int = 0, y: int = 0,
                   w: int | None = None, h: int | None = None) -> np.ndarray:
        """
        Return plane/tile `i` of series `s` as a numpy array, native byte
        order, shape (h, w) or (h, w, samples) for RGB. The raw bytes from
        Bio-Formats are reinterpreted, never rescaled.
        """
        r = self.reader
        r.setSeries(s)
        r.setResolution(0)
        w = int(r.getSizeX()) if w is None else w
        h = int(r.getSizeY()) if h is None else h
        buf = bytes(r.openBytes(i, x, y, w, h))
        dt = np.dtype(_PIXEL_TYPES[int(r.getPixelType())])
        dt = dt.newbyteorder("<" if r.isLittleEndian() else ">")
        a = np.frombuffer(buf, dtype=dt)
        spp = int(r.getRGBChannelCount())
        if spp > 1:
            a = a.reshape((h, w, spp)) if r.isInterleaved() else \
                a.reshape((spp, h, w)).transpose(1, 2, 0)
        else:
            a = a.reshape((h, w))
        return a.astype(a.dtype.newbyteorder("="), copy=False)

    def raw_bytes(self, s: int, i: int, x=0, y=0, w=None, h=None) -> bytes:
        """Undecoded byte buffer exactly as Bio-Formats returns it (for writing)."""
        r = self.reader
        r.setSeries(s)
        r.setResolution(0)
        w = int(r.getSizeX()) if w is None else w
        h = int(r.getSizeY()) if h is None else h
        return r.openBytes(i, x, y, w, h)
