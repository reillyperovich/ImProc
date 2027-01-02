# SEmProc workflow — steps, outputs, guarantees, limits

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060.
Code: `emproc/sem/`.

```
sources (read-only) ─► catalog ─► convert ─► render
                          │          └──────► analyse
                          └──────────────────────────► report (all tables)
```

Every table is written by `emproc.sem.tables`: UTF-8, LF, header row, rows sorted, floats as
`format(v, ".10g")` (the grey values of a 64-bit float picture in `__hist.csv` with all digits), booleans `true`/`false`, empty cell = no value. Paths inside `work_dir` are
relative to it; source paths are absolute. The only files with a timestamp are
`report/run_info.json` and the run manifest `improc_manifest.json` (run id and start time; see
`docs/PROVENANCE.md`). Since 1.2.0 the OME-TIFFs and PNGs also carry the ImProc provenance record (tool, version,
step, citation; for an OME-TIFF the conversion identifier of its source), which by default ends with the run id,
install id, start time and configuration hash of the run, as in 1.1.0. With `--identical-bytes` (or
`IMPROC_IDENTICAL_BYTES=1`) the record leaves these four out, and two runs over the same sources give byte-identical
outputs otherwise (tested). Without the switch, two runs differ only in the records of the OME-TIFFs and PNGs and in
the column `out_sha256` of `convert/conversion.csv` (tested); pixels and every other table are the same. A run manifest that cannot be written ends the run with exit code 1; `python -m improc verify
<work_dir>` checks the folder later.

## 1. catalog

Reads the source tree (sorted walk; `exclude_globs` matched with `fnmatch` against the
source-relative path with `/`).

**Recognition by signature** (never by the words of a file name). The ending says which files are opened: `.tif` and `.tiff` as TIFF, `.txt` as a sidecar, and the
files that a sidecar names. A SmartSEM picture with another ending or none is not read, and a warning in `errors.csv` names it (since 1.5):

| kind | signature |
|---|---|
| `zeiss_tiff` | TIFF whose first page carries tag 34118 (CZ_SEM), one page |
| `zeiss_multiframe` | same, more than one page: listed and skipped with a warning |
| `hitachi_sidecar` | `.txt` whose first non-empty line is `[SemImageFile]` and whose `ImageName` (or `FileName`) exists in the same folder |
| `hitachi_image` | the image named by such a sidecar (`ImageName`, or `FileName` in the files of the S-3600N): TIFF, and JPEG and BMP since 1.5 |
| `hitachi_sidecar_orphan` | sidecar whose image is absent, or a text of another form that is not read, such as that of the HF5000 (warning; the note says which) |
| `hitachi_sidecar_unreadable` | sidecar whose text cannot be read, for example in an encoding that `catalog.sidecar_encodings` does not allow (error in `errors.csv`, exit code 1) |
| `text_unreadable` | `.txt` that cannot be opened, so it may be a sidecar that was not recognised (warning in `errors.csv`) |
| `zeiss_tag_unreadable` | TIFF whose tag 34118 tifffile could not read and dropped (for example a value beyond the end of a truncated file); the tifffile message is in `note` (warning in `errors.csv`) |
| `tiff_other`, `tiff_unreadable`, `other` | everything else (`tiff_unreadable`, and a TIFF, JPEG or BMP whose own sidecar names another image: warning in `errors.csv`) |

**Which sidecar belongs to an image (Hitachi).** The sidecar that names the image in `ImageName`. When several do,
the one that also has the name of the image is used, and the others are errors (exit code 1); until 1.4.0 the
first in alphabetical order was used. When the sidecar with the image's own name names another image, or when
several with different contents name it and none has its name, the files were renamed, and the micrograph is
`failed`: its pixel size, sample and voltage cannot be known. Byte-identical images whose sidecars state different
sizes get no pixel size (`refused_sidecars`). When the only sidecar that names an image has another name, and an
image with that other name lies beside it, the image is `failed` too; when no such image lies there, the sidecar is
used and a warning names the image. All of this since 1.4.1.

**Same pixels, two sizes.** Files that differ but hold the same pixels are listed in `duplicates.csv` and all of them
are converted. When their pixel sizes differ (an edited copy beside its original), a warning names them: at most one
of the sizes can be right (since 1.4.1).

A source file that cannot be read (`tiff_unreadable`, `text_unreadable`, `zeiss_tag_unreadable`) is skipped with a
warning in `errors.csv`: it is not processed, and the warning does not change the exit code (the maintainer's
decision for 1.2.0). Read the warnings and the `kind` column of `files.csv` before using a run.

A run that finds no micrograph in its source folders is not a success: an error row says so and the exit code is 1 (since
1.4.1; earlier 0).

