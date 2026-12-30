# vEmProc (emproc.vem): volume-electron-microscopy arm of emproc

Version 1.5.0.dev0. Readers and checked processing steps for the files that a FIB-SEM slice-and-view run and a Dragonfly
segmentation session leave behind. Tests run offline on synthetic data that they generate themselves.

`python -m emproc` is a deprecated alias of `python -m emproc.vem` (it prints one line on stderr). The
two-dimensional SEM arm is SEmProc
(`emproc/sem/`); `python -m emproc --arms` lists the arms that are installed.

| Planned content of this arm | State |
|---|---|
| Reading FIB-SEM stacks and MRC volumes with their voxel size, which is a per-run value and is never assumed | MRC headers and volumes of modes 0, 1, 2 and 6 in either byte order (since 1.2.0; 1.1.0: 8-bit, little-endian), with an optional cross-check of each header by a second reader (of the same bytes: it finds a fault of the reader, not of the file), and the depth-resampling sidecar: done. Raw slice stacks: not yet |
| An open-source reader for Dragonfly session files, so segmentation results can be regenerated without Dragonfly, and macros that export from Dragonfly | Reader (`CAIFZ` container; since 1.5 the older `ORSZ` and `ORSD`, too): done, and voxel-identical to Dragonfly 2027.1's own export on every stored object of one real session. Export macro: done, run inside Dragonfly 2027.1 |
| Denoising and segmentation evaluation | Protocol written ([DENOISING_EVALUATION.md](../../docs/emproc/vem/DENOISING_EVALUATION.md)); no step implements it yet |
| Morphometrics (volumes, surface areas, contact sites) with stated voxel size | Volumes, connected components and marching-cubes surface areas: done. Contact sites: not yet |

Instrument and format notes: [docs/INSTRUMENTS.md](../../docs/INSTRUMENTS.md).

## What it does

vEmProc reads the files that a focused-ion-beam scanning electron microscope run and a Dragonfly segmentation
session leave behind, checks them, and turns them into open tables and arrays. Each task is a named step.

![vEmProc workflow](../../docs/emproc/vem/figures/workflow.png)

| Step | What it does | Main output |
|---|---|---|
| `inventory` | Lists every file under the source folders; records unreadable folders and duplicate copies | file table, error table |
| `mrc` | Reads MRC headers; flags truncated volumes | header table |
| `truez` | Compares physical and resampled slice spacing of a depth-resampled stack; measures per-slice noise against the blend weight | spacing table, noise tables |
| `session-index` | Lists the objects of a Dragonfly session without decoding voxels | object tables |
| `session-read` | Decodes image channels, regions and label images of a session and validates the decoding | object catalogue, validation table |
| `export-compare` | Compares the decoded objects voxel for voxel with an export made inside Dragonfly | comparison table |
| `morpho` | Voxel counts, volumes and connected components per class and per object | morphometrics tables |
| `traced` | Tells hand-traced slices from interpolated ones in sparsely annotated objects | traced-slice tables |
| `versions` | Lists the distinct saved versions of a session and their container format | version table |
| `mesh` | Compares a surface mesh exported from Dragonfly with the decoded voxels of one label | comparison table |

Full description, guarantees and limits: [docs/emproc/vem/WORKFLOW.md](../../docs/emproc/vem/WORKFLOW.md).
Session file format: [docs/emproc/vem/SESSION_FORMAT.md](../../docs/emproc/vem/SESSION_FORMAT.md).
Protocol for comparing denoising methods: [docs/emproc/vem/DENOISING_EVALUATION.md](../../docs/emproc/vem/DENOISING_EVALUATION.md).
Current state and roadmap: [docs/emproc/vem/HANDOVER.md](../../docs/emproc/vem/HANDOVER.md).

## Install (once per machine)

```bat
conda env create -f environment-emproc.yml
conda activate emproc
python -m unittest discover -s tests/emproc/vem -t . -v
```

The tests use synthetic inputs that they generate themselves; no microscope data are needed. All commands are run
from the repository root. `environment-emproc.yml` pins the packages that vEmProc imports;
`environment-emproc.lock.txt` lists every package and build of the environment in which the tests were last run
(Windows, 64-bit).

If Python is started in safe-path mode (environment variable `PYTHONSAFEPATH` set, or option `-P`), the current folder
is not searched for packages and `python -m emproc.vem` reports "No module named emproc". Set `PYTHONPATH` to the
repository root in that case (`set PYTHONPATH=%CD%` in `cmd`, `$env:PYTHONPATH = (Get-Location).Path` in PowerShell).

## Run

1. Copy `config/emproc/vem/pipeline.example.yaml` to a location **outside this repository** (from a pip installation:
   `python -m improc templates vemproc --out <file>`) and fill in your own paths.
   Source folders are opened read-only; every output goes under `work_dir`.
2. List the steps, then run the ones you need (`vemproc` is the same command when the package is installed with
   pip):
   ```bat
   python -m emproc.vem --list-steps
   python -m emproc.vem --config <your pipeline.yaml> --steps inventory,mrc,session-index
   python -m emproc.vem --config <your pipeline.yaml> --steps all
   ```
   With `--steps all`, a step whose configuration section is absent is skipped with a message; a step named
   explicitly in `--steps` whose section is absent is a configuration error (exit code 2, nothing runs). A misspelt
   section or key, a placeholder
   left in the section of a step that is to run, or a `work_dir` inside the repository stops the run before any step starts.
3. Read the exit code: 0 = every step that ran succeeded and at least one step ran; 1 = at least one step failed,
   a check compared nothing (`NOT VERIFIED`; the other steps still ran), or no step ran; 2 = wrong command line or configuration. Each step
   writes its tables to `<work_dir>/<step name with underscores>/` (file names: `docs/emproc/vem/WORKFLOW.md`,
   section 4), with `improc_manifest.json` listing each file and its SHA-256 (`docs/PROVENANCE.md`).
4. Memory: a session whose label images have about 0.66 billion voxels needed about 14.3 GiB up to 1.4.2 (`session-read`,
   `morpho`, `traced`); 1.5 needs less.

## Before every pull request

```bat
python -m unittest discover -s tests/emproc -t .
python -m unittest discover -s tests/improc -t .
python -m unittest discover -s tests/tools -t .
```

Maintainers also run the private-reference check (see `RUNNING.md`, "Before every pull request").

Credit: Reilly Perovich (https://orcid.org/0009-0002-2767-9060).
