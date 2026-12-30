# Review of failure paths (1.2.0)

One question was asked of every line of the modules below: **can a failure end with exit code 0, or with an
output that looks valid?** In particular: an exception caught and only logged; a fallback value used without a
row in a table of skipped items; a loop that continues after a failed item without counting it; a default
returned for a missing key; an empty table written as if it were a result.

These are the modules that `KNOWN_ISSUES.md` ("Limits of the checks done for this release", 1.1.0) named as read
for failure reporting but not line by line. The review was made after 1.1.0, for 1.2.0, on the code as it
stood then, with the earlier changes of that release applied. Each finding is either fixed, with a
test that fails on the code before the fix, or entered in [KNOWN_ISSUES.md](../KNOWN_ISSUES.md) as a numbered
entry. Three findings lie in modules outside the list, read because a listed module hands its failure to them;
they are marked "(outside the list)".

## Modules read

| Module | Lines | Read | Findings |
|---|---:|---|---|
| `emproc/sem/zeiss.py` | 183 | every line | Z1 |
| `emproc/sem/hitachi.py` | 157 | every line | H1 |
| `emproc/vem/caifz.py` | 551 | every line | C1 |
| `emproc/vem/steps/traced.py` | 300 | every line | T1, T2 |
| `lmproc/constructs.py` | 173 | every line | none |
| `lmproc/csmip.py` | 218 | every line | none |
| `lmproc/dedupe.py` | 397 | every line | D1 |
| `lmproc/spectral.py` | 535 | every line | S1 |
| `lmproc/qc/references.py` | 1,049 | every line (about 470 of them are the records of sources, lifetimes and spectra) | none |
| `lmproc/qc/averages_summary.py` | 345 | every line | A1 |
| `lmproc/qc/lifetime.py` | 1,784 | every line | L1, L3, L4, L5 |
| `lmproc/flim.py` | 2,480 | failure paths only: every `except`, fallback value, skipped channel and early return, and the whole of `analyse_lif_flim`; the fitting itself is not part of this review | F1 |

Line counts are those of the code that was read, before the fixes.

## Findings

Exit code, message and output are given as the user sees them in 1.1.0 (column "1.1.0") and after the fix
(column "Now"). "KI n" is entry n of `KNOWN_ISSUES.md`.