An image that a viewer shows with its high stored values dark is a failed item (since 1.4.1): the stored values are
converted as they are, so the result would be the negative. That is an image stored as WhiteIsZero, or with a colour
table that runs from light to dark. The grey table of SmartSEM files rises and is converted. An image with any other
table that is not a plain grey ramp (tinted, with entries kept for coloured annotation, a rainbow) is converted, too,
with a line in `reader_notes.csv`: the grey values are kept, the colours are not.

**Duplicates.** SHA-256 of every candidate file. Byte-identical files form one set (`kind file` in
`duplicates.csv`); the first by (source index, path) is the representative and the only row in
`micrographs.csv`, whose `duplicate_of` lists the other copies (`;`-separated paths). A link to a file is no copy: its role is `same_file`, and
`duplicate_of` does not name it; a file that two sources hold is listed once (both since 1.5). Different
files with identical pixels (pixel SHA-256) are listed as `kind pixels` sets but not merged.

**Pixel SHA-256** = SHA-256 of `"<dtype>|<rows>x<cols>|"` (dtype in the short form of numpy: `|u1` for 8 bits,
`<u2` for 16 bits) followed by the C-order little-endian pixel bytes, so it does not depend on the container.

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
  loses keys whose label line is upper case (e.g. `TEST 1.8V = 1.80 V`); a key or label in which the two parsers
  differ is written to `reader_notes.csv`. It keeps a value with a two-token unit (`1.00 K X`) as text, without a note. If tifffile's parser fails,
  the raw parser is used alone (`metadata_parser = raw`).
- Hitachi (`emproc/sem/hitachi.py`): encoding from the BOM (UTF-16 / UTF-8), else UTF-16-LE if
  every other byte is NUL, else UTF-8 then cp1252, restricted to `catalog.sidecar_encodings`.
  Parsed **line by line, split at the first `=`** (values may contain `=`, e.g. `Condition`).
- Both: text that is no key of its own (the second line of a SmartSEM user text, a Hitachi line without `=`, the second
  value of a repeated Hitachi key) is kept in `metadata_long.csv` and in the OME-TIFF as `<key> (line <number>)`, with
  the number of the line in the tag or sidecar, and noted in `reader_notes.csv` (since 1.4.1). The core fields do not use it.

**Normalised core fields** (`micrographs.csv`, then the extra columns `serial_raw, pixel_sha256,
source_index, relpath, folder, n_vendor_keys, metadata_parser, metadata_encoding,
pixel_size_source_key, calibration_check, calibration_rel_diff, pixel_size_header_nm,
pixel_size_field_width_nm, calibration_decision, status, message, calibration_tolerance,
pixel_size_scaling, calibration_basis, source_format, drawn_scale_px, drawn_scale_um, drawn_scale_check, sidecar_file, sidecar_sha256, tilt_correction, tilt_correction_deg, averaging_applied, pixel_time_us, stage_tilt_stored, beam_deceleration`; `calibration_tolerance` and `pixel_size_scaling` since 1.2.0,
`calibration_basis` since 1.4.1, `source_format` (TIFF, JPEG, BMP or `TIFF with JPEG`) and the last eleven since 1.5; `beam_deceleration` is `true` or blank).

