# Installing ImProc 1.4.2

ImProc is distributed as one Python distribution, **`improc-microscopy`**, which provides the import packages
`lmproc` (with `lmproc.qc` and `lmproc.tools`) and `emproc` (with `emproc.vem` and `emproc.sem`) and three
commands:

| Command | Same as | Arm |
|---|---|---|
| `lmproc` | `python -m lmproc` | LmProc, light microscopy |
| `vemproc` | `python -m emproc.vem` | vEmProc, volume electron microscopy |
| `semproc` | `python -m emproc.sem` | SEmProc, two-dimensional scanning electron microscopy |

`python -m lmproc.qc` (quality control) and `python -m emproc --arms` have no separate console command.

ImProc 1.4.2 is on PyPI as **`improc-microscopy`**, and can also be installed from the GitHub tag `v1.4.2` as shown
below. The PyPI name `improc` belongs to an unrelated project: `pip install improc` does **not** install this software.

There are two routes:

1. **conda (supported, full functionality).** The pinned environments bring Java, which pip cannot install, and one
   command adds Bio-Formats, which neither conda nor pip has at the tested release (see
   [Bio-Formats](#bio-formats-one-command)). Use this route for vendor-file conversion with LmProc.
2. **pip (reduced).** Python packages only, with the configuration templates and the Dragonfly export macro
   inside the package. Enough for SEmProc, vEmProc and `lmproc.qc`. The LmProc pipeline additionally needs a
   Java runtime and the Bio-Formats jar from somewhere else (see
   [Java and Bio-Formats for a pip installation](#java-and-bio-formats-for-a-pip-installation)).

## Which do I need?

| I want to | Route | What to install |
|---|---|---|
| Convert, render and analyse light-microscopy vendor files (`lmproc`: catalog, convert, render, analyse, report), including FLIM | conda | clone at `v1.4.2`, `environment-lmproc.yml` |
| Run LmProc quality control only (`python -m lmproc.qc`) on an existing archive | pip or conda | `improc-microscopy[qc]` |
| Process FIB-SEM volumes and Dragonfly sessions (`vemproc`) | pip or conda | `improc-microscopy[em]`, or `environment-emproc.yml` |
| Process single SEM micrographs (`semproc`) | pip or conda | `improc-microscopy` (no extra), or `environment-emproc.yml` |
| Reproduce a published run exactly | conda | the environment file **and** the lock file of the platform (`environment-<arm>.lock.txt` for 64-bit Windows, `environment-<arm>.linux-64.lock.txt` for 64-bit Linux) |
| Everything | conda | both environment files |

## Route 1: conda (full functionality)

Requires git and conda (Miniforge, Mambaforge or Anaconda). The environments were solved and tested on 64-bit Windows,
and the same files are tested on 64-bit Linux (see [Linux and Slurm clusters](#linux-and-slurm-clusters)).
On Windows with long paths disabled (the default), keep both the conda installation and the clone on a short
path such as `C:\ImProc`: package extraction under deep folders exceeds the 260-character path limit and
`conda env create` fails.

```bat
git clone --branch v1.4.2 --depth 1 https://github.com/reillyperovich/ImProc.git
cd ImProc
conda env create -f environment-lmproc.yml
conda env create -f environment-emproc.yml
conda activate lmproc
python -m lmproc.tools.get_bioformats
```

`environment-lmproc.yml` contains Python 3.12, `openjdk` (the JVM that JPype starts) and every Python package of
`lmproc`, `lmproc.qc` and `lmproc.tools`. `environment-emproc.yml` contains the packages of both EM arms, and needs no
Java and no Bio-Formats. The last line fetches Bio-Formats, once for each new environment.

### Bio-Formats: one command

LmProc reads vendor files with Bio-Formats 9.0.0, one Java file, `bioformats_package.jar` (52 MB). Up to ImProc 1.4.2 the
conda package `bftools` brought Bio-Formats 8.0.0. On 2026-12-25 the conda channels bioconda and ome had no release after
8.1.1, and those have
faults that 9.0.0 does not (UPGRADING, entry 59), so ImProc has a command for it:

```bat
python -m lmproc.tools.get_bioformats
```

It works in the same way on Windows, Linux and macOS, in a conda environment and in a Python virtual environment, and does this:

1. It fetches the file from the release page of its authors, the Open Microscopy Environment:
   `https://github.com/ome/bioformats/releases/download/v9.0.0/bioformats_package.jar`.
2. It compares the size (52,385,751 bytes) and the SHA-256 with those that are fixed in `lmproc/bf.py`:
   `3bcb9913d433d1afe7c5b4954ab709d2f323f2f605982d30987d017e73a6e4fb`. A file that differs in one byte is not installed, and
   the command ends with exit code 1.
3. It puts the file into the environment that runs it, at `share/bioformats-9.0.0/bioformats_package.jar`, where LmProc looks
   first. When the right file is there already, nothing is fetched.

| I want to | Command |
|---|---|
| See which file a run would use, and whether it is the tested one | `python -m lmproc.tools.get_bioformats --check` |
| Install on a computer without the internet, from a copy that was fetched elsewhere | `python -m lmproc.tools.get_bioformats --from-file <the jar>` |
| Use an environment that I cannot write to | `python -m lmproc.tools.get_bioformats --to <folder>`; the command prints how to set `LMPROC_BF_JAR` |

Every run records the version and the SHA-256 of the file that it used (`bioformats`, `bioformats_jar`,
`bioformats_jar_sha256` under `versions` in `run_config.used.yaml`), and prints a `WARNING` when it is not the tested file. Such
a run is not refused, so another release can be tried on purpose with `LMPROC_BF_JAR`. With another release, an Imaris `.ims`
series is accepted only when the second decoder compared it (UPGRADING, entry 60).

### Run the arms

Always activate the environment, or start each command with `micromamba run -n lmproc` or `conda run -n lmproc` (`emproc` for the EM arms), also in a scheduled
task or from an editor. On Windows, the steps `analyse` of LmProc and SEmProc end without a message, with the exit code 3228369023 (0xC06D007F), when
`python.exe` is started by its path from an environment that is not activated (known issue 123).

Then either run the arms from the repository root:

```bat
conda activate lmproc
python -m lmproc --config <your pipeline.yaml> --steps catalog,convert,render,analyse,report
```

or, inside the activated environment, also register the package and its commands without letting pip change
any conda package:

```bat
conda activate lmproc
python -m pip install --no-deps -e .
lmproc --help
```

`--no-deps` keeps the versions pinned by conda; `-e` (editable) keeps the code, the templates and the
parameter blocks in the clone, so that an edit there takes effect without reinstalling. If the environment variable `PYTHONSAFEPATH` is set, `python -m ...` run from the
repository root does not find the packages; either set `PYTHONPATH` to the repository root or use the editable
install above.

## Route 2: pip (reduced)

Requires Python 3.12 or newer (only 3.12 is tested) and, for the `git+` form, git on the PATH. Use a fresh virtual
environment or conda environment.

The exact line for this release, with every extra:

```bat
python -m pip install "improc-microscopy[all] @ git+https://github.com/reillyperovich/ImProc.git@v1.4.2"
```

Without git, the same tag as an archive:

```bat
python -m pip install "improc-microscopy[all] @ https://github.com/reillyperovich/ImProc/archive/refs/tags/v1.4.2.zip"
```

From PyPI (the distribution `improc-microscopy`), no git is needed and pip chooses the newest release:

```bat
python -m pip install "improc-microscopy[all]"
```

Replace `[all]` with the extras you need, for example `[em]` or `[qc,flim]`, or leave it out for the core only.

The configuration templates, the LmProc analysis and FLIM parameter blocks and the Dragonfly export macro are
installed with the package. Copy the template of the arm you use to a folder of your own, outside the
installation, and fill in every `<placeholder>`:

```bat
python -m improc templates --list
python -m improc templates lmproc --out <your folder>\lmproc_run.yaml
lmproc --config <your folder>\lmproc_run.yaml --steps catalog
```

The names are `lmproc`, `lmproc-qc`, `vemproc`, `semproc`, `lmproc-analysis`, `lmproc-flim` and `dragonfly-macro`.
A copy never replaces an existing file and is refused inside the installation folder. To change the code or the
templates themselves, install from a clone in editable mode instead; the clone's own files are then used:

```bat
git clone --branch v1.4.2 --depth 1 https://github.com/reillyperovich/ImProc.git
cd ImProc
python -m pip install -e ".[all]"
```

### Extras

The core (`pip install improc-microscopy`) installs numpy, pandas, PyYAML, tifffile, Pillow, matplotlib, liffile
and pypdf. That is enough to import every package, print the help of every command and run SEmProc completely.

| Extra | Adds | Needed for |
|---|---|---|
| `bioformats` | JPype1, imagecodecs, zarr, nd2 (which brings dask, ome-types and pydantic), h5py, hdf5plugin, czifile, oiffile, oirfile | LmProc `catalog`/`convert` and every `lmproc` run (the command starts the JVM with Bio-Formats for each run). **Also needs a JVM and `bioformats_package.jar`, which pip cannot install.** |
| `flim` | phasorpy (which brings xarray and scikit-learn), scipy | LmProc FLIM analysis (fits, phasors). PTU raw exports also need `ptufile` (optional, tested with one public export, not included). |
| `qc` | scipy, requests | `python -m lmproc.qc` steps intensity-metrics and flim-flags (scipy); `references --online` (requests) |
| `em` | scipy, scikit-image, zstandard | vEmProc truez, morpho and traced (scipy), morpho and mesh (scikit-image), decoding of Dragonfly sessions in session-read, export-compare, morpho, traced and mesh (zstandard). vEmProc inventory, mrc, session-index and versions need only the core. |
| `all` | all of the above | everything that pip can supply; also what the test suites import |

### Java and Bio-Formats for a pip installation

LmProc looks for the jar and the JVM in this order (see `lmproc/bf.py`):

1. The environment variables `LMPROC_BF_JAR` (path to `bioformats_package.jar`) and `LMPROC_JVM` (path to the JVM
   library, `jvm.dll`, `libjvm.so` or `libjvm.dylib`). A variable that is set but names no file stops the command
   with an error (exit code 2, nothing run); it is never passed over.
2. Fixed places inside the environment of the Python that runs ImProc (`sys.prefix`), nowhere else, in this
   order; the first that exists is used.
   - Jar: `share/bioformats-9.0.0/bioformats_package.jar`, where `python -m lmproc.tools.get_bioformats` puts the tested
     file. Then the places of an environment that was made for ImProc 1.4.2 or earlier: `bin/bioformats_package.jar` (where
     every bioconda build of `bftools` puts it, on Windows too), `Library/bin/bioformats_package.jar` and
     `share/bftools*/bioformats_package.jar`. A run with a jar of these places prints a `WARNING`, because it is another
     release than the tested one.
   - JVM, as conda-forge's `openjdk` installs it: `Library/lib/jvm/bin/server/jvm.dll` (Windows),
     `lib/jvm/lib/server/libjvm.so` (Linux) and `lib/jvm/lib/server/libjvm.dylib` (macOS); then the places of
     `openjdk` builds made before July 2022, which put the JDK into the environment itself:
     `Library/bin/server/jvm.dll`, `lib/server/libjvm.so` and `lib/server/libjvm.dylib`.
3. For the JVM only: JPype's default JVM (`JAVA_HOME`, then the system's Java), unless it lies inside another conda
   environment. Activating a conda environment that has `openjdk` sets `JAVA_HOME` to that environment's Java, so
   that Java is refused, with a message that names it, when ImProc runs from a different environment; set
   `LMPROC_JVM` to use it anyway. The same holds when `JAVA_HOME` is a symbolic link into another environment.
   A Java outside every conda environment (a system Java, or a `JAVA_HOME` outside every environment) is used, so
   that an installation with pip and the system's Java runs without further settings, but not silently: when the
   JVM starts, one line on standard error ("lmproc: note: no JVM in the environment that runs Python ...") names
   the JVM library and `JAVA_HOME`, and the run records `jvm_found_by: jpype default`. Set `LMPROC_JVM` to that
   library to choose it yourself; the line is then not printed.

The activated conda environment (`CONDA_PREFIX`), the installation a virtual environment was made from, and the
folders around the interpreter are not searched, so the jar or JVM of another environment is used only when
`LMPROC_BF_JAR` or `LMPROC_JVM` names it ([KNOWN_ISSUES.md](../KNOWN_ISSUES.md), entry 36; ImProc up to 1.2.0
searched them). What a run used is recorded under `versions` in its `run_config.used.yaml`: `bioformats_jar` and
`bioformats` (the jar and its Bio-Formats version), `jvm` (the JVM library given to JPype), `jvm_found_by` (the
step above that found it: `LMPROC_JVM`, `sys.prefix` or `jpype default`), and `java` and `java_home` (the version
and home folder of the Java that ran). The simplest way to provide both is to install them
into the same conda environment as ImProc:

```bat
conda install -c conda-forge openjdk=17
python -m lmproc.tools.get_bioformats
```

In a Python virtual environment without conda, install a Java runtime, version 11 or later (17 is the tested one), and run the
second line.

The versions recorded in a run report (Bio-Formats, Java, every Python package) decide how a vendor file was
decoded. For results that must be reproduced, use Route 1 with the lock file.

The environment files pin the packages that ImProc imports, not their dependencies. A fresh build therefore gets the
newest compatible dependencies, which can be newer than those in the lock file (on 2026-12-06 there were six such
packages, with other patch or minor versions).
The lock file records the environment in which the tests were run; compare it with `conda list` when a result must
match a published run exactly. The lock files `environment-lmproc.lock.txt` and `environment-emproc.lock.txt` are for
64-bit Windows (`win-64`). For 64-bit Linux, `environment-lmproc.linux-64.lock.txt` and
`environment-emproc.linux-64.lock.txt` are explicit lock files: `conda create --name lmproc --file
environment-lmproc.linux-64.lock.txt` (or `micromamba create`) installs exactly the conda packages listed, then the
`pip install --no-deps ...` line in the header of the lmproc file adds the packages that pip installed, and
`python -m lmproc.tools.get_bioformats` adds Bio-Formats, checked by its SHA-256.

On Windows, cut the lock file in two at its line `# pip`: the conda packages above it into `conda.txt`, the packages below it
into `pip.txt` (the file of emproc has no second part). Then:

```bat
conda create --name lmproc --override-channels --channel conda-forge --channel bioconda --file conda.txt
conda activate lmproc
python -m pip install --no-deps -r pip.txt
```

(Tried on 2026-12-30 as a dry run of micromamba and pip for `win-64`: exactly the 128 conda packages of lmproc and the 117 of
emproc were chosen, and every pip package was found.)

## Known limits of a plain pip install

These apply to a **non-editable** installation (a wheel, or `pip install` from a `git+` or archive URL), in
which the packages live in `site-packages` with no repository next to them. Route 1 and the editable install
of Route 2 do not have them.

1. **The refusal of output folders "inside the code repository"** refers to the installation folder
   (`site-packages`), not to any clone you may also have.
2. **The installed templates and parameter blocks are read-only copies.** LmProc reads its template (the list of
   keys a configuration may hold) and the analysis parameter block from the installed copy; set your own values
   in your configuration file (key `analysis`), not by editing files under `site-packages`, which the next
   installation replaces.
3. **Tests, documentation and figures are not installed.** They are in the repository; the source archive holds the text of the
   documentation, too.

In ImProc 1.0.0 a plain pip installation could not start a pipeline, because the templates were not in the
package; the route above needs 1.0.1 or later.

## Check the installation

After a pip installation (Route 2, plain or editable), from any folder outside the repository:

```bat
python -c "import lmproc, emproc, improc; print(lmproc.__version__, emproc.__version__, improc.__version__)"
lmproc --help
vemproc --help
semproc --help
lmproc --version
vemproc --version
semproc --version
python -m lmproc --help
python -m emproc.vem --help
python -m emproc.sem --help
python -m emproc --arms
python -m lmproc.qc --list-steps
python -m improc provenance --show
python -m improc templates --list
```

Each command exits with code 0. The version printed is `1.4.2`.

The same checks, and more (every template found in the installed package and copied unchanged, an unfilled
LmProc template refused for its placeholders, the analysis parameters read from the installed block, and the quick
start `python -m improc quickstart` for every arm the installation can run), are made by one script of the
repository. It is for a plain installation: after an editable one, which uses the files of the clone, it prints FAIL for
them. Run it with the Python of the environment that holds the installation, from a folder outside any clone:

```bat
python <clone>\tools\check_install.py --repo <clone>
```

It prints PASS or FAIL per check, or SKIP for an arm of the quick start that the installation cannot run (LmProc
where no Java runtime and no Bio-Formats jar are found, as after a pip installation), and exits 0 when every check
passed. Git for Windows gives the text files of a clone CRLF line ends unless `core.autocrlf` is changed; the release has LF.
Since 1.4.0 the script takes them as LF and says so. Up to 1.3.1 it printed FAIL for the seven templates of such a clone,
although the installation was right; make the clone with `git clone -c core.autocrlf=false` for these versions. The
continuous integration of the repository runs it on a new installation of the wheel for every pull request.

## Linux and Slurm clusters

The conda route works on 64-bit Linux with the same environment files. The lock files `environment-<arm>.lock.txt`
are Windows-specific; `environment-<arm>.linux-64.lock.txt` record Linux environments in which the suites passed
(records of tested environments, usable with `conda create --file`). On a cluster, build the environments where there is internet access (usually a
login node) and run the arms in batch jobs on compute nodes, which often have none: ImProc downloads nothing at
run time. The JVM comes with `environment-lmproc.yml`; fetch Bio-Formats on the login node too, as shown below.

```bash
# once, on a node with internet access (micromamba shown; conda or mamba take the same arguments)
git clone --branch v1.4.2 --depth 1 https://github.com/reillyperovich/ImProc.git <code-dir>/ImProc
cd <code-dir>/ImProc
micromamba create -y -n lmproc -f environment-lmproc.yml
micromamba create -y -n emproc -f environment-emproc.yml
micromamba run -n lmproc python -m lmproc.tools.get_bioformats
micromamba run -n lmproc python -m pip install --no-deps -e .
micromamba run -n emproc python -m pip install --no-deps -e .
```

A batch job then runs one arm with a configuration file kept outside the clone, with `work_dir` and the output
folders on storage that compute nodes can write:

```bash
#!/bin/bash
#SBATCH --account=<your-allocation>
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=04:00:00
#SBATCH --output=improc-%j.out
ENV=<env-root>/envs/lmproc          # micromamba: ~/micromamba/envs/lmproc unless you chose another root
export PYTHONPYCACHEPREFIX="${TMPDIR:-/tmp}/improc-pycache"   # see the notes below
cd <code-dir>/ImProc
echo "commit: $(git rev-parse HEAD)  host: $(hostname)  start: $(date -Is)"
CONDA_PREFIX="$ENV" PATH="$ENV/bin:$PATH" "$ENV/bin/lmproc" --config <your-folder>/lmproc_run.yaml --steps catalog
```

Notes:

- Some clusters refuse jobs submitted from home directories. Submit from a scratch or project folder
  (`sbatch --chdir=<scratch-folder> job.sh`).
- Some clusters mount home directories read-only on compute nodes. Keep `work_dir` and every output folder on
  writable storage, and keep the clone's bytecode cache off it with `PYTHONPYCACHEPREFIX` (one test,
  `test_every_module_compiles`, writes bytecode and fails without it).
- In batch jobs, call the environment's own programs (`<env>/bin/python`, `<env>/bin/lmproc`) rather than
  `micromamba run` or `conda run`: these lock a file in the home cache folder, which fails where home is read-only.
  LmProc takes the JVM and the Bio-Formats jar from the environment whose Python runs (`$ENV/bin/python`, or
  `$ENV/bin/lmproc`, which starts it); `CONDA_PREFIX` is not searched. Setting it as above does no harm, and
  ImProc 1.2.0 and earlier also looked there.
- Size memory from the data: a vEmProc `session-read` of a session with about 0.66 billion label voxels needed
  about 14.3 GiB up to 1.4.2, and less since 1.5 ([RUNNING.md](../RUNNING.md)). ImProc uses no GPU.
- Python environments that keep pip packages outside `site-packages` (on a separate path added only to the
  interpreter that the tool itself starts) hide them from the subprocesses that some tests start with
  `PYTHONPATH` set to the repository root; build the environment with conda, mamba or micromamba as above.
- The test suites run unchanged on Linux (continuous integration runs them on Linux, Windows and macOS); run them once in
  a batch job on a compute node before the first real run, the same way:
  `CONDA_PREFIX="$ENV" PATH="$ENV/bin:$PATH" "$ENV/bin/python" -m unittest discover -s tests/lmproc`.

## Running the tests

The tests are in the repository, not in the installed package. From the root of a clone, in the environment of
the arm:

```bat
python -m unittest discover -s tests/emproc -t . -v
python -m unittest discover -s tests/lmproc -v
python -m unittest discover -s tests/improc -t . -v
python -m unittest discover -s tests/tools -t . -v
```

`python tools/run_tests.py tests/lmproc` runs the tests of LmProc with up to four test files at a time, in less time: 13 minutes instead of 34 on a computer with four cores.

The test modules put the repository root first on `sys.path` and start their subprocesses with `PYTHONPATH` set
to it, so inside a clone they always test the clone's source, even when a copy is installed. To test an
installed copy instead, copy `tests/`, `config/`, `macros/`, `docs/` and `tools/` (but not `improc/`, `lmproc/` or
`emproc/`) to an empty folder and run the same commands there. In that layout some tests fail, because a few
tests read the package source files from the repository folder. To check an installation, use
`tools/check_install.py` (above) instead.

## Building the wheel and source archive yourself

```bat
python -m pip install build
python -m build
```

This writes `dist/improc_microscopy-1.4.2-py3-none-any.whl` and `dist/improc_microscopy-1.4.2.tar.gz`. The wheel
holds only `improc/`, `lmproc/` and `emproc/` (with the README files and the reference tables of `lmproc.qc`), and
inside `improc/` a copy of `config/` (as `improc/_config/`) and of the Dragonfly export macro with its README (as
`improc/_macros/`). The source archive also holds the licence and citation files, the documentation text, the conda environment files and the
configuration templates; it holds no tests and no figures. If the isolated build environment cannot be created
(for example, no network access), install `setuptools>=77` and `wheel` and run `python -m build --no-isolation`.

## Uninstalling

```bat
python -m pip uninstall improc-microscopy
```

Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
