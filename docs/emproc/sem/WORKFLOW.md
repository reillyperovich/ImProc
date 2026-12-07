# SEmProc workflow — steps, outputs, guarantees, limits

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060.
Code: `emproc/sem/`.

```
sources (read-only) ─► catalog ─► convert ─► render
                          │          └──────► analyse
                          └──────────────────────────► report (all tables)
```

Every table is written by `emproc.sem.tables`: UTF-8, LF, header row, rows sorted, floats as
`format(v, ".10g")`, booleans `true`/`false`, empty cell = no value. Paths inside `work_dir` are
relative to it; source paths are absolute. The only files with a timestamp are
`report/run_info.json` and the run manifest `improc_manifest.json` (run id and start time; see
`docs/PROVENANCE.md`). Two runs over the same sources give byte-identical outputs otherwise (tested).

## 1. catalog

Reads the source tree (sorted walk; `exclude_globs` matched with `fnmatch` against the
source-relative path with `/`).

**Recognition by signature only** (never by file name):

| kind | signature |
|---|---|
| `zeiss_tiff` | TIFF whose first page carries tag 34118 (CZ_SEM), one page |
| `zeiss_multiframe` | same, more than one page — listed, left to vEmProc |
| `hitachi_sidecar` | `.txt` whose first non-empty line is `[SemImageFile]` and whose `ImageName` exists in the same folder |
| `hitachi_image` | the image named by such a sidecar (TIFF in this release; BMP/JPEG are failed items) |
| `hitachi_sidecar_orphan` | sidecar whose image is absent (warning) |
| `tiff_other`, `tiff_unreadable`, `other` | everything else |

**Duplicates.** SHA-256 of every candidate file. Byte-identical files form one set (`kind file` in
`duplicates.csv`); the first by (source index, path) is the representative and the only row in
`micrographs.csv`, whose `duplicate_of` lists the other copies (`;`-separated paths). Different
files with identical pixels (pixel SHA-256) are listed as `kind pixels` sets but not merged.

**Pixel SHA-256** = SHA-256 of `"<dtype>|<rows>x<cols>|"` followed by the C-order little-endian
pixel bytes, so it does not depend on the container.

**Twins (Hitachi).** `<stem>.tif` and `<stem>_raw.tif` in the same folder are paired when the 20
acquisition keys of `HITACHI_TWIN_KEYS` (instrument, serial, date, time, size, pixel size, kV, WD,
magnification, emission current, signal, vacuum, FOV, lens mode, scan speed, stage X/Y/Z/R/T) are
identical; image-processing keys (ImgEnhance, EdgeEnhance, NoiseRejection, …) may differ.
`twins.csv` lists every stem match with `status` `paired` or `keys_differ` and the differing keys;
`twin_of` is filled only for `paired`.

**Readers.**
- Zeiss (`emproc/sem/zeiss.py`): tag text = unnamed leading numbers, then line pairs `KEY` /
  `Label = value[ unit]` (dates and times are written `Label: value`), CRLF, cp1252, final NUL.
  tifffile's parser (`TiffFile.sem_metadata`) and an independent raw parser both run; the raw
  parser keeps each value exactly as written. tifffile treats any all-upper-case line as a key, so it
  loses keys whose label line is upper case (e.g. `TEST 1.8V = 1.80 V`) and drops two-token units
  (`1.00 K X`); such disagreements are written to `reader_notes.csv`. If tifffile's parser fails,
  the raw parser is used alone (`metadata_parser = raw`).
- Hitachi (`emproc/sem/hitachi.py`): encoding from the BOM (UTF-16 / UTF-8), else UTF-16-LE if
  every other byte is NUL, else UTF-8 then cp1252, restricted to `catalog.sidecar_encodings`.
  Parsed **line by line, split at the first `=`** (values may contain `=`, e.g. `Condition`).

**Normalised core fields** (`micrographs.csv`, then the extra columns `serial_raw, pixel_sha256,
source_index, relpath, folder, n_vendor_keys, metadata_parser, metadata_encoding,
pixel_size_source_key, calibration_check, calibration_rel_diff, pixel_size_header_nm,
pixel_size_field_width_nm, calibration_decision, status, message`).