| field | Zeiss key (unit as stored) | Hitachi key (documented unit) |
|---|---|---|
| instrument / serial (+ `serial_raw` verbatim) | `sv_serial_number`: serial = `NN-NN` or ten digits at the end, instrument = the text before it (since 1.4.1); any other value is split at the LAST `-`; no `-` → instrument blank (format_unknown), serial = whole value. Since 1.5 an instrument that is blank after this is taken from `dp_sem` | `InstructName` / `SerialNumber` |
| software_version | `sv_version` | `SemVersion` |
| date / time | `ap_date` (`DD Mon YYYY`) / `ap_time` | `Date` (MM/DD/YYYY; blank where the same microscope writes the day first) / `Time` |
| pixel_size_x_nm (= y) | `ap_image_pixel_size`; if that key is absent, `ap_pixel_size`, which SmartSEM defines for a 1024-pixel raster: the pixel size of the stored image is then that value × 1024 / columns (e.g. 5.825 nm on a 512-column frame = 11.65 nm), and `pixel_size_scaling` reads `ap_pixel_size x 1024 / <columns>`. The columns are those of the raster that the header names (`dp_image_store`), not of the frame, so a cropped copy is noticed (since 1.4.1). Since 1.2.0; 1.1.0 used the value as stored, so the cross-check reported `mismatch` on any frame not 1024 wide (`KNOWN_ISSUES.md` 12). Since 1.5 the fourth unnamed value (`_unnamed_03`, metres for 1024 columns) replaces an `ap_image_pixel_size` that is the same with too few digits, and is the size of a header without names (`not_checked`) | `PixelSize` (nm), never scaled |
| field_width_um / height | `ap_width` / `ap_height` | `FOV` (unit in the value) / not recorded |
| magnification | `ap_mag` (`X`, `K X`) | `Magnification` |
| accelerating_voltage_kv | `ap_actualkv`; since 1.5 blank (`beam_off:ap_actualkv`) for 0 kV: the picture was saved after the high voltage had been switched off | `AcceleratingVoltage` (`NNN Volt`) |
| landing_energy_kv | `ap_landing_energy`, only if `dp_stage_bias_high` (beam deceleration) is On, or (since 1.5) `dp_tandem_deceleration`, a second switch of newer microscopes, | blank: not recorded (TODO), or since 1.5 `not_applicable` where `DecelerationVoltage` is 0 and `ambiguous` where it is another number |
| working_distance_mm | `ap_wd` | `WorkingDistance` (`NNN um`) |
| detector / detector_b / mixing | `dp_detector_channel` / `dp_implied_detector` / `dp_mixing` | `SignalName` / `SubSignalName` / not recorded |
| vacuum_mode / chamber_pressure_pa | `dp_vac_mode` / `ap_chamber_pressure` | `Vacuum` blank = `high vacuum`; number (Pa) = `variable pressure`; since 1.5 `High` and `Low` = `high vacuum` and `low vacuum`, without a pressure; of a tabletop model (`InstructName` begins with `TM`) `High`, or a number below 6 (0, too), is given as `setting <value> (pressure not recorded)`, and a blank entry gives no mode |
| probe_current_a | `ap_iprobe`; since 1.5 blank (`placeholder:ap_iprobe`) for `200.0 nA` and for less than 1 pA, which are no measured values (see below) | `ProbeCurrent` (unit in the value) |
| dwell_time_ns | `dp_dwell_time` as stored: 50 or 100 ns whatever the scan speed, NOT the time per pixel (see below) | `DwellTime` (unit in the value; number only = unit_unknown) |
| line / frame averaging, noise_reduction_mode | `ap_line_average_count`, `ap_frame_average_count`, `dp_noise_reduction` | not recorded (TODO: ScanSpeed, TotalFrameNumber) |
| averaging_applied (since 1.5) | `line N`, `frame N` or `none`, from `dp_noise_reduction` and the count that belongs to it | not recorded |
| pixel_time_us (since 1.5) | an upper limit: `ap_line_time` / columns of the raster, × N for a frame mode; without a line time `ap_frame_time` (its upper end, because it is rounded: 1.95 min for `1.9 Mins`) / pixels; blank where the two differ by more than 10 %, or one has a unit that is not known | not recorded |
| scan_rotation_deg | `ap_scanrotation`; since 1.5 blank (`not_applicable:dp_scan_rot`) for an angle that is stored while the rotation is off | `RasterRotation` (no unit: unit_unknown) |
| stage_x/y/z_mm | `ap_stage_at_x/y/z` | `StagePositionX/Y/Z` (TODO: nm assumed; X and Y of 0 with the others blank are no position, since 1.5) |
| stage_tilt / rotation_deg | `ap_stage_at_t` / `ap_stage_at_r` | `StagePositionT` / `R` (no unit: unit_unknown; since 1.5 the number of `StagePositionT` stands in `stage_tilt_stored`) |
| tilt_correction / tilt_correction_deg (since 1.5) | `dp_tilt_correction` (`On`, `Off`; German `Ein`, `Aus`) / `ap_tilt_angle`, which is filled in when the correction is off, too | `TiltCompensation`: 0 = `false`, another number = blank (`ambiguous`); not recorded without this key / blank |
| cryo_stage_fitted / set_c / actual_c | `dp_cryo_stage_fitted`; `ap_cryo_stage_set_t` / `_actual_t` only if fitted | not recorded |
| user_text / sample_id / operator_text | `sv_user_text` / `sv_sample_id` / `sv_operator` | `Comment` / `SampleName` / `UserName` |

Three SmartSEM values do not mean what their names say. This was found in 312 public headers of 25 instruments (SmartSEM of 2008 to 2024), not in the
documentation of Zeiss; the largest probe current is from its data sheets:

- `ap_line_average_count` and `ap_frame_average_count` are both always filled in, but only the one of the mode in `dp_noise_reduction` took effect.
  The header calls `ap_frame_time` the cycle time, the time of one complete cycle with the selected noise reduction and speed.
  In the line modes and in pixel averaging the frame time is rows × line time whatever the frame count is (1 to 100); in the frame modes it is N times that (4 pictures with N above 1). `Frame Int. Busy` means that the picture was saved before
  all frames were taken; how many were is not known, so `averaging_applied` and `pixel_time_us` are blank then. The methods text names every picture saved with `Busy`.
