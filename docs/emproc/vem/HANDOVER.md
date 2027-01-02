# vEmProc (emproc.vem) handover

Read this first. Last updated 2026-12-23.

## State

1. vEmProc (`emproc.vem`, emproc 1.5.0.dev0): ten steps (see `WORKFLOW.md`), run as `python -m emproc.vem`; the former
   command `python -m emproc` is kept as a deprecated alias. Readers for MRC, the depth-resampling sidecar,
   the Dragonfly session container and binary STL.
2. Tests: 357 unit tests on synthetic inputs only (`tests/emproc/vem`, generators in `synth.py`), all passing in the
   pinned environment: session container and run tables (`test_caifz`, 24), command line and configuration checks
   (`test_cli`, 25), MRC, depth-resampling sidecar, noise and STL readers (`test_readers`, 17), the `session-read` step
   with its hard checks and layout controls (`test_session_read`, 17), the other steps (`test_steps`, 35), the
   export macro outside Dragonfly, against a stand-in object model, with `export-compare` on its output
   (`test_macro`, 21), and the failure paths: a truncated or unreadable volume, a missing or wrong-length sidecar, an
   unrequested session and a zero-filled resampled volume each end a run with exit code 1
   (`test_failure_paths`, 19), the export macro found in an installed package (`test_installed_macro`, 3), and which
   files the `mrc` step reads: `.map` and `.mrcs` with the MRC2014 stamp, others listed as skipped (`test_mrc_extensions`, 6).
   Added after 1.1.0: a `work_dir` inside a source folder is refused (`test_output_folders`, 2); the MRC reader in
   both byte orders and four voxel modes, modes it does not read refused, the cross-check with a second reader
   (against a stand-in; the test with the library `mrcfile` itself is skipped where it is not installed) and
   `session_read.controls` under `enforce` and `report` (`test_mrc_reader`, 36, one of them skipped without
   `mrcfile`); findings of the failure-path review (`docs/FAILURE_REVIEW.md`, `test_failure_review`, 8).
   Added for 1.4.1: the second reading of the voxel size in a session, and objects whose two sizes differ
   (`test_dragonfly_voxel_size`, 22); voxel sizes of MRC headers that are zero, negative, missing or contradicted by the
   sidecar (`test_voxel_size_checks`, 4); and what a step has to name or refuse instead of passing over it, with the tags
   of the sessions, the surfaces of `mesh` and the layout controls (`test_nothing_left_out`, 68).
   The tests of the repository tools are in `tests/tools` (85).
3. Validation on real data is done outside this repository. What may be said here: before 1.0.0, all steps except
   `export-compare` were run on real acquisition files and sessions, and their tables were identical to those of the
   earlier implementation from which this package was ported, apart from intended changes (file names, generic
   wording, rows that were specific to one study). `session-read` passed every hard check and layout control on
   sessions of container formats 1619, 1627 and 2063. `mesh` was run on one mesh exported by Dragonfly.
   Release-candidate test, 2026-12-06, Dragonfly 2027.1.0.2243 (bundled Python 3.14.3), one real session of container
   format 1619: the export macro ran inside Dragonfly for the first time and exported 120 objects with 0 errors and
   0 voxel-count mismatches (undo buffers left out by setting). `export-compare`: 119 of 119 exported objects that
   are stored in the session were voxel-identical to the reader's decoding. The 120th was a channel that Dragonfly
   creates at load time (`volume_roi_channel <title>`, marked not representable, absent from the session file);
   since then such objects are reported as runtime-only and do not fail the step. `morpho`: voxel counts of 57 of 57
   labels and regions equal the counts Dragonfly returned; `mesh`: enclosed volume of Dragonfly's STL / decoded
   voxels = 1.000041. A second session (container 2063) passed hard checks 12/12 and layout controls 10/10. The TIFF
   export of `session-read` has run on synthetic data only.
4. Not yet built: registration and stripe removal, denoising, segmentation training and inference, evaluation against a
   gold standard. The protocol for comparing denoisers is written (`DENOISING_EVALUATION.md`) but no step implements it.
5. The light-microscopy arm is `lmproc/` (see `docs/lmproc/HANDOVER.md`).
6. Layout (2026-11-29): the volume-EM code moved from `emproc/` to the subpackage `emproc/vem/` without any change
   of behaviour (see `CHANGELOG.md`). The two-dimensional SEM arm, SEmProc (`emproc/sem/`), is a
   sibling subpackage; `python -m emproc --arms` lists the arms that are installed.

## Known gaps

- The Dragonfly export macro (`macros/emproc`) has been run inside one Dragonfly version (2027.1.0.2243) only.
- Session reader: image channels other than unsigned 8-bit, unsigned 16-bit and 32-bit float, rotated objects and time series are not handled. The older
  containers `ORSZ` and `ORSD` (read since 1.5) were compared with no export of the Dragonfly versions that wrote them; `ORSD` was, with the `CAIFZ`
  session of the same scan.
- MRC reader (since 1.2.0): big-endian files and modes 1, 2 and 6 are tested on files written by the tests
  only; no real big-endian or 16-bit volume has been read. The cross-check with `mrcfile` (`mrc.crosscheck`) has not
  been run against the library itself, which is not in the environment files (adding it waits for the maintainer's
  yes). A public volume as evidence for this arm is not part of this change.
- Surface areas come from marching cubes (Lewiner case table) and are not matched to Dragonfly's estimator: on eight
  real labels they were 0.03 % below to 2.2 % above Dragonfly's printed values (the classic case table reproduces the
  two largest differences), and 18 % above for one label whose printed value excluded an enclosed label. Volumes and
  voxel counts agree exactly.
- Memory: up to 1.4.2 about 14.3 GiB peak (less since 1.5) on a session whose label images have about 0.66 billion voxels (`session-read`,
  `morpho`, `traced`).
- `morpho` does not yet take a mesh as a second surface estimate; `mesh` compares enclosed volume and bounding box only.
- `pip install .` builds the package (`pyproject.toml`, distribution `improc-microscopy`) with the configuration
  templates and the Dragonfly export macro inside it (`improc/_config/`, `improc/_macros/`, since 1.0.1).

## How to resume

1. Create the environment and run the tests (`../../../emproc/vem/README.md`, "Install").
2. Read `WORKFLOW.md` (what each step does and writes), then the header of the module you will change.
3. A new step is one module in `emproc/vem/steps/` with `run(cfg) -> int`, an entry in the registry
   (`emproc/vem/steps/__init__.py`), its keys in `emproc/vem/config.py` and in the template, a synthetic generator in
   `tests/emproc/vem/synth.py` if it needs a new input type, and tests.
4. Changes arrive by pull request. Before opening one: the tests and a `CHANGELOG.md` entry (a maintainer runs the
   private-reference check before merging; it needs a term list that is not public).

## Rules for anyone continuing

See `../../../agents/README.md`. In short: generic code only, synthetic tests only, configuration outside the repository, pull
requests only, and the tests before every pull request.

## Roadmap

| Next step | Needs |
|---|---|
| `register`: slice registration and stripe suppression on physical slices | raw slices |
| `resample`: open implementation of the depth resampling described by the sidecar | raw slices |
| `denoise` and `denoise-eval`: candidates and measures of `DENOISING_EVALUATION.md` | raw slices, a GPU environment |
| `segment`, `evaluate`: training on traced slices only, scoring against densely annotated blocks | annotated blocks |
| Surface-area estimator that can be matched to other software | a reference implementation or table |

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
