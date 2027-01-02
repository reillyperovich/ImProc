# lmproc.qc input tables

The QC steps do not decide what an image is. A study states it in three tables that it builds itself (from its
catalogue, its sample records and its own decisions) and places in one QC folder (`--qc`). This document lists every
column that a step reads; `python -m lmproc.qc validate --qc <folder> [--steps ...] [--config <yaml>]` checks a folder
against it before any step runs (implementation: `lmproc/qc/schema.py`; the column lists below follow it and say more in some places).

Conventions

* Tables are CSV files with a header row, UTF-8. Lists inside a cell are separated by `;` (no spaces).
* `item_id` is a text without `;`, `/` and `\`; it must be unique in tables 01 and 04 and identical in both. Every step reads it
  as text, so `001` keeps its leading zeros and is not the same id as `1`.
* A column is required when one of the steps that is run reads it ("read by"). Other columns may be present; the
  optional table-04 columns `instrument`, `treatment_source`, `treatment_rule`, `expected_channel_names`,
  `expected_band_nm` and `band_check` are copied into the outputs (and by `dup-apply`) when present.
* Item roles follow from `reference_class` (table 04): empty = treated item; one of `vocabulary.reference_classes` of
  the configuration = reference image (used as background, never flagged); `vocabulary.positive_control_class` =
  positive control (evaluated like a treated item, never used as background).
* Independence: only rows whose `unit_role` starts with `independent observation` are counted; derived images
  (vendor projections, deconvolved copies) and duplicates carry `parent_item` and inherit the flag of the parent. Since
  1.4.1 such an item is no further reference: intensity-flags uses it only when `control_items` does not name the item that it
  comes from, or that item cannot be used, and flim-flags only when that item is no reference acquisition. (Deconvolved images are compared with deconvolved references,
  which are always derived ones.)
* Words. The steps compare the words of `em_class`, `series_class`, `unit_role`, `channel_map_status`, `assessability`,
  `expected_colour`, `control_tier`, `flim`, `reference_class`, `visual_score` and `action` exactly. Since 1.4.1 a word in
  another case, with a space or with a hyphen (`Red`, `S `, `Far-red`, `Duplicate`), and a word that is not known where the list
  is closed, is refused: `validate` lists it as an error, and every step that reads the column stops with exit code 1
  before it computes anything. The message names the table, the column, the item, the row and the word to write. The same
  holds for an item id in `control_items`, `parent_item`, table 03, `duplicate_sets.csv` or a table of scores that differs from
  `item_id` of table 04 in case or by a space (`IT-01; IT-02`), and for a `ch_family` or `treatment` that differs in this way from
  a name in the configuration (`intensity.families_without_exposure_normalisation`, `flim.reference_rules`). `em_class` can hold any
  text for a channel without fluorescence: a word that is not known (`gren`) is not refused there, and `validate` names it in a warning.
  The same holds for a reason in `assessability` without the words `not assessable` (`out of focus`). `intensity-flags` and the averaged
  documents use such an image; `flim-flags` gives it no lifetime flag and leaves it out of the baselines, and `review-select` does not draw it as a
  reference. Write `not assessable: out of focus` or `assessable`.
  The words of the configuration are compared by `validate` and by the steps that use them: `reference_class` by `intensity-flags`,
  `intensity-report`, `flim-flags` and `review-select`, `ch_family` by `intensity-flags`, `treatment` by `flim-flags`. `consolidate` and the
  `avg-` steps do not compare them: after a change in table 04 run `validate --config <file>` first.
* After a change in table 03 or 04, run `intensity-flags` (and `flim-flags`, where there are lifetimes) and the steps after it again; after another `name`, `em_class` or `exposure_s` in table 03, another
  `tif_path` or a new image, `intensity-metrics` first. The message of a step that stops names all of them in their order. `intensity-flags` and `flim-flags` keep the cells that decide their flags in
  `inputs_of_flags.csv`, beside the flags. When one of them has changed since, `consolidate`, `review-select`, `review-sheets` and the `avg-` steps name it and stop with exit code 1. A
  name, a date, a treatment or an organism that decides no intensity flag can be corrected without that: `consolidate` takes it from table 04.
* A score of the visual review whose `item_id` is not in table 04 is an error of `validate`, and `consolidate` stops on it, because the score would be lost. A spreadsheet can save `001` as `1`.
* Item ids are parts of file names: ids that differ only in capital letters (one file on Windows and macOS), and ids with `/`, `\` or a line break, are an error of `validate`, and every step stops on them. Other signs that Windows does not allow give a warning.
* An image that cannot be used, for example because it is out of focus, gets `not assessable: <reason>` in `assessability`. Since 1.4.1
  it has no intensity flag and no evidence class, and it sets no threshold as a reference; the same holds for its copies and derived images. The
  reason is in `reason` of the image and in `references_excluded` of the images that were to be compared with it.
* An empty `acq_date`, `session_folder`, `organism`, `ch_family` or `treatment` is allowed. The image is counted in a group `(not
  recorded)` (since 1.4.1; before, it was missing from the counts). Without a `session_folder` avg-build cannot place the document
  and says so (exit code 1).
* Control tier (first word of `control_tier`): `A` same date, negative control, settings matched; `B` same date,
  untreated or unstained tissue, settings matched; `C` other date, same organism, settings matched; `A-`, `B-`, `C-`
  as A, B, C but only channel and objective match (exposure, gain or power differ); `D` same organism and emission
  class, settings differ (channel ratio only); `none` no reference. "Same date" means the same `session_folder`.
  "Settings matched" means equal `sig_strict` in table 03 (excitation line(s), detector, gain, exposure, emission
  band, objective); number of Z planes, zoom, pixel size and binning are not part of the signature.
* Tier assignment, the reference items (`control_items`) and the treatment of every item are decisions of the study.
  The steps use them as given and never change them (except `dup-apply`, which applies the study's duplicate decisions).

Files read besides the tables (written by lmproc, read-only):
`<analysis_dir>/<image_name>__intensity_stats.csv` (intensity-metrics: channel `role`, `detector_class`, `name`,
`background_method`, `population` and the statistics it is verified against), the OME-TIFF at `tif_path`, the lmproc
FLIM tables `<analysis_dir>/<image_name>__flim_fits.csv`, `__flim_phasor.csv`, `__spectral_windows.csv`,
`__flim_lasx_mapstats.csv`, `__flim_lasx_fitparams.csv`, `__flim_summary.json`, `__flim_fit_ch<k>.csv` (flim-flags), and
`<root>/<session_folder>/analysis/<image_name>__emission_profile.csv`, `__z_profile.csv`, `__flim_fit_ch<k>.csv` (avg-build).


## `01_sheet_catalogue_reconciliation.csv`

One row per catalogue item (the converted image and where it came from). Key: `item_id` (unique).

| column | read by | meaning |
|---|---|---|
| `item_id` | every step | unique identifier of the catalogue item (any text without ';') |
| `ome_tiff_relpath` | dup-hash | path of the OME-TIFF relative to --root of dup-hash; empty when not converted |
| `pixel_size_um_xyz` | review-select, avg-thumbnails, avg-build, avg-summary | pixel size in um, 'x;y;z' (x and y are compared with the OME-TIFF; an image whose OME-TIFF states no size, or whose pixels are not square, gets no scale bar) |
| `raw_rel` | intensity-metrics | raw source file of the item (used to document output-name collisions) |

## `03_acquisition_settings_per_channel.csv`

One row per item x channel of the converted image.

| column | read by | meaning |
|---|---|---|
| `item_id` | every step | item of table 04 |
| `channel` | every step | 0-based channel index in the OME-TIFF (integer) |
| `name` | intensity-metrics, intensity-flags, intensity-report, review-select, flim-flags | channel name |
| `em_class` | intensity-metrics, intensity-flags, intensity-report, review-select, flim-flags, avg-thumbnails, avg-build, avg-summary | emission class: blue, cyan, green, yellow, red or farred for fluorescence channels; any other text (for example transmitted) marks a channel without fluorescence |
| `exposure_s` | intensity-metrics, intensity-flags, intensity-report, review-select | exposure time in s (camera systems); empty when not recorded |
| `sig_strict` | intensity-flags, avg-build (when present) | settings signature used for 'settings matched' (equal text = matched): excitation line(s) and power, detector, gain, exposure, emission band, objective |
| `sig_relaxed` | intensity-flags | signature of channel and objective only (tiers A-, B-, C-) |
| `excitation` | consolidate, flim-flags | JSON list of excitation lines, [{"nm": 488.0, "pct": 6.0}, ...] |
| `detector` | flim-flags | detector name (FLIM: 'HyD NDD 1' .. 'HyD NDD 3') |
| `acq_date` | flim-flags | acquisition date (YYYY-MM-DD) |
| `band_begin_nm` | flim-flags | emission band start in nm |
| `band_end_nm` | flim-flags | emission band end in nm |
| `band_confidence` | flim-flags | how the band was obtained (free text) |
| `gain` | flim-flags | detector gain |
| `objective` | flim-flags | objective name |
| `Zoom` | flim-flags | scan zoom (Leica) |
| `PixelDwellTime` | flim-flags | pixel dwell time in s (Leica) |
| `FrameAverage` | flim-flags | frame average (Leica) |
| `Line_Accumulation` | flim-flags | line accumulation (Leica) |

## `04_control_assignment.csv`

One row per catalogue item: treatment, expected channel and the reference images it is compared with. Key: `item_id` (unique).

| column | read by | meaning |
|---|---|---|
| `item_id` | every step | item identifier (same set as table 01) |
| `acq_date` | intensity-flags, consolidate, avg-build, avg-summary | acquisition date (YYYY-MM-DD) |
| `session_folder` | intensity-flags, consolidate, flim-flags, review-select, avg-build | imaging session (one folder of the processed archive); 'same date' means same session |
| `image_name` | intensity-metrics, intensity-flags, flim-flags, avg-build | base name of the lmproc outputs of the item (<analysis_dir>/<image_name>__*.csv) |
| `organism` | intensity-flags, consolidate, avg-build, avg-summary | organism code (free text) |
| `ch_family` | intensity-flags, consolidate, review-select, avg-build | acquisition family (for example LASX, SpinSR_SD, SpinSR_SR, widefield_filterset, RGB) |
| `series_class` | intensity-flags | raw, cs_projection (vendor maximum projection) or deconvolved |
| `parent_item` | intensity-flags, intensity-report, consolidate | item this one is derived from or a copy of (empty for independent acquisitions) |
| `unit_role` | intensity-flags, consolidate, flim-flags | text starting 'independent observation' for independent acquisitions; anything else is not counted |
| `treatment` | intensity-flags, flim-flags, review-select, consolidate, avg-build | treatment label of the item (free text; the FLIM reference rules are keyed on it). `None`, `NA`, `N/A`, `null` and `nan` count as an empty cell, and when all labels are numbers, `01` and `1` are one label |
| `reference_class` | intensity-flags, intensity-report, flim-flags, review-select, consolidate | empty for treated items; one of vocabulary.reference_classes for reference images; vocabulary.positive_control_class for positive controls |
| `expected_colour` | intensity-flags, consolidate, avg-build | emission class of the expected label (';' if several) |
| `expected_channels` | intensity-flags, intensity-report, flim-flags, review-select, consolidate | ';'-separated channel indices (table 03) that should carry the label; empty for references |
| `secondary_channels` | intensity-flags | ';'-separated channels in which the label also emits (excluded from ratios) |
| `channel_map_status` | intensity-flags, review-select, consolidate | text starting 'resolved' when the expected channel is known; other prefixes: 'reference', 'no fluorescence channel', 'unresolved: treatment', 'unresolved: channels unnamed', 'expected channel not acquired' |
| `fl_classes` | review-select | emission classes of the fluorescence channels (empty = none) |
| `flim` | flim-flags, review-select, consolidate | 'y' for FLIM acquisitions, else 'n' |
| `flim_no_stored_decay` | flim-flags | True when a FLIM acquisition has no stored decay histogram |
| `assessability` | intensity-metrics, intensity-flags, intensity-report, flim-flags, review-select, consolidate, avg-build | 'assessable', or a reason: 'not assessable: <reason>' (the image gets no flag and is no reference), or text containing 'not converted' (no OME-TIFF) or 'empty' (frame mostly empty) |
| `objective` | review-select | objective name |
| `control_tier` | intensity-flags, flim-flags, review-select, consolidate, avg-build | first word = tier code A, B, C, A-, B-, C-, D or none, followed by its description |
| `n_control` | intensity-flags, dup-apply | number of assigned reference items |
| `control_items` | intensity-flags, intensity-report, dup-apply | ';'-separated item ids of the assigned references |
| `tif_path` | intensity-metrics, review-select, avg-thumbnails, avg-build, avg-summary | absolute path of the OME-TIFF (read-only). intensity-metrics reads whole numbers from 0 to 65,535; an image with negative values, 32-bit or floating-point pixels ends it with exit code 1 |
| `analysis_dir` | intensity-metrics, flim-flags | folder with the lmproc per-item tables of the item |

## `duplicates/duplicate_sets.csv`

Decision per member of a set of pixel-identical images (written by the study after dup-hash). Key: `item_id` (unique).
The file is not needed when dup-hash found no set (since 1.4.1). A set without a decision is named in the summary.

| column | read by | meaning |
|---|---|---|
| `item_id` | dup-apply, avg-summary | member of the set |
| `dup_set` | avg-summary | set number (from duplicate_sets_raw.csv) |
| `keep_item` | dup-apply | member that stays the independent acquisition |
| `action` | dup-apply, avg-summary | 'keep', 'duplicate' or 'duplicate; relabelled ...' (copy takes the labels of keep_item) |
| `basis` | dup-apply | why (free text, written into treatment_source) |

## `visual_review/visual_review_unblinded.csv`

Round-1 blinded scores joined to the unblinded key. Key: `item_id` (unique).

| column | read by | meaning |
|---|---|---|
| `item_id` | consolidate | item |
| `code` | consolidate | blind code |
| `visual_score` | consolidate | S, S?, A, N or U |
| `visual_note` | consolidate | one-line note of the scorer |

## `visual_review/visual_review_round2_unblinded.csv`

Round-2 blinded scores joined to the unblinded key.

| column | read by | meaning |
|---|---|---|
| `item_id` | consolidate | item |
| `code` | consolidate | blind code |
| `visual_score` | consolidate | score |
| `visual_note` | consolidate | note |
| `why` | consolidate | selection reason; 'blind repeat ...' rows are dropped |

## `visual_review/visual_scores_blind.csv`

Round-1 scores by code only (typed by the scorer before unblinding). Key: `code` (unique).

| column | read by | meaning |
|---|---|---|
| `code` | review-select | blind code |
| `visual_score` | review-select | score |

## Checks made by `validate`

Errors (exit code 1): a required file or column is missing; `item_id` repeated or empty, or equal to another one but for capital letters, or with `/` or `\`; an item of table 04 not in
table 01, or of table 03 not in table 04; `channel` not an integer or repeated per item; a `reference_class` value
outside the configured vocabulary; a word that the steps do not know (see Words, above), with `control_tier` not starting
with a tier code and `flim` other than `y` / `n`; `control_items` naming an unknown item; an `expected_channels` index that table 03 does not list for the item,
or that is no fluorescence channel there (`em_class`).
Warnings: a missing table of duplicate decisions or of scores; items of table 01 without a row in table 04; `excitation` that is not a JSON list of `{"nm": ...}` (treated
as not recorded: flim-flags marks the pulses of such a channel `not assessable: excitation line not recorded`; it treats
an empty list `[]` the same way, which `validate` does not warn about); an empty cell in `excitation` of a FLIM image, for the same reason; items used in `control_items` without a reference class; `n_control` different from the number of
`control_items`; `control_items` naming a reference twice, or beside a copy of it (it is used once); an item that is
not an independent observation and has no `parent_item`; an empty cell in a column by which images are counted; `parent_item` not in the table (the item is evaluated on its own); `tif_path` missing for a converted
item (only when intensity-metrics is checked); no fluorescence emission class in table 03; one text in `sig_strict` for exposures that differ by more than 1 %; an `item_id` with a sign that Windows does not allow in names of files; a word in `em_class` other than the fluorescence classes, `transmitted` and `none`.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