- `dp_dwell_time` is 50 or 100 ns at every scan speed from 1 to 12. In most of these headers (an observation, with exceptions) one pass takes 100 to 113 ns × 2^(speed − 1) for each pixel, whichever
  of the two is stored. The line time gives an upper limit of the time per pixel (it contains the fly-back, 52 µs or more for each line, and waiting for the mains
  where `dp_mains_sync` is on, which made it up to 53 % longer): 0.45, 0.9,
  1.65, 3.3, 6.5, 12.9 and 25.7 µs for one pass at the speeds 3 to 9.
- `ap_iprobe` is exactly `200.0 nA` in 110 of the 312 headers, in every picture of 10 of the 25 instruments, at 1 to 20 kV and with apertures of 20 to 120 µm. Instruments of one model (Supra 40) have `240 pA` and
  `200.0 nA` for the same voltage and aperture, without and with its high-current mode. The data sheets of SUPRA and ULTRA name 20 or 100 nA as the largest
  probe current, the manual of SmartSEM 6 40 or 100 nA. Why the value is written is not known. The 8 public pictures of one Sigma 300 have `0.1 pA` with an aperture of 60 µm; the manual
  of this model names 3 pA as the smallest probe current. Less than 1 pA is left blank, too.

Rules: a unit is converted only if it is in the tables of `emproc/sem/units.py` (exact decimal
arithmetic; micro may be `u`, U+00B5 or U+03BC). Anything else leaves the field blank and adds
`unit_unknown:<key>`; an unreadable value adds `format_unknown:<key>`; absent or empty keys list
the field name. `missing_fields.csv` gives every blank field of a micrograph that was read with its reason (`absent`, `empty`,
`unit_unknown:…`, `format_unknown:…`, `ambiguous:…`, `out_of_range`, `placeholder:…`, `beam_off:…`, `raster_unknown:…`, `refused:…`, `not_recorded_by_vendor`, `not_applicable:…`); the
`missing_fields` column leaves out the last two. The fields of a micrograph with the status `failed` are all blank, and `message` gives the reason. **The pixel size is never derived from the
magnification.** Calibration cross-check: pixel size × columns (rows) against the stored field
width (height); `calibration_check = mismatch` above the tolerance, `ok` at or below it, `not_checked` when the
file holds no second value. The column `calibration_basis` names the second value. Where neither a field width
nor a field height is stored it is, since 1.4.1:

* Zeiss: the fourth unnamed value of the tag (metres per pixel of a 1024-column raster) × 1024, or `ap_pixel_size` × 1024;
* Hitachi: `PixelSize` × the columns of `DataSize`, which must be 127 mm / `Magnification` (164 mm for the TM3000), the
  width of the photograph for which Hitachi defines the magnification. In 641 public files of nine models this holds
  within 0.06 %, and the bar in the picture agrees in 617 of the 620 pictures in which it was read. The pixel size is
  compared with it, never taken from it. For the models on which the rule was measured (S-3400, S-3600N, S-4800, SU-70,
  SU3500, SU3800, SU6600, SU8000, SU8200, SU8600, TM3000, TM4000) a width that is more than 5 % away (or more than
  `catalog.calibration_tolerance`, when that is larger) contradicts the
  magnification: the micrograph reads `mismatch` and gets no bar. Between 0.5 % and 5 %, and for any other model, it reads
  `not_checked`: other instruments of the model TM3000 have 162 and 170 mm.

A frame whose columns differ from the raster that the header names was cropped or resized after it was saved: it reads
`mismatch` when its width then differs from the field width by more than the tolerance. Where only the rows differ and no field height is stored, it reads `not_checked`: the data bar may have been
cut off (the size is right) or the picture squeezed (it is right for X only). So does a Zeiss image whose header says
that it was made with the ion beam (`DP_FIB_IMAGING` is not `SEM`): no public file was found that shows whether `AP_IMAGE_PIXEL_SIZE` or `AP_FIB_PIXEL_SIZE`
belongs to the pixels of such an image. The warning, the refusal and the methods text name it. A pixel size of zero, below zero, or outside 1 pm to 1 mm is no pixel size. An `ok` cannot show that a
picture was cut out and enlarged back to its first raster: only the bar in the picture can. **Whatever is
`not_checked` or has no size is a warning** in `errors.csv`, on the screen (with the names) and in `summary.md`; the
exit code stays 0. The tolerance is the setting `catalog.calibration_tolerance` (a fraction above 0 and at most 0.1; default 0.005
= 0.5 %, the value of 1.1.0); the value used is written to the column `calibration_tolerance` of every row and
to `report/run_info.json`; what 0.5 % rests on is said below. Both candidate values are kept in
every row: `pixel_size_header_nm` (the header key, scaled as above for `ap_pixel_size`) and
`pixel_size_field_width_nm` (field width, or the second value in its place, / columns). The label of the data
bar is not read: that needs text recognition, which is not a dependency (TODO).

