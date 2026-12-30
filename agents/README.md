# House rules for automated coding agents

These rules apply to any automated coding agent (and to any person) changing code or documentation in this
repository. Read `README.md` and `RUNNING.md` first; instrument and format notes are in `docs/INSTRUMENTS.md`.
Notes that only concern one particular agent product live in a sub-folder of `agents/` named after it; nothing
outside such a sub-folder names an agent product or its vendor.

## 1. Neutrality: the rule that defines this repository

ImProc is a **generic** image-processing library. Nothing here may point to a specific research project,
institution or site, on any branch, in code, comments, docs, file names, test data or commit messages. That
excludes:

- names of universities, institutes, imaging facilities, laboratories, research groups or cities, and their web
  addresses, rooms, machines or compute systems;
- names of research projects, and the study organisms, tissues, samples, constructs or treatments of a particular
  study;
- data locations, folder names, raw file names, dataset identifiers, results or figures from a study;
- names of other repositories, papers in preparation, chapters, or anyone's allocation codes and accounts.

Allowed and wanted: vendor, instrument-model and software names where the code depends on them (for example Zeiss
Crossbeam, SmartSEM, Hitachi SU, Leica Stellaris, LAS X, Evident IXplore, cellSens, Dragonfly, Bio-Formats); how
those instruments, their software and file formats work; credit to the author. Use placeholders for anything site-
or user-specific (`<data-root>`, `<iana-time-zone>`, `<your-allocation>`), and synthetic or openly published, cited
data for examples and tests.

If you move code here from elsewhere, remove such pointers on the way, and record where the code came from in the
source's own records, not here. Before merging a pull request, a maintainer runs
`python tools/check_private_refs.py --denylist <term list kept outside this repository>`; contributors without the
term list cannot run it. The term list is itself a pointer: never commit it. A hit of the built-in checks
(absolute path, e-mail address) that has been read and is not a pointer is recorded in
`tools/private_refs_reviewed.txt` (path, reason and a hash of the line; see the header of the tool). Reviewed hits of
the term list are kept with the term list, not here: a list of the lines that hold a private term is itself a pointer.

## 2. Tests are required

- Every module states purpose, inputs, outputs and parameters, and has unit tests that run offline on synthetic data
  that the tests generate themselves. No microscope data are needed or committed.
- Run the tests before every pull request, from the repository root:
  `python -m unittest discover -s tests/lmproc`, `python -m unittest discover -s tests/emproc -t .` and
  `python -m unittest discover -s tests/tools -t .` and `python -m unittest discover -s tests/improc -t .` (a single `discover -s tests` does not collect
  `tests/lmproc`, which is not a package). `python tools/run_tests.py tests/lmproc` runs the same tests, several files at a time.
  Each arm runs in its own pinned environment (`environment-lmproc.yml`, `environment-emproc.yml`). The LmProc
  environment needs `python -m lmproc.tools.get_bioformats` once; without it a part of the
  tests that read files skips and others fail, so a run without Bio-Formats says nothing about a change.
- Never weaken or delete a test to make it pass. A test that checks pixel hashes or a lossless round trip must keep
  passing unchanged. If a behaviour changes on purpose, rewrite the test to assert the new behaviour and record the
  change in `CHANGELOG.md`.
- Pin the environment when code lands, one environment per arm: `environment-<arm>.yml` (every directly imported
  package at an exact version) plus the exact lock file `environment-<arm>.lock.txt` (every package and build of the
  environment in which the tests last passed). Nothing assumes one environment runs both arms.

## 3. Outputs are never written inside the repository

- Everything data-specific is configuration. Copy the arm's template (`config/lmproc/pipeline.example.yaml`,
  `config/lmproc/qc/qc.example.yaml`, `config/emproc/vem/pipeline.example.yaml`,
  `config/emproc/sem/pipeline.example.yaml`) to a folder outside the repository and fill it in there. A study's own
  vocabulary (organism codes, label prefixes, reference classes, seeds, treatment-to-reference rules, report notes)
  belongs in that copy, never in code or templates here.