| Id | Function | What can fail | 1.1.0 | Now | Fix and test, or entry |
|---|---|---|---|---|---|
| Z1 | `emproc.sem.zeiss.decode_tag` | Bytes of a CZ_SEM tag that are neither UTF-8 nor cp1252 text | Replaced by U+FFFD without a word; the values that hold them are not the bytes the instrument wrote; exit 0 | Same text; an anomaly (`reader_notes.csv`) gives the number of bytes replaced | Fixed: `decode_tag_counted`; `tests/emproc/sem/test_sem_failure_reporting.py` |
| H1 | `emproc.sem.hitachi.sniff_sidecar` | A `.txt` file that cannot be read | Taken as "not a sidecar"; if it was the sidecar of an image, the image became `tiff_other` without a reason; exit 0 | The file is a catalogue row of kind `text_unreadable` with the reason, and a warning in `errors.csv` | Fixed in `sniff_sidecar` and `catalog._classify`; same test file |
| H1b | `emproc.sem.steps.catalog` (outside the list) | An unreadable TIFF, a SmartSEM TIFF whose CZ_SEM tag cannot be parsed, an unreadable `.txt` | A warning for the TIFF and (after H1) the `.txt`; the TIFF with a damaged tag became `tiff_other` without a word; exit 0 | The maintainer decided (2026-12-12) that an unreadable source file is skipped with a warning and does not fail the run. The TIFF with a damaged tag is now kind `zeiss_tag_unreadable` with a warning | Fixed (`_TifffileMessages` in `catalog._classify`); `tests/emproc/sem/test_sem_failure_reporting.py`. KI 20 was opened for the decision and is no longer listed |
| C1 | `emproc.vem.caifz.read_caifz_label_names` | A label-name frame whose decoded length differs from the declared length, a frame shorter than its 8-byte label number, a label number that occurs twice | Read without a check; a repeated number replaced the earlier name without a word | `ValueError` naming the frame and the numbers; the step ends with exit code 1 | Fixed; `tests/emproc/vem/test_failure_review.py` |
| T1 | `emproc.vem.steps.traced.run` | An entry of `traced.object_roi_prefixes` that matches no named ROI (for example a typing error) | No rows for it; exit 0 | The validation table lists the entry; the step writes its tables and ends with exit code 1 (`FAILED: ...`) | Fixed; same test file; `docs/emproc/vem/WORKFLOW.md` |
| T2 | same | A single-slice multi-ROI that cannot be placed on the full grid (empty, no z origin, origin not on the grid, no image channel giving the grid) | Skipped without a word | Counted on the console with title and reason, and in the validation table; exit code unchanged (the ROI is not evidence) | Fixed; same test file |
| T3 | `emproc.vem.steps.morpho` (outside the list) | An entry of `morpho.object_roi_prefixes` that matches no ROI | No rows for it; exit 0 | Since 1.4.1 the step fails (exit code 1) and names the entry; before, unchanged | KI 21 |
| D1 | `lmproc.dedupe.find_content_duplicates`, `find_pixel_duplicates` | A pixel-bearing file that cannot be hashed | A log line; the container is kept and converted (safe), but no table says that its duplicate check was not done | `catalog_files.csv` gives the reason in column `reason`; the catalogue prints the number of such containers | Fixed (`unhashed` argument; `lmproc.catalog.classify_files`); `tests/lmproc/test_failure_review.py` |
| D2 | `lmproc.catalog.lif_series_duplicates` (outside the list) | A LIF image whose memory block cannot be hashed | A log line; the image is kept; no table says why | Since 1.4.0: the image is in `<work_dir>/duplicates.csv` and `catalog_series.csv` (`duplicate_check`) with the reason | KI 22, fixed |
| S1 | `lmproc.spectral.lif_windows` | In a sequential acquisition, a channel whose `SequentialSettingIndex` has no sequence definition | Detector, band and excitation taken from the master setting, `band_confidence` `exact`, no row in the table of missing metadata | A missing-metadata row (field `sequence_setting`), `band_confidence` `master_setting_only`, the band source says so | Fixed; same test file |
| A1 | `lmproc.qc.averages_summary` | Groups that `avg-build` could not build (status `ERROR`) or skipped | Left out of the summary without a word (the document count and the index list the built groups only); exit 0 | Page 1 and the index page name every group not built; the console gives the counts; exit code 1 when a group has status `ERROR` (after the report is written) | Fixed; `tests/lmproc/qc/test_pipeline.py` (`test_09`); `docs/lmproc/qc/METHODS.md` |
| L1 | `lmproc.qc.lifetime.perpixel_spread` | LAS X phasor maps not stored as exactly one image each; a channel outside the map stack; a fitted-IRF phasor that is not finite | No per-pixel spread, no reason, exit 0 | Column `ph_px_note` and a clause of `value_caveat` give the reason; exit code unchanged (not a read error) | Fixed; `tests/lmproc/qc/test_failure_review_flim.py` |
| L3 | `lmproc.qc.lifetime.step_shift`, `step_reference` | An expected channel that no FLIM detector recorded | `shift` wrote no row for it; `reference` stopped with `IndexError` | Both write a row that names the channel and says it was not recorded by a FLIM detector | Fixed; same test file |
| L4 | `lmproc.qc.lifetime.step_shift` | No reference subgroup large enough for the leave-one-out check | Stopped with `KeyError 'layer'` | The table is written with its columns and no rows; the log says why | Fixed; same test file |
| L5 | `lmproc.qc.lifetime.step_evidence`, `step_shift` | No row holds a value of a lifetime column (no `__flim_fits.csv` in the run); no value compared with a baseline (a run without reference acquisitions) | `baseline`, `shift` and `reference` stopped with `KeyError` | The columns are written as NA (logged); every row of `flim_shift_vs_baseline.csv` says why in `status` | Fixed; same test file |
| F1 | `lmproc.flim.analyse_lif_flim` | `fit.source: ptu` ("require a PTU export") without a usable PTU export | The decay LAS X stored in the XML is fitted instead; `decay_source` of `__flim_fits.csv` and `decay_source_note` of `__flim_summary.json` say so; no row in `analysis_skipped.csv`; exit 0 | Fixed since 1.4.0: nothing is fitted, and each channel is in `analysis_skipped.csv` with the reason (`tests/lmproc/test_flim.py`, `test_without_an_export_nothing_is_fitted_and_the_channel_is_listed`, which runs `analyse_lif_flim` on a stand-in for the `.lif`) | KI 23 |