**The scale in the picture** (since 1.5, `emproc/sem/drawn_scale.py`; Hitachi, and Zeiss pictures with an information bar). Its pixels times the pixel size must be near 1, 2, 3, 4 or 5 times a
power of ten (within 1 %, or 4 pixels if that is more; Zeiss: 1.5 pixels for each 1,024 columns). If not, `calibration_check` reads `scale_mismatch` (or `mismatch`, when the field width contradicts the size, too), and the size is refused
(`refused_drawn_scale`, exit code 1) unless `pixel_size` was chosen for the file. **It can contradict, not confirm:** a wrong factor of 2, 2.5, 5 or 10 passes, so
`drawn_scale_check = agrees` never turns `not_checked` into `ok`. An empty `drawn_scale_check` means that no scale was measured, and then the picture
confirms nothing: a picture that was enlarged can have lost its scale, or the blurred one is not recognised. `catalog` and `report/summary.md` say in how many pictures it was compared.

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
bar or a calibration specimen; the choice applies to every mismatching micrograph of the run, or, with `catalog.on_calibration_mismatch_of` (since 1.5), to single files. `field_width` is
refused where the stored height contradicts the stored width, and a warning names each micrograph whose frame is not
the raster of its header: there `pixel_size` is right for a cropped and wrong for a resized picture, `field_width` the
other way round (both since 1.4.1). `field_width` is also refused where the file holds no field width that can be read and only the magnification
contradicts the pixel size: no size is taken from the magnification. The same holds for a field width that gives pixels outside 1 pm to 1 mm.

**Steps that are run apart** (since 1.4.1). `render` stops for a micrograph whose OME-TIFF holds another pixel size than
`micrographs.csv` (catalog was run again, convert was not), and `report` ends with exit code 1 when the table, the
OME-TIFF and the scale bar do not hold one size. Each of `catalog`, `convert`, `render` and `analyse` writes its version of SEmProc to `made_by.csv` in its folder (since 1.5). `report` ends with exit code 1, and the methods text names the files, when the OME-TIFFs, pictures or measured values were made by another version than the catalogue: after an update, run `--steps all`. `convert`, `render` and `analyse` move the files of an earlier run that they
did not make again to `_superseded/` and name them in `errors.csv` (since 1.5; nothing is deleted). When a source folder holds no file or cannot be read, `catalog` gives an error, because a disk can be away, and nothing is moved. An OME-TIFF or a PNG gets its name when it is whole, and the OME-TIFF when both readers have found it right. After a `catalog` of a version before 1.5, or with other values of `sources`, `exclude_globs`, `catalog` or `databar` than the run has (`catalog/settings.csv`), the steps `convert`, `render`, `analyse`
and `report` stop with exit code 1: run all steps again, so that every pixel size is checked. Patterns of `exclude_globs` in another order, or a source folder that is
reached through a link to the same folder, are the same settings; a folder that was moved, or a link that leads to another folder now, is not. When `catalog` itself cannot finish, for example because
one of its tables is open in Excel, no later step of that run starts (`NOT RUN` in the last line, exit code 1), because it could take the pixel sizes of an
earlier run: close the table and run the same steps again, with `catalog`. A later step that is run alone stops, too, until `catalog` has finished:
`catalog/_unfinished/` holds a mark for that time. `render` and `analyse` without `convert` name in a `WARNING` each source file that is not the one that was converted.

**What the scaling and the tolerance rest on, and how to measure them.** The scaling of `ap_pixel_size` and of the fourth
unnamed value by 1024 / columns rests on 398 public SmartSEM headers of 41 named instruments, with frames of 512 to 3072
columns: the stored field width divided by the fourth unnamed value is 1023.6 to 1024.4. One public micrograph has
`ap_pixel_size` only (512 columns, 5.825 nm, field width 5.965 µm): scaled, the two agree within 0.01 %; as stored they
differ by a factor of 2. The default tolerance of 0.5 % lies between the two groups that were found in 816 readable public
micrographs: where the values of the file agree they differ by at most 0.13 %, and in the four that ImProc refuses by 0.97 %
or more. A picture that was cropped by less than 0.5 % of its width is therefore not found.

The measurement reads only `micrographs.csv` (no image, no header):

