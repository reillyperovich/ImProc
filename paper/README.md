# paper/: demonstration and figures for the ImProc manuscript

Scripts behind the manuscript that describes ImProc 1.1.0 (archived release:
<https://doi.org/10.5281/zenodo.24947971>). Nothing here is imported by the packages.

| File | What it does |
|---|---|
| `demo/run_synthetic_demo.py` | Builds the synthetic inputs of the unit tests, runs LmProc conversion and rendering, the five SEmProc steps and the ten vEmProc steps on them, runs three cases that must not pass, re-checks every run manifest, and writes `demo_results_em.json` and `demo_results_lm.json`. |
| `demo/open_data_sources.json` | The public files of the open-data demonstration: repository, commit, path, licence and SHA-256 of each. No file is redistributed with ImProc. |
| `demo/fetch_open_data.py` | Fetches those files at the fixed commits and stops if any SHA-256 differs from the table. |
| `demo/run_open_data_demo.py` | Runs the three pipeline commands on the public files, twice. Records exit codes, run times, the pipeline's own verification, four comparisons that do not use the pipeline's readers, whether a source changed, whether every manifest matches, and whether the second run gave the same pixels. |
| `demo/run_fault_injection.py` | Damages copies of the converted OME-TIFF files in ten ways and records which check notices: ordinary readers, the two read-backs of LmProc, the manifest. |
| `demo/recheck_manifests.py` | Re-checks every run manifest under an output folder, current and superseded, with the clone's own `verify_manifest`, and counts the files listed, reported missing and reported changed. |
| `demo/run_timing.py` | Times a verified conversion and its parts on synthetic stacks, and converts the public Leica series with `bfconvert` (no read-back) for comparison. |
| `figures/make_figures.py` | Draws the design figure (graphical abstract) and two figures of the synthetic demonstration. |
| `figures/make_evidence_figures.py` | Draws Figures 2, 3 and 4 of the manuscript from the records of the three evidence scripts, and writes `figure_numbers.json`, every value printed in them. With `--record-before`, the two metadata rows of Figure 2b show the earlier release beside this one. |

Offline tests of these scripts: `tests/tools/test_paper_evidence.py` (the fault generators, the table of sources, the MRC header parsed by hand, the manifest re-check, the refusal to write inside the repository).

Figure S1 of the manuscript is `docs/figures/improc_overview.png`, drawn by `docs/make_overview_figure.py`.

## How to run

From a clone at the tag described, with an output folder **outside** the clone (rule 3 of `agents/README.md`):

```bat
conda activate emproc
python paper/demo/run_synthetic_demo.py --repo . --out <new folder outside the clone> --arm em
conda activate lmproc
python paper/demo/run_synthetic_demo.py --repo . --out <the same folder> --arm lm
python paper/figures/make_figures.py --demo <the same folder> --out <figure folder outside the clone>
```

The electron-microscopy part needs no Java. The light-microscopy part needs the `lmproc` environment
(Bio-Formats through JPype). `make_figures.py` needs matplotlib and Pillow, which both environments have.

## Evidence runs on public files (draft 4 of the manuscript, ImProc 1.1.0)

From a clone at tag `v1.1.0`, with every folder **outside** the clone:

```bash
python paper/demo/fetch_open_data.py --data <data>                       # about 250 MB, needs git
conda activate emproc
python paper/demo/run_open_data_demo.py  --repo . --data <data> --out <record>/demo --arm em
conda activate lmproc
python paper/demo/run_open_data_demo.py  --repo . --data <data> --out <record>/demo --arm lm
python paper/demo/run_fault_injection.py --repo . --demo <record>/demo --out <record>/faults --seeds 20
python paper/demo/run_timing.py          --repo . --data <data> --demo <record>/demo --out <record>/timing
python paper/demo/recheck_manifests.py   --repo . --folder <record>/demo/lm/run2/out --json <record>/manifest_recheck.json
python paper/figures/make_evidence_figures.py --record <record> [--record-before <record of 1.0.0>] --out <figure folder>
```

Run the timing script while nothing else uses the processor. The whole sequence takes about fifteen minutes on two
cores. The demonstration records the git tree hashes of `lmproc/`, `emproc/` and `improc/` (`git rev-parse
HEAD:lmproc`), which identify the code that was run in any repository that holds the same files. The record of the
first round (tag `v1.0.0`) is made with the same commands from a clone at that tag.

### Result recorded on 2026-12-07 for 1.1.0 (Linux, two CPU cores, environments from the two environment files)

Code: lmproc `c79f74f43da0`, emproc `2c573ee7be7c`, improc `e10e0feb2197` (git tree hashes).

- LmProc, 5 Leica files, 9 series, 440 planes: all planes identical under tifffile and Bio-Formats, with the pixel
  sizes (X, Y and, where the source has one, Z) and the channel names read back equal under both; the same 440 planes
  from liffile, which shares no code with Bio-Formats; 6 of 6 third-party reference planes equal; 53 PNGs, 53 scale
  bars; 306 files in two manifests, none changed; sources unchanged; second run: same plane hashes for 9 of 9 series.
  The plane hashes equal those of the 1.0.0 record.
- SEmProc, 8 files, default setting: exit code 1. The 512-pixel micrograph (header 5.825 nm, field width 11.65 nm
  per pixel) is converted and verified without a physical pixel size and has no scale bar; the 1,024-pixel
  micrograph is unchanged. With `on_calibration_mismatch: field_width`: exit code 0, bar 1 µm over 86 px; with
  `pixel_size`: exit code 0, bar 500 nm over 86 px. Second run byte-identical.
- vEmProc: 4 volumes read (2 `.mrc`, 2 `.map`), voxel sizes equal to a header parsed by hand; a copy cut to 60 %
  ends with exit code 1.
- Fault injection, 839 damaged copies: every copy with changed pixel values rejected by at least one read-back
  (495 of 495); a doubled pixel size rejected by both read-backs in 9 of 9 copies (1.0.0: 0 of 9); a renamed channel
  rejected by both in 9 of 9 (1.0.0: tifffile 0, Bio-Formats 9); one bit flipped anywhere: 122 of 163 by a read-back
  (1.0.0: 121), all 163 by the manifest.
- Superseded manifests of the run made with separate commands (5 manifests, 62 files): 0 files reported missing,
  6 reported changed (rewritten by the later command). 1.0.0 reported 52 as missing.
- Run time: 15 to 32 MB/s for a verified conversion; the two read-backs take 24 to 45 % of it.
- Unit tests on Linux: lmproc 267, emproc 232 (1 optional skipped), improc 49 (1 skipped), all pass.

### What the first round (1.0.0) showed, and what 1.1.0 does about it

1. One public SmartSEM micrograph (512 pixels wide) carries a header pixel size that is half the value its stored
   field width implies. 1.0.0 flagged it, drew the scale bar from the header value and ended with exit code 0.
   **1.1.0:** no pixel size is passed on and the run ends with exit code 1 until the configuration names the value
   (`catalog.on_calibration_mismatch`).
2. The read-back of LmProc checked that a pixel size was present and did not compare its value.
   **1.1.0:** both read-backs compare X, Y and Z with the source.
3. The tifffile read-back recorded whether the channel names were in the OME-XML and did not fail on it.
   **1.1.0:** it parses the OME-XML and fails on a name that differs.
4. `verify_manifest` resolved paths against the folder of the manifest file, so a manifest moved to `_superseded/`
   reported its files as missing. **1.1.0:** resolved against the folder the manifest was written for.
5. The `mrc` step selected files by the extension `.mrc`. **1.1.0:** `.map` and `.mrcs` with the MRC2014 stamp are read.
6. When the last plane of a series is blank and its IFD is missing, the Bio-Formats read-back alone still passes; the
   tifffile read-back catches it by the plane count. No change: this is why there are two readers.

Still to do: repeat these runs on 64-bit Windows in the locked environments, and on the public tag once it exists
(the tree hashes above must then equal `git rev-parse v1.1.0:lmproc` and so on).

## Result recorded for draft 2 of the manuscript (2026-12-07, Linux, two CPU cores)

- LmProc: 24 of 24 planes identical under tifffile and under Bio-Formats; OME-XML valid; 14 PNGs, 14 scale bars
  at 0.325 um per pixel; plane hashes that do not belong to the file refused.
- SEmProc: exit code 0; 6 micrographs converted; sources unchanged; 44 files in the manifest, none changed;
  a configuration with a placeholder refused with exit code 2.
- vEmProc: 9 of 10 steps exit code 0; `mrc` exit code 1 on the deliberately truncated volume; 10 manifests,
  25 files, none changed.
- Run time: under one minute in total.

These runs were made on Linux, which the release itself was not tested on (the pinned environments and the
lock files are for 64-bit Windows). TODO: repeat on Windows in the locked environments before submission.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