| field | Zeiss key (unit as stored) | Hitachi key (documented unit) |
|---|---|---|
| instrument / serial (+ `serial_raw` verbatim) | `sv_serial_number`: instrument = text before the LAST `-`, serial = text after it (TODO: unconfirmed convention); no `-` → instrument blank (format_unknown), serial = whole value | `InstructName` / `SerialNumber` |
| software_version | `sv_version` | `SemVersion` |
| date / time | `ap_date` (`DD Mon YYYY`) / `ap_time` | `Date` (MM/DD/YYYY, TODO confirm) / `Time` |
| pixel_size_x_nm (= y) | `ap_image_pixel_size`; if that key is absent, `ap_pixel_size`, which SmartSEM defines for a 1024-pixel raster and is therefore too large by columns/1024 on wider frames: the calibration cross-check below then reports `mismatch`, and no pixel size is passed on for such a micrograph unless the configuration names the value to use (see below and `KNOWN_ISSUES.md` 12) | `PixelSize` (nm) |
| field_width_um / height | `ap_width` / `ap_height` | `FOV` (unit in the value) / not recorded |
| magnification | `ap_mag` (`X`, `K X`) | `Magnification` |
| accelerating_voltage_kv | `ap_actualkv` | `AcceleratingVoltage` (`NNN Volt`) |
| landing_energy_kv | `ap_landing_energy`, only if `dp_stage_bias_high` (beam deceleration) is On | not recorded (TODO) |
| working_distance_mm | `ap_wd` | `WorkingDistance` (`NNN um`) |
| detector / detector_b / mixing | `dp_detector_channel` / `dp_implied_detector` / `dp_mixing` | `SignalName` / `SubSignalName` / not recorded |
| vacuum_mode / chamber_pressure_pa | `dp_vac_mode` / `ap_chamber_pressure` | `Vacuum` blank = `high vacuum`; number (Pa) = `variable pressure` |
| probe_current_a | `ap_iprobe` | `ProbeCurrent` (unit in the value) |
| dwell_time_ns | `dp_dwell_time` | `DwellTime` (unit in the value; number only = unit_unknown) |
| line / frame averaging, noise_reduction_mode | `ap_line_average_count`, `ap_frame_average_count`, `dp_noise_reduction` | not recorded (TODO: ScanSpeed, TotalFrameNumber) |
| scan_rotation_deg | `ap_scanrotation` | `RasterRotation` (no unit: unit_unknown) |
| stage_x/y/z_mm | `ap_stage_at_x/y/z` | `StagePositionX/Y/Z` (TODO: nm assumed) |
| stage_tilt / rotation_deg | `ap_stage_at_t` / `ap_stage_at_r` | `StagePositionT` / `R` (no unit: unit_unknown) |
| cryo_stage_fitted / set_c / actual_c | `dp_cryo_stage_fitted`; `ap_cryo_stage_set_t` / `_actual_t` only if fitted | not recorded |
| user_text / sample_id / operator_text | `sv_user_text` / `sv_sample_id` / `sv_operator` | `Comment` / `SampleName` / `UserName` |

Rules: a unit is converted only if it is in the tables of `emproc/sem/units.py` (exact decimal
arithmetic; micro may be `u`, U+00B5 or U+03BC). Anything else leaves the field blank and adds
`unit_unknown:<key>`; an unreadable value adds `format_unknown:<key>`; absent or empty keys list
the field name. `missing_fields.csv` gives every blank field with its reason (`absent`, `empty`,
`unit_unknown:…`, `format_unknown:…`, `not_recorded_by_vendor`, `not_applicable:…`); the
`missing_fields` column leaves out the last two. **The pixel size is never derived from the
magnification.** Calibration cross-check: pixel size × columns (rows) against the stored field
width (height); `calibration_check = mismatch` above 0.5 %, `ok` at or below it, `not_checked` when no
field width is stored. Both candidate values are kept in every row: `pixel_size_header_nm` (the header
key) and `pixel_size_field_width_nm` (field width / columns).

**A mismatch is never resolved silently** (since 1.1.0; key `catalog.on_calibration_mismatch`). The two
values contradict each other and the file cannot say which holds, so the configuration must:

| value | pixel size passed on | scale bar | `calibration_decision` | exit code |
|---|---|---|---|---|
| `refuse` (default) | none: the micrograph is treated as uncalibrated | not drawn; reason in `scale_bars.csv` | `refused_mismatch` | 1 |
| `field_width` | stored field width / columns | drawn | `field_width` | 0 |
| `pixel_size` | the header key, as before 1.1.0 | drawn | `pixel_size_accepted` | 0 |