```bat
python -m emproc.sem.tools.calibration_agreement --catalog <work_dir>/catalog/micrographs.csv [--catalog ...] --out <folder outside the repository> [--tolerance 0.005] [--tolerances 0.0001,0.001,0.005,0.01,0.05]
```

Per micrograph, `calibration_agreement.csv`: the header pixel size and the key it came from, whether it was
scaled and the value as stored, the columns and rows, the field width and height, the pixel size each implies,
the relative difference to each and the larger of the two (the value of `calibration_rel_diff`), the same
without the scaling, and the outcome at `--tolerance` (`ok`, `mismatch`, `not_checked` without a header pixel
size or a stored field width or height, `not_read` for a micrograph the catalogue could not read). This table
names the files: keep it with the data. `calibration_agreement_summary.json` and the printed lines hold, per
family (column `vendor`), key, scaling and column count, the number of micrographs and of those compared, the
outcome counts, the largest relative difference, the number above each of `--tolerances` and, for scaled
groups, how many would be within `--tolerance` without the scaling: no path, file name, id, instrument, serial
number or value of a pixel size or a field width, so that a run on data that must stay private can be reported
by its printed lines alone. A micrograph found again (the same SHA-256 in another catalogue, or the second file
of a paired Hitachi twin) is listed but counted once. Exit code 0 every micrograph compared within
`--tolerance` (default 0.5 %); 1 at least one mismatch, or nothing compared; 2 wrong input (a catalogue that
cannot be read, lacks a column, was written before the scaling, or holds a number that is not one; a tolerance
outside 0 < v < 1; `--out` inside the code repository; a value of `IMPROC_IDENTICAL_BYTES` other than 1, 0 or
empty). `--identical-bytes` is accepted, as on every command line, and changes nothing here. An earlier output is
moved to `_superseded/`.

### Data-bar algorithm (`emproc/sem/databar.py`, method `row_stats_v2`)