- Steps open sources read-only and write only under the configured output folders (`work_dir`, `output_root`,
  `config_dir`). The command lines refuse an output folder inside the repository and any unfilled placeholder; keep
  it that way in new code.
- Validation on real data is done outside this repository. Only the generic conclusion (for example "tested on
  container formats X and Y") is recorded here, in the arm's `HANDOVER.md`.

## 4. Other standing rules

1. **No data, no secrets.** No image or volume data and no credentials in git.
2. **Pull requests only.** No direct pushes to `main`. An agent does not merge its own pull request; the maintainer
   reviews and merges.
3. **Never delete.** Superseded files move to `_superseded/` with a note.
4. **No invented facts.** Unconfirmed instrument or machine details are written `TODO`.
5. **Interfaces are documented.** Algorithms, defaults, output file names and table columns are part of the
   interface: a change to any of them is recorded in `CHANGELOG.md` with the reason, and in the arm's `WORKFLOW.md`
   or methods documents.
6. **Licence.** The code is under the Apache License, Version 2.0 (`LICENSE`). Code from other parties keeps its own
   terms and is listed with them.

## 5. Per arm

### lmproc (light microscopy)

- Run and test from the repository root: `python -m unittest discover -s tests/lmproc`, `python -m lmproc --help` and
  `python -m lmproc.qc --list-steps`. Environment: `environment-lmproc.yml` with the exact list in
  `environment-lmproc.lock.txt`, and then `python -m lmproc.tools.get_bioformats` once, which fetches Bio-Formats.
- State, known gaps and roadmap: `docs/lmproc/HANDOVER.md`. What each step does and writes: `docs/lmproc/WORKFLOW.md`;
  methods: `docs/lmproc/ANALYSIS_METHODS.md`, `docs/lmproc/FLIM_METHODS.md`, `docs/lmproc/qc/METHODS.md`; QC inputs:
  `docs/lmproc/qc/INPUT_SCHEMA.md`.

### emproc (electron microscopy)

- Two sub-arms: vEmProc (`emproc/vem/`, `python -m emproc.vem`) and SEmProc (`emproc/sem/`, `python -m emproc.sem`).
  `emproc/__init__.py` holds only the version (`__version__`, also as `version`) and imports no sub-arm.
  `python -m emproc --arms` lists them; `python -m emproc <options>` is a deprecated alias of `python -m emproc.vem`. Each sub-arm keeps its own
  `config/emproc/<arm>/`, `docs/emproc/<arm>/` and `tests/emproc/<arm>/` (with an `__init__.py`, so that test modules
  of the two arms never share a dotted name).
- vEmProc: `python -m unittest discover -s tests/emproc/vem -t .` and `python -m emproc.vem --list-steps`. The
  Dragonfly export macro stays in `macros/emproc/`. State and roadmap: `docs/emproc/vem/HANDOVER.md`; steps:
  `docs/emproc/vem/WORKFLOW.md`.
- SEmProc: `python -m unittest discover -s tests/emproc/sem -t .` and `python -m emproc.sem --list-steps`; template
  `config/emproc/sem/pipeline.example.yaml`; steps and data-bar rules: `docs/emproc/sem/WORKFLOW.md`; state and TODO
  assumptions: `docs/emproc/sem/HANDOVER.md`. Vendor sidecar files are parsed line by line (split at the first `=`),
  never with a multi-line regular expression. OME-XML is written as UTF-8 with literal characters (a numeric
  character reference in a unit attribute makes Bio-Formats ignore the OME-XML).

## 6. Interpreters that set safe-path mode

If `PYTHONSAFEPATH` is set (or Python runs with `-P`), the current folder is not searched for packages and
`python -m lmproc` / `python -m emproc.vem` report "No module named ...". Set `PYTHONPATH` to the repository root
(`$env:PYTHONPATH = (Get-Location).Path` in PowerShell, `set PYTHONPATH=%CD%` in cmd).