Under `refuse` the micrograph is still converted and its pixels verified (the pixels are not in doubt); the
OME-TIFF carries no `PhysicalSizeX`, `conversion.csv` records `calibration = refused_mismatch`, the reason
is listed in `catalog/errors.csv`, and `pixel_size_x_nm` appears in `missing_fields.csv` with the reason
`refused:calibration_mismatch`. A micrograph whose two values agree is not affected by the key, and reads
`calibration_decision = vendor`. The report counts each decision and names it in the methods paragraph.
Choose `field_width` or `pixel_size` only after checking one micrograph of the session against its data
bar or a calibration specimen; the choice applies to every mismatching micrograph of the run.

### Data-bar algorithm (`emproc/sem/databar.py`, method `row_stats_v2`)

Both vendors store the full scan frame; an annotated image has an information bar drawn over its
bottom rows. The bar height is never assumed. Three layouts are recognised from row statistics
only, tried in this order; `databar.csv` records which rule (`kind`) fired and why.
Search window: bottom 40 % of the rows; grey range = frame max − frame min; d = frame minimum;
MIN_ROWS = max(8, 2 % of the rows).

**1. framed_panel — Zeiss SmartSEM data zone.** A light panel bounded above and below by
full-width dark frame lines; a few image rows may follow below the lower line.

| rule | threshold |
|---|---|
| frame line | row with ≥ 98 % of its pixels equal to d |
| pair of lines t < b | ≥ MIN_ROWS panel rows between them; ≤ 10 % of the rows below b |
| panel edges | first and last panel rows (t+1, b−1) share the modal value v covering ≥ 90 % of each row |
| light panel | v − d ≥ 50 % of the grey range |
| panel body | v is the mode of ≥ 60 % of the panel rows; ≥ 0.2 % of panel pixels differ from v by > 25 % of the grey range (text) |
| line thickness | each frame line is up to ⌈cols / 1024⌉ rows thick (1 / 2 / 6 rows on 1024 / 2048 / 6144-px frames, measured on real frames); the walk over adjacent line rows stops at that bound |
| choice | the lowest qualifying pair; first_row = first row of the upper frame line, band_last_row = last row of the lower frame line |

*Why (fix 1 after the 0.1.0 validation):* in backscatter (ESB) images the content directly above the zone can be
clipped to exactly the panel value (near white) or to black. It then merges with the panel or with
the upper frame line, and the 0.1.0 rule, which looked at band-value fractions above the band,
rejected the zone ("upper edge not sharp" / "band value covers 0.58"). The frame lines and the
uniform inner panel edges do not depend on the content above.

*Why (fix 2, after validation iteration 1):* fix 1 returned the row of the upper frame line next to
the panel. On frames wider than 1024 px the line is several rows thick, so its upper rows (1 on
2048-px, 5 on 6144-px frames) stayed in the valid region. The bound on the walk keeps black content
clipped directly above the zone in the image (it would otherwise be read as a thick line).

**2. translucent_overlay — Hitachi SU series.** The bottom rows are darkened by a
semi-transparent overlay (texture shows through at about half its intensity) carrying full-white
text and a tick scale bar; both the annotated and the `_raw` image carry it. M(rows) = median of
the pixels of those rows; W = 6 rows; 16 equal column blocks.

| rule | threshold |
|---|---|
| one-row drop at e | M(e…e+W−1) / M(e−W…e−1) ≤ 0.75 and M(row e) / M(row e−1) ≤ 0.75 |
| visible content | M(e−W…e−1) ≥ 1.5 % of the grey range |
| full width | blocks with a median above the edge ≥ 1.5 % of the grey range are informative (black blocks cannot show a darkening); ≥ 50 % of blocks informative and ≥ 90 % of them with block ratio ≤ 0.85 |
| lasts to the bottom | no later row where ≥ 90 % of the informative blocks brighten by ≥ 1/0.75, measured on the 25th percentile of each block over W rows (text lines cover less than three quarters of a block, so they do not end the overlay); H − e ≥ MIN_ROWS |
| text | ≥ 0.2 % of the pixels of rows e…H−1 ≥ frame max − 5 % of the grey range (text is drawn at full white; darkened content cannot reach it) |
| choice | the uppermost qualifying edge; first_row = e |

*Why:* the real Hitachi bar is not an opaque uniform band, so the 0.1.0 band-value rule never
fired on it. The overlay halves the row median in one row across the full width; that step, its
persistence to the bottom and the full-white text identify it. A first version measured the
"lasts to the bottom" test on row medians and was ended early by dense text lines; it is
measured per block on the 25th percentile instead. Limit: an end of a darkened stripe that falls
inside a text line covering more than three quarters of most column blocks is not seen (tested
control: a darkened stripe with sparse text that ends before the bottom is rejected).

**3. opaque_band — generic (the 0.1.0 rule, unchanged).**