Both vendors store the full scan frame; an annotated image has an information bar drawn over its
bottom rows. (Some Hitachi models, and SmartSEM in some pictures, draw the text and the scale straight into the image, without a
bar: see `tick_bar` under render for the Hitachi models.) The bar height is never assumed. Three layouts are recognised from row statistics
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
the zero-transparency limit of rule 2 and is usually found by it. White text on black below a picture that is black there,
too, has no edge and is not found (1 of 159 public Zeiss pictures, a reduced raster on black). These rows then count as
image in the measures, and the scale bar of ImProc can lie on the text.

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
(omitted when there is none), every vendor key as `<M K="key">label = value</M>` (the value alone for Hitachi and for unnamed values) in one
MapAnnotation (namespace `emproc.sem/vendor-metadata`), the ImProc record in a second MapAnnotation
(namespace `improc-provenance/2`, since 1.2.0), the data bar as ROI `Rectangle` (X 0,
Y first row, full width, rows to the bottom). The XML is UTF-8 with literal non-ASCII characters
(see below); XML-forbidden control characters are replaced by U+FFFD and counted. No UUID attribute
and no acquisition date of OME is written; the ImProc record holds the run id and start time, unless `--identical-bytes` is given. Read-back check with two readers, tifffile (which also wrote the file) and Pillow (since 1.4.1; it shares no
code with tifffile): pixel SHA-256 (columns `pixel_sha256_readback` and `pixel_sha256_readback_2`) and physical size (same
text). Pillow holds the pixel types uint8, uint16, int16, int32 and float32; for any other type the second column is empty and
a warning says so. With tifffile also: OME recognised, entry count of
the vendor MapAnnotation, and an offline structural check of the ImageDescription bytes (`ometiff.check_structure`:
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
`EMPROC_SEM_SHOWINF` names a program that behaves like Bio-Formats' `showinf`; it
requires the OME-TIFF format for files with and without MapAnnotation, data-bar ROI and pixel size,
8 and 16 bit. Any independent Bio-Formats reader can be used instead: the acceptance criterion is
reader = OMETiffReader and PhysicalSizeX/Y = the vendor pixel size in µm.

The LmProc environment has the jar of Bio-Formats and no `showinf` launcher (up to 1.4.2 the conda package `bftools` had
one, for Linux and macOS only). Call the jar directly. On Windows, save this as `showinf.bat` anywhere and point
`EMPROC_SEM_SHOWINF` at it (paths from your environment; `java.exe` is under `Library/lib/jvm/bin`, not `Library/bin`):

```bat
@echo off
"%CONDA_PREFIX%\Library\lib\jvm\bin\java.exe" -Djava.awt.headless=true ^
  -cp "%CONDA_PREFIX%\share\bioformats-9.0.0\bioformats_package.jar" loci.formats.tools.ImageInfo %*
```

On Linux and macOS, save this as `showinf` and make it executable (`chmod +x showinf`):

```bash
#!/bin/sh
exec "$CONDA_PREFIX/lib/jvm/bin/java" -Djava.awt.headless=true \
  -cp "$CONDA_PREFIX/share/bioformats-9.0.0/bioformats_package.jar" loci.formats.tools.ImageInfo "$@"
```

The arm's own environment (`environment-emproc.yml`) carries no Java, so run this check from an
environment that has `openjdk` and Bio-Formats, the LmProc environment:

```bat
conda activate lmproc
python -m lmproc.tools.get_bioformats
set EMPROC_SEM_SHOWINF=<path to showinf.bat>
python -m unittest tests.emproc.sem.test_sem_ometiff.TestBioFormatsOptional -v
```

Verified on win-64 with Bio-Formats 8.0.0 and on Linux (x86-64) with Bio-Formats 9.0.0, both with openjdk 17.0.18: all five
variants are reported as `[OME-TIFF]`. A `ClassNotFoundException: org.apache.log4j.Level` on stderr is expected and harmless
— the packaged jar has no log4j backend — and does not affect the exit code or the reported format.

Not done: XSD validation of the OME-XML (no validator in the environment).

## 3. render

`render` and `analyse` compare each OME-TIFF with `out_sha256` of `convert/conversion.csv` first; a file that differs is
not used, and the micrograph is `failed` (since 1.4.0).

From the OME-TIFF: `png/<id>__valid.png` = the valid rows at their stored grey levels. An 8- or 16-bit
frame of unsigned whole numbers keeps its values and bit depth: there is no display stretch, so brightness and contrast are those
the instrument stored (since 1.2.0; until then the valid rows were mapped linearly to 0–255 between their
0.1 and 99.9 percentiles, which also made the noise of a frame with a narrow grey range more visible).
Only a frame of another dtype (float or signed 16-bit, for example), which has no stored grey scale a PNG can hold, is
still mapped linearly to 0–255 between those percentiles (numpy linear). `display_ranges.csv` records per
PNG the column `mapping` (`stored grey levels` or `linear between display_low and display_high`) and the
grey values shown as black and white (`display_low`, `display_high`: 0 and the dtype maximum for stored
grey levels; `p_low` and `p_high` empty). The valid rows are block-mean reduced (means rounded half up)
by the smallest integer factor that brings the longer side to ≤ `max_px`;
scale bar = largest `s × 10^k` (s from `series`) not above `scale_bar_fraction[1]` of the displayed
field width (it is ≥ `scale_bar_fraction[0]` for 1-2-5 and 0.10–0.25); bar length in pixels =
round(L / displayed pixel size); drawn bottom right, at the dtype maximum on a box at 0, with a built-in 5 × 7
bitmap font. Some Hitachi pictures (seen from SU8000, SU8200, SU3500, SU6600, S-3400 and TM4000) have the legend of the microscope drawn
straight into the image, without an information bar: its scale of eleven white strokes and its length are then at the
bottom right and belong to the valid rows. In Hitachi pictures `databar.tick_bar` looks for these strokes, and where the box
of ImProc's bar would cover them it is drawn at the top right instead, with the same length (since 1.4.1; before, it covered
part of the scale of the microscope). It found them in all public pictures that were tried: 142 TIFF files, and 23 JPEG files
that were saved as TIFF. In a copy that was made smaller or smoother, saved as a JPEG of low quality, cut strongly, widened
at the right, stretched in contrast or inverted, or where white specimen touches the first or the last stroke or stands one
step beside them, it can miss them, and the bar then lies on them. Eleven equal white lines or
dots of the specimen at this place can be taken for a scale; the bar is then at the top right. The length of the bar is right
in both cases. `scale_bars.csv` records L, label, pixels, the length the drawn bar represents and its
rounding error (also in words, column `reason`, above 1 %), the place of the bar (column `place`: `bottom right`,
`top right`, or empty without a bar), and the outcome of the cross-check. No pixel size → no bar (recorded). `png/<id>__frame.png` = the full frame
unchanged (8- or 16-bit greyscale PNG; not written for a frame of another dtype, column `message` of `display_ranges.csv`). PNGs are written by SEmProc (zlib level 6, no time chunk; the only
text chunk is the ImProc record, one `iTXt` chunk added after writing, since 1.2.0).

## 4. analyse

