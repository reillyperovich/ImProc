# SEmProc (`emproc.sem`) — two-dimensional SEM micrographs

SEmProc is the 2-D scanning-electron-microscopy arm of ImProc's `emproc` package (the volume /
FIB-SEM arm is vEmProc, `emproc.vem`). It reads single micrographs written by Zeiss SmartSEM
(TIFF tag 34118, CZ_SEM) and by Hitachi SU-series software (image plus a `[SemImageFile]`
sidecar), and

1. catalogues them (vendor by signature, SHA-256 duplicates, Hitachi annotated/`_raw` twins,
   every vendor key, normalised core fields, burned-in data bars);
2. converts each one losslessly to OME-TIFF with the physical pixel size and all vendor keys,
   checked by reading it back;
3. renders PNGs with a scale bar computed from the metadata;
4. measures generic image-quality descriptors;
5. writes a report with a generated methods paragraph.

![SEmProc workflow](figures/workflow.png)

The figure is drawn by `python docs/emproc/sem/make_workflow_figure.py` (PNG and SVG, text kept as text).

What each step does, writes and guarantees: [WORKFLOW.md](WORKFLOW.md). State, gaps and roadmap:
[HANDOVER.md](HANDOVER.md).

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060

## Install

SEmProc needs Python ≥ 3.12 with numpy, pyyaml, tifffile and, for the second reading of every converted file, Pillow (the
pinned versions are those of `environment-emproc.yml` / `environment-emproc.lock.txt` at the repository root). Without
Pillow it runs, reads no JPEG or BMP, and says that the files were not read with a second reader. PNG files and the scale-bar font are written by
SEmProc itself.

```
conda env create -f environment-emproc.yml
conda activate emproc
```

## Run

Always from the repository root.

```
python -m emproc.sem --list-steps
```

1. Copy `config/emproc/sem/pipeline.example.yaml` to a folder **outside** the repository (from a pip installation:
   `python -m improc templates semproc --out <file>`).
2. Replace `<data-root>` with the folder(s) holding the micrographs and `<work-dir>` with an empty
   output folder outside the repository and outside every source folder.
3. Run all steps (they always run in the order catalog → convert → render → analyse → report):

```
python -m emproc.sem --config <your copy of pipeline.example.yaml> --steps all
python -m emproc.sem --config <...> --steps catalog,convert
```

Exit codes: `0` every requested step succeeded; `1` at least one item failed (see the
`errors.csv` of each step and `report/summary.md`), `catalog` could not finish, for example because one of its tables is
open in Excel (then no later step runs, the reason is on the screen only, and those two are still of the earlier run), no micrograph was found, `work_dir` holds the catalogue of a version
before 1.5 or made with other settings, and `catalog` was not run (since 1.4.1, with other settings since 1.5), or the run manifest could not be written (since 1.2.0);
`2` command line or configuration refused, or another run is writing to the same `work_dir` (since 1.5; nothing was run).

Sources are only read. Every output is under `work_dir`:

```
<work_dir>/catalog/   files.csv micrographs.csv duplicates.csv twins.csv metadata_long.csv
                      missing_fields.csv databar.csv reader_notes.csv settings.csv errors.csv
<work_dir>/convert/   tif/<id>.ome.tif conversion.csv errors.csv
<work_dir>/render/    png/<id>__valid.png png/<id>__frame.png display_ranges.csv scale_bars.csv errors.csv
<work_dir>/analyse/   analysis/<id>__hist.csv image_quality.csv errors.csv
<work_dir>/report/    summary.md METHODS_sem.md acquisition_table.csv run_info.json
<work_dir>/           improc_manifest.json (the files this run wrote, with SHA-256; docs/PROVENANCE.md)
```

## Tests

Offline, on synthetic files only (generated in temporary folders by `emproc/sem/synthetic.py`, in the package since 1.2.0 so that the quick start needs no clone):

```
python -m unittest discover -s tests/emproc/sem -t . -v
```

The same tests are also collected by `python -m unittest discover -s tests/emproc`.

Optional Bio-Formats check (needs Java; skipped otherwise): set `EMPROC_SEM_SHOWINF` to
a small launcher of Bio-Formats (WORKFLOW.md gives it for Windows and for Linux) before running the tests;
`test_sem_ometiff.TestBioFormatsOptional` then requires that Bio-Formats opens SEmProc's
OME-TIFFs as OME-TIFF. See WORKFLOW.md (convert) for the acceptance criterion.

Note for sandboxed interpreters that set `PYTHONSAFEPATH=1` (the current folder is then not put
on `sys.path`): run with `PYTHONPATH=<repository root>`, or unset `PYTHONSAFEPATH`. The tests that
start a separate interpreter set `PYTHONPATH` themselves.