| rule | threshold |
|---|---|
| band-like row | fraction of pixels equal to the row mode ≥ 0.50 |
| merge runs across text lines | gaps ≤ max(2, 1 % of rows) |
| height | ≥ MIN_ROWS |
| one band value | commonest mode v covers ≥ 60 % of the block's rows |
| text | ≥ 0.2 % of the block's pixels differ from v by > 25 % of the grey range |
| straight upper edge | each of the 3 rows above has < 35 % of its pixels equal to v |
| sharp step | mean or standard deviation step ≥ 10 % of the grey range |
| choice | the lowest qualifying block |

A single black last scan line never qualifies (MIN_ROWS). An opaque dark band with white text is
the zero-transparency limit of rule 2 and is usually found by it.

Result: `databar_first_row`, `databar_rows` = rows from there to the bottom of the frame,
`valid_rows` = rows above it, `kind` in `databar.csv`. The rows are recorded (OME ROI, tables)
and excluded from display scaling and measures, never removed.

Tests (synthetic, `tests/emproc/sem/test_sem_measures.py`): SmartSEM zones (also with clipped
near-white or black content directly above, 2 image rows below), Hitachi translucent overlays
(half intensity, dense text line, tick scale bar; very dark content; black columns; 8/16 bit;
two frame sizes) and opaque bands are found at the exact first row; controls without a bar
(plain content, black last row, saturated or clipped regions with irregular edges, zero-clipped
dark content, straight darkening without text, a darkened stripe ending before the bottom) give
none. Real-data validation is done outside this repository.

## 2. convert

For every `ok` micrograph: re-reads the source frame and checks its pixel SHA-256 against the
catalogue; writes `tif/<id>.ome.tif` with tifffile — the full stored frame, same dtype, zlib (or
no) compression; OME-XML (2016-06) with `PhysicalSizeX/Y` in µm copied from the vendor pixel size
(omitted when there is none), every vendor key as `<M K="key">label = value</M>` in one
MapAnnotation (namespace `emproc.sem/vendor-metadata`), the data bar as ROI `Rectangle` (X 0,
Y first row, full width, rows to the bottom). The XML is UTF-8 with literal non-ASCII characters
(see below); XML-forbidden control characters are replaced by U+FFFD and counted. No UUID or date
is written. Read-back check: pixel SHA-256, physical size (same text), OME recognised, MapAnnotation
entry count, and an offline structural check of the ImageDescription bytes (`ometiff.check_structure`:
UTF-8, XML declaration, `</OME>` at the end, no numeric character reference, OME 2016-06
namespace, one Image / Pixels / Channel, one TiffData IFD 0, µm units, unique IDs, no dangling
ROIRef / AnnotationRef; column `ome_structure`). Any difference makes the item fail.
`conversion.csv` records all of it plus the output file SHA-256.

*Encoding of the OME-XML (fix 1 after the 0.1.0 validation).* The XML is written to ImageDescription as UTF-8 bytes with
literal non-ASCII characters (the micro sign of `PhysicalSizeXUnit="µm"`, vendor values with
µ, °, μ), as the OME-TIFF specification and tifffile's own OME writer do. Version 0.1.0 wrote
ASCII with numeric character references (`&#181;m`); Bio-Formats 8.0.0 then opened the files
with TiffDelegateReader instead of OMETiffReader and reported PhysicalSizeX = 1 µm. Bisection
against a tifffile `ome=True` control showed that the character reference in the unit attribute
is the only trigger: the same XML with a literal µ, or without the unit attributes, is read as
OME-TIFF; UUID, XML declaration, newlines, Description, MapAnnotation, ROI, Creator, Software
tag and compression made no difference.

*Bio-Formats check (manual / optional).* Not part of the offline tests because it needs Java.
`tests/emproc/sem/test_sem_ometiff.py` has a test that runs only when the environment variable
`EMPROC_SEM_SHOWINF` names a program that behaves like Bio-Formats' `showinf` (bftools 8.0.0); it
requires the OME-TIFF format for files with and without MapAnnotation, data-bar ROI and pixel size,
8 and 16 bit. Any independent Bio-Formats reader can be used instead: the acceptance criterion is
reader = OMETiffReader and PhysicalSizeX/Y = the vendor pixel size in µm.

On Windows the conda `bftools` package installs only the POSIX shell script `<env>/bin/showinf`,
which cmd.exe cannot run, so the variable has nothing to point at. Call the jar directly instead.
Save this as `showinf.bat` anywhere and point `EMPROC_SEM_SHOWINF` at it (one line, paths from your
environment; `java.exe` is under `Library/lib/jvm/bin`, not `Library/bin`):