On the valid rows (`emproc/sem/quality.py`): exact histogram (`analysis/<id>__hist.csv`); counts and
fractions of pixels at the dtype maximum and at 0, and since 1.5 at the values where the picture is clipped (many microscopes clip white at
254, not 255: `white_level`, `white_fraction`, `black_level`, `black_fraction`); noise sigma = 1.4826 · MAD(r) / 6 with r the
residual of the kernel [[1,−2,1],[−2,4,−2],[1,−2,1]], over 3 × 3 windows touching no clipped pixel
(white-noise assumption; scan-correlated noise is underestimated; the value goes in steps of 0.247 grey levels, because the grey
values are whole numbers, so a noise below about 1.2 can be more than 10 % off; many clipped pixels make it too low, because the
windows that are left are the quiet ones: 1 % at 0.2 % clipped, 6 % at 3 %, 21 % at 17 %, 34 % at 35 %, measured with white
noise of 10 grey levels; fine texture is counted as noise); variance of the 4-neighbour
Laplacian and that divided by the region variance (`sharpness_laplacian_var`, `sharpness_rel`; white noise of standard deviation
s adds 20 s² to the first, so a noisy blurred picture can have a larger value than a sharp quiet one: compare only pictures of
like noise); stripe index = share of the row-mean power
spectrum (linear trend removed, Hann window, constant term left out) at ≥ 0.1 cycles/row, with the standard deviation of
the row means without their linear trend minus the 9-row running mean of these (the first and the last value repeated at the ends) and the peak period (the index is a share, not an amount: noise without any
stripes has about 0.8, because 0.8 of the frequencies are above the limit, and the same stripes give a small index on a picture
with much content; compare it only between pictures of like content, and read it with `stripe_hf_std`); drift = slope of the row means
and (bottom 10 % − top 10 %) / mean. Validated on synthetic ground truth only: noise sigma within
10 % (σ = 2, 5, 12), saturation counts exact, stripe index strictly increasing with stripe
amplitude. These are descriptive, not calibrated, measures.

## 5. report

`summary.md` (counts per step, conversion log, every error and warning, since 1.4.2 also each step of the run that ended with `FAILED`), `acquisition_table.csv`,
`METHODS_sem.md` (one generated paragraph per source folder: instrument, kV, landing energy if
used, WD, detector, vacuum/pressure, probe current, an upper limit of the time per pixel and the averaging that took effect (since 1.5; before, the stored dwell time and both counts), noise-reduction mode,
magnification, frame size and pixel size as ranges, data bars, conversion; "not recorded" where the
metadata hold no value; since 1.4.2 also a stage tilt of 1 degree or more, and a paragraph for a folder that holds only copies; since 1.5 the copies in a folder with other pictures and the number of different pictures, the number of files that could not be read or were left out ("Not described: N files"; the reasons are in `catalog/errors.csv`), and the number of further TIFF, JPEG and BMP files that have no metadata of a microscope and no text file: perhaps their text files were lost. PNG exports and the `._` files of macOS are not in these numbers; "not used" where the values in the file contradict each other) and `run_info.json` (versions, configuration SHA-256, steps, code commit
read from `.git` when available, timestamp; since 1.2.0 also `calibration_tolerance` and
`on_calibration_mismatch`).

## Guarantees and limits

| guarantee | how | tested |
|---|---|---|
| sources read-only | files opened `rb`; census (size, mtime, SHA-256) before/after; run with every source file read-only | yes |
| lossless conversion | read-back pixel SHA-256 equals the source, with two readers (tifffile, Pillow) | yes |
| calibration traceable | pixel size copied with its unit (`ap_pixel_size` scaled to the stored raster); field-width cross-check; on a mismatch above `catalog.calibration_tolerance` (default 0.5 %) no pixel size is passed on and the run ends with exit code 1, unless the configuration names the value to use | yes |
| no silent failure | per-item status in every table; exit 1 on any failed item; exit 2 on any refused configuration | yes |
| deterministic | sorted rows, fixed formatting, no timestamps outside run_info.json, improc_manifest.json and, by default, the record embedded in OME-TIFFs and PNGs | yes (two runs with `--identical-bytes`, identical bytes) |

Limits: no calibration-specimen check; the pixel size holds across the beam: on a surface parallel to a tilted stage, lengths up the slope are
too short by the cosine of the angle, unless the tilt correction of the microscope was on (the methods text names such micrographs, since 1.4.2). With the correction on, lengths
in Y are right along a surface tilted by its angle, and too long by 1/cosine across the beam: a `WARNING` and `errors.csv` name such micrographs (since 1.5); multi-frame SmartSEM TIFFs are only listed; a Hitachi TIFF with more than one
image is a failed item (since 1.4.1; a page marked as a smaller copy does not count); the grey
values of a JPEG are those that the file holds, close to but not equal to those of the detector (reader note), and damage inside a JPEG that
is not cut short cannot be seen; a colour picture is a failed item unless red, green and blue are equal in every pixel (since 1.5); image-quality measures are
validated on synthetic data only; data-bar thresholds are fixed and tested on synthetic frames only.