## Read, with no finding

- `emproc/sem/zeiss.py`: `has_cz_sem` returns `False` on any error. The catalogue classifies files itself and records
  an error row; since 1.5 it asks `has_cz_sem` only about a TIFF whose name has another ending, which it then leaves out with a warning. A tag shorter than declared is dropped by tifffile before
  `read_tag_bytes` runs (see H1b).
- `emproc/sem/hitachi.py`: anomalies go to `reader_notes.csv`; a sidecar without its image is a warning; a key
  that occurs twice keeps its first value and the anomaly says so.
- `emproc/vem/caifz.py`: every record length is checked against the file size and the walk must end at the end
  of the file; the decoded length of every frame and record is checked; refused data types and sizes raise.
  `caifz_object_geometry` rounds the number of voxels from size over spacing without checking that it is whole;
  for channels the record length then catches a wrong count. Observation only.
- `emproc/vem/steps/traced.py`: multi-ROIs with fewer than four slices and empty ROIs are skipped by design (they
  are not evidence).
- `lmproc/constructs.py`: a date that cannot be read gives the label `TODO: no acquisition date ...` and the
  source `no-date` in the catalogue; a configured window with a wrong date stops the run (`ValueError`).
- `lmproc/csmip.py`: every refusal is a row of `csmip_channel_names.csv` with its reason; an unreadable record
  or a missing plane raises into `convert_series`, where the series fails and is counted; defaults are written
  into each record.
- `lmproc/dedupe.py` (apart from D1): `payload_bytes` counts a member it cannot size as 0 bytes, documented;
  such a member can then not take part in a size collision, with the same outcome as D1 (the container is kept).
  A damaged hash cache stopped the catalogue; now a row that is not complete is passed over and its file is read again
  (KI 78).
- `lmproc/spectral.py` (apart from S1): for cellSens and OME sources, every value not found is a row of the table
  of missing metadata; `emission_profile` refusals are skipped rows with a reason.
- `lmproc/qc/references.py`: an anchor not found ends with exit code 1 (or is marked `unverified` with
  `--allow-unverified`); a missing cache file is reported the same way; an online Crossref mismatch or missing
  BibTeX is recorded (`doi_verification.csv`, the register, section 3 of the notes) and counted, with exit 0 as
  documented.
- `lmproc/qc/averages_summary.py` (apart from A1): items without thumbnails are left out of the example panels,
  whose caption says "up to six"; a missing table stops the step.
- `lmproc/qc/lifetime.py` (apart from L1 to L5): fit failures are rows (`p2_status`); a failed parallel fit is
  repeated serially with the same result and a warning; a missing table stops the step through the dispatcher;
  `flags` asserts one row per acquisition; `qcplot` gives no page to an acquisition without a pulse-resolved
  fit (its rows in `_cache_two_pulse_fits.csv` give `p2_status`) and marks a channel without one on the page.
- `lmproc/flim.py` (failure paths, apart from F1): a `.lif` that liffile cannot open, an empty project or an
  unreadable image list raise `FlimFileError`, which `analyse` records as a skipped row and an error; a channel
  without a decay histogram gets a reason (`own_fit_skip_reason`) and a row of `analysis_skipped.csv`; a float16
  map whose conversion factor cannot be read is decoded with factor 1, and `unit_check` then compares it with
  the statistics LAS X stored in the XML (`mismatch` where they differ).

## Noticed, not a failure path

`lmproc/qc/lifetime.py` cites `FLIM_FLAG_METHODS.md` in the description of `step_sensitivity`; no file of that name
exists (the methods are in `docs/lmproc/qc/METHODS.md`). Up to its correction the header of
`flim_evidence_per_channel.csv` cited it, too.

## Not checked

- The fixes were tested on synthetic inputs only. TODO: an `avg-summary` run and a `flim-flags` run on a real QC
  archive, and a SmartSEM file with a damaged tag.
- `lmproc/flim.py` was not read line by line outside its failure paths.
- Modules outside the list were read only where a listed module hands a failure to them.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