```bat
@echo off
"%CONDA_PREFIX%\Library\lib\jvm\bin\java.exe" -Djava.awt.headless=true ^
  -cp "%CONDA_PREFIX%\bin\bioformats_package.jar" loci.formats.tools.ImageInfo %*
```

The arm's own environment (`environment-emproc.yml`) carries no Java, so run this check from an
environment that has `bftools` and `openjdk` — `environment-lmproc.yml` provides both:

```bat
conda activate lmproc
set EMPROC_SEM_SHOWINF=<path to showinf.bat>
python -m unittest tests.emproc.sem.test_sem_ometiff.TestBioFormatsOptional -v
```

Verified on win-64 with bftools 8.0.0 and openjdk 17.0.18: all five variants are reported as
`[OME-TIFF]`. A `ClassNotFoundException: org.apache.log4j.Level` on stderr is expected and harmless
— the packaged jar has no log4j backend — and does not affect the exit code or the reported format.

Not done: XSD validation of the OME-XML (no validator in the environment).

## 3. render

From the OME-TIFF: display range = 0.1 and 99.9 percentiles (numpy linear) of the valid rows,
recorded in `display_ranges.csv`; `png/<id>__valid.png` = valid rows mapped linearly to 0–255,
block-mean reduced by the smallest integer factor that brings the longer side to ≤ `max_px`;
scale bar = largest `s × 10^k` (s from `series`) not above `scale_bar_fraction[1]` of the displayed
field width (it is ≥ `scale_bar_fraction[0]` for 1-2-5 and 0.10–0.25); bar length in pixels =
round(L / displayed pixel size); drawn bottom right, white on a black box, with a built-in 5 × 7
bitmap font. `scale_bars.csv` records L, label, pixels, the length the drawn bar represents and its
rounding error. No pixel size → no bar (recorded). `png/<id>__frame.png` = the full frame
unchanged (8- or 16-bit greyscale PNG). PNGs are written by SEmProc (zlib level 6, no
text/time chunks).

## 4. analyse

On the valid rows (`emproc/sem/quality.py`): exact histogram (`analysis/<id>__hist.csv`); counts and
fractions of pixels at the dtype maximum and at 0; noise sigma = 1.4826 · MAD(r) / 6 with r the
residual of the kernel [[1,−2,1],[−2,4,−2],[1,−2,1]], over 3 × 3 windows touching no clipped pixel
(white-noise assumption; scan-correlated noise is underestimated); variance of the 4-neighbour
Laplacian and that divided by the region variance; stripe index = share of the row-mean power
spectrum (linear trend removed, Hann window) at ≥ 0.1 cycles/row, with the standard deviation of
the row means minus their 9-row running mean and the peak period; drift = slope of the row means
and (bottom 10 % − top 10 %) / mean. Validated on synthetic ground truth only: noise sigma within
10 % (σ = 2, 5, 12), saturation counts exact, stripe index strictly increasing with stripe
amplitude. These are descriptive, not calibrated, measures.

## 5. report

`summary.md` (counts per step, conversion log, every error and warning), `acquisition_table.csv`,
`METHODS_sem.md` (one generated paragraph per source folder: instrument, kV, landing energy if
used, WD, detector, vacuum/pressure, probe current, dwell, averaging, noise-reduction mode,
magnification, frame size and pixel size as ranges, data bars, conversion; "not recorded" where the
metadata hold no value) and `run_info.json` (versions, configuration SHA-256, steps, code commit
read from `.git` when available, timestamp).

## Guarantees and limits

| guarantee | how | tested |
|---|---|---|
| sources read-only | files opened `rb`; census (size, mtime, SHA-256) before/after; run with every source file read-only | yes |
| lossless conversion | read-back pixel SHA-256 equals the source | yes |
| calibration traceable | pixel size copied with its unit; field-width cross-check; on a mismatch > 0.5 % no pixel size is passed on and the run ends with exit code 1, unless the configuration names the value to use | yes |
| no silent failure | per-item status in every table; exit 1 on any failed item; exit 2 on any refused configuration | yes |
| deterministic | sorted rows, fixed formatting, no timestamps outside run_info.json and improc_manifest.json | yes (two runs, identical bytes) |

Limits: no calibration-specimen check; multi-frame TIFFs are only listed; Hitachi BMP/JPEG images
are failed items in this release; RGB or multi-sample frames are failed items; image-quality measures are
validated on synthetic data only; data-bar thresholds are fixed and tested on synthetic frames only.
