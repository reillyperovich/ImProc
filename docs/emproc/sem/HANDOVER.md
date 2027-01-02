# SEmProc handover — state, gaps, roadmap

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060. Version: emproc.sem 1.5.0.dev0.

## State

- Package `emproc/sem/` (run as `python -m emproc.sem`), self-contained: it imports nothing from
  the vEM modules, has its own configuration loader and command line, and depends only on numpy,
  pyyaml, tifffile and, for JPEG and BMP (since 1.5), Pillow.
- Steps: catalog, convert, render, analyse, report (WORKFLOW.md).
- Readers: Zeiss SmartSEM CZ_SEM tag (tifffile parser plus an independent raw parser) and Hitachi
  `[SemImageFile]` sidecars (line by line, split at the first `=`).
- Tests: `tests/emproc/sem/` — 314, offline, synthetic data only
  (`python -m unittest discover -s tests/emproc/sem -t . -v`).
- Real-data validation is done outside this repository; only generic conclusions are recorded
  here. 0.1.0 was validated on real micrographs of both vendor families: Zeiss SmartSEM
  V07.00 TIFFs from a Crossbeam 350 (1024 x 768, 2048 x 1536 and 6144 x 4608 frames, with and
  without the data zone; SE2, InLens and ESB detectors) and Hitachi SU8700 TIFF + UTF-16 sidecar
  pairs (annotated and `_raw` twins; high-vacuum and variable-pressure; 1280 x 960 and 2560 x 1920),
  against pre-registered criteria and reference tables built independently (own TIFF-tag parser,
  Bio-Formats 8.0.0, image measurement of data bars and scale bars, separate hash census).
  Recognition, duplicates, twins, core metadata, pixel size against field width and against the
  Hitachi scale bar, data-bar first row (exact), lossless OME-TIFF (tifffile and Bio-Formats
  OMETiffReader read-back), determinism of two complete runs and read-only sources all passed.
  The labelled SmartSEM pixel size has 4 significant figures, so it differs from Bio-Formats'
  full-precision value by up to 5 x 10^-4; Bio-Formats LEOReader reported twice the pixel size for
  some 2048-pixel SmartSEM frames. Not covered by that validation: cryo-SEM micrographs, Hitachi
  images without an information bar, Hitachi BMP/JPEG exports, a calibration specimen.
- The 1.0.0 release candidate was run again on real micrographs of both vendor families (Zeiss SmartSEM from a
  Crossbeam 350, frames with the data zone and bar-free exports, 1024 to 6144 pixels wide; Hitachi SU8700 annotated
  and `_raw` twins): every step succeeded for every micrograph; data bars were detected and never cropped; pixel
  SHA-256 after read-back and the OME pixel size matched the vendor values for every file; Bio-Formats 8.0.0
  `showinf` opened every converted file with `OMETiffReader`; the run manifest held no absolute path, user name or
  host name.

## Assumptions marked TODO (to confirm with vendor documentation or validation)

1. Hitachi `StagePositionX/Y/Z` numbers are taken as nm.
2. Hitachi `Date` is taken as MM/DD/YYYY, as 12 of 16 public instruments write it for certain (a first field > 12 is reported as format_unknown, and the
   other dates of that microscope as ambiguous). One TM3000 writes DD-MM-YYYY, which is not read.
3. Hitachi `StagePositionT/R`, `RasterRotation` have no documented unit and are reported as
   unit_unknown (raw value kept).
4. Hitachi line/frame averaging, dwell and noise-reduction mode: the keys `ScanSpeed`,
   `TotalFrameNumber`, `CaptureSpeed_Integration` are kept in `metadata_long.csv` but not mapped.
5. Hitachi landing energy under deceleration (`DecelerationVoltage`, `Vb_*`) is not computed.
6. Zeiss `Serial No.` holds model and serial number in one value (`<model> <model number>-<serial>`). It is kept
   verbatim in `serial_raw`. The serial number is `NN-NN` or ten digits (394 of 394 public SmartSEM headers of 40
   instruments; up to 1.4.0 `Crossbeam 340-47-38` became instrument `Crossbeam 340-47`, serial `38`). Any other value is split
   at the LAST `-`. Where it gives no model, `DP_SEM` does (since 1.5); a value without `-` and
   without `DP_SEM` leaves instrument blank (format_unknown) and
   serial = the whole value.
7. Zeiss pixels and Hitachi pixels are square (each stores one pixel size).
8. Zeiss line/frame averaging counts are reported as stored; whether they took effect depends on
   the noise-reduction mode, reported beside them; since 1.5 `averaging_applied` names the one that did.
9. Data-bar thresholds (WORKFLOW.md, method `row_stats_v2`) are fixed from the layouts described
   there and tested on synthetic frames. Fix 1 (after the 0.1.0 validation) added the framed_panel rule (SmartSEM zone
   anchored on its dark frame lines, for content clipped to the panel or line value directly
   above it) and the translucent_overlay rule (Hitachi SU bars are a semi-transparent darkening,
   not an opaque band). Their behaviour on the full real dataset is for the external validation.

## Known gaps

- Cryo-SEM: the Zeiss cryo fields (`dp_cryo_stage_fitted`, `ap_cryo_stage_set_t`,
  `ap_cryo_stage_actual_t`) are read and reported, but untested on real cryo data; Hitachi
  cryo-stage keys are unknown.
- Hitachi JPEG and BMP pictures are read since 1.5 (`emproc/sem/pictures.py`); damage inside a JPEG that is not cut short cannot be seen.
- RGB / multi-sample frames with colour and multi-frame TIFFs are not converted (multi-frame TIFFs are listed, with a warning).
- OME-XML is not validated against the XSD (no validator in the pinned environment). The offline
  tests check its structure (`ometiff.check_structure`); Bio-Formats acceptance (OMETiffReader,
  PhysicalSizeX/Y = vendor pixel size) is a manual / optional check (WORKFLOW.md, convert). The
  0.1.0 files, written with `&#181;m`, are read by Bio-Formats 8.0.0 as plain TIFF with a 1 µm
  pixel: re-run convert with fix 1 or later for any OME-TIFF made by the first 0.1.0 build.
- No calibration-specimen check; image-quality measures are validated on synthetic data only.
- Calibration (since 1.2.0): `catalog.calibration_tolerance` (default 0.5 %) and the scaling of
  `ap_pixel_size` by 1024 / columns are tested on synthetic headers (`tests/emproc/sem/test_sem_calibration_scaling.py`)
  and were measured on 398 public SmartSEM headers and 816 public micrographs (WORKFLOW.md, catalog, "What the scaling and the
  tolerance rest on"). The measurement can be repeated with `python -m emproc.sem.tools.calibration_agreement`. Since
  1.4.1 a micrograph without a stored field width is compared with another value of the file (WORKFLOW.md, catalog),
  and named in a warning when there is none. The label that the microscope burned into the picture is not read: that
  needs text recognition, which is not a dependency.
- Zeiss tag 34119 and the Hitachi XP tags (40092/40093) are not read.

## Roadmap

1. External validation on real data (both vendors): reader agreement, data-bar rows on
   annotated vs `_raw` twins, conversion read-back — record only generic conclusions here.
2. Cryo-SEM: real cryo micrographs to test the cryo fields; add Hitachi cryo keys when known.
3. (Done in 1.5: Hitachi JPEG and BMP, with Pillow.)
4. Resolve the TODO assumptions above with vendor documentation.
5. Optional: OME-XML schema validation in the tests; Zeiss multi-frame hand-over to vEmProc.
