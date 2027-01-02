# Upgrading

This page lists every change that alters the result, the exit code or an output name of a run that worked in an
earlier version, each with what you see and what to do. Additions that leave an existing run as it was (new steps, new
tools, new optional settings) are in [CHANGELOG.md](../CHANGELOG.md) only. What is still open is in
[KNOWN_ISSUES.md](../KNOWN_ISSUES.md).

- From 1.4.2: read [From 1.4.2 to 1.5.0](#from-142-to-150): its introduction first, then the entries that the table names for your steps (58 to 64, 170 to 185, 190 to 209, 220, 230 to 276, 280 to 348, 360 to 372, 380 to 438, 440 to 456, 460 to 465).
- From 1.4.1: read [From 1.4.1 to 1.4.2](#from-141-to-142) (entries 160 to 169, 210 and 211). Nothing has to be made again, except in an archive of 1.2.0 or earlier (entry 167), and the image of a damaged `.czi` or `.lsm` is set aside (entry 210).
- From 1.4.0: read [From 1.4.0 to 1.4.1](#from-140-to-141) (entries 76 to 159) first. It says what to do with images that an earlier version converted.
- From 1.3.1: read [From 1.3.1 to 1.4.0](#from-131-to-140) (entries 35 to 57 and 70 to 75).
- From 1.3.0: read [From 1.3.0 to 1.3.1](#from-130-to-131) (entries 27 to 34) first.
- From 1.2.0: read [From 1.2.0 to 1.3.0](#from-120-to-130) (entries 17 to 26) first.
- From 1.1.0: read all parts, [From 1.1.0 to 1.2.0](#from-110-to-120) (entries 1 to 16) first.

The numbers of the entries never change.

# From 1.4.2 to 1.5.0

**At a glance: which flags, names and folders are others than in 1.4.2.** The number of the entry is in brackets.

*Not changed:* the pixel values, the pixel sizes in X and Y, and the scale bars of images that 1.4.2 converted rightly. An image of one plane has no Z step any more (447).

*Flags of `lmproc.qc`.* Run its steps again and compare the flags before you use them.
- "Above control" needs three references and a mean above their 95 % prediction limit; with one or two references the flag is at most "candidate" (271). Fewer images are above control.
- "Not assessable" in place of "not above control" when the label is cut off at the largest grey value (420), or one of several expected channels could not be judged (433).
- References with another exposure time, or an image with a saturated other channel, are compared in another way (273, 275, 421).
- Lifetimes: three references and three of two days are not pooled (270); detectors other than HyD NDD 1 to 3 give no value (386).
- A step refuses flags and tables that are older than what they were made of, and names the steps to run again (381, 423, 435, 461).

*Other results.* More lifetimes are `poor` (176, 276, 402, 446). Planes that are not in the file are left out of means and profiles (443, 450). Lifetimes of a PTU export of a repeated scan are others (392).
The background-subtracted bleaching ratio needs a stated camera offset (274), which is not taken off for laser scanning microscopes and deconvolved images (444, 451).

*Pictures.* Channels named AF488, Alx568 and so on have a colour and are in the merges (182, 409). A channel whose name says nothing has the colour that the file states (410). A `.nd2` of a colour camera is one picture, `<base>__rgb.png` (411).

*Channels of a `.vsi`.* In the rare file in which a channel has no name, or the channels stand in another order, names and colours go to the right channels (454).

*Names and folders.* `earlier_images.csv` lists every image that has another name now, and says which earlier folders can be deleted.
- `.nd2` images are in a folder with their date in place of `NODATE_...` (408).
- `Größe` is `Groesse`, not `Gr_e` (407); some `.lif` images and folders with six digits that are no date have another name (418, 419).
- An image that is wrong or damaged is in `tif/_failed/`, with exit code 1 (63, 404, 442). What a run does not make again, or refuses now, goes to `_superseded/` (171, 193, 202, 406, 441).
- Of two files with equal pixels and another pixel size both are converted (403).

*Electron microscopy.*
- vEmProc `session-read` ends with `NOT DECIDED` and exit code 1, not with `ok`, when nothing in a session can test the order of x and y (369).
- SEmProc gives no scale bar, and exit code 1, when the scale drawn in a picture contradicts its header (195, 259).
- Blank in place of a number that was not measured: a probe current of 200 nA or below 1 pA (288, 295), 0 kV (289), a Hitachi date that may have the day first (206).
- Named in a `WARNING`: tilt correction (208, 252), beam deceleration (207, 291), images without data in a session (327).

**Environments, settings and archives.** Both environments change, LmProc reads vendor files with a newer Bio-Formats, and `convert` decodes the Zeiss and Olympus formats a
second time (entry 63). **Make new environments, and in the LmProc
environment run `python -m lmproc.tools.get_bioformats` once** (entries 58 and 59). No setting was removed or renamed. New and optional are
`analysis.flim.fit.max_relative_se` (entry 276), `intensity.min_references_above_control` of `lmproc.qc`, and one of SEmProc (entry 195). A configuration file of 1.4.2 is accepted as it is, except for values that have no meaning (entries 177 and 265). An archive of an earlier version is continued: what is done and unchanged is not
converted again, except for an image that gets a date (entry 408) or another name (entries 407, 418 and 419).

**Pictures of an existing archive change where a channel is named after an Alexa Fluor dye in its short form (AF405, AF488, AF555, AF647 and so on):** such a channel was
grey and missing from the merged pictures. It has the colour of the dye now and is in them (entry 182). The earlier pictures go to
`png/_superseded/`. Some statistics change when `analyse` is run again: the per-pixel phasor and the amplitude rows of FLIM images (entries 303 and 304), and the share of
bright pixels in averaged documents (entry 305). An analysis that is done is made again by itself only when the image or the colour of a channel is another one.

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 58 | all | [Python 3.12](#58-python-312) | | | none; the environments have to be made again |
| 59 | LmProc | [Bio-Formats 9.0.0, by a command of its own](#59-bio-formats-900-by-a-command-of-its-own) | 2 without it, nothing is run | | a `WARNING` for a run with another Bio-Formats |
| 60 | LmProc `convert`, `verify` | [Imaris `.ims`: more files, more checks](#60-imaris-ims-more-files-more-checks) | 1 → 0 for files that Bio-Formats 8.0.0 could not read; 0 → 1 for planes of zeros that no second reader confirmed, for a wrong smaller level, and for a file whose image is not stored in blocks; with another Bio-Formats than 9.0.0, 8.0.0 too: 0 → 1 for a series that was not compared, 0 → 2 with `python -m lmproc verify` | | files with LZ4 are converted |
| 61 | LmProc `catalog`, `convert` | [What Bio-Formats 9.0.0 reads differently](#61-what-bio-formats-900-reads-differently) | 1 → 0 for some `.nd2` and `.czi` | | more metadata; plane times of `.vsi`, and with them `time_s` of `t_profile.csv` in `analyse`. Exposure times (`.czi`) and plane times (`.oir`) are those that 1.4.1 writes (entry 110) |
| 62 | all | [Other versions of the packages](#62-other-versions-of-the-packages) | | | none in the images and tables; `versions` in the records names them |
| 63 | LmProc `convert` | [Second decoders for Zeiss `.czi` and `.lsm` and Olympus `.oib`, `.oif` and `.oir`](#63-second-decoders-for-zeiss-czi-and-lsm-and-olympus-oib-oif-and-oir) | 0 → 1 for a series with a wrong, missing or empty plane | the image of such a series is in `tif/_failed/` | a failed series where the image was wrong |
| 64 | LmProc `convert`, `catalog`, `check_sources` | [Further files of a long Olympus `.oir`, and `.lsm` of 4 GiB or more: refused when cut short](#64-further-files-of-a-long-olympus-oir-and-lsm-of-4-gib-or-more-refused-when-cut-short) | 0 → 1 for such a file | no output of such a file | `REFUSED_INCOMPLETE_SOURCE` where the tables said `ok` |
| 170 | LmProc `convert` | [A source file that changes while it is converted](#170-a-source-file-that-changes-while-it-is-converted) | 0 → 1 for such a file |  | such an image has no output, or keeps its earlier one |
| 171 | LmProc `convert`, `render` | [No pictures beside a conversion that is not verified](#171-no-pictures-beside-a-conversion-that-is-not-verified) | 0 → 1 with `render` alone when an OME-TIFF is gone or has another size |  | such pictures are in `_superseded/` |
| 172 | LmProc `verify` | [The first line says when Bio-Formats alone read the source](#172-the-first-line-says-when-bio-formats-alone-read-the-source) | unchanged |  | one more row in `<name>.verify.csv` for planes that the source does not hold |
| 173 | LmProc `convert` | [A change of `convert.on_pixel_size_mismatch` reaches converted images](#173-a-change-of-converton_pixel_size_mismatch-reaches-converted-images) | unchanged |  | images whose size the setting decides are made again after a change to `ome` or `vendor` |
| 174 | LmProc `convert`, `report` | [Planes that are copies of an earlier plane are named](#174-planes-that-are-copies-of-an-earlier-plane-are-named) | unchanged |  | text in the column `source_check_note` of `conversion_log.csv` |
| 175 | LmProc `catalog` | [A `.vsi` whose pixel files may not be read is refused](#175-a-vsi-whose-pixel-files-may-not-be-read-is-refused) | 0 → 1 for a link to a folder that cannot be read |  | no image instead of the small preview picture |
| 176 | LmProc `analyse` (FLIM) | [A lifetime at the end of its range is `poor`; no phasor without a pulse frequency](#176-a-lifetime-at-the-end-of-its-range-is-poor-no-phasor-without-a-pulse-frequency) | unchanged |  | `quality` in `<base>__flim_fits.csv` can change from `ok` to `poor` |
| 177 | LmProc, all steps | [Impossible numbers of `render.scale_bar` are refused](#177-impossible-numbers-of-renderscale_bar-are-refused) | 2 for a configuration with such a value |  | unchanged for values that are in the range |
| 178 | LmProc `render` | [A long label of `render.label_display_range` is not cut](#178-a-long-label-of-renderlabel_display_range-is-not-cut) | unchanged |  | pictures with such a label differ in the line at the top |
| 179 | LmProc `render` | [A black picture of pixels that are not 0 is named](#179-a-black-picture-of-pixels-that-are-not-0-is-named) | unchanged |  | pictures unchanged; a new column in `display_ranges.csv` when there is such a channel |
| 180 | LmProc `render`, `analyse`, `report` | [An image whose source file was replaced by an incomplete one is named](#180-an-image-whose-source-file-was-replaced-by-an-incomplete-one-is-named) | unchanged |  | unchanged |
| 181 | LmProc QC | [Treatments, organisms and sessions that are numbers stay as they are written](#181-treatments-organisms-and-sessions-that-are-numbers-stay-as-they-are-written) | unchanged | names made of such a label keep its leading zeros | other groups when two labels differ only in leading zeros |
| 182 | LmProc `catalog`, `render`, `analyse` | [Channels named AF488, AF594 and so on have a colour and are in the merges](#182-channels-named-af488-af594-and-so-on-have-a-colour-and-are-in-the-merges) | unchanged | new PNGs `merge_...` and one in colour for such channels | **merged pictures change under the same names**; `role` and `colour` in the tables; pixel values and sizes unchanged |
| 183 | LmProc `catalog`, `convert` | [A later file of a divided .CZI recording is refused on Linux, too](#183-a-later-file-of-a-divided-czi-recording-is-refused-on-linux-too) | 0 → 1 for such files | no image of the later files any more | the image of the first file is unchanged |
| 184 | LmProc `catalog`, `convert` | [A damaged file of a divided .czi recording is found with any numbers in the names](#184-a-damaged-file-of-a-divided-czi-recording-is-found-with-any-numbers-in-the-names) | 0 → 1 for such files | unchanged | no image of such a recording |
| 185 | LmProc `convert` | [One worker process converts the files when a .czi holds JPEG XR pixels](#185-one-worker-process-converts-the-files-when-a-czi-holds-jpeg-xr-pixels) | a crash of Java → 1 | unchanged | unchanged |
| 230 | LmProc QC `review-sheets` | [An image that is not the measured one is an error](#230-an-image-that-is-not-the-measured-one-is-an-error) | 0 → 1 for such an image |  | another `status` in `render_log.csv` |
| 231 | LmProc `catalog`, `convert` | [A divided .czi with two spaces before the number is refused](#231-a-divided-czi-with-two-spaces-before-the-number-is-refused) | 0 → 1 for such a file |  | such a file has no output; an earlier one is named and stays |
| 247 | `lmproc.qc flim-flags` | [The reason names reference groups that disagree](#247-the-reason-names-reference-groups-that-disagree) | | | another text under `status` in `flim_shift_vs_baseline.csv` |
| 232 | LmProc `verify` | [The table names the blocks that an .ims does not hold](#232-the-table-names-the-blocks-that-an-ims-does-not-hold) | unchanged |  | one more row in `<name>.verify.csv` for such a file |
| 233 | LmProc `catalog` | [Copies with the same pixel files and another pixel size are named](#233-copies-with-the-same-pixel-files-and-another-pixel-size-are-named) | unchanged |  | a new `WARNING`, and its text in `reason` |
| 234 | LmProc `render` | [The display range of signed colour pictures](#234-the-display-range-of-signed-colour-pictures) | unchanged |  | such a picture is twice as bright |
| 235 | LmProc `convert`, `render`, `report` | [Odd pixel sizes are named](#235-odd-pixel-sizes-are-named) | unchanged |  | a new `WARNING`, and its text in `pixel_size_x_note` and in the PNG text |
| 236 | LmProc `convert` | [Colour snapshots of some widths are not refused any more](#236-colour-snapshots-of-some-widths-are-not-refused-any-more) | 1 → 0 for such a file |  | an image that was missing |
| 237 | LmProc `analyse`, `qa_full_run` | [Files that are gone are named by the check after a run](#237-files-that-are-gone-are-named-by-the-check-after-a-run) | 0 → 1 for `qa_full_run` when a file is gone, or a source file was cut short |  | `files_beside` in `<base>__analysis.json`; new keys in `qa_summary.json` |
| 238 | LmProc `catalog` | [File names that are not UTF-8 text](#238-file-names-that-are-not-utf-8-text) | stays 1, but the other images are converted |  | rows in `access_denied.csv` and `excluded_paths.csv` |
| 241 | LmProc `analyse` | [A new PTU export is noticed](#241-a-new-ptu-export-is-noticed) | unchanged |  | new lifetimes for an image whose export changed; `ptu_export` in `<base>__flim_summary.json` |
| 239 | `lmproc.qc flim-flags` | [The spread of the phasor follows the maps of LAS X](#239-the-spread-of-the-phasor-follows-the-maps-of-las-x) | unchanged |  | `ph_px_...` columns where LAS X made the maps again |
| 240 | `lmproc.qc avg-build`, `avg-summary` | [No averaged document from pictures and numbers of two images](#240-no-averaged-document-from-pictures-and-numbers-of-two-images) | 0 → 1 when a step before was left out |  | no document is written then; the earlier one stays |
| 242 | LmProc `convert` | [A divided `.czi` without a middle file is refused from its first file too](#242-a-divided-czi-without-a-middle-file-is-refused-from-its-first-file-too) | 0 → 1 when only the first file was converted; else unchanged |  | no image of the first file when a middle file is missing |
| 243 | LmProc `convert` | [Stacks of a `.lif` with filled-up rows are compared](#243-stacks-of-a-lif-with-filled-up-rows-are-compared) | 0 → 1 when a file holds such a stack |  | no image of such a stack; before, one with wrong pixels |
| 244 | LmProc `convert` | [A `.czi` or `.lsm` that lost bytes among its pixels is refused](#244-a-czi-or-lsm-that-lost-bytes-among-its-pixels-is-refused) | unchanged |  | none, from 1.4.2: the same as entry 210 |
| 245 | LmProc `render` | [Merged pictures with other channels than before are named](#245-merged-pictures-with-other-channels-than-before-are-named) | unchanged |  | one more line in `run.log` |
| 246 | LmProc `convert`, `verify` | [The planes of a cellSens `.vsi` are decoded a second time](#246-the-planes-of-a-cellsens-vsi-are-decoded-a-second-time) | 1 for a `.vsi` whose planes differ |  | `second_decoder` of a `.vsi`: `identical` in place of `not compared` |
| 248 | LmProc `analyse` | [A setting that does nothing is named: `z_mode: per_z`](#248-a-setting-that-does-nothing-is-named-z_mode-per_z) | unchanged |  | one more line in `run.log` |
| 249 | LmProc `convert`, `verify` | [A compressed tile with a lost part is named](#249-a-compressed-tile-with-a-lost-part-is-named) | unchanged |  | `not compared` in place of `identical` for such an image, with the reason |
| 220 | `improc verify` | [What a check of a folder cannot see is said](#220-what-a-check-of-a-folder-cannot-see-is-said) | unchanged |  | new lines `NOTE` and `NOT CHECKED` in the output of `verify` |
| 300 | LmProc `catalog` | [Files that are found twice are no duplicates of themselves](#300-files-that-are-found-twice-are-no-duplicates-of-themselves) | unchanged |  | fewer rows in `duplicates.csv` and `catalog_files.csv`; `same-file-through-a-link` in `duplicate_relation` |
| 301 | LmProc | [A second run with the same `work_dir` is refused](#301-a-second-run-with-the-same-work_dir-is-refused) | 2 for the second run |  | none |
| 302 | `lmproc.tools.check_sources` | [A link that is not followed is named](#302-a-link-that-is-not-followed-is-named) | 0 → 1 when a folder holds such a link |  | none |
| 303 | LmProc `analyse` (FLIM), `lmproc.qc flim-flags` | [The per-pixel phasor without the dark pixels](#303-the-per-pixel-phasor-without-the-dark-pixels) | unchanged |  | other per-pixel phasors for images with dark pixels; the same fits and flags |
| 304 | LmProc `analyse` (FLIM) | [The amplitude rows of the LAS X maps are weighted by photons](#304-the-amplitude-rows-of-the-las-x-maps-are-weighted-by-photons) | unchanged |  | other values in the rows `FlimAmplitude` of `<base>__flim_lasx_mapstats.csv` |
| 305 | `lmproc.qc avg-build` | [The share of bright pixels is counted at 10, 100 and 1000](#305-the-share-of-bright-pixels-is-counted-at-10-100-and-1000) | unchanged |  | other values in three rows of the table of each averaged document |
| 306 | `lmproc.qc consolidate`, `avg-summary` | [References without recorded laser lines are named](#306-references-without-recorded-laser-lines-are-named) | unchanged |  | other words in `reference_excitation_match`; `mixed` in place of `all` or `none` in `refs_same_excitation` |
| 307 | LmProc `analyse` | [An emission profile says when it is not known whether its channels can be compared](#307-an-emission-profile-says-when-it-is-not-known-whether-its-channels-can-be-compared) | unchanged |  | `directly_comparable` False in place of True when the file does not state the excitation, or neither gain nor exposure time |
| 308 | `lmproc.qc flim-flags` | [Images with a fit window get their pulse-resolved fit](#308-images-with-a-fit-window-get-their-pulse-resolved-fit) | unchanged |  | a fit and a flag in place of `fit failed`, only with `flim.fit.fit_window_ns` |
| 309 | LmProc `analyse` (FLIM) | [Fits whose amplitudes have no error, and better fits that are refused](#309-fits-whose-amplitudes-have-no-error-and-better-fits-that-are-refused) | unchanged |  | another selected model where the errors of the old one were empty; a new `WARNING` |
| 310 | LmProc `catalog`, `convert`, `render`, `analyse` | [Images of a `.lif` with a letter such as ’ or β in their name have their own channels](#310-images-of-a-lif-with-a-letter-such-as--or-β-in-their-name-have-their-own-channels) | unchanged | PNGs of these images have the names and colours of the channels in place of `unnamed` or a dye of the setting | channel names, roles, colours, merges, spectral windows and lifetimes of these images; images that LAS X calculated are left out |
| 311 | LmProc `convert`, `verify` | [TIFF files with the ending `.nd2` are compared by a second decoder](#311-tiff-files-with-the-ending-nd2-are-compared-by-a-second-decoder) | 1 when the second decoder finds other pixels |  | `identical` in place of `not compared` for such files |
| 312 | LmProc | [Texts in the figures of `analyse` no longer cover each other](#312-texts-in-the-figures-of-analyse-no-longer-cover-each-other) |  |  | figures `intensity`, `spectral_windows`, `z_profile`, `t_profile` and `emission_profile` |
| 313 | LmProc `analyse` | [Bands and laser lines that were not read are no longer called absent](#313-bands-and-laser-lines-that-were-not-read-are-no-longer-called-absent) |  |  | other texts in `spectral_windows`, `emission_profile` and `spectral_missing.csv` |
| 314 | LmProc `convert`, `verify` | [Exposure times of `.nd2` images are those of the file](#314-exposure-times-of-nd2-images-are-those-of-the-file) | `verify`: 1 for an image of an earlier version with a wrong exposure time |  | other `Plane.ExposureTime` and `exposure_s` for `.nd2` images of laser scanners |
| 315 | LmProc `report` | [The methods text and the counts of `report` say what is there](#315-the-methods-text-and-the-counts-of-report-say-what-is-there) |  |  | other sentences and counts in `METHODS_batch_conversion.md` and `summary.json`; a new last column in `metadata_corrections.csv` |
| 316 | LmProc `convert` (`.lif`) | [A `.lif` image of which the file holds too few bytes is refused](#316-a-lif-image-of-which-the-file-holds-too-few-bytes-is-refused) | 1 instead of 0 for such a file |  | such an image has the status `FAILED_VERIFICATION` and no `.ome.tif` |
| 317 | LmProc `catalog` | [A copy with other channels is named](#317-a-copy-with-other-channels-is-named) |  |  | a new `WARNING`; more text in `reason` of `duplicates.csv` and in `duplicate_check` |
| 318 | LmProc `analyse` (FLIM) | [Photon exports that cannot be read, and decays without a valid model](#318-photon-exports-that-cannot-be-read-and-decays-without-a-valid-model) |  |  | new `WARNING`s; other words in the figure, the caption and `selection_reason` for a decay without a valid model; an export with one bin more than the laser period is read |
| 319 | LmProc `catalog`, `report` | [Images filed under the name of another folder are in the table of dates](#319-images-filed-under-the-name-of-another-folder-are-in-the-table-of-dates) |  |  | new rows and the column `filed_under` in `folder_date_issues.csv` |
| 340 | LmProc `catalog`, `report` | [A converted copy is known by its content](#340-a-converted-copy-is-known-by-its-content) |  |  | `converted_copy` is empty where only the name was equal; a new `WARNING` |
| 341 | LmProc `analyse` | [The excitation lines of a `.czi` are those of the light](#341-the-excitation-lines-of-a-czi-are-those-of-the-light) |  |  | other excitation lines and values for `.czi`, or none; a new column `vendor_excitation_nm` |
| 342 | LmProc `analyse` (FLIM) | [Standard errors of decays without background](#342-standard-errors-of-decays-without-background) |  |  | larger `_se` and `_se_sys` where the fitted background is near 0; some models that were refused are valid |
| 343 | LmProc `analyse` (FLIM) | [The phasor with a fit window](#343-the-phasor-with-a-fit-window) |  |  | with `fit_window_ns` only: other phasors and apparent lifetimes |
| 344 | LmProc `analyse` | [Empty saturation cells for decimal images](#344-empty-saturation-cells-for-decimal-images) |  |  | `saturated_n` and `saturated_fraction` empty in place of 0, only without a saturation value |
| 345 | LmProc `catalog` | [The rule of a dye that the table does not know](#345-the-rule-of-a-dye-that-the-table-does-not-know) |  |  | other text in `rule` |
| 346 | LmProc `get_bioformats` | [No Bio-Formats file inside the clone](#346-no-bio-formats-file-inside-the-clone) | 2 for `--to <folder in the clone>` |  |  |
| 460 | `lmproc.qc consolidate`, `validate` | [A visual score of an unknown item is refused](#460-a-visual-score-of-an-unknown-item-is-refused) | 0 → 1 for such a score |  | no lost scores |
| 461 | `lmproc.qc` | [Flags that are older than tables 03 and 04 are refused](#461-flags-that-are-older-than-tables-03-and-04-are-refused) | 0 → 1 when a cell that decides a flag has changed | new: `inputs_of_flags.csv` in `intensity/` and `flim/` | the same flags |
| 462 | `lmproc.qc avg-build` | [The lifetime baseline of a document is that of the flags](#462-the-lifetime-baseline-of-a-document-is-that-of-the-flags) |  |  | other `baseline` rows where a reference is not assessable |
| 463 | `lmproc.qc avg-build` | [Documents of an earlier name, and channels with nearly the same band](#463-documents-of-an-earlier-name-and-channels-with-nearly-the-same-band) |  |  | a new `NOTE`; more points in some emission profiles |
| 464 | `lmproc.qc review-select` | [The second review round says how many references it has](#464-the-second-review-round-says-how-many-references-it-has) |  |  | a new line and a new `WARNING`; the same images |
| 465 | `lmproc.qc` | [Counts and sentences of the quality control](#465-counts-and-sentences-of-the-quality-control) | `flim-flags`: 1 → 0 when one reference has no date |  | other counts and sentences |
| 347 | LmProc `convert` | [An image without its stored projection is converted again](#347-an-image-without-its-stored-projection-is-converted-again) |  |  | none, if no file in `meta/` was deleted |
| 348 | LmProc `analyse` | [Long lifetimes with few photons are fitted from a second start](#348-long-lifetimes-with-few-photons-are-fitted-from-a-second-start) |  |  | `<base>__flim_fits.csv` and what is made from it, only for decays whose first start was noise |
| 380 | `lmproc.qc flim-flags` | [The detector, bin width and pulse rate of the file count](#380-the-detector-bin-width-and-pulse-rate-of-the-file-count) | 0 → 1 for another bin width or pulse rate |  | other values where a detector was off (574, 575) |
| 381 | `lmproc.qc avg-thumbnails`, `avg-build`, `avg-summary` | [The averaged documents need the last flags](#381-the-averaged-documents-need-the-last-flags) | 0 → 1 when `consolidate` was left out |  | new table `inputs_of_consolidate.csv`; a stack below its background has no Z profile |
| 382 | LmProc `report` | [The methods text says what was done](#382-the-methods-text-says-what-was-done) |  |  | other sentences in `METHODS_batch_conversion.md`; new keys in `summary.json` |
| 383 | LmProc `catalog` | [Excluded folders in another spelling, and names that lose a sign](#383-excluded-folders-in-another-spelling-and-names-that-lose-a-sign) |  |  | folders that `exclude_paths` names in another spelling are left out now; new `WARNING`s |
| 384 | LmProc on Windows | [`sessions.csv` that is open in another program is found before the run](#384-sessionscsv-that-is-open-in-another-program-is-found-before-the-run) | 1 → 2, before anything is read |  |  |
| 385 | LmProc `catalog` | [Links and single files that are excluded](#385-links-and-single-files-that-are-excluded) |  |  | files that `exclude_files` names in another spelling are left out now; new `WARNING`s |
| 386 | `lmproc.qc flim-flags` | [Other detectors, and lasers at 0 %](#386-other-detectors-and-lasers-at-0-) |  |  | no value from a detector other than HyD NDD 1 to 3; other flags where a laser at 0 % is listed |
| 387 | `lmproc.qc avg-build` | [Images that are not assessable are a class of their own](#387-images-that-are-not-assessable-are-a-class-of-their-own) |  |  | fewer images under "no evidence"; one more class in the pages and tables |
| 388 | `lmproc.qc consolidate` | [A study without a second round of scores](#388-a-study-without-a-second-round-of-scores) | 1 → 0 without a second round |  |  |
| 389 | `lmproc.qc avg-thumbnails`, `avg-build`, `avg-summary` | [Studies that an earlier version consolidated](#389-studies-that-an-earlier-version-consolidated) | 0 → 1 when the flags are newer than `treatment_flags.csv` |  |  |
| 390 | LmProc `convert` and `analyse` | [The light of `.oir`, `.lsm` and `.oib` images](#390-the-light-of-oir-lsm-and-oib-images) |  |  | wavelengths in the OME-XML of `.oir`, `.lsm`, `.oib` and `.oif` images; `<base>__spectral_windows.*` of `.oir` images; no pixel, picture or intensity |
| 391 | LmProc | [Places of a mosaic without a tile are named](#391-places-of-a-mosaic-without-a-tile-are-named) |  |  | a WARNING and a column |
| 392 | LmProc | [PTU exports of a repeated scan](#392-ptu-exports-of-a-repeated-scan) |  |  | **other lifetimes** |
| 393 | LmProc | [No mean lifetimes from a LAS X fit that was not made](#393-no-mean-lifetimes-from-a-las-x-fit-that-was-not-made) |  |  | rows are gone |
| 394 | LmProc | [No detection band for a wavelength scan](#394-no-detection-band-for-a-wavelength-scan) |  |  | a band is missing |
| 395 | LmProc | [The times of `.lif` images](#395-the-times-of-lif-images) |  |  | metadata only |
| 396 | LmProc | [Tables of the light of `.czi` and `.oir` are made again](#396-tables-of-the-light-of-czi-and-oir-are-made-again) |  |  | tables and figures are made again |
| 397 | LmProc | [The objective of a `.vsi`](#397-the-objective-of-a-vsi) |  |  | metadata only |
| 398 | LmProc | [A copy of a `.czi` takes the place of one that cannot be read](#398-a-copy-of-a-czi-takes-the-place-of-one-that-cannot-be-read) |  | new images | an image more |
| 399 | LmProc `catalog` | [Pixel files that cannot be read are named](#399-pixel-files-that-cannot-be-read-are-named) | 1 for a path that is too long |  | messages |
| 400 | LmProc | [No excitation line of a laser that was off (`.oif`, `.oib`)](#400-no-excitation-line-of-a-laser-that-was-off-oif-oib) | no | no | yes |
| 401 | LmProc | [A PTU export must have as many channels as the acquisition has detectors](#401-a-ptu-export-must-have-as-many-channels-as-the-acquisition-has-detectors) | no | no | yes |
| 270 | `lmproc.qc flim-flags` | [Three references and three are not pooled any more](#270-flim-flags-three-references-and-three-are-not-pooled-any-more) | | | flags of images that were compared with such a pooled baseline |
| 271 | `lmproc.qc intensity-flags` | ["Above control" needs three references, and lies above their 95 % limit](#271-above-control-needs-three-references-and-lies-above-their-95--limit) | | | flags; new columns `c1_probability_by_chance`, `c1_limit`, `c1_limit_kind`, `c1_fold_over_limit`, `alt_bound_control_maximum` |
| 272 | `lmproc.qc avg-summary`, `intensity-report` | [The leave-one-out of the references is not called specificity](#272-the-leave-one-out-of-the-references-is-not-called-specificity) | | | the text of the summary and of `INTENSITY_METHODS.md` |
| 273 | `lmproc.qc intensity-flags` | [Images and references with different exposure times](#273-images-and-references-with-different-exposure-times) | | | flags, `c1` to `c3`, thresholds and folds of images whose exposure differs from that of a reference |
| 274 | LmProc `analyse` | [The background-subtracted bleaching ratio needs a stated camera offset](#274-the-background-subtracted-bleaching-ratio-needs-a-stated-camera-offset) | | | `bleach_ratio_last_first_bg_subtracted` is empty unless the background is a constant; the legend of the figure |
| 275 | `lmproc.qc intensity-flags` | [A saturated other channel of the image](#275-a-saturated-other-channel-of-the-image) | | | flags and `c3_ratio_above_ctrl` of such images |
| 276 | LmProc `analyse` | [A lifetime with a large error is not `ok`](#276-a-lifetime-with-a-large-error-is-not-ok) | | | `quality` `poor` instead of `ok` in the table of the fits and in the figure |
| 402 | LmProc | [A lifetime is poor when a refused model fits clearly better](#402-a-lifetime-is-poor-when-a-refused-model-fits-clearly-better) |  |  | flag, text |
| 403 | LmProc `catalog` | [Equal pixels with two pixel sizes: both files are converted](#403-equal-pixels-with-two-pixel-sizes-both-files-are-converted) |  |  | more images; a WARNING |
| 404 | LmProc `convert` | [An image with damaged planes is not ok](#404-an-image-with-damaged-planes-is-not-ok) | 0 → 1 for such images | the image goes to `tif/_failed/` | status |
| 405 | LmProc (`.lif`) | [The environment has liffile 2026.12.12](#405-the-environment-has-liffile-20261212) |  |  | channel names of images with one name; more images compared |
| 406 | LmProc `convert` | [A change of `convert.on_pixel_size_mismatch` back to `refuse` withdraws the accepted sizes](#406-a-change-of-converton_pixel_size_mismatch-back-to-refuse-withdraws-the-accepted-sizes) | 1 | earlier images to `_superseded/` | images whose size was accepted with `ome` or `vendor` |
| 407 | LmProc `catalog` | [Latin letters with marks stay in output names](#407-latin-letters-with-marks-stay-in-output-names) |  | folders and files with such a letter |  |
| 408 | LmProc (`.nd2`) | [The date of a Nikon `.nd2` is read from the file](#408-the-date-of-a-nikon-nd2-is-read-from-the-file) | 0 or 1 → 0 for images that were held as undated | dated folders in place of `NODATE_...` | images that were not converted for lack of a date |
| 409 | LmProc | [Channels named `TD` and `Alx568` are known](#409-channels-named-td-and-alx568-are-known) |  | coloured PNGs for `Alx` | channels that were `UNKNOWN` |
| 410 | LmProc (`.ims`, `.lsm`, `.czi`, `.oir`, `.nd2`) | [The display colour of the file is used when the name of a channel says nothing](#410-the-display-colour-of-the-file-is-used-when-the-name-of-a-channel-says-nothing) |  | coloured PNGs and merges | channels that were `UNKNOWN` |
| 411 | LmProc (`.nd2`) | [A picture of a colour camera is one colour picture](#411-a-picture-of-a-colour-camera-is-one-colour-picture) |  | `<base>__rgb.png` in place of three grey PNGs | images of colour cameras |
| 412 | LmProc (`.ims`) | [The times of an Imaris time series are in the output](#412-the-times-of-an-imaris-time-series-are-in-the-output) |  |  | `DeltaT` and time axes of `.ims` series |
| 413 | LmProc | [The settings of matplotlib on the computer change no figure](#413-the-settings-of-matplotlib-on-the-computer-change-no-figure) | no | no | figures only where the computer has such settings |
| 414 | LmProc (`.lif` with FLIM) | [Two FLIM images of one name have their own lifetimes](#414-two-flim-images-of-one-name-have-their-own-lifetimes) |  | new entry `image_place` in `<base>__flim_summary.json` | FLIM results of the second and later images of one name |
| 415 | LmProc (`.ims`, `.oif`, `.oib`) | [The saturation value of an .ims from a .lif, and of a reference image](#415-the-saturation-value-of-an-ims-from-a-lif-and-of-a-reference-image) |  | none | `saturation_value`, `saturation_rule`, `saturated_n`, `saturated_fraction` of these images |
| 416 | LmProc `catalog` | [Channel names with ph, trans, chl or uv in another word](#416-channel-names-with-ph-trans-chl-or-uv-in-another-word) |  | pictures of such a channel | role and colour of such a channel |
| 417 | LmProc | [Accents, and the folder of duplicates.prefer, fit in every spelling](#417-accents-and-the-folder-of-duplicatesprefer-fit-in-every-spelling) |  | another copy or label where a rule did not fit before |  |
| 418 | LmProc `catalog` | [Output names of .lif images with other letters, and names of devices](#418-output-names-of-lif-images-with-other-letters-and-names-of-devices) |  | such images |  |
| 419 | LmProc `catalog` | [Source folders that share an output folder are named](#419-source-folders-that-share-an-output-folder-are-named) |  | folders with six digits that are no date |  |
| 420 | `lmproc.qc intensity-flags` | [A label that is cut off at the largest grey value is not called absent](#420-a-label-that-is-cut-off-at-the-largest-grey-value-is-not-called-absent) | no | no | **flags**: "not above control" becomes "not assessable" |
| 421 | `lmproc.qc intensity-flags` | [The higher of two limits, when the references have different exposures](#421-the-higher-of-two-limits-when-the-references-have-different-exposures) | no | no | `c1`, `c1_limit` and flags of such images |
| 422 | `lmproc.qc intensity-flags` | [`c1_probability_by_chance` counts every expected channel](#422-c1_probability_by_chance-counts-every-expected-channel) | no | no | the column; no flag |
| 423 | `lmproc.qc` | [Steps refuse measurements of another image, and tables of a step that did not end](#423-steps-refuse-measurements-of-another-image-and-tables-of-a-step-that-did-not-end) | 1 | no | no |
| 424 | `lmproc.qc consolidate`, `review-select`, `review-sheets` | [The score of an image that was replaced is not used](#424-the-score-of-an-image-that-was-replaced-is-not-used) | 1 for `review-select --round 2` with the key of another draw | new column `image_sha256` in the UNBLINDED key | evidence class of images that were replaced after the review |
| 425 | `lmproc.qc avg-summary`, `avg-build` | [The summary refuses documents of earlier tables](#425-the-summary-refuses-documents-of-earlier-tables) | 1 | new columns `made_of` and `positive_control` in `avg_build_log.csv` | no |
| 426 | `lmproc.qc avg-build`, `avg-summary` | [A corrected name in table 04 asks for `consolidate`](#426-a-corrected-name-in-table-04-asks-for-consolidate) | 1 | no | no |
| 427 | `lmproc.qc dup-apply` | [Decisions are compared with the pixels, and an original takes the place of its copy](#427-decisions-are-compared-with-the-pixels-and-an-original-takes-the-place-of-its-copy) | 1 for a decision that cannot be right | no | `control_items`, `n_control` and flags where a reference was lost |
| 428 | `lmproc.qc` | [Positive controls are known by the word of the configuration](#428-positive-controls-are-known-by-the-word-of-the-configuration) | no | documents of such groups | role, counts and documents of positive controls whose class has another name |
| 429 | `lmproc.qc consolidate` | [Laser lines are compared for the channels that were compared](#429-laser-lines-are-compared-for-the-channels-that-were-compared) | no | new column `channels_compared` in `intensity_flags.csv` | `reference_excitation_match` and its fraction |
| 430 | `lmproc.qc validate` and every step | [Item ids that are one file, and one signature for two exposures](#430-item-ids-that-are-one-file-and-one-signature-for-two-exposures) | 1 for such ids | no | no |
| 431 | `lmproc.qc flim-flags` | [Lifetimes of LAS X for the whole image only, and `own_fit_poor`](#431-lifetimes-of-las-x-for-the-whole-image-only-and-own_fit_poor) | no | no | `lasx_fit_*` and `own_fit_poor` in `flim_evidence_per_channel.csv`; no flag |
| 432 | `lmproc.qc avg-build`, `avg-summary`, `intensity-report` | [What the documents say about limits and chance](#432-what-the-documents-say-about-limits-and-chance) | 0 in place of 1 for a projection that was not converted | no | text |
| 433 | `lmproc.qc intensity-flags` | [Several expected channels, one of which could not be judged](#433-several-expected-channels-one-of-which-could-not-be-judged) | no | no | **flags**: "not above control" becomes "not assessable" for such images |
| 434 | `lmproc.qc intensity-metrics` | [The background and the planes of `analyse`](#434-the-background-and-the-planes-of-analyse) | 1 → 0 for right images | no | signal, background and ratios of stacks with planes that are not in the file, and of images with a stated offset |
| 435 | `lmproc.qc` | [Every message names all steps to run again](#435-every-message-names-all-steps-to-run-again) | 0 → 1 after such a correction | new rows `image_sha256` in `inputs_of_flags.csv` of `flim-flags` | no |
| 436 | `lmproc.qc consolidate`, `avg-build` | [Scores: what was replaced, and what to score again](#436-scores-what-was-replaced-and-what-to-score-again) | 1 with a sentence, for an image with two scores | no | scores that were dropped are used again |
| 437 | `lmproc.qc dup-apply` | [A third copy, and a copy of a copy](#437-a-third-copy-and-a-copy-of-a-copy) | no | no | the label of a relabelled copy of a relabelled copy |
| 438 | `lmproc.qc avg-summary` | [Documents that did not change are accepted](#438-documents-that-did-not-change-are-accepted) | 1 → 0 | `made_of` in `avg_build_log.csv` has other values than in the trials of 1.5 | no |
| 440 | LmProc `convert` | [Images whose source file was left out are named](#440-images-whose-source-file-was-left-out-are-named) |  |  | rows in earlier_images.csv |
| 441 | LmProc `convert`, `verify` | [Damaged planes after a change of the setting, and in verify](#441-damaged-planes-after-a-change-of-the-setting-and-in-verify) | 0 → 1 | the image goes to `_superseded/` | a refused image where the tables said `ok` |
| 442 | LmProc `catalog`, `convert` | [More damaged files are found](#442-more-damaged-files-are-found) | 0 → 1 for such a file | the image of such a file is in `tif/_failed/`, or there is none | a failed image where the image was wrong |
| 443 | LmProc `analyse` | [Planes that are not in the file are left out](#443-planes-that-are-not-in-the-file-are-left-out) |  |  | statistics, profiles and ratios of such images |
| 444 | LmProc `analyse` | [No camera offset for deconvolved images](#444-no-camera-offset-for-deconvolved-images) |  |  | background and ratio of deconvolved images, with `method: constant` |
| 445 | LmProc | [Every laser of an .oir channel](#445-every-laser-of-an-oir-channel) |  |  | `spectral_windows.csv`, and the excitation in the OME-TIFF of a new conversion |
| 446 | LmProc `analyse`, FLIM | [Tail fits beside a better one, and a second peak at the end](#446-tail-fits-beside-a-better-one-and-a-second-peak-at-the-end) |  |  | `quality` of such fits |
| 447 | LmProc | [No Z step for an image of one plane](#447-no-z-step-for-an-image-of-one-plane) |  |  | `z_step_um` and `PhysicalSizeZ` empty |
| 448 | LmProc `report` | [Texts on time zones, snapshots, phases and folders that are gone](#448-texts-on-time-zones-snapshots-phases-and-folders-that-are-gone) | 2 for a configuration without `tiff` or `render` |  | the methods text |
| 449 | LmProc `catalog`, `convert` | [Disks that are not connected are named](#449-disks-that-are-not-connected-are-named) | 0 → 1 for an empty source folder |  | a new `WARNING`, a row in `access_denied.csv` |
| 450 | LmProc `analyse` | [Missing planes are left out for images of 1.4.2, too](#450-missing-planes-are-left-out-for-images-of-142-too) |  |  | other means, histograms and profiles for such images, by themselves at the next `analyse` |
| 451 | LmProc `analyse` | [No camera offset for images of laser scanning microscopes](#451-no-camera-offset-for-images-of-laser-scanning-microscopes) |  |  | `background_method` `percentile`, another background-subtracted ratio for such `.czi` and `.nd2` |
| 452 | LmProc `catalog`, `render`, `report` | [Channel names and colours, second part](#452-channel-names-and-colours-second-part) |  |  | roles and colours of such channels; a TODO in the methods text |
| 453 | LmProc `convert` | [A cancelled scan in a .vsi is named](#453-a-cancelled-scan-in-a-vsi-is-named) |  |  | a `WARNING` for such an image |
| 454 | LmProc `catalog`, `convert`, `render`, `analyse` | [Names and colours of the channels of a .vsi](#454-names-and-colours-of-the-channels-of-a-vsi) |  | file names of the pictures of such an image | other names, roles, colours, wavelengths and exposure times of such channels |
| 455 | LmProc `catalog`, `convert` | [Small colour images in a .vsi are converted](#455-small-colour-images-in-a-vsi-are-converted) | 1 → 0 when it was the only image | a new image; `<base>` of another image in the same file can become `<base>__s00_...` | more images |
| 456 | LmProc `convert`, `render`, `report`, `check_sources` | [Cut .oib and .oif files and empty files are incomplete](#456-cut-oib-and-oif-files-and-empty-files-are-incomplete) | 0 → 1 for a cut `.oib` or `.oif` that Bio-Formats still opened |  | the image of the whole file stays in use |
| 190 | SEmProc `catalog` | [The difference of the pixel size check is the real one, and an impossible field width is refused](#190-semproc-the-difference-of-the-pixel-size-check-is-the-real-one-and-an-impossible-field-width-is-refused) | 0 → 1 with `field_width` for a picture with such a field width | | `calibration_rel_diff` and `pixel_size_field_width_nm` of Hitachi pictures without a field of view |
| 191 | SEmProc `convert`, `render`, `analyse`, `report` | [Steps that are run alone say when their tables or source files do not fit](#191-semproc-steps-that-are-run-alone-say-when-their-tables-or-source-files-do-not-fit) | 0 → 1 after an unfinished `catalog`, or with a table that was cut short | | a `WARNING` for a source file that was replaced |
| 192 | vEmProc | [A failed step is named in its folder, and later steps do not use its tables](#192-vemproc-a-failed-step-is-named-in-its-folder-and-later-steps-do-not-use-its-tables) | 0 → 1 for `mrc` without an MRC file | | `ERROR` rows in `export_manifest.csv`; `step_status` in the manifest |
| 193 | SEmProc `convert`, `render`, `analyse` | [Files of an earlier run are moved aside, and no file is begun under its own name](#193-semproc-files-of-an-earlier-run-are-moved-aside-and-no-file-is-begun-under-its-own-name) | | what a run does not make again goes to `_superseded/` | |
| 194 | SEmProc `catalog`, `convert` | [Hitachi pictures in JPEG, BMP and grey colour TIFF are read, and three kinds of files that stopped or were left out](#194-semproc-more-hitachi-pictures-are-read) | 1 → 0 for a folder with such pictures; a file name that is not UTF-8: the others are read, 1 | | more micrographs; new column `source_format` |
| 195 | SEmProc `catalog` | [The scale in a Hitachi picture can contradict the pixel size, and the choice of the pixel size can be made per file](#195-semproc-the-scale-in-a-hitachi-picture-can-contradict-the-pixel-size) | 0 → 1 for a picture whose scale contradicts its text file | | no scale bar for such a picture; three new columns; new setting `catalog.on_calibration_mismatch_of` |
| 196 | SEmProc `convert`, `render`, `analyse` | [A text file that was changed is a source file that was changed](#196-semproc-a-text-file-that-was-changed-is-a-source-file-that-was-changed) | 0 → 1 for `convert` alone after such a change | | new `conversion_id` for Hitachi pictures; two new columns |
| 197 | SEmProc `catalog`, `render` | [Pixel sizes from the unnamed values of a SmartSEM header, and scale bars of upright and wide pictures](#197-semproc-pixel-sizes-from-the-unnamed-values-of-a-smartsem-header-and-scale-bars-of-upright-and-wide-pictures) | 1 → 0 for some pictures | | a pixel size and a scale bar where there was none; another thickness or label size of the bar on upright and on wide, low pictures |
| 198 | vEmProc `mrc`, `session-read` | [More files and a second pixel size in `mrc`; controls that only chance decides](#198-vemproc-more-files-and-a-second-pixel-size-in-mrc-controls-that-only-chance-decides) | 1 → 0 for some sessions; 0 → 1 where a file of IMOD is incomplete | | more rows, one new column |
| 199 | vEmProc, steps that read a Dragonfly session | [Images of 16 bits and floats, and large label images](#199-vemproc-images-of-16-bits-and-floats-and-large-label-images) | 1 → 0 for sessions that could not be read in full | | three columns of `export_manifest.csv` that were empty are filled |
| 200 | Dragonfly export macro; SEmProc `report` | [Whole files from the export macro](#200-whole-files-from-the-export-macro) | | | |
| 201 | vEmProc, steps that read a Dragonfly session | [Sessions of Dragonfly 2021 and 2022](#201-vemproc-sessions-of-dragonfly-2021-and-2022) | 1 → 0 for these sessions | | |
| 202 | vEmProc `session-read` | [TIFFs of an earlier export are moved aside](#202-vemproc-session-read-tiffs-of-an-earlier-export-are-moved-aside) | 0 → 1 when one of them cannot be moved | what a run does not export again goes to `_superseded/` | |
| 203 | vEmProc `session-read`, `morpho` | [Stored volumes of the labels are compared](#203-vemproc-stored-volumes-of-the-labels-are-compared) | 0 → 1 when they all differ by one factor | | new rows |
| 204 | SEmProc `catalog`, `report` | [The model of the microscope is taken from its second entry](#204-semproc-the-model-of-the-microscope-is-taken-from-its-second-entry) | | | `instrument` of some Zeiss pictures; run `catalog` and `report` again if the methods text says "instrument model not recorded" |
| 205 | SEmProc `catalog`, `report` | [Dates of German and French microscopes are read](#205-semproc-dates-of-german-and-french-microscopes-are-read) | | | `date` of some Zeiss pictures; run `catalog` and `report` again if the methods text says "date not read" |
| 206 | SEmProc `catalog` | [No date where a Hitachi microscope writes the day first](#206-semproc-no-date-where-a-hitachi-microscope-writes-the-day-first) | | | `date` of such pictures; reason `ambiguous:Date` in `missing_fields.csv` |
| 207 | SEmProc `catalog`, `report` | [Beam deceleration of a Hitachi microscope is named](#207-semproc-beam-deceleration-of-a-hitachi-microscope-is-named) | | | reasons in `missing_fields.csv` for `landing_energy_kv` |
| 208 | SEmProc `catalog`, `report` | [Tilt compensation of a Hitachi microscope is named](#208-semproc-tilt-compensation-of-a-hitachi-microscope-is-named) | | | `tilt_correction` of newer Hitachi models: `false` in the place of blank |
| 209 | vEmProc and SEmProc, `python -m improc verify` | [`improc verify` names steps that did not end well](#209-vemproc-improc-verify-names-steps-that-did-not-end-well) | 0 → 1 for `python -m improc verify` when a step did not end well | | a line for each such step |
| 250 | vEmProc, steps that read a Dragonfly session | [Objects of one grid with different voxel sizes are named](#250-vemproc-objects-of-one-grid-with-different-voxel-sizes-are-named) | | | a `WARNING`, and a row in the table of checks |
| 251 | vEmProc `mrc`, `truez` | [8-bit volumes with a minimum below 0 are read as signed](#251-vemproc-8-bit-volumes-with-a-minimum-below-0-are-read-as-signed) | | | `voxel_mode`; the noise of such a volume in `truez` |
| 252 | SEmProc `catalog`, `report` | [micrographs taken with tilt correction are named](#252-semproc-micrographs-taken-with-tilt-correction-are-named) | | | two more columns in `micrographs.csv`; a `WARNING`; the methods text |
| 253 | vEmProc `session-read`, `morpho` | [sessions with very many labels, and with regions only](#253-vemproc-sessions-with-very-many-labels-and-with-regions-only) | 1 → 0 for sessions with such labels; 2 → 0 without `morpho.multiroi_title` | | read instead of refused; `morpho.multiroi_title` is optional; `morpho` is faster |
| 254 | vEmProc `export-compare`, `session-read`, `traced`, `truez`, `morpho` | [tables list what was not compared](#254-vemproc-tables-list-what-was-not-compared) | | | rows for what was not checked; a `WARNING` |
| 255 | vEmProc `session-read` | [an intensity scale of an image is named](#255-vemproc-an-intensity-scale-of-an-image-is-named) | | | a `WARNING` and a row in `reader_validation_*.csv` |
| 256 | vEmProc `truez` | [clipped slices are named](#256-vemproc-truez-slices-with-clipped-pixels-are-named) | | | column `fraction_at_254_255`; a `WARNING` |
| 257 | SEmProc `analyse` | [clipping at other values than 0 and 255](#257-semproc-analyse-clipping-at-other-values-than-0-and-255) | | | six columns more in `image_quality.csv`; another `noise_sigma` for pictures clipped at another value |
| 258 | vEmProc `traced` | [calls that nothing could test are named](#258-vemproc-traced-calls-that-nothing-could-test-are-named) | | | a `WARNING` |
| 259 | SEmProc `catalog` | [The scale in a Zeiss picture can contradict the pixel size](#259-semproc-the-scale-in-a-zeiss-picture-can-contradict-the-pixel-size) | 0 → 1 for a picture whose scale contradicts its header | | no scale bar for such a picture; `drawn_scale_*` columns filled for Zeiss pictures |
| 260 | vEmProc `mrc` | [Two more voxel sizes that may be no sizes are named](#260-vemproc-mrc-two-more-voxel-sizes-that-may-be-no-sizes-are-named) | | | two new texts in `voxel_size_note`, and a `WARNING` |
| 261 | vEmProc, steps that read a session | [An index that is no text is named](#261-vemproc-an-index-that-is-no-text-is-named) | | | a `WARNING`, and a row in `reader_validation_<tag>.csv` |
| 262 | vEmProc `session-read` | [The label of every run is compared with a second record](#262-vemproc-session-read-the-label-of-every-run-is-compared-with-a-second-record) | 0 → 1 when the two differ | | one more hard check in `reader_validation_<tag>.csv` |
| 263 | vEmProc `traced` | [Thick pieces with gaps between them are no annotated slices](#263-vemproc-traced-thick-pieces-with-gaps-between-them-are-no-annotated-slices) | | | such label images leave the tables; such objects get `inferred` calls |
| 264 | SEmProc `analyse`, `catalog` | [Exact histogram values, and SmartSEM pictures with another ending are named](#264-semproc-exact-histogram-values-and-smartsem-pictures-with-another-ending-are-named) | | | more digits in `<id>__hist.csv` of 64-bit float pictures; a warning |
| 265 | SEmProc and vEmProc, all steps | [Placeholders in names, and the hash of the settings](#265-semproc-and-vemproc-placeholders-in-names-and-the-hash-of-the-settings) | 1 → 2, before anything starts | | another `settings_sha256` in manifests of SEmProc |
| 266 | vEmProc `session-read` | [Named labels without voxels have a row](#266-vemproc-session-read-named-labels-without-voxels-have-a-row) | | | more rows in `session_objects_<tag>.csv`, with 0 voxels |
| 267 | vEmProc `inventory`, `versions` | [One file is one copy, however many paths lead to it](#267-vemproc-inventory-and-versions-one-file-is-one-copy-however-many-paths-lead-to-it) | | | lower numbers of copies where roots lie inside each other, or links exist |
| 268 | SEmProc `catalog` | [A file that two sources hold, or that a link leads to, is no duplicate](#268-semproc-catalog-a-file-that-two-sources-hold-or-that-a-link-leads-to-is-no-duplicate) | | | fewer rows and duplicates where sources lie inside each other, or links exist |
| 269 | vEmProc `versions` | [Two versions with one name and one size have two rows](#269-vemproc-versions-two-versions-with-one-name-and-one-size-have-two-rows) | | | more rows in `session_history.csv` in this rare case, with a warning |
| 280 | SEmProc and vEmProc, all steps | [A second run into the same work_dir is refused](#280-semproc-and-vemproc-a-second-run-into-the-same-work_dir-is-refused) | 0 or 1 → 2 for the second run | | none: the second run writes nothing |
| 281 | vEmProc, steps that read a session | [Tables of two saves of one session are named](#281-vemproc-tables-of-two-saves-of-one-session-are-named) | 0 → 1 when the session is saved during the run | | none; a warning |
| 282 | SEmProc, runs without `report` | [Pictures with the former pixel size are named at once](#282-semproc-pictures-with-the-former-pixel-size-are-named-at-once) | | | none; a warning |
| 283 | SEmProc `catalog`, `render`, `analyse` | [Very large pictures need much less memory](#283-semproc-very-large-pictures-need-much-less-memory) | 1 → 0 where memory ran out | | none |
| 284 | SEmProc `analyse` | [No stripes in a constant picture](#284-semproc-analyse-no-stripes-in-a-constant-picture) | | | `stripe_index`, `stripe_hf_std`, `stripe_peak_period_rows` of pictures with constant rows |
| 285 | vEmProc `morpho` | [Objects at the border and small objects are named](#285-vemproc-morpho-objects-at-the-border-and-small-objects-are-named) | | | new column `touches_border`; warnings |
| 286 | vEmProc `mesh`, `truez` | [More digits, and the ratio that is expected](#286-vemproc-mesh-and-truez-more-digits-and-the-ratio-that-is-expected) | | | `stl_area_um2`, `stl_volume_um3`, `voxel_volume_um3`; new column `ratio_predicted` |
| 287 | SEmProc `catalog`, `report` | [Averaging and time per pixel of Zeiss pictures](#287-semproc-averaging-and-time-per-pixel-of-zeiss-pictures) | | | methods text; new columns `averaging_applied`, `pixel_time_us` |
| 288 | SEmProc `catalog`, `report` | [A probe current of 200 nA is left blank](#288-semproc-a-probe-current-of-200-na-is-left-blank) | | | `probe_current_a` |
| 289 | SEmProc `catalog`, `report` | [0 kV and a scan rotation that is off are left blank](#289-semproc-0-kv-and-a-scan-rotation-that-is-off-are-left-blank) | | | `accelerating_voltage_kv`, `scan_rotation_deg`, `stage_x_mm`, `stage_y_mm`, `probe_current_a` of such pictures |
| 290 | SEmProc `report` | [A Hitachi stage tilt is named](#290-semproc-a-hitachi-stage-tilt-is-named) | | | methods text; new column `stage_tilt_stored` |
| 291 | SEmProc `catalog`, `report` | [The landing energy with tandem deceleration](#291-semproc-the-landing-energy-with-tandem-deceleration) | | | `landing_energy_kv` of Zeiss pictures with tandem deceleration |
| 292 | SEmProc `catalog`, `convert` | [Colours in the data bar do not refuse a picture](#292-semproc-colours-in-the-data-bar-do-not-refuse-a-picture) | 1 → 0 for a folder with such a picture | | a picture that was missing; a note in `reader_notes.csv` |
| 293 | SEmProc `catalog` | [A hole of zeros in a picture file is named](#293-semproc-a-hole-of-zeros-in-a-picture-file-is-named) | | | a `WARNING` in `errors.csv` |
| 294 | vEmProc `mrc` | [A voxel size that is the number of voxels is named](#294-vemproc-mrc-a-voxel-size-that-is-the-number-of-voxels-is-named) | | | a new text in `voxel_size_note`, and a `WARNING` |
| 295 | SEmProc `catalog`, `report` | [A Zeiss probe current below 1 pA is not given](#295-semproc-a-zeiss-probe-current-below-1-pa-is-not-given) | | | `probe_current_a` of such pictures is empty; methods text |
| 296 | SEmProc `catalog` | [The drawn scale is looked for in the data bar alone](#296-semproc-the-drawn-scale-is-looked-for-in-the-data-bar-alone) | | | the columns `drawn_scale_...` of some Zeiss pictures |
| 297 | vEmProc `session-index` | [The class table counts the objects of the file](#297-vemproc-the-class-table-counts-the-objects-of-the-file) | | | `distinct_objects` in `session_index_classes.csv`; rows can be added or go; run the step again |
| 298 | vEmProc `session-index`, `session-read` | [A file with nothing that can be read is named](#298-vemproc-a-file-with-nothing-that-can-be-read-is-named) | | | one more row in `reader_validation_<tag>.csv` for such a file |
| 299 | SEmProc `catalog` | [The true reason for text files of another form](#299-semproc-the-true-reason-for-text-files-of-another-form) | | | `note` in `files.csv`, messages in `errors.csv` for such files |
| 320 | SEmProc `render`, `analyse`, `report` | [Micrographs that were not converted are named](#320-semproc-micrographs-that-were-not-converted-are-named) | 0 → 1 when the catalogue holds a micrograph that `convert` has not seen | | rows in `errors.csv` and `summary.md` |
| 321 | SEmProc `catalog` | [Text files of equal copies that say different things are named](#321-semproc-text-files-of-equal-copies-that-say-different-things-are-named) |  | | a `WARNING`, and a row in `errors.csv` and `summary.md` |
| 322 | SEmProc `render`, `analyse`, `report` | [A report that would describe another run is an error](#322-semproc-a-report-that-would-describe-another-run-is-an-error) | 0 → 1 for `report` in these cases | | `convert/conversion.csv` has the column `sidecar_sha256`; rows in `errors.csv` and `summary.md` |
| 323 | SEmProc `catalog`, `convert`, `report` | [Pictures that were stored as JPEG are named in the results](#323-semproc-pictures-that-were-stored-as-jpeg-are-named-in-the-results) |  | | `source_format` can be `TIFF with JPEG`; a sentence in the methods text and a row in `summary.md` |
| 324 | SEmProc `catalog` | [A TIFF marked as turned or mirrored is named](#324-semproc-a-tiff-marked-as-turned-or-mirrored-is-named) |  | | a `WARNING`, and a row in `errors.csv` and `summary.md` |
| 325 | SEmProc `catalog` | [Pictures that are left out or damaged are named on the screen](#325-semproc-pictures-that-are-left-out-or-damaged-are-named-on-the-screen) |  | | lines on the screen; a row in `errors.csv` for a SmartSEM TIFF named `.jpg` or `.bmp` |
| 326 | vEmProc `export-compare` | [The names of the labels are compared](#326-vemproc-the-names-of-the-labels-are-compared) | 0 → 1 when Dragonfly and the session give a label different names | | the result `different`, with both names in `diagnosis` |
| 327 | vEmProc, steps that read a Dragonfly session | [An image or region without data is named in newer sessions, too](#327-vemproc-an-image-or-region-without-data-is-named-in-newer-sessions-too) | 0 → 1 for `session-read` when an image has no data | | a row for each such object |
| 328 | vEmProc `mrc` | [A stack of volumes is named](#328-vemproc-a-stack-of-volumes-is-named) |  | | a text in `voxel_size_note`, and a `WARNING` |
| 329 | vEmProc `export-compare` and the Dragonfly macro | [A repeated export does not keep files with a former voxel size](#329-vemproc-a-repeated-export-does-not-keep-files-with-a-former-voxel-size) | `export-compare` can end with 1 for an export folder that was used twice | | `diagnosis` of `reader_vs_export_*.csv`; the manifest of a second run keeps its counts; run the macro again into a new folder if you used one twice |
| 330 | vEmProc `traced` | [One annotated slice, and every second one, are listed](#330-vemproc-one-annotated-slice-and-every-second-one-are-listed) |  | | more rows in `traced_slices.csv` and `traced_slices_summary.csv` |
| 331 | vEmProc `truez` | [Windows paths are taken apart on every system](#331-vemproc-windows-paths-are-taken-apart-on-every-system) |  | | on Linux and macOS `source_dir`, `src1` and `src2` |
| 332 | vEmProc `mrc` | [Size and date are those of the file that was read](#332-vemproc-size-and-date-are-those-of-the-file-that-was-read) |  | | `GiB` and `modified` of `mrc_headers.csv` |
| 333 | SEmProc, steps after `catalog` | [A catalogue made with other settings is refused](#333-semproc-a-catalogue-made-with-other-settings-is-refused) | the later steps end with 1 when `sources`, `exclude_globs` or a setting of `catalog` or `databar` was changed without `catalog`, and with a catalogue of 1.4.2 or earlier | | new table `catalog/settings.csv`; run all steps once after the update |
| 334 | SEmProc `report`, `catalog` | [The methods text counts pictures, copies and tilted micrographs as they are](#334-semproc-the-methods-text-counts-pictures-copies-and-tilted-micrographs-as-they-are) |  | | new column `beam_deceleration` in `micrographs.csv`; `vacuum_mode` for Hitachi files with `Vacuum=High` or `Low`; other sentences in `METHODS_sem.md` |
| 335 | SEmProc | [Pictures and rows that a step passed over are named](#335-semproc-pictures-and-rows-that-a-step-passed-over-are-named) | `render` and `analyse` end with 1 when an earlier `convert` failed for a micrograph; `report` when `image_quality.csv` has a row without a micrograph, or the OME-TIFF names another data bar | | more warnings of `catalog` |
| 336 | vEmProc, Dragonfly macro | [The file of a renamed object does not stay beside the new one](#336-vemproc-the-file-of-a-renamed-object-does-not-stay-beside-the-new-one) |  | | nothing; look into `_superseded/` |
| 337 | vEmProc `session-read`, `versions` | [The build number of a session has all its digits](#337-vemproc-the-build-number-of-a-session-has-all-its-digits) |  | | nothing |
| 338 | vEmProc `morpho` | [The warnings count every object and every region](#338-vemproc-the-warnings-count-every-object-and-every-region) |  | | read the new lines |
| 339 | vEmProc `traced`, `inventory`, `mrc`; shared | [Four small numbers and notes](#339-vemproc-four-small-numbers-and-notes) | one count of `traced`, one line of `inventory_summary.csv`, notes of `mrc` | | nothing |
| 360 | SEmProc `catalog`, `report` | [File names exchanged after the conversion are named](#360-semproc-file-names-exchanged-after-the-conversion-are-named) | `report` ends with 1 when two micrographs exchanged their names after `convert` | | run all steps after you rename source files |
| 361 | SEmProc; vEmProc `mrc`, `truez` | [A refused step leaves the outputs of the run before as they were](#361-semproc-a-refused-step-leaves-the-outputs-of-the-run-before-as-they-were) |  | | nothing |
| 362 | vEmProc, Dragonfly macro | [An export in parts, and one with thousands of labels, keep the manifest](#362-vemproc-an-export-in-parts-and-one-with-thousands-of-labels-keep-the-manifest) |  | | copy the new macro into Dragonfly |
| 363 | vEmProc `session-read` | [A region without a grey level of its own does not fail a right session](#363-vemproc-a-region-without-a-grey-level-of-its-own-does-not-fail-a-right-session) | fewer false failures of a layout control | | nothing |
| 364 | SEmProc | [Pairs, sentences and one side tool](#364-semproc-pairs-sentences-and-one-side-tool) | more rows in `twins.csv`; vacuum of tabletop microscopes in the tables and the methods text | | read the methods text again |
| 365 | vEmProc `versions`, `inventory` and others | [Files that may not be opened are no copies, and five small ones](#365-vemproc-files-that-may-not-be-opened-are-no-copies-and-five-small-ones) | `inventory` ends with 1 when a file may not be read (Linux, macOS) | | look at rows with `UNREADABLE` in an earlier `session_history.csv` |
| 366 | vEmProc `session-read` | [Edges, shading and scan lines do not decide the order of x and y](#366-vemproc-edges-shading-and-scan-lines-do-not-decide-the-order-of-x-and-y) | a right session with resin or padding at an edge does not end with 1 any more | | run `session-read` again if it ended with 1 only for a layout control |
| 367 | SEmProc `catalog` and `report` | [Files of two versions, left out pictures and three small faults](#367-semproc-files-of-two-versions-left-out-pictures-and-three-small-faults) | `report` ends with 1 when the OME-TIFFs, pictures or measured values were made by another version | | after an update run all steps again |
| 368 | SEmProc `report` and vEmProc `session-read` | [Pictures without a text file are named, and a control that decides nothing says so](#368-semproc-pictures-without-a-text-file-are-named-and-a-control-that-decides-nothing-says-so) | `report` ends with 0 when all files are of one version, also when it runs with a later one | | read the new sentence and `WARNING` |
| 369 | vEmProc `session-read` | [A session whose order of x and y cannot be tested does not end with ok](#369-a-session-whose-order-of-x-and-y-cannot-be-tested-does-not-end-with-ok) | 0 → 1 for such sessions |  | status `NOT DECIDED` |
| 370 | SEmProc | [Half-written pictures, patterns that fit nothing, and a folder that 1.4.2 used in between](#370-half-written-pictures-patterns-that-fit-nothing-and-a-folder-that-142-used-in-between) | the later steps end with 1 for such a folder |  | a warning for a half-written picture |
| 371 | vEmProc | [The order of x and y is tested more strictly](#371-the-order-of-x-and-y-is-tested-more-strictly) | 0 → 1 for an exchanged region that passed by luck; 1 → 0 for stacks with padding |  |  |
| 372 | SEmProc, vEmProc | [An empty source folder, tables saved again, and padded stacks](#372-an-empty-source-folder-tables-saved-again-and-padded-stacks) | SEmProc: 0 → 1 for an empty source folder |  |  |

### 58. Python 3.12

**What changed.** Both environments have Python 3.12.16, where they had 3.11.18, and the Python package needs 3.12 or newer. The
packages that read `.czi`, `.oif` and `.oib` without Bio-Formats, which `convert` uses now (entry 63), do not run on 3.11.

**What you see.** `pip install` with Python 3.11 ends with `requires a different Python` or takes ImProc 1.4.2 or an earlier version. A clone of the
new version still starts in an environment of 1.4.2 or earlier, but it reads the files with Bio-Formats 8.0.0 and says so in a `WARNING`
(entry 59).

**What to do.** Make the environments again under a new name, and keep the old ones until you have compared a run:

```bat
conda env create -n lmproc-py312 -f environment-lmproc.yml
conda activate lmproc-py312
python -m lmproc.tools.get_bioformats
conda env create -n emproc-py312 -f environment-emproc.yml
```

### 59. Bio-Formats 9.0.0, by a command of its own

**What changed.** LmProc reads vendor files with Bio-Formats 9.0.0 (14 December 2026), where it had 8.0.0. The conda package
`bftools` that brought it has no newer release than 8.0.0 on bioconda and 8.1.1 on the channel of the Open Microscopy Environment
(on 2026-12-25). Those releases read some `.nd2` files wrongly and make invalid OME-XML for some `.czi` files (known issues 25 and
26); both are right from 8.3.0. So Bio-Formats is no longer a package of the environment. `python -m
lmproc.tools.get_bioformats` fetches the one file from the release page of its authors, compares its size and SHA-256 with those in
`lmproc/bf.py`, and puts it into the environment ([INSTALL.md](INSTALL.md#bio-formats-one-command)). It is the same command and the same
file on Windows, Linux and macOS. The command-line tools of `bftools` (`bfconvert`, `showinf`) are not in the environment any
more; no step of ImProc uses them.

**What you see.**
- Without the command, `lmproc` ends with exit code 2 and names the command. Nothing is run.
- `versions` in `run_config.used.yaml` has the new key `bioformats_jar_sha256`.
- With another Bio-Formats file than the tested one, which `LMPROC_BF_JAR` or an environment of 1.4.2 or earlier can give, each run of `lmproc`
  prints a line `WARNING` with the release that it uses, and so do `lmproc verify`, `python -m improc quickstart` and
  `lmproc.tools.crosscheck_lif`. The run goes on. When the file is of another release than 9.0.0, an `.ims` series is accepted only
  when a second decoder compared it (entry 60).

**What to do.** Run the command once in each new LmProc environment. On a computer without the internet, fetch the file elsewhere and
use `--from-file`. Where `LMPROC_BF_JAR` is set, remove it, or point it to the new file. If you need `bfconvert` or `showinf`,
install `bftools` into an environment of its own.

### 60. Imaris `.ims`: more files, more checks

**What changed.**
- Files that are compressed with LZ4 are read, with two exceptions that are faults of Bio-Formats (known issue 91): a block that
  LZ4 did not make smaller, which is likely for an image of pure noise, ends with an error, and of a block that was compressed in
  several pieces Bio-Formats reads the first piece and gives zeros for the rest, without an error. The environment has the package
  `hdf5plugin`, so h5py, the second decoder, reads these files too, and `convert` refuses a wrong image. Without a second decoder
  that compared it, a file with LZ4 is refused as well.
- **Planes of zeros.** From 8.1.0 to 9.0.0 the Imaris reader of Bio-Formats keeps a part of the file in memory, and for an image of
  more than one Z plane that is stored in blocks of one plane it returns zeros, without an error (known issue 90). `convert`
  switches that memory off, so the reader takes each plane from the file as 8.0.0 did, and it does not accept planes of zeros on the word of
  Bio-Formats: a series with such a plane, and without a second decoder that compared it, fails its verification.
- The rule of entry 73 stays, for every release but the one that is installed now: an `.ims` series that another Bio-Formats than
  9.0.0 read, 8.0.0 too, is accepted only when a second decoder compared it.
- The smaller resolution levels that Bio-Formats lists as series of their own are compared with h5py as well. They were `not
  compared`.
- `lmproc verify` decodes an `.ims` source a second time with h5py too, and refuses it (exit code 2) when the two do not agree.
- An `.ims` whose image is not stored in blocks (HDF5 calls this *contiguous*) cannot be read any more; Bio-Formats 8.0.0 could read
  it (known issue 92). Imaris writes blocks, and none of the public files that were tried is of this kind; other programs can write
  such a file.

**What you see.**
- `ok` for files that were `unreadable` before. Of 24 public `.ims` files, the full image of 18 was converted before, and that of 23 is
  now. In one of these the two smaller resolution levels get the pixel size of the full image from Bio-Formats (known issue 64); `convert` corrects it (entry 96).
- In `verification.second_decoder` of `meta/<base>.conversion.json`: `bioformats_imaris_cache` (`switched off by ImProc`),
  `ims_resolution_level`, and for a series that fails for its planes of zeros `zero_planes_not_confirmed` with the reason. Such a
  series has the status `FAILED_VERIFICATION`, its file is in `tif/_failed/`, and the exit code is 1.
- With `second_decoder.enabled: false`, planes of zeros, LZ4 and another release of Bio-Formats give a line `WARNING` and no failure. A
  series of which **every** plane is zeros fails all the same. With the key set to `true` it is accepted when h5py finds the same zeros
  in the file.

**What to do.** Nothing for an archive: 1.4.2 and earlier used Bio-Formats 8.0.0, which does not have the fault. **If you ran ImProc
1.3.1 or earlier with a Bio-Formats from 8.1.0 to 9.0.0 of your own** (`LMPROC_BF_JAR`), or 1.4.0 to 1.4.2 with such a release and `second_decoder.enabled: false`, look at `bioformats` in the records
(`meta/<base>.conversion.json`) of your `.ims` files (the line `WARNING convert: N .ims file(s) are ok without the second decode ...` counts
them), and convert those again: `--steps catalog,convert --match "[.]ims$" --force`, then
`--steps render,analyse,report`. This helps for a file in LZ4 too, which 1.4.2 and earlier cannot convert again (entry 73), but for the two exceptions above. When a series fails for its planes of zeros, the reason says
why h5py could not compare it; a missing package is the usual one (`pip install h5py hdf5plugin`).

### 61. What Bio-Formats 9.0.0 reads differently

**What changed.** Both releases open the same 126 public files, with 363 series and 21,571 planes, and everything
that they returned was compared: the SHA-256 of each plane, the sizes, the pixel type, the pixel size, the OME-XML and the original
metadata. Neither can read 2,130 of these planes, the full image of one `.ims` (known issue 27). **No pixel size differs, and, with the memory of the Imaris reader switched off as ImProc does (entry 60), no plane that
1.4.0 accepted.** Bio-Formats 9.0.0 by itself gives zeros for the 33 planes of one `.ims`, and for 5 planes of another one that 8.0.0
cannot read (known issue 27); with the memory switched off, the 33 are right and the 5 end with the error. A value that is the same in
both releases can still be wrong in both: this was a comparison, not a proof. The table says what Bio-Formats gives by itself. ImProc 1.4.1 already writes the
exposure times of a `.czi` and the times of an `.oir` that the file records (entry 110), so these two rows change nothing in an image that 1.4.1
converted. What differs:

| Format | What | Which is right |
|---|---|---|
| `.nd2` | Every plane of one 8-bit RGB file of 2,223 pixels in width (known issue 25). `convert` refused it, because the `nd2` package read other planes; now all 132 planes are equal in both. | 9.0.0 |
| `.czi` | The OME-XML of two files is valid; `convert` refused them (known issue 26). | 9.0.0 |
| `.czi` | The exposure time of the planes of three files has the unit `ms`, where it had `s` with the same number (known issue 104). | 9.0.0: one of the files states 112 ms, for example. In one of the three the number itself is wrong in both releases (known issue 93) |
| `.czi` | Lasers with their power, and for some the model, in 14 files; they were missing. | 9.0.0 |
| `.czi` | In one file two filter sets no longer name their dichroic mirror, although the file does, and the identifier of a mirror is `Dichroic:Dichroic:1`. | 8.0.0; a small loss of 9.0.0 |
| `.oir` | The time of each plane of one time series: 20, 40 and 60 s, where it was 10, 20 and 30 s (known issue 105). | 9.0.0: the frames of the file were recorded 20 s apart |
| `.vsi` | The time of each plane of the main image, in all six files; it was missing (known issue 106; the small overview image has none). | 9.0.0 |
| `.ims` | Five files can be read that could not (entry 60). | 9.0.0 |
| `.vsi` | One public slide, not among the 126 files: the last columns of tiles, of which none was recorded, have the grey value that the file states for its gaps. They were black (known issue 332). | 9.0.0 |
| `.vsi` | Other names in the original metadata: the time stamps are `Timestamp Value #N` and `Timestamp Units #N`. They stood among `Value #N` and `Units #N`, whose numbers have moved, so the same name can hold another setting. | 9.0.0 |
| `.nd2`, `.oir` | More entries in the original metadata, and for `.oir` other names of numbered ones (`#01`, where it was `#1`). | |

**What you see.** In the OME-XML of files that are converted from now on, the values above. The PNGs of `render`, the pixel sizes
and the intensities do not depend on them. Two tables of `analyse` do: `time_s` in `<base>__t_profile.csv`, and the time axis of that
figure, come from `DeltaT` (`.oir`; for a `.vsi` the column was empty and the axis was the number of the time point), and
`exposure_s` in `<base>__spectral_windows.csv` comes from the exposure time (`.czi`). Two of the files that were tried are
unreadable with both releases (one `.lif`, one `.oir`), with another text of the error for the `.lif`.

**What to do.** **If you use the exposure time of the planes of a `.czi` that 1.4.0 or earlier converted**, from the OME-XML or from
`spectral_windows.csv`, **check its unit:** `ExposureTimeUnit="s"` with a number such as 112 means milliseconds. Correct the column
`exposure_s` of your input table of `lmproc.qc` where you filled it from there, and run `intensity-metrics` and the steps after it again, in the
order of entry 56 (known issue 121). **For a time series from an
`.oir`** the unit is right, but `DeltaT` and `time_s` can be too small: in one of the two time series that were tried they were half
of the true time. Known issue 105 says where the interval is that was set. To have both right, convert these images again (`--steps
catalog,convert --force --match "<regex>"`), then run `analyse` again. That corrects the unit of an exposure time, not a number that
Bio-Formats takes from the settings instead of the recorded one (known issue 93, corrected in 1.4.1; 104 says where the recorded times
are). A program of yours that reads numbered entries from
`meta/<base>.original_metadata.json` of a `.vsi` or an `.oir` needs a look too. Images that failed before because of known issues 25
and 26 are converted by the next run, without `--force`. **A `.vsi` slide that an earlier version converted counts as done and keeps a black strip at its right
edge, where nothing was scanned** (known issue 332). If you see one in its PNG, convert it again with `--force --match "<regex>"`, then run the other steps.

### 62. Other versions of the packages

**What changed.** In the LmProc environment `tifffile` is 2026.12.12 (it was 2026.3.3) and `imagecodecs` 2026.11.11 (2026.3.6),
because `czifile`, `oiffile` and `oirfile` need them. These three and `hdf5plugin` are new, and `bftools` is gone (entry 59). The other
packages that the `.yml` file names have the same versions as before, and in the emproc environment only Python changed. An
installation with pip takes the newest package that fits, for example phasorpy 0.13 where the environment has 0.7 (the limit of 1.4.0 to 1.4.2, known
issue 113, is gone; that of zarr, 111, stays). The tests of LmProc
pass with those too (on 2026-12-25).

**What you see.** The same images and tables. 45 public files (`.czi`, `.ims`, `.lif`, `.lsm`, `.nd2`, `.oib`, `.oir`, `.vsi`; 61 image series)
were converted, rendered and analysed with 1.4.0 and with this version, each in its own environment. All 2,578 planes are equal, and
so are 766 of the 768 PNG images and 426 of the 429 tables. The three tables are the ones of entry 61: `exposure_s` of a `.czi`, and
`time_s` of an `.oir` and of a `.vsi`. The two images are the time profiles that are drawn from the last two. Three archives that 1.4.0
had made, one of them with combined PDFs, were continued with this version: nothing was converted or analysed again, no output changed, and `improc verify` found
every file unchanged. The SEM example of `python -m improc quickstart` gives the same bytes in every image with Python 3.11 and 3.12.

**What to do.** Nothing.

### 63. Second decoders for Zeiss `.czi` and `.lsm` and Olympus `.oib`, `.oif` and `.oir`

**What changed.** `convert` decodes every plane of these files a second time with another reader than Bio-Formats, and both must
be equal, as for `.lif`, `.nd2` and `.ims`: czifile for `.czi`, tifffile for `.lsm`, oiffile for `.oib` and `.oif`, and
ImProc's own code for `.oir`. They share no code with Bio-Formats; the codecs of JPEG and JPEG XR, in some `.czi`, are the same
libraries in both ([WORKFLOW.md](lmproc/WORKFLOW.md), section 3.2). czifile and oiffile are in the new environment
and in the pip extra `bioformats`.

**What you see.**
- `second_decoder` = `identical` in `conversion_log.csv` for these files, where it was `not compared`.
- A series that Bio-Formats reads wrongly fails: status `FAILED_VERIFICATION`, the image in `tif/_failed/`, exit code 1, the planes
  with both digests in the record, and the cause, where it is known, in `second_decoder_reason`. Most `.czi` files of this kind are
  refused by `catalog` since 1.4.1 (entry 111), before anything is decoded; the second decoder is a check that does not depend on it.
  Known issues 95 to 97 list what was found.
- A `WARNING` in `run.log` and a text in `second_decoder_reason`, with the status `ok`, for planes, rows or tiles that the file does
  not hold and that are zeros in the output, for a mosaic of which one channel lies a few pixels beside the others (known issue 207; it is converted, as in
  1.4.1), for a recording that was stopped or that holds fewer planes than its settings state,
  for planes that were recorded at several places, for a `.czi` that Bio-Formats puts together with the other parts of its recording or
  with an exact copy (every other `.czi` that it confuses because of the names is refused, entry 71), and for an `.oif` whose planes are in the folder of another one. The `WARNING` is now also given for a series that fails, where it was left out.
- `not compared` with the reason, also in a line `note:` or `WARNING` of `run.log`, for a file that the second reader cannot decode and
  for the label and the preview of a slide; and in an environment without these packages, such as one of 1.4.2 or earlier (`czifile is not installed ...`). A line at the end of `convert` counts the files
  that were not compared for this reason, or because an earlier version converted them, and gives the command that does it.
- `convert` takes longer: the source is decoded twice.

**What to do.** Nothing for new conversions. **To check images that an earlier version converted, convert them again:**
`--steps convert --force` with `--match` for these files. For a series that fails, see known issues 95 to 97. To convert it
nevertheless, set `second_decoder.enabled: false` for this run; the record then says that the image was not compared.

### 64. Further files of a long Olympus `.oir`, and `.lsm` of 4 GiB or more: refused when cut short

**What changed.** 1.4.1 refuses an `.oir` that is shorter than its head says (entry 101), but looks at the first file of a long
recording only. Now the files in which it goes on (`<name>_00001`, `<name>_00002` ...) are checked too. Bio-Formats reads a cut
file without an error: the lost planes are missing or black. A file whose head was not completed, because the program stopped
during the recording, is marked `not closed`; in 1.4.1 it was `not checked`. An `.lsm` of 4 GiB or more, which was not checked, is refused when its uncompressed pixels are longer than
the file.

**What you see.** Status `REFUSED_INCOMPLETE_SOURCE`, no output, exit code 1, and the reason in `source_checks.csv`; `incomplete`
from `python -m lmproc.tools.check_sources`. When the numbers of the further files have a gap, a `WARNING`. Of 252
public `.oir` files whose heads were read, all agree with their head but one, which was not closed.

**What to do.** Copy the file again from the microscope computer, with all its further files, and run `convert`.

### 170. A source file that changes while it is converted

**What changed.** `convert` looks at each source file again after the last reading of every image. When the file is not the one of which the SHA-256 goes into the record (replaced, cut, still being copied, or gone), the image that is being read and the
images after it are not converted. Up to 1.4.2 such an image could hold pixels of two states of the file, with the status `ok` (known issue 270). A file that has only another time, with the same content, is converted as before; it is read once more for that.

**What you see.** `FAIL`, with `the source file ... changed while it was converted`, the status `FAILED_NOT_CONVERTED` and exit code 1. Images of the file that were finished before the change stay. So does an earlier output that was good, when it was made again with `--force`.

**What to do.** Wait until nothing writes to the file, then run `catalog` and `convert` again.

### 171. No pictures beside a conversion that is not verified

**What changed.** `render` makes no picture of an image whose OME-TIFF is gone or has another number of bytes than the verified file; up to 1.4.2 it drew the image from the stored projection (known issue 271). When a conversion fails and the image has no verified output any more, `convert` itself moves the pictures, figures, tables
and the combined PDF of the earlier image to `_superseded/`. Up to 1.4.2 this waited for the next `render` and `analyse`. An image whose earlier output stays in use, for example because its source file is cut now, keeps its pictures.

**What you see.** `render ERROR ... OUTPUT_MISSING: the OME-TIFF ... is not there. Run --steps convert, then this step again`, and exit code 1. After a failed conversion, a line of `run.log` with the number of files moved. Nothing is deleted.

**What to do.** Run `convert`, then the other steps. If you removed OME-TIFFs on purpose to save space, do not run `render` over that archive: it moves the pictures of these images to `png/_superseded/`.

### 172. The first line says when Bio-Formats alone read the source

**What changed.** The first line is `VERIFIED AGAINST BIO-FORMATS ALONE: ...` when no second reader compared the planes of the source. The table has a row `not compared: ...` with the number of planes that the source does not hold, holds only in part, or holds at another place than the output (known issue 273).

**What you see.** The same exit codes and the same words in the JSON record. Only the first line and the added rows differ.

**What to do.** Nothing, unless a script of yours looks for `VERIFIED:` with the colon: use the exit code, and `source_second_decoder.passed` of the JSON record (`true`, or `null` when nothing was compared).

### 173. A change of `convert.on_pixel_size_mismatch` reaches converted images

**What changed.** The record of an image holds the setting with which it was made. When the present setting is `ome` or `vendor` and would give this image another pixel size, `convert` makes it again (known issue 274). An image of which both readers give the same size is left as it is. What a change back to `refuse` does is in entry 406.

**What you see.** `NOT ACCEPTED AS DONE ...: its pixel size was decided with another value of convert.on_pixel_size_mismatch: ome then, vendor now (X, Y)`. The earlier files and their pictures go to `_superseded/`.

**What to do.** Run `render` and `analyse` after `convert`.

### 174. Planes that are copies of an earlier plane are named

**What changed.** `convert` and `report` compare the SHA-256 values of the planes of each image, which every conversion record holds. A plane with exactly the pixels of an earlier plane is named (known issue 236). Planes that hold nothing but zeros keep their own note, and images of one row are left out, because few pixels can be equal by chance. Images of earlier versions are named too; nothing is converted again.

**What you see.** `WARNING convert: in N image(s) some planes hold exactly the picture of an earlier plane`, and in `source_check_note`: `4 of the 10 planes hold exactly the picture of an earlier plane (C 1 T 2 = C 1 T 1, ...)`.

**What to do.** Leave these planes out of curves over time or depth: a copy is no measurement.

### 175. A `.vsi` whose pixel files may not be read is refused

**What changed.** `catalog` lists the folders behind a linked `_<name>_` or `<name>.oif.files`, too. A `.vsi` or `.oif` of which one such folder cannot be read is not opened (known issue 252).

**What you see.** The folder in `access_denied.csv`, the file with the class `unreadable` in `catalog_files.csv`, a line `UNREADABLE ...` in `run.log`, and exit code 1.

**What to do.** Give the user who runs ImProc the right to read the folder, and run `catalog` and `convert` again. For an image that an earlier version made of the preview picture, add `--force` and `--match`.

### 176. A lifetime at the end of its range is `poor`; no phasor without a pulse frequency

**What changed.** The quality flag has one more reason: `tau1_ns at the end of the allowed range`. The lifetimes themselves are the same. When the file gives a pulse frequency of 0 or none that is a number, no phasor is made; its row was filled with `inf` (known issue 276).

**What you see.** `poor: ...` and `[POOR FIT]` in the title of the figure. For the phasor, a row in `analysis_skipped.csv` with the reason.

**What to do.** Analyse FLIM images again (`--steps analyse --force`) when you use the column `quality` to choose fits. A range can be widened with `fit.tau_bounds_ns`.

### 177. Impossible numbers of `render.scale_bar` are refused

**What changed.** The check of the configuration, which runs before anything starts, also looks at the numbers of `render.scale_bar`: `target_fraction` and `max_fraction` must be from 0.01 to 1, `thickness_fraction`, `margin_fraction` and `label_height_fraction` from 0 to 1, `min_px`, `min_thickness_px` and `min_label_px` 1 or more, and the others 0 or more. `enabled` and `label` must have a value. Any other key of this section without a value has its default. A font without digits is not used for the label (known issue 278).

**What you see.** One line for each such key, for example `'render.scale_bar.target_fraction' is 15; it must be from 0.01 to 1`, and nothing is run.

**What to do.** Write the fraction (0.15 for 15 %), or leave the key out. A `target_fraction` above `max_fraction` is still allowed and gives the longest bar that is allowed.

### 178. A long label of `render.label_display_range` is not cut

**What changed.** A line that is wider than the picture has smaller letters, down to 8 pixels. When that is not enough, `...` stands for its middle. Up to now its end was missing at the right edge (known issue 205). A label that fits is drawn as before, and so are all pictures without this setting, which is off unless you turn it on.

**What to do.** Nothing. For new pictures: `--steps render --force`. The PNG text `DisplayRange_label` always holds the whole line.

### 179. A black picture of pixels that are not 0 is named

**What changed.** When (nearly) every pixel of a projection has the same value and this value is not 0, the picture has no contrast and is black. The run now says so in a `WARNING` with the name, the channel and the value. The value is also in the column `all_black_value` of `display_ranges.csv` and in the text of the PNG (known issue 279).

**What to do.** Look at the value. When it is the highest one that the camera or detector gives, the image is saturated and cannot be used for intensities. When it is low, the channel holds only the offset of the detector.

### 180. An image whose source file was replaced by an incomplete one is named

**What changed.** `render`, `analyse` and `report` write `WARNING: the source file of N image(s) is another file now, and an incomplete one` with the names, and use the image of the earlier conversion, as before (known issue 280). A source file that is there and cannot be read is named since 1.4.2 (entry 161). One that is not there at all is no reason for a line: an archive can be put away after its conversion.

**What to do.** Copy the source file again, and run the same steps once more.

### 181. Treatments, organisms and sessions that are numbers stay as they are written

**What changed.** The columns `treatment`, `organism`, `session_folder`, `session` and `image_name` of every quality-control table are read as text (known issue 284). When all treatments of a study were numbers, `01` and `1` were one group.

**What to do.** Only when your labels are numbers alone: run the steps again from `intensity-flags` on. Numbers in `averages.organism_names`, `summary.organism_short_names` and `summary.highlight_treatments` of the configuration still fit; write a label with a leading zero in quotes there (`'01'`).

### 182. Channels named AF488, AF594 and so on have a colour and are in the merges

**What changed.** `AF` before the number of an Alexa Fluor dye, also as `AF 488`, `AF-488` or within `AF488-T1`, is read as the dye: 405 blue, 488 green, 546, 555, 568 and 594 red, 633, 647 and 660 magenta. Such a channel was drawn in grey only (known issue 286).

**Pictures that you have already used can change.** The next run with `render` draws `merge_noTL`, `merge_all` and the pairs of earlier images again, now with these channels, under the same file names. In a public file whose merge showed DAPI alone, it shows five more dyes. The earlier pictures go to `png/_superseded/`. One `WARNING render` names the images (entry 245).

**What you see in the tables.** Such a channel has the role `FL` and a colour, instead of `UNKNOWN`, in `channel_table.csv` and `worked_up_images.csv`, and in `<base>__intensity_stats.csv` after `--steps analyse --force`. The conversion record keeps `UNKNOWN`. No pixel value, size or measured number changes.

**What to do.** Compare the merged pictures that you have used with the new ones. No new conversion is needed. In the figures of `analyse`, the lines of such a channel in the profiles have its colour after `--steps analyse --force`.

### 183. A later file of a divided .CZI recording is refused on Linux, too

**What changed.** `Exp (1).CZI` beside `Exp.CZI` is not converted by itself when both are parts of one recording: it has the class `unreadable` in `catalog_files.csv`, with the reason, as such a file with another name has since 1.4.1 (entry 149). The image of `Exp.CZI` holds the whole recording. Files of different recordings, and files on Windows and macOS, are not concerned (known issue 292).

**What to do.** Give the files the ending `.czi`; then all are read as one recording, without a message. An image of a later file that an earlier version made is named at the end of `convert`; delete it with its pictures.

### 184. A damaged file of a divided .czi recording is found with any numbers in the names

**What changed.** The files of a divided recording are found by any whole number in the last brackets of their names, as Bio-Formats finds them, and not only when there is one with the number 1 or 2. When one of them was cut short, `catalog` gives all files of the recording the class `unreadable`, with the name of the damaged one in the reason; when its end was never filled, the check says `ends in zeros` (entry 156, known issue 295).

**What to do.** Copy the damaged file again and run all steps. Images that an earlier version made of such a recording are black in a part.

### 185. One worker process converts the files when a .czi holds JPEG XR pixels

**What changed.** The library that Bio-Formats uses for JPEG XR can crash with a damaged block, and the whole run ended there when it had one job (known issue 257). `convert` with one job now converts the files in one worker process when a `.czi` among them holds such pixels, and says so in `run.log`. When the library crashes, the series of this file are counted as failed, the other files are converted, and the exit code is 1. Files, names and pixels are the same as before.

**What to do.** Nothing. The worker process has a Java virtual machine of its own, with the memory of `jvm_heap`. `catalog` still reads all files in one process.

### 230. An image that is not the measured one is an error

**What changed.** Round 1 compares the lowest, highest and mean value of each shown image with `per_image_channel_metrics.csv` (known issue 350).

**What you see.** `not the image that intensity-metrics measured: min, max, mean ... now, ... in the table` in `render_log.csv`, and exit code 1.

**What to do.** Run the steps again from `intensity-metrics` on, then `review-select` with the same seed and `review-sheets`.

### 231. A divided .czi with two spaces before the number is refused

**What changed.** `Exp.czi` is refused when a later file of its recording is beside it and Bio-Formats does not find it because of the spaces in its name, as `Exp  (1).czi` (known issue 351). Up to 1.4.2 its image was made without the planes of the later files.

**What you see.** `Bio-Formats reads this file without Exp  (1).czi, another part of it, because of its name` in `run.log` and in `catalog_files.csv`, and exit code 1. For an image that is there already: a `WARNING` with its name.

**What to do.** Give the files names with one space before the number and run `catalog` and `convert` again.
### 247. The reason names reference groups that disagree

**What changed.** One reason of `no matched baseline` was false and is corrected (known issue 363). No number and no flag changes.

**What you see.** "the reference groups with other excitation configurations disagree with each other, or could not be tested" where it said
"n < 3 usable acquisitions" of groups that have three or more.

**What to do.** Nothing. A script that searches for `n < 3 usable acquisitions` finds fewer rows.

### 232. The table names the blocks that an .ims does not hold

**What changed.** The table has a row `not compared: ... block(s) of the ... are not in the source` when an `.ims` does not hold every block of the image (known issue 352). Entry 172 does the same for the other formats.

**What you see.** The same exit code, the same first line and the same `WARNING`.

**What to do.** Look at the image: these blocks are black.

### 233. Copies with the same pixel files and another pixel size are named

**What changed.** A `.vsi` or `.oif` whose pixel files are those of another one is opened, and its pixel size is compared (known issue 353). Entry 168 did this for all other duplicates. When the sizes differ, both files are converted (entry 403).

**What you see.** The `WARNING` of entry 403. `catalog` takes a little longer when there are such copies.

**What to do.** See entry 403.

### 234. The display range of signed colour pictures

**What changed.** The display range of a colour image with signed samples ends at 32,767 (`int16`) or 127 (`int8`), not at 65,535 or 255 (known issue 335).

**What you see.** `hi` in `display_ranges.csv` is 32767 or 127, and the picture is twice as bright. All other pictures are as before.

**What to do.** Run `--steps render --force` when you have colour images with signed samples.

### 235. Odd pixel sizes are named

**What changed.** An image whose pixel is smaller than 1 nm, larger than 1 mm, or not square is named (known issue 354).

**What you see.** `WARNING convert: 1 image(s) have pixels that are not square: ... (X 0.17 um, Y 0.77 um)` or `... have a size that no light microscope has`. Of 341 images of 142 public files that were converted, none is named for a size outside the limits, and none that has a pixel size in the output is named for pixels that are not square.

**What to do.** Compare the size with the software of the microscope. A scan along Z has pixels that are not square, and is right.

### 236. Colour snapshots of some widths are not refused any more

**What changed.** The second decoder reads a colour snapshot of a `.lif` whose rows are followed by 3 bytes at the right places (known issue 355).

**What you see.** A snapshot that had the status `FAILED_VERIFICATION` is converted.

**What to do.** Run `convert` again, then the other steps.

### 237. Files that are gone are named by the check after a run

**What changed.** `<base>__analysis.json` lists the tables and side files beside the figures, and `qa_full_run` asks for every file that `convert`, `analyse` and `--combine` made, and for the source files (known issue 333).

**What you see.** After an update, `WARNING: the analyses of N image(s) were made by a version before 1.5.0, which did not list the tables and side files beside the figures`. These analyses stay valid and are not made again. New lines name what is gone. `qa_summary.json` has the keys `saved_metadata_missing`, `projection_missing`, `combined_pdf_missing`, `source_file_incomplete_now`, `source_files_not_there` and `analysis_of_an_earlier_version_without_file_list`.

**What to do.** Nothing for the `WARNING`: `python -m improc verify <output_root>` compares every file with the manifests, or run `--steps analyse --force` once to have the lists. When a file is gone, do what the line says.

### 238. File names that are not UTF-8 text

**What changed.** A file or folder whose name is not UTF-8 text no longer ends `catalog` (known issue 356).

**What you see.** `denied: .../Gr\xf6sse.czi  [its name is not UTF-8 text, so no table can hold it: rename it, and run catalog again]`. The line on what could not be read says `folder(s) or file(s)` now.

**What to do.** Rename the file or the folder, and run `catalog` again.

### 241. A new PTU export is noticed

**What changed.** An image is analysed again when its PTU export was put into its folder, or replaced, after the lifetimes were fitted (known issue 357).

**What you see.** `the PTU export <name> was replaced after its lifetimes were fitted ...: analysed again` in `run.log`. The first run after the update sees no change for the images that an earlier version analysed.

**What to do.** When an export was changed before the update, run `--steps analyse --force` with `--match` for its image.

### 239. The spread of the phasor follows the maps of LAS X

**What changed.** `flim-flags` reads the phasor maps of an acquisition again when its `.lif` is another file than the one the cached spread was read from (known issue 119).

**What you see.** At the first run after the update: `the per-pixel spread of N acquisition(s) can be that of earlier phasor maps ...: they are read again`, once, because the cache of an earlier version does not say which file it was. When the `.lif` is not there, the cached values stay.

**What to do.** Nothing. Run `analyse` first after work in LAS X, as before.

### 240. No averaged document from pictures and numbers of two images

**What changed.** `avg-build` and `avg-summary` refuse when a thumbnail or a measurement is of an earlier image than the one that is there (known issue 121).

**What you see.** `refused: the document would hold pictures or numbers of an earlier image`, with the names of the images and of the step that was left out, and exit code 1.

**What to do.** Run the steps that the message names, in its order, then this step again.

### 242. A divided `.czi` without a middle file is refused from its first file too

**What changed.** The first file of a divided `.czi` recording is refused when a later file is beside it and one between them is missing, also when its metadata do not state the number of planes (known issue 358).

**What you see.** `the recording was divided into several files, and 1 of them is not there: <name>`, status `REFUSED_INCOMPLETE_SOURCE`, exit code 1.

**What to do.** Copy the missing file beside the others and run `convert` again.

### 243. Stacks of a `.lif` with filled-up rows are compared

**What changed.** A colour or grey stack of a `.lif` whose rows are filled up to a multiple of 4 bytes is compared by the second decoder (known issue 359). Bio-Formats 9.0.0 reads it wrongly.

**What you see.** `FAILED_VERIFICATION`, `planes decode differently in Bio-Formats and liffile`, exit code 1. An image of an earlier version stays until it is converted again; `python -m lmproc verify` ends with exit code 2 for it, because the two programs do not agree on its source.

**What to do.** Do not use the earlier image. Export the stack from LAS X as TIFF.

### 244. A `.czi` or `.lsm` that lost bytes among its pixels is refused

This is in 1.4.2 already: see entry 210. From 1.4.2 nothing changes.

### 245. Merged pictures with other channels than before are named

**What changed.** `render` compares the channels and colours of each merged picture with those of the PNG of the earlier run (known issue 361).

**What you see.** `WARNING render: merged pictures of N image(s) show other channels or colours than those of an earlier run with the same file names`, with the names, once.

**What to do.** When you have already used one of these pictures, compare it with the new one. The earlier one is in `png/_superseded/`.

### 246. The planes of a cellSens `.vsi` are decoded a second time

**What changed.** `convert` and `verify` decode the tiles of a `.vsi` without Bio-Formats and compare every plane (known issue 362), as they do for the other microscope formats.

**What you see.** `identical` in the column `second_decoder`. An image whose planes differ has the status `FAILED_VERIFICATION`. An image that cannot be compared is named at the end of `convert`, with the reason: for example a picture inside the `.vsi` when two of them have the same size, or tiles compressed as JPEG 2000 with loss, whose last digits two decoders round differently. The conversion of a large slide takes longer, because each tile is decoded twice.

**What to do.** Nothing for new conversions. For images that an earlier version converted, run `lmproc verify` with the `.vsi` as `--source`; they do not have to be converted again.

### 248. A setting that does nothing is named: `z_mode: per_z`

**What changed.** `analysis.flim.fit.z_mode: per_z` never gave a lifetime for each plane (known issue 364). It is still accepted, and `analyse` now says that it does nothing.

**What to do.** Set it to `sum_all_z`. The results stay the same.

### 249. A compressed tile with a lost part is named

**What changed.** Zeros in the middle of the compressed data of a tile show that a part was lost (known issue 365). Such planes are now reported as damaged.

**What you see.** The image fails, with the planes in the reason (entry 404).

**What to do.** Compare the file with the one that the microscope saved, and copy it again. Do not measure in these planes.

### 220. What a check of a folder cannot see is said

**What changed.** `python -m improc verify <folder>` names the step folders of vEmProc that it found a manifest in, and the steps that the same
runs were asked for and that are not there. A step folder that is gone takes its manifest with it, so `verify` cannot call it missing. It also names links to
folders, which it does not follow (known issue 472).

**What you see.** A line `NOTE: vEmProc writes one manifest into each step folder. Checked here: ...`, and `NOT CHECKED: N link(s) to folders`. The exit code of
`verify` is as before.

**What to do.** Compare the names in the note with the steps that you ran. Check a linked folder with a command of its own.

### 300. Files that are found twice are no duplicates of themselves

**What changed.** A file in a source that lies in another source is listed once, and a link to a file is not called a copy (known issue 366).

**What you see.** Fewer rows in `catalog_files.csv` and `duplicates.csv` when sources lie inside each other. A file is converted once; 1.4.1 made an image
of its own from each link, and from a file once more for each source that holds it. The names of the images stay. An image that is not made any more stays in its folder, and a `WARNING` of `convert` names it.

**What to do.** When you made a list of files to delete from `duplicates.csv` of an earlier version, make it again.

### 301. A second run with the same `work_dir` is refused

**What changed.** While a run works, another one with the same `work_dir` does not start (known issue 367).

**What you see.** `another run is writing to work_dir ...` and exit code 2. Nothing was run.

**What to do.** Start one run after the other. To use several computers or jobs at once, give each run a `work_dir` and a `config_dir` of its own. `output_root` can be the same only when no two files of the runs have the same session and name: one of the two images would replace the other (known issue 462). For several files at a time in one run there is `--jobs`.

### 302. A link that is not followed is named

**What changed.** The command names each link to a folder that it does not follow, and each link that leads to nothing (known issue 368).

**What you see.** `NOT CHECKED <link>: a link to <folder>, which is not followed: name that folder too`, and exit code 1.

**What to do.** Give the folder behind the link as one more argument.

### 303. The per-pixel phasor without the dark pixels

**What changed.** Pixels without photons do not go into the median of the per-pixel phasor any more (known issue 369). One pixel without a number in the phasor maps of LAS X does not remove all of them any more (known issue 430).

**What you see.** G and S of the row `per-pixel maps` in `<base>__flim_phasor.csv` agree with those of the summed decay for thin structures, too. The phasor plot, its maps and histograms change with them. In `lmproc.qc` the columns `ph_px_*` change.

**What to do.** An analysis that is done stays as it is. To make it again, run `--steps analyse,report --force --match-base "<name of the image>"`, then `python -m lmproc.qc flim-flags`. An image without dark pixels gives the same values.

### 304. The amplitude rows of the LAS X maps are weighted by photons

**What changed.** The rows `FlimAmplitude` use the pixels with at least `lasx.min_photons_per_pixel` photons and weight them by their photons, like all other rows (known issue 431).

**What you see.** Fewer pixels, the number of photons in `n_photons`, and mostly larger amplitudes.

**What to do.** An analysis that is done stays as it is. Do not compare these rows between versions: make them again with `--steps analyse,report --force`.

### 305. The share of bright pixels is counted at 10, 100 and 1000

**What changed.** The rows `fraction of mask pixels above background + x` are counted at x (known issue 433).

**What you see.** Other, mostly smaller, shares in these rows for the group and the references.

**What to do.** Run `python -m lmproc.qc avg-build` again for documents whose three rows you use.

### 306. References without recorded laser lines are named

**What changed.** `reference_excitation_match` names the references whose laser lines are not recorded (known issue 434).

**What you see.** `some references share the excitation lines; not recorded for ...` in place of `all references share the excitation lines`. `reference_excitation_match_fraction` is, as before, the share of the references with a record. The flags do not change.

**What to do.** Enter the missing lines in table 03 when you know them, and run `consolidate` again. A program of your own that looks for the whole text needs the new ones.

### 307. An emission profile says when it is not known whether its channels can be compared

**What changed.** What the file does not state is not taken for equal any more (known issue 435).

**What you see.** `not known whether directly comparable: the file does not state the excitation setting` in `comparability_note`, in the notes of the figure and in the figure. The values are the same.

**What to do.** Nothing, or look up the settings in the software of the microscope.

### 308. Images with a fit window get their pulse-resolved fit

**What changed.** Rows of `<base>__flim_fit_ch<k>.csv` that hold no decay are left out (known issue 432).

**What you see.** A fit in place of `fit failed`.

**What to do.** Run `python -m lmproc.qc flim-flags` again when you use `fit_window_ns`. `analyse` need not run again.

### 309. Fits whose amplitudes have no error, and better fits that are refused

**What changed.** A fit of two or three lifetimes whose amplitudes have no standard error is not valid any more (known issue 437). When a model that is not valid fits clearly better than the selected one, the program says so (known issue 438).

**What you see.** In the first case another model is selected, so `tau_amp_ns` and `tau_int_ns` change. In the second case the quality is `poor`, with the reason `a refused model fits clearly better`, where it could be `ok`, and the text changes: `selection_reason` and the caption end with `BUT a model that the validity rules refuse fits clearly better`, and `run.log` has a `WARNING`.

**What to do.** Run `analyse` again for images with FLIM data. Look at the decays that a `WARNING` names before you use their lifetimes.

### 310. Images of a `.lif` with a letter such as ’ or β in their name have their own channels

**What changed.** LmProc finds such an image in the `.lif` now (known issue 439), as every other image: its detectors, dyes and colours are read, its spectral windows and lifetimes are analysed, and it is compared with the images of other `.lif` files. Images that LAS X calculated from others are left out, unless `lasx_derived.convert: true` is set.

**What you see.** `convert` does not take such an image of an earlier version as done: `NOT ACCEPTED AS DONE` names known issue 439, the image is converted again, and its earlier pictures and tables go to `_superseded/`. Grey PNGs are replaced by coloured ones, with other file names. In files of older LAS AF versions a channel was named by the dye of its setting (`Leica/DAPI`); it is named by its number and colour now, as in every other image of these files. The pixels are the same. All other images are not concerned, but for the tiles of tile scans that 1.1.0 or earlier converted: they had no channel names either and are converted again, too.

**What to do.** Run `catalog` and then all steps, with the `.lif` files in place. Look for the new names where you refer to these PNGs.

### 311. TIFF files with the ending `.nd2` are compared by a second decoder

**What changed.** A file with the ending `.nd2` that is a TIFF file is decoded a second time with tifffile (known issue 440). Its pixel size is read a second time, too, if the file states it in micrometres.

**What you see.** `second_decoder` is `identical` for such an image, and the `WARNING` about images that Bio-Formats alone has read does not name it any more. The pixel size is `confirmed`, or a `MISMATCH` is reported. The outputs are the same.

**What to do.** Nothing for new images. Images of an earlier version stay as they are; `lmproc verify` compares one, and `--steps convert --force` with `--match` converts it again.

### 312. Texts in the figures of `analyse` no longer cover each other

**What changed.** In `<image>__spectral_windows` the title stands above the names of the excitation lines, and in `<image>__chNN_intensity` the legend stands below the histogram. In `<image>__z_profile` and `__t_profile` a second channel of the same colour has a dashed line with open markers, and the legend stands below. In `<image>__emission_profile` the names of the channels are in a legend beside the panels (known issue 441).

**What you see.** New figures of these kinds are a little larger. Pictures, values and tables are the same.

**What to do.** Nothing. Figures of an earlier version stay until their image is analysed again; `--steps analyse --force` draws them new.

### 313. Bands and laser lines that were not read are no longer called absent

**What changed.** The figure of the detection windows, the note of the emission profile and the column `reason` of `spectral_missing.csv` say that a detection band or an excitation wavelength was not read. Before, they said that it is not in the metadata, which is false for many `.czi`, `.lsm` and `.lif` files (known issue 442).

**What you see.** Other sentences in new figures and in new rows of the table. All values are the same.

**What to do.** If you took a band for not recorded because of an earlier figure, look at the file in the program of the vendor. A script that looks for the old sentences needs the new ones. Figures of an earlier version stay until their image is analysed again; `--steps analyse --force` draws them new.

### 314. Exposure times of `.nd2` images are those of the file

**What changed.** The exposure time of a channel is taken from the setting that the file records for it (known issue 451).

**What you see.** `convert` names the `.nd2` images of an earlier version that have other times in a `WARNING`. They are not converted again by themselves.

**What to do.** When you use exposure times of `.nd2` images, run `--steps catalog,convert --match "[.]nd2$" --force`, and then the other steps. The pixels do not change.

### 315. The methods text and the counts of `report` say what is there

**What changed.** The methods text says how the colours were chosen and how many images have no date (known issue 454). PNGs that were moved aside are not counted (known issue 460). `metadata_corrections.csv` has the column `out_folder` at its end (known issue 461).

**What you see.** Other sentences and numbers after `report`. `summary.json` has the new entry `undated_of_series_converted_ok`. The pictures and all other tables are the same.

**What to do.** Run `--steps report` again before you use the paragraph in a text. A script that reads `metadata_corrections.csv` by the names of the columns needs no change.

### 316. A `.lif` image of which the file holds too few bytes is refused

**What changed.** LmProc compares the length of the block of pixels with the sizes of the image (known issue 450).

**What you see.** For a damaged file: `the file holds 768 bytes of pixels for this image, and its sizes need 2,304`. None of 793 images of 114 public files is such a case.

**What to do.** Copy the file again from the microscope, or export the image again in LAS X. Outputs of earlier versions stay as they are. `--force` converts them again and names such an image.

### 317. A copy with other channels is named

**What changed.** `catalog` compares the names, dyes and colours of the channels of two images with the same pixels (known issue 452).

**What you see.** `WARNING <file> series N is not converted: same pixels, but other channels than <other file> series N, which is converted: channel 0 is AF647, magenta here, AF488, green there`. The images are the same as before.

**What to do.** Make sure that the converted file has the right names. If it has not, leave it out with `exclude_files`, and run `--steps catalog,convert`, then the other steps.

### 318. Photon exports that cannot be read, and decays without a valid model

**What changed.** A PTU export that is there and cannot be read is named (known issue 458). When no model of a decay is valid, the figure, the table and the log say so, in place of `selected` (known issue 459).

**What you see.** `WARNING analyse <image>: the PTU export <file> could not be used (ImportError: ptufile is required ...)`, or `no model of <channel> is valid`. The figure has `[NO VALID MODEL]` in its title. The numbers are the same as before in both cases. They change for an export with one bin more than the laser period: it could not be read before, and now the lifetimes come from its photons in place of the decay that LAS X stored.

**What to do.** Install `ptufile` when you want the lifetimes from the exports, and run `analyse` again: it makes images that 1.5 analysed without `ptufile` again by itself. An image that 1.4.2 or earlier analysed, with or without `ptufile`, is not made again by itself: when `decay_source` in its `<base>__flim_fits.csv` does not begin with `raw per-pixel histograms` although there is an export, run `--steps analyse --match <part of the name> --force`. Do not use the lifetimes of a decay without a valid model.

### 319. Images filed under the name of another folder are in the table of dates

**What changed.** Images that get the name of another session folder, because that one is named for their day, have a row in `folder_date_issues.csv` (known issue 473; the `WARNING` is in entry 211). The names are the same as before.

**What you see.** Rows with the status `FILED_UNDER_OTHER_FOLDER`: the folder of the image, its day, the number of images, their files, and in the new last column `filed_under` the folder whose name they got.

**What to do.** As in entry 211. A script that takes the last column of this table by its place has to take it by its name.

### 340. A converted copy is known by its content

**What changed.** The column `converted_copy` of `missing_pixel_data.csv` and `catalog_files.csv` named any converted file of the same name (known issue 474). It names a file with the same content now.

**What you see.** Fewer entries in this column, and a `WARNING` with the `.vsi` and `.oif` files that hold no pixels and have no copy.

**What to do.** Look for the pixels of these files where they were first saved. Do not rely on this column in tables of 1.4.2 and earlier.

### 341. The excitation lines of a `.czi` are those of the light

**What changed.** For a `.czi`, the excitation in `<base>__spectral_windows` was the best wavelength of the dye. It is that of the laser or the lamp now, as the file states it (known issue 475).

**What you see.** For example 405 nm in place of 353 nm for DAPI on a confocal microscope. No line, and a row in `spectral_missing.csv`, when LmProc finds no light in the file. The column `laser` says where the value comes from.

**What to do.** Figures of an earlier version stay until their image is analysed again: `--steps analyse --force`. Correct excitation wavelengths of `.czi` images that you took from them.

### 342. Standard errors of decays without background

**What changed.** The standard errors were wrong when the fitted background was near 0 and the decay had a million photons or more (known issue 443). The lifetimes and the other fitted values are the same.

**What you see.** Larger errors for such decays, by a factor of two and more, and errors where there were none. A model that was refused only because it had no error is valid now, and can be the selected one.

**What to do.** Run `--steps analyse --force` for images whose lifetimes you quote with an error.

### 343. The phasor with a fit window

**What changed.** With `flim.fit.fit_window_ns`, the phasor of the summed decay and the IRF for the phasors of the pixels are calculated from the whole decay, not from the window (known issue 444). Without this setting nothing changes.

**What you see.** Other values in the phasor tables, and in the column `what` the words "all bins, also those outside fit_window_ns".

**What to do.** Run `--steps analyse --force` if you use this setting.

### 344. Empty saturation cells for decimal images

**What changed.** Without a saturation value, `saturated_n` and `saturated_fraction` in `<base>__intensity_stats.csv` are empty, not 0 (known issue 446). The side file of an intensity figure has one more key, `display_percentile_method`.

**What to do.** Nothing for images of whole numbers. A script that adds up these columns has to expect empty cells.

### 345. The rule of a dye that the table does not know

**What changed.** For a `.lif` channel with a dye that the table does not know, `rule` is `lif:LUT=red;dye not in the table: <dye>`, not `lif:LUT=red;no-dye` (known issue 447). `no-dye` stays for a channel without a dye.

**What to do.** Nothing. Look at channels with the new rule: their colour comes from the LUT, not from the dye.

### 346. No Bio-Formats file inside the clone

**What changed.** `--to` refuses a folder inside the code repository (known issue 449).

**What to do.** Name a folder outside it. A file that you put into the clone earlier still works through `LMPROC_BF_JAR`.

### 460. A visual score of an unknown item is refused

**What changed.** A score of the visual review whose `item_id` is not in table 04 was dropped (known issue 476). It is an error now.

**What you see.** `1 score(s) of an item that is not in 04_control_assignment.csv, so the score would be lost: 1 (row 5)`, and exit code 1.

**What to do.** Correct the `item_id` in the table of scores (a spreadsheet can save `001` as `1`), or delete the row when the item was taken out of the study.

### 461. Flags that are older than tables 03 and 04 are refused

**What changed.** `intensity-flags` and `flim-flags` keep the cells of tables 03 and 04 that decide their flags (known issue 477). `consolidate`, `review-select`, `review-sheets`, `avg-thumbnails`, `avg-build` and `avg-summary` compare them with the tables of now.

**What you see.** `refused: 1 cell(s) that decide the flags were changed after intensity-flags made them: R3 in table 04, assessability: 'assessable' then, 'not assessable: wrong tissue' now`. For flags of 1.4.2 and earlier a note says that this is not known.

**What to do.** Run the step that the message names and those after it again. For a study of an earlier version, run `intensity-flags` once more when you are not sure.

### 462. The lifetime baseline of a document is that of the flags

**What changed.** References that table 04 marks as not assessable are not in the baseline of the averaged documents any more (known issue 479).

**What you see.** Another n, mean, median and SD of the baseline, equal to those of `flim_baseline_groups.csv`.

**What to do.** Run `avg-build` again, and correct values that you quoted.

### 463. Documents of an earlier name, and channels with nearly the same band

**What changed.** A `NOTE` lists the documents in `analysis_AVG` that are of no group of the present tables (known issue 480). Two channels of one image whose band centres are rounded to the same 10 nm are two points of the emission profile (known issue 482).

**What you see.** The `NOTE`, and `band centre 515 nm, channel GFP` in place of `band centre 520 nm` in the `.csv` for such channels only.

**What to do.** Delete the documents of an earlier run that the `NOTE` names, and the `.csv` beside each.

### 464. The second review round says how many references it has

**What changed.** Only messages (known issue 481).

**What you see.** `round 2: 0 reference(s) are mixed in, not 20`, and a `WARNING` when there is none.

**What to do.** Report it with the scores of this round.

### 465. Counts and sentences of the quality control

**What changed.** The points of known issue 483.

**What you see.** An image marked `not converted` is `not evaluable` in `item_role` and in no count of treated images or references. `not recorded` in `refs_same_excitation`. `not used in the autofluorescence baseline: <reason>` in `flag_reason` of references. The report of `avg-summary` can have one page more.

**What to do.** Run `consolidate` and the `avg-` steps again before you quote a number of images. A script that looks for `member of the autofluorescence baseline` finds only the members now.

### 347. An image without its stored projection is converted again

**What changed.** `convert` takes an image as done only when `meta/<base>.proj.npz` is there, too (known issue 530).

**What to do.** Nothing. If you deleted these files to save space, the next `convert` reads the source files of these images again.

### 348. Long lifetimes with few photons are fitted from a second start

**What changed.** The fit has a second start for the time of the laser pulse when the steepest step of the decay is not where the decay rises (known issue 531). Its result is taken only when its curve is clearly better; all other fits are the same to the last digit.

**What to do.** Repeat `analyse` with `--force` for images whose fits are called `poor` and whose lifetime may be longer than about 8 ns at 80 MHz.

### 380. The detector, bin width and pulse rate of the file count

**What changed.** Decays are given to detectors by the name in the file (known issue 574). `flim.tcspc_bin_ns` and `flim.rep_rate_mhz` are compared with `__flim_summary.json` (575). Two laser lines beside 1045 nm count as not recorded (578).

**What you see.** `flim-flags: refused: 1 FLIM image(s) have another pulse rate or bin width than the configuration`, with the values. A `WARNING` for two lines.

**What to do.** Set the values of your files in the section `flim` of the configuration. Images with different values need a QC folder each.

### 381. The averaged documents need the last flags

**What changed.** Known issues 576, 577 and 578. `consolidate` writes `inputs_of_consolidate.csv`.

**What you see.** `refused: intensity/intensity_flags.csv changed after consolidate joined them`. A line on the page for a stack without a Z profile. `-` for `/` in the names of documents.

**What to do.** Run the steps that the message names. For a study that an earlier version consolidated see entry 389.

### 382. The methods text says what was done

**What changed.** Known issue 579. New keys in `summary.json`: `scale_bars_of_pngs`, `projections_of_time_series`, `images_with_cellsens_emission_moved`, `images_with_flim_channels`.

**What you see.** Other sentences on scale bars, projections, wavelengths, TIFF files and files that could not be read.

**What to do.** Run `--steps report` and use the new text.

### 383. Excluded folders in another spelling, and names that lose a sign

**What changed.** Known issues 580 and 581.

**What you see.** More rows in `excluded_paths.csv` where a drive letter and the name of a share meant the same folder. A `WARNING` for each image whose folder, file or image name has a plus, a minus that belongs to one word, a Greek letter or a sign such as µ that the output name lacks, or whose name was cut. No name changes.

**What to do.** Images of such a folder that an earlier run converted stay on the disk: remove them if they are not wanted.

### 384. `sessions.csv` that is open in another program is found before the run

**What changed.** Known issue 582.

**What you see.** The message that names tables that cannot be replaced has `sessions.csv`, `reports/METHODS_batch_conversion.md` and `reports/summary.json`, too.

**What to do.** Close the file and start again.

### 385. Links and single files that are excluded

**What changed.** Known issues 580 and 585. A link in `exclude_paths` is left out as a link, and the folder that it points to stays when it is a source, too. `exclude_files` holds for another spelling of the same file.

**What you see.** More rows in `excluded_paths.csv` for files in another spelling. A `WARNING` for a file in `exclude_paths`, a folder in `exclude_files`, and an entry that lies in none of the sources.

**What to do.** Read these `WARNING`s and correct the entries. Images of such a file that an earlier run converted stay on the disk: remove them if they are not wanted.

### 386. Other detectors, and lasers at 0 %

**What changed.** Known issues 574, 575 and 578. The decay of a detector such as HyD NDD 4 or HyD S is given to none of HyD NDD 1 to 3. A laser line with a power of 0 % does not count as excitation. Images with two lines beside 1045 nm are compared only with images of the same lines.

**What you see.** Empty lifetimes where the detector is not in the file. A `WARNING`, not a refusal, for an image with another bin width that table 04 marks as not assessable.

**What to do.** Run `flim-flags` and the steps after it again when your files have such detectors or lines.

### 387. Images that are not assessable are a class of their own

**What changed.** Known issue 583.

**What you see.** `not assessable` with its own count, colour (light blue) and rows in the averaged documents.

**What to do.** Run `avg-build` and `avg-summary` again before you quote the number of images without evidence.

### 388. A study without a second round of scores

**What changed.** Known issue 584.

**What you see.** `note: no second round of scores`, and the tables of `consolidate`.

**What to do.** Nothing. If there was a second round, put its table where the note says, and run the step again.

### 389. Studies that an earlier version consolidated

**What changed.** Known issue 577. Such a study has no `inputs_of_consolidate.csv`, so its intensity and lifetime flags are compared with those in `treatment_flags.csv`. Visual scores cannot be compared.

**What you see.** `refused: intensity/intensity_flags.csv holds other flags than treatment_flags.csv, which an earlier version made`.

**What to do.** Run the steps that the message names. Do so, too, when the visual scores were changed after the last `consolidate`.

### 390. The light of `.oir`, `.lsm` and `.oib` images

**What changed.** The excitation wavelength of an `.oir` channel is its laser and no longer the first edge of the detection band (known issue 560). The lasers of an `.lsm` have the wavelength that their name states, and a channel of an `.oib` or `.oif` no longer refers to a laser of another wavelength (known issue 561).

**What to do.** `analyse` makes the tables and figures of `.oir` images again by itself (entry 396). The OME-TIFFs get the right values with `--steps convert,render,analyse,report --force --match "[.](oir|lsm|oib|oif)$"`; do this when a program reads the wavelengths from them.

### 391. Places of a mosaic without a tile are named

**What changed.** For a mosaic with places that no tile covers, `analyse` writes a WARNING, a row in `analysis_skipped.csv` and the column `pixels_in_no_tile_per_plane` in `<name>__intensity_stats.csv` (known issue 562). All other tables have the columns they had. The statistics are the same as before: they count these places. With `second_decoder.enabled: false` nothing names them.

**What to do.** Do not compare the means of such mosaics with those of other images. Crop the image first.

### 392. PTU exports of a repeated scan

**What changed.** The frames of a PTU export are added before a pixel is compared with `mask_min_photons_per_pixel` (known issue 563). Before, each frame was compared by itself, so dim pixels were missing in the fit.

**What to do.** Only if you use PTU exports (`flim.ptu.search_dirs`) of scans that were repeated: run `--steps analyse,report --match "[.](lif)$" --force` and compare the lifetimes. The fits concerned have `raw per-pixel histograms` in the column `decay_source`. All others stay.

### 393. No mean lifetimes from a LAS X fit that was not made

**What changed.** `<name>__flim_lasx_fitparams.csv` has no derived mean lifetimes for a channel for which LAS X holds start values only (known issue 564).

**What to do.** Nothing for new images. If you took a mean lifetime from this table, check the column that says whether LAS X marks the parameters as valid: if none is, the value is no result.

### 394. No detection band for a wavelength scan

**What changed.** `<name>__spectral_windows.csv` and its figure have no detection band for a `.lif` wavelength scan, and say why (known issue 565).

**What to do.** For images of an earlier version run `--steps analyse,report --match "[.](lif)$" --force`, or do not use the band.

### 395. The times of `.lif` images

**What changed.** Each tile of a `.lif` tile scan has its own date and times in the OME-TIFF, and no longer those of the first tile (known issue 566). The time between two time points (`TimeIncrement`) of a `.lif` time series is the one that passed, and no longer the one that was set; there is none when the time points are not at equal intervals (known issue 567). Names and folders stay.

**What to do.** Nothing, when you do not use these times. `convert` names the time series of an earlier version that have another time than their planes. To make the OME-TIFFs again, run `--steps catalog,convert --match "[.](lif)$" --force`, then the other steps.

### 396. Tables of the light of `.czi` and `.oir` are made again

**What changed.** `analyse` makes the tables of a `.czi` or `.oir` image of an earlier version again when their excitation line comes from the OME metadata (known issue 569). The lines can be others than before (known issues 475 and 560).

**What to do.** Nothing. The first run takes longer.

### 397. The objective of a `.vsi`

**What changed.** The name of the objective in the OME-TIFF of a `.vsi` is the objective, and no longer another part of the light path (known issue 571).

**What to do.** Nothing, when you do not read `<Objective Model>`. To make the OME-TIFFs again, run `--steps catalog,convert --match "[.](vsi)$" --force`, then the other steps.

### 398. A copy of a `.czi` takes the place of one that cannot be read

**What changed.** When a `.czi` cannot be read and a copy with the same content is there under another name or in another folder, the copy is converted (known issue 573).

**What to do.** Nothing. After the first `catalog`, images can be there that were missing. The file that cannot be read is still named, and the exit code is 1.

### 399. Pixel files that cannot be read are named

**What changed.** `catalog` names the recordings whose first file is not there, and the source files whose path is too long for Windows (known issue 572).

**What to do.** Copy the missing `.oir`, `.oif` or `.vsi` from where it was first saved. For a path that is too long, copy the folder to a place with a shorter path.

### 400. No excitation line of a laser that was off (`.oif`, `.oib`)

**What changed.** A channel of an `.oif` or `.oib` has no excitation wavelength when the file says that no laser of this wavelength was on (known issue 593).

**What to do.** `--steps convert,render,analyse,report --force --match "[.]oi[fb]$"` makes the OME-TIFFs, pictures, tables and figures of these images again. Images whose lasers were on do not change.

### 401. A PTU export must have as many channels as the acquisition has detectors

**What changed.** Otherwise it is not used, because nobody can tell which channel belongs to which detector (known issue 595).

**What to do.** Look for the `WARNING` in `run.log`. The stored decay is fitted in its place, or nothing with `fit.source: ptu`.

### 270. `flim-flags`: three references and three are not pooled any more

**What changed.** `flim-flags` puts the references of two days, or of two laser settings of one day, together when a permutation test finds no difference between
them. With three references and three this test cannot find one: the smallest possible p is 0.1, and the limit (`flim.alpha`) is 0.05. Up to 1.4.2 such
groups were therefore always pooled and called "agree", however far apart they were (known issue 338). Now two groups are pooled only when the test
could have told them apart. With the default limit only 3 and 3 are concerned; with a lower `flim.alpha` further small groups are.

**What you see.** In `flim_baseline_pooling_tests.csv` `testable` and `agree_at_alpha` are `False` for such a pair, and the conclusion is "not testable (with 3 and 3
references p cannot be below 0.1, and the limit is 0.05): not pooled". A treated image without three references of its own day and laser setting is then compared with
each day separately, and is shifted only when it lies outside every one; when only its own day has references, of other laser settings, it is "not
assessable". So flags can change, from "not distinguishable from autofluorescence" to a shifted lifetime, and from any flag to "not assessable".

**What to do.** Run `python -m lmproc.qc flim-flags all` again, then `flim-flags reference` when you use it, and compare the flags. Record four references or more for
each day and laser setting; five or more find a difference of twice their spread in four of five cases.

### 271. "Above control" needs three references, and lies above their 95 % limit

**What changed.** An image was "above control" when its mean was higher than that of its brightest reference. An image without label is brighter than the brightest of n references with probability
1/(n + 1): 50 %, 33 %, 25 %, 17 % for 1, 2, 3, 5 references (known issue 391). From three references on, the mean must now lie above the one-sided 95 % prediction limit, computed from the logarithms of the
reference means. 5 % of the images without label do so by chance, whatever the number of references, when image means are log-normal. With one or two references the flag is at most "candidate".
The criteria for the bright pixels and for the channel ratios are the same as before, so an image without label still becomes "candidate" by its ratio alone in about 1 of n + 1 cases.

**What you see.** Fewer images "above control", most of all with one to five references: they become "candidate", or "not above control". With seven references or more an image can also be above the limit
and below the brightest reference (the limit lies below it in 6 of 10 studies with 20 references). In `intensity_flags.csv` and `thresholds.csv`, `c1_limit` holds the limit and `c1_limit_kind` its kind; `c1_probability_by_chance` stands beside each flag that rests on an absolute comparison, and
`alt_bound_control_maximum` is the flag under the old limit. `c1_fold_over_ctrl_max` is still the ratio to the brightest reference. `stability_extended` counts one more alternative definition.

**What to do.** Run `intensity-flags`, `intensity-report` and the later steps again, and compare the flags. Record at least three references for each setting, better five: when images differ by 30 %, the limit of three references lies at about 2.8 times
their mean, and that of five at 2.0 times. With `intensity.min_references_above_control` (default and smallest value 3) a study asks for more. Say in the paper which version and which limit were used.

### 272. The leave-one-out of the references is not called specificity

**What changed.** Of n references one is always the brightest, so the first criterion is met by 1 in n, whatever the images show. The documents called the result a specificity or a false-positive rate (known issue 392).

**What you see.** "References against each other" where the first page of the summary said "Specificity check", with this reason. The tables are the same.

**What to do.** Do not quote the numbers of an earlier summary as a specificity. Enter images without label that are no references into table 04 as treated images, and count their flags.

### 273. Images and references with different exposure times

**What changed.** Signals are compared per second of exposure when the exposures differ. The noise of the camera does not grow with the time, so an image without any light had more "counts per second" than its references when its
exposure was shorter, and was "candidate" (known issue 393). A reference is now divided by the shorter of the two exposures; in a ratio the reference gets the longer one for the other channel. An image is above a
reference only when it is above in counts and in counts per second. Between the two bounds, above per second but by less than the factor between the exposures, it is "not assessable": a label weaker than that factor cannot be told from noise.

**What you see.** Fewer "candidate" flags in the tiers `A-`, `B-`, `C-` and `D`. In made-up images without any light and with half the exposure, 97 to 100 % were flagged before and 15 to 28 % now, as many as with equal exposures and four references; the others are "not assessable", and `reason` states the factor. A label is found when it is stronger than that factor, in this
example twice the tissue at half the exposure and four times at a quarter; a weaker one is "not assessable", not "not above control". Images with the exposure of their references are not concerned.

**What to do.** Run `intensity-flags` and the steps after it again. Record references with the exposure of the images.

### 274. The background-subtracted bleaching ratio needs a stated camera offset

**What changed.** The background was the 1st percentile of the maximum over all time points and planes. It lies above the offset of the camera, and the ratio of a weak signal was wrong by as much as the signal: a true 0.60 was given as
0.50, -0.32 or 1.86 (known issue 394). No estimate from the picture gave the true ratio in every made-up series; the true offset did.

**What you see.** The column is empty, and `notes` in `<base>__t_profile.json` and the figure say why. For photon counting (background 0) nothing changes. The raw ratio is as before; it holds the offset and lies nearer to 1 than the bleaching.

**What to do.** Take a picture with the shutter closed, and set its mean, for example `analysis.intensity.background.camera: {method: constant, value: 100}`. Versions up to 1.4.2 refuse this setting for a camera. Images that are analysed already need `--steps analyse,report --force` after it. This constant is then the background of the other results of `analyse`, too. Do not quote the column of an earlier version
for a weak signal; the means in the same table are right.

### 275. A saturated other channel of the image

**What changed.** A channel cut off at the highest value makes the ratio of the expected channel to it too high. References with such a channel were left out, the image was not (known issue 395). Now a ratio above the references is not used when 0.1 % or
more of the pixels of that channel are saturated in the image, and the flag is at most "candidate". A ratio that is not above them stays a result, because the true one is lower still.

**What you see.** "candidate" or "not assessable" where "above control" or "candidate" was; `reason` and `notes` name the channel.

**What to do.** Run `intensity-flags` and the steps after it again. Record such images again without saturation.

### 276. A lifetime with a large error is not `ok`

**What changed.** `quality` asked for enough photons, a reduced chi-square near 1 and a fit that converged. A decay with little or no signal on a background has all three, because the photons of the background count, too (known issues 396 and 398).
Now the error of the headline lifetime (`headline_lifetime_ns_se_sys`) is asked as well: above 20 % of the lifetime, or not known, the fit is `poor`. The new setting is `analysis.flim.fit.max_relative_se`: another share, or `null` for the rule of 1.4.2.

**What you see.** `poor: error of the lifetime 1.9 of 2.6 ns > 20 %` where `ok` was. No lifetime, error, chi-square or choice of a model changes.

**What to do.** Nothing for lifetimes that stay `ok`. For the others look at the decay: is there a peak above the background? More signal or less background helps; another limit does not.

### 402. A lifetime is poor when a refused model fits clearly better

**What changed.** When a model with more lifetimes describes a decay clearly better, but is refused, for example because one of its lifetimes lies at the end of its range, LmProc keeps the simpler model and says so (known issue 438). The simpler model then describes the decay wrongly, and its lifetimes can be wrong. Its quality is now `poor`, with the reason `a refused model fits clearly better`; it was `ok`.

**What you see.** More fits with the quality `poor` in `__flim_fits.csv` and the figures. The selected model, its lifetimes and their errors are the same as before.

**What to do.** Look at the residuals and at `selection_reason`, which names the refused model and its lifetimes. Use the amplitude-weighted or intensity-weighted mean with care, and do not report the lifetimes of such a decay as a result.

### 403. Equal pixels with two pixel sizes: both files are converted

**What changed.** Two files can hold the same pixels and state different pixel sizes, for example when a copy was calibrated again. They counted as copies, and only one was converted, with its own size (known issues 269 and 353). Nothing in the files tells which size is right, so the right one could be left out. Both are now converted, each with its own size and scale bar. Of several copies with one and the same size, one is converted. Copies that differ only in channel names, dyes or colours are still converted once.

**What you see.** `WARNING <file> series N: same pixels, but another pixel size than <other file> series N: X 0.082 um here, 0.041 um there. Both are converted ...`. `duplicates.csv` has the relation `same-pixels-OTHER-PIXEL-SIZE (kept)`. `convert` then also names the two images as a group with exactly the same pixels. An image that was converted before keeps its name and its folder, unless both files lie in folders that give the same output name.

**What to do.** Find out which size is right, add the other file to `exclude_files`, and run `--steps catalog,convert`, then the other steps. Until then count the recording once.

### 404. An image with damaged planes is not ok

**What changed.** The second decoder can find that the data of some planes are damaged in the source file. Bio-Formats gives pixels for such planes without an error, and they can be wrong. The image had the status `ok` with a `WARNING`. It now fails.

**What you see.** `FAILED_VERIFICATION` and exit code 1. `second_decoder` in `conversion_log.csv` is `DAMAGED`, and `second_decoder_reason` names the planes. The other images of the file are converted. None of the public files that were tried is such a case.

**What to do.** Copy the file again from where the microscope saved it. When no good copy exists, set `convert.on_incomplete_source: convert`: the image is then converted, with the `WARNING` of before. Do not measure in the planes that it names.

### 405. The environment has liffile 2026.12.12

**What changed.** `environment-lmproc.yml` and the lock files name liffile 2026.12.12 in place of 2026.2.16. It finds every image of a name that several images of a `.lif` share, and it refuses an image whose pixels are not all in the file. An installation with pip could have it already. LmProc still runs with 2026.2.16.

**What you see.** Images of a repeated name have their own channels, dyes and colours, and are compared by the second decoder. Everything else is as before.

**What to do.** Make the environment again from `environment-lmproc.yml`, or run `python -m pip install liffile==2026.12.12` in it. For a `.lif` with several images of one name, run all steps once with `--force --match '<name of the .lif>'`.

### 406. A change of `convert.on_pixel_size_mismatch` back to `refuse` withdraws the accepted sizes

**What changed.** Up to 1.4.2 an image that was accepted with `ome` or `vendor` stayed when the setting was changed back to `refuse`, and only a `WARNING` named it (known issue 586). `convert` now makes such an image again. Its two pixel sizes still differ, so it is not verified.

**What you see.** `NOT ACCEPTED AS DONE ...: its pixel size was decided with another value of convert.on_pixel_size_mismatch: ome then, refuse now (X, Y)`, and exit code 1. The earlier OME-TIFF, its pictures and its figures go to `_superseded/`. An image whose source file is not there stays, and a `WARNING` names it. An `.lsm` whose own two sizes differ is made again without a size, with the status `ok` and exit code 0.

**What to do.** Nothing, when you did not change this setting. To keep a size that you accepted, leave the setting as it was. It counts for every image that a run selects, so an image that you accepted with `--match` alone needs the same setting in each later run of `convert` that selects it.

### 407. Latin letters with marks stay in output names

**What changed.** A letter outside A to Z became `_` in the names of output folders and files: `Größe` gave `Gr_e` (known issue 587). Latin letters are now written with the letters A to Z: `ä`, `ö`, `ü` and `ß` as `ae`, `oe`, `ue` and `ss`, `å`, `æ` and `ø` as `aa`, `ae` and `oe`, and all others without their mark (`é` as `e`). A letter that macOS stores as two signs gives the same name as on Windows. Words with such letters in `naming.organisms` are found, too. Other signs, such as `µ` and Greek letters, are left out as before, and a `WARNING` names these images.

**What you see.** `Groesse` in place of `Gr_e`. `catalog` and `convert` name the images that have another output name now, and `earlier_images.csv` lists them. A description that you confirmed in `sessions.csv` stays as it is.

**What to do.** Nothing, when no folder, file or image name has such a letter. Otherwise `convert` makes these images again under the new name, beside the earlier ones. Run all steps, then delete the earlier folders that `earlier_images.csv` says can be deleted.

### 408. The date of a Nikon `.nd2` is read from the file

**What changed.** Bio-Formats gives no date for an `.nd2`, so these images were held as undated, or went to a folder `NODATE_...` with `undated.action: convert` (known issue 203). `catalog` now reads the beginning of the recording, a Julian day in UTC, with the library nd2, and converts it to the configured time zone as for other formats. NIS-Elements also writes this time as text in the clock of its computer. In all 12 public files that hold both, the two agree to the second, apart from a time zone of whole or half hours. The OME-TIFF gets the date as `AcquisitionDate`.

**What you see.** `metadata(NIS-Elements, UTC)` in `date_source`; when the text date is another time, `date_source` says so. A Julian day that is further from the text than time zones are is not used, and milliseconds that older versions of NIS-Elements added to it as days are taken off (known issue 589). Every `.nd2` image that has a date gets a folder with this date, and `convert` makes it again there. `catalog` and `convert` name the earlier images, and `earlier_images.csv` lists them. An `.nd2` without a Julian day that can be used is filed under the day of its text, `metadata(NIS-Elements text, local)`, when this can be one day only: not `3/4/2025`, which is 3 April or 4 March. Without such a text it stays undated.

**What to do.** Run all steps with the source files in place. Then delete the earlier `NODATE_...` folders that `earlier_images.csv` says can be deleted. Look at `sessions.csv`: the rows now have a date, and a name that you confirmed for the undated images has to be written again when `catalog` lists the row as `TODO`.

### 409. Channels named `TD` and `Alx568` are known

**What changed.** `TD` (also `TD1`, as the whole name only) is the transmitted detector of Nikon and Olympus confocal microscopes: role `TL`. `Alx` before the number of an Alexa Fluor dye, as in `Alx568`, is read as the dye, in the colours of entry 182.

**What you see.** Other values of `role`, `colour` and `rule` in `channel_table.csv`; coloured pictures and merges for these channels. Pixels and OME-TIFF files stay.

**What to do.** Run `render`, `analyse` and `report`. Nothing is converted again.

### 410. The display colour of the file is used when the name of a channel says nothing

**What changed.** A channel such as `Ch1-T1` or `CH2` had the role `UNKNOWN` and was drawn in grey only, also when the file states a display colour for it. Now it has the role `FL` and the one of the six display colours that is nearest, as for a `.lif` with a colour table and no dye. White and grey change nothing, and neither does a colour of a channel whose name can be transmitted light (`T-PMT`, `Brightfield1`).

**What you see.** `no-rule-matched;display colour of the file #00FF00` in the column `rule` of `channel_table.csv`; coloured and merged PNGs; the channel counts as fluorescence in the tables. Pixels and OME-TIFF files stay.

**What to do.** Run `catalog`, `render`, `analyse` and `report`. Nothing is converted again. A colour in a file is a choice of the person at the microscope: it proves no dye, and a transmitted image can have one. Check such channels in `channel_table.csv` before you call them fluorescence.

### 411. A picture of a colour camera is one colour picture

**What changed.** Bio-Formats gives the three colours of such a file as three channels named Blue, Green and Red, and each was drawn in grey with a display range of its own (known issue 456). The library nd2 says that they are the samples of one picture. They now have the role `RGB`, one colour PNG with one range for the three colours, and one histogram figure, as in the other formats.

**What you see.** `RGB` in `channel_table.csv`. The three grey PNGs and the figures of the single channels go to `_superseded/`, unless the image has a dated folder now (entry 408). The OME-TIFF holds the same three channels as before.

**What to do.** Run `catalog`, `render`, `analyse` and `report`.

### 412. The times of an Imaris time series are in the output

**What changed.** An `.ims` states a date for each time point, and Bio-Formats does not pass it on (known issue 457). `convert` now writes the seconds since the first time point into the OME-TIFF as `DeltaT` of every plane. Not taken over are times that begin on 2000-01-01, which Imaris writes when it knows none, times that are missing and times that do not rise.

**What you see.** Numbers in `time_s` of `<base>__t_profile.csv` and a time axis in the figure; `Plane.DeltaT(from TimePoint1, TimePoint2 ... of the file)` in `metadata_corrections.csv`. When the time points are exactly 1 s apart, a `WARNING` of `convert` names the series, because programs also write this when they know no time.

**What to do.** An image that was converted before stays as it is. To add the times, run `--steps convert,render,analyse,report` with `--force` and `--match '[.]ims$'`.

### 413. The settings of matplotlib on the computer change no figure

**What changed.** `analyse`, `combine` and `lmproc.qc` took settings that they do not set themselves from the computer: a `matplotlibrc` of the user, or the one that `MATPLOTLIBRC` names. The letters of a figure, its lines and its size could then differ from one computer to the next (known issue 588). Now every figure starts from the settings of matplotlib itself. Curves, tables and the images in the figures were the same.

**What you see.** On a computer without such settings nothing changes. Elsewhere, new figures can have other letters.

**What to do.** Nothing. To make figures of earlier runs again, run `analyse` with `--force`.

### 414. Two FLIM images of one name have their own lifetimes

**What changed.** In a `.lif` with two FLIM acquisitions of the same name, the second one got the lifetimes, maps and phasors of the first when liffile was 2026.10.3 or later (known issue 591). Each image is now read by its place in the file. A PTU export is not used for such images, because its name does not say to which of them it belongs.

**What you see.** `analyse` makes the FLIM results of the second and later images again when the `.lif` is there. A `WARNING` names a PTU export that is not used. `image_place` holds the place of the image among those with its path, from 0, and their number.

**What to do.** If you quoted lifetimes of a `.lif` in which two images have one name, run `analyse,report` and compare. Give each acquisition its own name in LAS X when you want to use PTU exports.

### 415. The saturation value of an .ims from a .lif, and of a reference image

**What changed.** Imaris writes the bits of a `.lif` into the `.ims` that it makes of it (`Resolution`), and Olympus FluoView writes the bits of the reference image of a line scan (`ValidBitCounts`). Bio-Formats passes on neither: it gives 16 bits. LmProc reads both now, as it has done for `.lif`, `.czi`, `.vsi` and `.nd2` since 1.4.0. When the image holds a higher value than these bits allow, the maximum of the storage type stays.

**What you see.** An `.ims` of 12 bits has the saturation value 4095 (before: 65535), and the voxels at 4095 are counted as saturated. `saturation_rule` names the field. Pixels, means and figures of the values stay as they were.

**What to do.** Nothing: `analyse` makes the results of such images again by itself when it runs on an earlier output folder.

### 416. Channel names with ph, trans, chl or uv in another word

**What changed.** `pH3`, `S-phase EdU`, `PH-Halo` and `trans-Golgi` are no transmitted light any more, `Durchlicht` is, and `Chlamydia` and `HUVEC` have no colour from a part of their name (known issue 602). A name that can be both stays `UNKNOWN`.

**What you see.** Another `role` or `colour` in `channel_table.csv`. A `WARNING` names a channel whose name speaks for transmitted light while the file states a colour; it is drawn grey as `UNKNOWN`.

**What to do.** Nothing. `render` makes the pictures of such an image again, and the earlier ones go to `png/_superseded/`. Look at a merged picture that you used before.

### 417. Accents, and the folder of duplicates.prefer, fit in every spelling

**What changed.** An accented letter fits in both forms in which it can be stored (known issue 604), and `duplicates.prefer` is compared as `sources` is (known issue 605).

**What you see.** A `WARNING` for an entry of `exclude_dir_names` that fits no folder, and for a folder of `duplicates.prefer` that lies in no source.

**What to do.** Correct the entry that the `WARNING` names.

### 418. Output names of .lif images with other letters, and names of devices

**What changed.** The name of a `.lif` image is read from the file itself where Bio-Formats replaces letters (known issue 606), and no image is called `aux`, `con`, `nul` or `com1` (known issue 666).

**What you see.** New output names for such images, made by `convert` again. `earlier_images.csv` names the former ones. The new column `lif_name` of `catalog_series.csv` holds the name in the file.

**What to do.** Delete the earlier images when nothing of yours refers to them.

### 419. Source folders that share an output folder are named

**What changed.** Six digits in the name of a folder are left out of the description only when they are a date (known issue 607).

**What you see.** Folders whose name holds such a number get a new name, and their images are converted again; `earlier_images.csv` lists the former ones. `WARNING`: several source folders share an output folder by the proposed name. It is no fault when they hold one sample.

**What to do.** To separate them, give each a description in `sessions.csv`. To keep them together, confirm the rows, and the `WARNING` ends.

### 420. A label that is cut off at the largest grey value is not called absent

**What changed.** When 0.1 % or more of the pixels of the expected channel of an image are saturated, its signal and its ratios to the other channels are lower limits. They can show that the image is above its references, never that it is not (known issue 624). Up to 1.4.2 such an image was "not above control" when the limit itself was not above.

**What you see.** **This changes flags.** An image with a saturated expected channel whose ratio is not above that of its references is "not assessable" now, no longer "not above control", and `reason` says so with the share of saturated pixels. When its absolute criteria cannot be decided and its ratio is met, it stays "candidate". "above control" stays as it is. `evidence_summary_posthoc` and the counts of the summary can change with it. An image without saturation has the flag that it had.

**What to do.** Run `intensity-flags` and the steps after it again. Do not count such images as negative. Record them again with less light or a shorter exposure, when you can.

### 421. The higher of two limits, when the references have different exposures

**What changed.** For an image that is compared in counts per second there are two limits: in grey values for the shorter exposure, and per second of the own exposure of each reference (entry 273). When the references have different exposures, the second one can be the higher. c1 is met only above both (known issue 637).

**What you see.** `c1_limit` holds the higher of the two. c1 is empty when the mean is between them, and the flag is then decided by the other criteria, or "not assessable" with the factor. With equal exposures nothing changes.

**What to do.** Run `intensity-flags` and the steps after it again. References with one exposure time avoid this.

### 422. `c1_probability_by_chance` counts every expected channel

**What changed.** The column holds the probability that an image without label meets c1 in at least one of its expected channels: 0.0975 for two channels of 0.05 each (known issue 630). It holds for channels that vary independently of each other; when they vary together it is lower, and never below that of one channel.

**What you see.** Another number for images with several expected channels. No flag changes.

**What to do.** Nothing. To keep 5 % for the whole image, give it one expected channel.

### 423. Steps refuse measurements of another image, and tables of a step that did not end

**What changed.** `intensity-flags`, `intensity-report`, `consolidate` and `review-select` compare each OME-TIFF with the one that `intensity-metrics` measured: the SHA-256 of its planes by the record of the conversion, or else its size (known issue 623). `inputs_of_flags.csv` also holds the SHA-256 of the three tables of measurements. `intensity-metrics` writes `{"unfinished": true}` into `verification_summary.json` when it begins, and the whole record at its end; `consolidate` writes `inputs_of_consolidate.csv` after its tables (known issue 626).

**What you see.** `refused: 1 image(s) are not those that intensity-metrics measured`, `... changed after intensity-flags made the flags from it`, or `intensity-metrics was stopped, or could not write one of its tables`, and exit code 1. Flags of an earlier version are accepted; only the image is compared then.

**What to do.** Run the step that the message names, and those after it. Close tables in the spreadsheet program before you start a step.

### 424. The score of an image that was replaced is not used

**What changed.** `review-select` writes into the key which image was drawn. When table 04 has another image for the item now, `consolidate` does not use its score, nor for its copies and projections (known issue 622). `review-select --round 2` and `consolidate` compare the codes and items of the key with those of the scores (known issue 634).

**What you see.** A `WARNING` with the items. Their `visual_score` is "not reviewed", and `visual_basis` says that they are to be scored again. A key of an earlier version does not say which image was drawn; a note says so. `review-sheets` gives exit code 1 when an image was replaced since the draw.

**What to do.** Draw and score these images again. Keep the key with the scores that were joined to it.

### 425. The summary refuses documents of earlier tables

**What changed.** `avg-build` writes a SHA-256 of the rows of each group and of its references into its log, and `avg-summary` compares it (known issue 621). `avg-build --group` puts the row of its group into the log.

**What you see.** `avg-summary: refused: the documents of avg-build are of tables of before, for these groups: ...` and exit code 1. With a log of an earlier version there is a note and no stop.

**What to do.** Run `avg-build` again, for all groups or with `--group` for those that the message names.

### 426. A corrected name in table 04 asks for `consolidate`

**What changed.** `inputs_of_consolidate.csv` also holds a SHA-256 of the columns that `consolidate` copies from table 04, such as dates, names, organisms and treatments (known issue 631). `review-select` and `intensity-report` read these names from table 04 itself.

**What you see.** `refused: 04_control_assignment.csv changed after consolidate joined them`. A table that a spreadsheet program only saved again is no change, nor is a new empty column.

**What to do.** Run `consolidate` and the steps after it again.

### 427. Decisions are compared with the pixels, and an original takes the place of its copy

**What changed.** `dup-apply` compares `duplicate_sets.csv` with the hashes of `dup-hash` (known issue 620). It names identical images without a decision. In a list of references the original takes the place of its copy when it is a reference of the same class and is not in the list yet (known issue 632). `treatment_source` no longer says that the time is identical (known issue 641).

**What you see.** `STOPPED, no file was changed`, with the items, when the pixels differ or when two items are copies of each other. One line for each list that changed. An image that had two references in this way can have three, and can be "above control".

**What to do.** Correct `duplicate_sets.csv`, or run `dup-hash` again after an image was replaced. Then run `dup-apply` and the steps after it.

### 428. Positive controls are known by the word of the configuration

**What changed.** Every step takes the role of an image from `item_role` of `intensity_flags.csv`, which compares `reference_class` with `vocabulary.positive_control_class` (known issue 625).

**What you see.** With the default word nothing changes. With another one, positive controls are counted as such, have an evidence class and a document that compares them with the references. A treatment whose name begins with "positive control" has a document.

**What to do.** When you set that word, run `consolidate` and the steps after it again.

### 429. Laser lines are compared for the channels that were compared

**What changed.** `reference_excitation_match` compares the lines of the expected channel and of the channels of the ratios, each with the channel of the reference that it was compared with (known issue 628). Before, one more channel in the image made it "no reference shares".

**What you see.** More images with "all references share the excitation lines". An image is still "uninformative" when one of the compared channels had another line. With flags of an earlier version all lines are compared, as before.

**What to do.** Run `intensity-flags` and the steps after it again.

### 430. Item ids that are one file, and one signature for two exposures

**What changed.** Item ids are parts of file names. Ids that differ only in capital letters, and ids with `/`, `\` or a line break, are refused (known issue 636). `validate` warns of other signs that Windows does not allow, and of a `sig_strict` that stands for exposures that differ by more than 1 % (known issue 638).

**What you see.** `ids that differ only in capital letters, which are one file on Windows and macOS: IT-04 = it-04`, and exit code 1.

**What to do.** Give one of them another id in all tables. Add the exposure to `sig_strict`, or use the tiers for other exposures.

### 431. Lifetimes of LAS X for the whole image only, and `own_fit_poor`

**What changed.** The `lasx_fit_*` columns take the fit of the whole image, never that of a region or of one plane (known issue 627). `own_fit_poor` is True whenever `own_fit_quality` begins with "poor" (known issue 639).

**What you see.** Empty cells where LAS X fitted only a region, and more `True` in `own_fit_poor`.

**What to do.** Run `flim-flags evidence` again when you quote these columns.

### 432. What the documents say about limits and chance

**What changed.** The documents name the 95 % prediction limit where they named the highest reference (known issue 633). They say in how many cases an image without label is "candidate" by chance: up to about 1 of n + 1 with n references (known issue 635). A derived image that was not converted no longer fails the check of `intensity-report` (known issue 629). The legend of the dots fits on the page, and stacks of two planes are named as such (known issue 640).

**What you see.** Other sentences on the cover of a group and on page 1 of the summary. No number changes.

**What to do.** Nothing. When you copied the sentence on criterion (i) into a text, compare it.

### 433. Several expected channels, one of which could not be judged

**What changed.** An image with several expected channels is "not above control" only when every channel that was compared could be judged. Where one is saturated, or its exposure differs so that a label could be hidden, and no other channel is above the references, the image is "not assessable" (known issue 643). The text on saturation names the tissue mask (known issue 657).

**What you see.** **Flags change** from "not above control" to "not assessable" for these images. `reason` begins with the channel, for example `channel 0: the expected channel of the image is saturated in ...`. Images with one expected channel, and "candidate" and "above control", do not change. `INTENSITY_METHODS.md` states the rule. Scores by eye stay as they are, also when the picture showed the other expected channel (known issue 701).

**What to do.** Run `intensity-flags` and the steps after it again when images have two or more `expected_channels`. Do not count the changed images as images without signal.

### 434. The background and the planes of `analyse`

**What changed.** `intensity-metrics` leaves out the planes that `analyse` leaves out, and finds the background by the rule that `background_method` of its table names: a stated offset, or a percentile. Both are still computed from the pixels and compared (known issue 642). An item with a difference is looked at again in each run, and so is a result of an earlier version with the zeros of planes that are not in the source file (700).

**What you see.** No `MISMATCH` for such images, and a note in `per_image_mask.csv` with the number of planes that were left out. When `analyse` was run with 1.4.2 or earlier, such a stack is a `MISMATCH` until `analyse` is run again. Other images keep their numbers.

**What to do.** Run `analyse`, then `intensity-metrics` and the steps after it again for studies with such images.

### 435. Every message names all steps to run again

**What changed.** The messages take their steps from one list of what each step reads (`lmproc/qc/steps.py`). `intensity-flags`, `intensity-report`, `consolidate` and `review-select` refuse measurements when table 03 has another name, class or exposure (known issue 644), when table 04 names another image (645), and when a marked copy has other pixels than its original (646). `consolidate` refuses lifetime flags of an image that was replaced (648), and `avg-summary` documents with another pixel size (647).

**What you see.** `refused: ...`, exit code 1, and for example `Run intensity-metrics, intensity-flags, intensity-report, consolidate, avg-thumbnails, avg-build and avg-summary again, in this order`. `dup-hash`, `dup-apply` and `flim-flags` are named where the study has duplicates or FLIM images. An archive that was moved as a whole is not refused. Without a conversion record, or with measurements of 1.4.2 or earlier, a file with another name or in another session folder is (658).

**What to do.** Do what the message says, in that order. When you put two exchanged images right, or corrected a class in table 03, with an earlier version, run `intensity-metrics` and all steps after it once.

### 436. Scores: what was replaced, and what to score again

**What changed.** A corrected class in table 03 no longer drops a score (known issue 650). Scores of new images can stand beside the earlier ones (654). An image with a score in both rounds is refused with a sentence (655). The cover of a document says of an image that was replaced that it has no score (649).

**What you see.** The `WARNING` says what to draw and to score again, first for round 1, then for round 2. A new draw can give other codes, and a replaced image changes the grey levels of all pictures, so all images of the new sheets need a new score.

**What to do.** Nothing without this `WARNING`. After new sheets for round 1, draw and score round 2 again as well.

### 437. A third copy, and a copy of a copy

**What changed.** A further image that is identical to a decided pair is named (known issue 652). A copy of a copy takes the label of the first image in any order of the rows (656).

**What you see.** `WARNING: identical images without a decision in duplicate_sets.csv, so each is counted on its own: IT-06 (identical to IT-04, IT-05)`.

**What to do.** Add a row for that image to `duplicate_sets.csv`, and run `dup-apply` and the steps after it again.

### 438. Documents that did not change are accepted

**What changed.** `avg-summary` no longer compares the running number of the comparison groups (known issue 651), and reads an `avg_build_log.csv` that a spreadsheet program saved (653), but for dates whose day and month cannot be told apart, such as `2/1/2000`.

**What you see.** With a log of a trial of 1.5: one refusal that asks for `avg-build`.

**What to do.** With a trial of 1.5: run `avg-build` once. From 1.4.2: nothing.

### 440. Images whose source file was left out are named

**What changed.** An image of an earlier run that the present run does not convert, because its file is excluded or gone, is named (known issue 608).

**What you see.** One `WARNING` with their number, and their rows in `earlier_images.csv`.

**What to do.** Do not use these images when you left the file out for a fault. `exclude_files` leaves out every image of a file.

### 441. Damaged planes after a change of the setting, and in verify

**What changed.** An image with damaged planes that was accepted with `on_incomplete_source: convert` is refused again when the setting is `refuse` (known issue 609). `lmproc verify` counts damaged planes as a failed check (known issue 669).

**What you see.** `NOT ACCEPTED AS DONE`, and a row `FAIL` in `verify`. The methods text has a TODO with the number of such images.

**What to do.** Look at the planes that are named. Copy the file again from the microscope's computer when its checksum differs.

### 442. More damaged files are found

**What changed.** Found now: a `.nd2` that is cut short and has no date (known issue 610), a lost block in an `.ims` with LZ4 (known issue 611), and an `.oib` or `.oif` with every plane damaged (known issue 612).

**What you see.** `INCOMPLETE`, or the names of the damaged planes.

**What to do.** Copy the file again. An image that is converted already is looked at only with `--force`.

### 443. Planes that are not in the file are left out

**What changed.** Zeros that stand for planes which were never recorded do not count as measured (known issue 613).

**What you see.** A `WARNING`, a row in `analysis_skipped.csv` and the column `planes_not_in_the_file`. For an image that an earlier version converted, the `WARNING` says that the planes still count, when it is not known which ones they are (entry 450).

**What to do.** For such an image run `--steps catalog,convert,render --match <name> --force`, then `--steps analyse --match <name>`. Do not use its earlier means and ratios.

### 444. No camera offset for deconvolved images

**What changed.** The offset that you state is that of the camera, and a deconvolved image does not hold it (known issue 614).

**What you see.** `background_method` says `percentile`, and the background-subtracted ratio is empty with a note. The raw ratio is the right one for such images.

**What to do.** Run `--steps analyse,report --force` if you stated an offset and have deconvolved images.

### 445. Every laser of an .oir channel

**What changed.** A channel has every laser that was on, and none that was switched off (known issue 615).

**What you see.** Two lines in the figure of such a channel. The OME-TIFF has no excitation wavelength then, because its field holds one; `metadata_corrections.csv` names both. Bands of a wavelength scan have a line where none was shown.

**What to do.** Nothing.

### 446. Tail fits beside a better one, and a second peak at the end

**What changed.** A tail fit is `poor` when a refused model fits clearly better (known issue 616). A second peak that the fit moved to the last bin makes that model invalid (known issue 618).

**What you see.** `poor: a refused model fits clearly better`, also in the `WARNING` of `analyse`; for some decays another selected model.

**What to do.** Use the lifetime of the reconvolution fit, or none.

### 447. No Z step for an image of one plane

**What changed.** The value was a setting of the microscope and no measure of the image (known issue 617). In `catalog_series.csv`, rows that are times or planes have no height either (`physical_size_y_um` is empty; known issue 603).

**What you see.** A row `Pixels.PhysicalSizeZ(removed)` in `metadata_corrections.csv`. Images that are converted already keep the value.

**What to do.** Nothing. Ignore the value in an earlier image with one plane.

### 448. Texts on time zones, snapshots, phases and folders that are gone

**What changed.** The methods text names the time zone with which the folders were made (known issue 667), calls colour pictures pictures of a colour camera or snapshots, and says that phases count as time points (known issue 668). Folders that are gone have no TODO (known issue 665).

**What you see.** `WARNING: timezone is ... now` when the setting was changed and `catalog` is not among the steps.

**What to do.** Run all steps after a change of `timezone`. Take the new sentences into a manuscript that used the earlier ones.

### 449. Disks that are not connected are named

**What changed.** An empty source folder is named and gives exit code 1 (known issue 676). When an image gives way to one of the same name whose former source file is not there, a `WARNING` says so (known issue 674).

**What you see.** `this source folder holds no file` in `access_denied.csv`; `WARNING ...: the image that had this output name was made of ..., which is not there now`.

**What to do.** Connect the disk and run again. Take a folder that stays empty out of `sources`.

### 450. Missing planes are left out for images of 1.4.2, too

**What changed.** Planes that are not in the file, or only partly, are left out also for images that 1.4.2 converted, in colour pictures, and with the second decoder switched off, when it is known which ones they are (known issues 672 and 673). A channel of which no plane is there as a whole keeps its planes, and the zeros in them count.

**What you see.** `run.log` says that the version before counted planes that are not in the file, and `analyse` makes the tables again. Otherwise a `WARNING` says that the zeros count as measured, in every run.

**What to do.** Do not use the earlier means and ratios of such images. Follow entry 443 when the `WARNING` comes.

### 451. No camera offset for images of laser scanning microscopes

**What changed.** The offset of a camera is not taken off when the file states a scanning microscope, a pinhole or a point detector (known issue 671).

**What you see.** `detector_class` is `unknown` in place of `camera` in `intensity_stats.csv`; the background and the values above it follow the rule of that class. Raw ratios, means and pictures are unchanged.

**What to do.** Run all steps once, so that the catalogue is of this version, and then `--steps analyse,report --force`, if you use background-subtracted values of `.czi` or `.nd2` images of a confocal microscope.

### 452. Channel names and colours, second part

**What changed.** Words for transmitted light in other languages count when the file states a colour (known issue 679). Images that are converted already get the roles and colours of this version, and the methods text says when the pictures are older (known issue 678). `session_containers` fits accents in both forms (known issue 680), and years of the Buddhist calendar are translated (known issue 681).

**What you see.** A `WARNING` with the names of the channels. `TODO: ... PNGs were drawn when ImProc gave their channels another role or colour`.

**What to do.** Run `render` after the change to this version.

### 453. A cancelled scan in a .vsi is named

**What changed.** An image of a `.vsi` whose `.ets` file holds no tile was converted as a white image, and nothing said that the file has no pixels of it (known issue 703).

**What you see.** A `WARNING`: `1 of the 1 planes are not in the file`, and the same in the record of the conversion. The image is written as before.

**What to do.** Look for plain white images of `.vsi` files that are converted already, and leave them out of your numbers. `convert` with `--force` names them.

### 454. Names and colours of the channels of a .vsi

**What changed.** Names, emission wavelengths and exposure times of a `.vsi` with several channels are read by the number of the channel (known issue 707). They were taken by their place in a list, which is another one when a channel has no name or the channels do not stand in order.

**What you see.** Mostly nothing. A file that is concerned is converted again by itself once `catalog` and `convert` run: the log says `gave channels of this .vsi the name, the wavelength or the exposure time of other channels`, `metadata_corrections.csv` has the rows `Channel[c].Name(corrected)`, and the earlier image and pictures go to `_superseded/`.

**What to do.** Run all steps over an archive with `.vsi` files. For an image that is named, replace its merged pictures and the numbers of its channels where you have used them. A channel without a name has the role `UNKNOWN`: it is drawn in grey and is in no merge.

### 455. Small colour images in a .vsi are converted

**What changed.** A colour image of at most 1,024 pixels on its longer side was taken for the preview of the file, also when it is an image of the camera (known issue 708).

**What you see.** New images, and fewer files in `missing_pixel_data.csv`. When such an image is the second one of its file, the first gets a longer name; `earlier_images.csv` lists both names. A small overview or label that a slide scanner saved with pixels of its own is converted, too.

**What to do.** Run all steps. In an archive of an earlier version, look for `skip:thumbnail` in `catalog_series.csv` with a name other than `macro image`.

### 456. Cut .oib and .oif files and empty files are incomplete

**What changed.** LmProc finds that an `.oib` ends before the last data that its own tables name, that the text of an `.oif` ends inside a line, and that a file is empty (known issue 709).

**What you see.** When the source file of a converted image is cut later, the image stays in use, with a `WARNING`. A cut file that was not converted yet has the status `REFUSED_INCOMPLETE_SOURCE`, or is `unreadable` with the reason. Before, Bio-Formats decided, and gave right planes for some `.oib` files that lacked their end.

**What to do.** Copy the file again. If no whole copy exists, `convert.on_incomplete_source: convert` converts what is there, as for the other formats. An image that an earlier version set aside lies in `_superseded/`.

### 190. SEmProc: the difference of the pixel size check is the real one, and an impossible field width is refused

**What changed.** Where a Hitachi sidecar stores no field of view, the pixel size is confirmed by the magnification. `calibration_rel_diff` read 0 for every such picture; it now holds the difference between the two, and `pixel_size_field_width_nm` the size that the magnification implies (known issue 301).
With `catalog.on_calibration_mismatch: field_width`, a field of view that gives pixels outside 1 pm to 1 mm is refused (known issue 300).

**What you see.** Small numbers in place of 0, for example 0.0004. No pixel size, scale bar or `calibration_check` changes. A picture with an impossible field width has no scale bar, and the exit code is 1.

**What to do.** Nothing for the numbers. If you used `field_width` before, look in `catalog/micrographs.csv` for `calibration_decision` = `field_width` with a `pixel_size_x_nm` above 1000000, and do not use the scale bars of these pictures.

### 191. SEmProc: steps that are run alone say when their tables or source files do not fit

**What changed.** `catalog` leaves a mark in `catalog/_unfinished/` until its last table is written. While the mark is there, the later steps stop (known issue 302). `convert` compares the number of vendor keys in `metadata_long.csv` with the one in `micrographs.csv` (known issue 303). `render` and `analyse` without `convert` read each source file again and compare its SHA-256 (known issue 304).

**What you see.** `the last run of the step catalog did not finish`, or a `WARNING` that names the source files that are not the ones that were converted. The exit code stays 0 for the `WARNING`, because the pictures are right for the former file. Source files that cannot be read, for example on a drive that is not connected, are named in one line.

**What to do.** Run all steps again.

### 192. vEmProc: a failed step is named in its folder, and later steps do not use its tables

**What changed.** A step leaves a mark in `<work_dir>/<step>/_unfinished/` when it ends with an error or is stopped; `mrc` and `truez` stop while the inventory has one (known issue 305). `session-read` goes on when one export file cannot be written, and gives that object the status `ERROR` (306). A box that is no whole number of voxels is named (307). `mrc` ends `NOT VERIFIED`, exit code 1, when the inventory lists no MRC file (308). `improc_manifest.json` of both arms holds `step_status` (309).

**What you see.** `the last run of the step inventory did not finish`; a `WARNING` that names the objects; `ERROR` in `export_manifest.csv`.

**What to do.** Close the table or the TIFF that is open in another program, and run the step again. If a former `session-read` with `export_titles` ended with a `PermissionError`, delete its `export_<tag>/` and run it again: that folder can hold TIFFs of two voxel sizes.

### 193. SEmProc: files of an earlier run are moved aside, and no file is begun under its own name

**What changed.** An OME-TIFF, a PNG or a histogram that the run did not make again (its micrograph failed, was removed, or is not in the sources any more) is moved to the folder `_superseded/` beside it. Up to 1.4.2 it stayed, with a `WARNING` for the OME-TIFFs and PNGs only (known issue 206). An OME-TIFF and a PNG are written under a temporary name; the OME-TIFF takes its own when both readers have found it right. So a run that is stopped leaves the whole file of the run before, not a part of a new one.

**What you see.** `... are of an earlier run and were not made again: they are now in convert/tif/_superseded/`, and one row in the `errors.csv` of the step with all names. A file that is open in another program stays and is an error, exit code 1. `python -m improc verify` takes the moved OME-TIFF as moved, not as missing, as long as the same bytes lie in `_superseded/`.

**What to do.** Nothing. If you run several sets of sources one after the other into one `work_dir`, give each its own: the files of the former set are moved aside now.

### 194. SEmProc: more Hitachi pictures are read

**What changed.**

- JPEG and BMP pictures with their text file are read, with Pillow, and so are TIFF, JPEG and BMP pictures that are stored in colour when red, green and blue are equal in every pixel (known issue 310). One coloured pixel outside the data bar (entry 292) refuses the picture. In 77 public pictures of this kind (68 JPEG, 9 BMP) every pixel was grey, and the pixel size agreed with the magnification. A second decoder gives the same pixels for the BMP pictures, and for the JPEG pictures grey values that differ by 1 at most.
- The text files of the S-3600N name their picture with `FileName`; it is used where `ImageName` is missing.
- `PixelSize=16,60` is read as 16.60 when the picture is of a model whose field width is known and the magnification gives the same size within 5 % (known issue 312). `pixel_size_source_key` says `PixelSize (decimal comma)`. The check with the tolerance of the settings follows as for every size, so a size that is more than 0.5 % off is used with the warning `NOT CHECKED`.
- A file whose name is not UTF-8 text (Linux) is an error if it is a picture or a text file, else a warning, and the others are read (known issue 311).

**What you see.** More rows in `micrographs.csv`, the new column `source_format` (`TIFF`, `JPEG` or `BMP`), and a note in `reader_notes.csv` for each JPEG: it is stored with loss, so its grey values are close to those of the detector and not equal to them. The OME-TIFF holds exactly what the JPEG holds, and its description says that the source is a JPEG. Pictures that 1.4.2 read are converted and drawn as before.

**What to do.** Run all steps again for folders with such pictures. Measure grey values (`analyse`) in the TIFF where there is one. Rename a file that is named as not UTF-8.

### 195. SEmProc: the scale in a Hitachi picture can contradict the pixel size

**What changed.** Most Hitachi microscopes draw a scale into the picture: eleven strokes, or a black bar (TM3000). Its length is 1, 2, 3, 4 or 5 times a power of ten. `catalog` measures its pixels and multiplies them with the pixel size. When the product is more than 1 % (or 4 pixels, if that is more) away from every such length, the pixel size of the text file does not belong to this picture, and it is refused: no pixel size, no scale bar, exit code 1 (known issue 313). Of 227 public pictures, 219 have a scale that is found; 218 agree within 0.55 %, and one is 2.2 % off, which its label confirms.

**What this check does not show.** An agreement is no proof. A factor between two such lengths (2, 2.5, 5, 10 and others) is not seen, and the label is not read. So an agreement never makes a size `ok`: a size that nothing else confirms stays `not_checked`, and its warning only adds what was seen. Pictures without such a scale, and those of the S-3600N, are not measured. Zeiss pictures: entry 259.

**What you see.** The new columns `drawn_scale_px`, `drawn_scale_um` and `drawn_scale_check` (`agrees`, `contradicts` or empty) in `micrographs.csv`; `calibration_check` = `scale_mismatch` (`mismatch` when the field width contradicts, too) and `calibration_decision` = `refused_drawn_scale` for a refused picture. Pixel sizes and scale bars of the others do not change.

**What to do.** Read the label in the picture that is named, and look for its original. If the pixel size holds all the same (eleven equal lines of the specimen can look like a scale), say so for this file: `on_calibration_mismatch_of: {"folder/picture.tif": pixel_size}` in the section `catalog`. This setting is new, takes paths as in the column `relpath` or patterns, and gives single files the same choices as `on_calibration_mismatch` gives all files of a run: SmartSEM's own crops beside whole pictures, for example. `field_width` does not help against the scale in the picture.

### 196. SEmProc: a text file that was changed is a source file that was changed

**What changed.** `catalog` writes the name and the SHA-256 of the text file of a Hitachi picture to `micrographs.csv` (new columns `sidecar_file` and `sidecar_sha256`). `convert` compares the SHA-256 of the image and of the text file before it writes, where 1.4.2 compared only the pixels. `render` and `analyse` without `convert` compare both, too. The `conversion_id` of a Hitachi picture holds the SHA-256 of both files, and the description in the OME-TIFF names both.

**What you see.** `h.txt changed since catalog: ...` for a picture whose text file was corrected after `catalog`. Another `conversion_id` than in the OME-TIFFs of earlier versions, which change with each version anyway.

**What to do.** Run all steps again after a text file was changed.

### 197. SEmProc: pixel sizes from the unnamed values of a SmartSEM header, and scale bars of upright and wide pictures

**What changed.** A SmartSEM header starts with values without names. The fourth is the pixel size in metres for 1,024 columns, with seven digits. It is used in two cases. (1) The header states `ap_image_pixel_size` with so few digits that it contradicts the stored field width (`0.9 nm` for 0.918 nm): the fourth value is taken if it rounds to the one written and agrees with the field width and height. `calibration_check` is `ok`, and `calibration_basis` says which value was used. (2) The header has no names at all: the size is taken with `calibration_check` = `not_checked`. In both cases `pixel_size_source_key` is `_unnamed_03`.

The thickness of the scale bar is 1.2 % of the shorter side of the picture; it was 1.2 % of the rows. The label of a picture more than twice as wide as high is larger. Pictures that are wider than high, and not more than twice, look as before.

**What to do.** Where a picture gets `not_checked`, compare the scale bar with the one in the picture.

### 198. vEmProc: more files and a second pixel size in `mrc`, controls that only chance decides

**What changed.** `mrc` reads `.rec`, `.st`, `.ali` and `.preali` files that have the stamp of an MRC file or of IMOD. Others with these endings are listed in `mrc_skipped_not_mrc.csv`. The new last column `second_pixel_size_nm` of `mrc_headers.csv` holds the pixel size from an extended header of the type FEI1 or FEI2. Where it differs from the voxel size by more than 1 %, `voxel_size_note` says so and a `WARNING` names the file. The exit code and the voxel size stay.

`session-read`: a layout control fails when the exchanged order of x and y fits better by more than chance: a neighbour correlation that is higher by more than 0.02 and is above four standard errors of plain noise; for regions and labels, a value that is larger by more than a tenth and is above 5 % of the standard deviation of the image. Up to 1.4.2 any larger value was a failure.

**What to do.** Read the `WARNING` lines of `mrc`, and compare a volume that is named with the settings of the microscope. A session that failed by chance passes now; the rows `not decisive` of the validation table give both numbers.

### 199. vEmProc: images of 16 bits and floats, and large label images

**What changed.** Images with unsigned 16-bit or 32-bit float voxels are read; up to 1.4.2 only 8-bit images were. The voxels are given and exported as they are stored. Dragonfly keeps a slope and an offset beside them (`ValueSlope`, `ValueOffset`); they are not applied, and `export_manifest.csv` holds them with the type in the columns `dragonfly_data_type`, `value_slope` and `value_offset`, which were empty.

A label image (multi-ROI) with labelled voxels from number 2^31 on (2048 x 2048 from slice 513 on) is read. Up to 1.4.2 the step stopped or left it out with an error. The number of voxels must equal the number that Dragonfly stored, as before. Label images below this limit are read as before.

**What to do.** Run `session-read`, `morpho`, `mesh` and `traced` again for sessions that ended with exit code 1 for one of these reasons. For grey values in the unit of the original image, compute value x slope + offset; whether Dragonfly's own export does so is compared by `export-compare`.

### 200. Whole files from the export macro

**What changed.** `macros/emproc/dragonfly_export_session.py` writes each TIFF and its table as `<name>.part` first and renames the file when it is whole. Up to 1.4.2 a file that was cut short stayed under its final name, and the next run left it as it was. The new way was tested outside Dragonfly, with stand-ins for its objects.

SEmProc: `summary.md` names a step whose last run did not finish.

**What to do.** Use the new copy of the macro. Delete a `.part` file that stays after Dragonfly was closed in the middle of an export.

### 201. vEmProc: sessions of Dragonfly 2021 and 2022

**What changed.** Files that begin with `ORSZ` or `ORSD` are read by every step. Up to 1.4.2 they were refused with one line. Their index gives the place of each part of the file, and `session-read` checks that the places and the parts belong together, beside all other checks. The format is described in `docs/emproc/vem/SESSION_FORMAT.md`. It was worked out from public files. For one scan that is public both as an `ORSD` session and as the `CAIFZ` session that a later Dragonfly made of it, all 15 common objects are identical.

**What to do.** Run `session-read` on such a file first and read its checks.

### 202. vEmProc `session-read`: TIFFs of an earlier export are moved aside

**What changed.** A run with `export_titles` moves the TIFFs in `export_<tag>/` that it did not write to `_superseded/` in that folder (known issue 329). Nothing is deleted. A run without `export_titles` leaves the folder as it is and says that it is of an earlier run.

**What you see.** `WARNING: 2 TIFF(s) in ... are of an earlier run and were not made again`. A TIFF that is open in another program cannot be moved: `FAILED`, exit code 1.

**What to do.** In a folder of an earlier version, use only the TIFFs that `export_manifest.csv` lists with the status `exported`.

### 203. vEmProc: stored volumes of the labels are compared

**What changed.** Some sessions store a volume for each label of a label image, measured in Dragonfly. `session-read` (all label images) and `morpho` (the one it measures) compare it with the number of decoded voxels times the voxel volume. In a public session all 9,297 labels were equal.

**What you see.** A row `volumes of its labels as the session stores them` in `reader_validation_<tag>.csv`, and one in `morphometrics_comparison.csv`. When all volumes differ by one factor, the row fails, exit code 1: the voxel size was another one when the labels were measured, or it is read wrongly. When single labels differ, a `WARNING` gives their number.

**What to do.** After a failure, find out which voxel size is right before you use any length, area or volume of the session. If the scale of the image was corrected after the measurement, measure again in Dragonfly, or set `session_read.controls: report`.

### 204. SEmProc: the model of the microscope is taken from its second entry

**What changed.** SEmProc took the model of a Zeiss microscope from the entry `SV_SERIAL_NUMBER`, which holds model and serial number. On some microscopes it is blank, and the methods text said "instrument model not recorded", although the header names the model in the entry `DP_SEM`, too (known issue 424). Now that entry is used where the serial number gives no model.

**What you see.** 12 of 575 public Zeiss pictures have a model now (`Supra 40`, `GeminiSEM 300`) and had none; in the others nothing changed. The column `serial` stays blank.

**What to do.** If your methods text has the words "instrument model not recorded", run `--steps catalog,report` again.

### 205. SEmProc: dates of German and French microscopes are read

**What changed.** SmartSEM writes the month in the language of its user interface. Dates such as `24 Mai 2023`, `5 Mär 2024`, `7 Avr 2022` and `9 Juin 2022` were not read: the column `date` was blank, with the reason `format_unknown:ap_date`, and the period in the methods text left these pictures out (known issue 425). German and French month names are read now, and `oui` and `non` like `yes` and `no`.

**What you see.** 18 of 575 public Zeiss pictures have a date now and had none; no other date changed. The month `Jui` alone, which can be June or July, is still not read, and a day that does not exist, such as `45 Mai 2020`, gives no date.

**What to do.** If your methods text has the words "date not read", run `--steps catalog,report` again.

### 206. SEmProc: no date where a Hitachi microscope writes the day first

**What changed.** SEmProc reads the `Date` of a Hitachi text file as month/day/year, which is right for 12 of 16 public instruments and probable for three more. A tabletop microscope writes the date as its Windows is set, so the day can come first. `21/01/2015` was then left blank, but `06/01/2015` of the same microscope was read as 1 June without a word (known issue 426). Now, where a microscope (`SerialNumber`) has one date whose first number is above 12, its other dates that could be read in both orders are left blank as well, with a warning.

**What you see.** `the first number of Date=06/01/2015 can be the day or the month: other text files of this microscope (SerialNumber) have the day first. No date is used`. None of the 745 public Hitachi text files changes. If all pictures of a run were taken on the first twelve days of a month, nothing in the files shows the order, and the month is still taken first.

**What to do.** If your Hitachi microscope writes the day first, take the dates from the text files.

### 207. SEmProc: beam deceleration of a Hitachi microscope is named

**What changed.** The text files of most Hitachi models hold `DecelerationVoltage`. SEmProc did not look at it and gave "not recorded" as the reason for the blank `landing_energy_kv`. The methods text named the accelerating voltage alone, also for a picture taken with a slowed beam (known issue 427). Now such a picture gets a warning, and the methods text says for how many pictures the deceleration was on.

**What you see.** `taken with beam deceleration (DecelerationVoltage=1500 Volt, AcceleratingVoltage=3000 Volt): the text file does not say with which energy the beam met the specimen, and the column accelerating_voltage_kv may not be it`. No energy is calculated, because no public file shows which of the two energies `AcceleratingVoltage` is. In all 745 public text files the deceleration is off or the entry blank; for those that say 0, the reason is `not_applicable:beam_deceleration_off` now.

**What to do.** For pictures with this warning, give the landing energy that the microscope showed in your methods text by hand.

### 208. SEmProc: tilt compensation of a Hitachi microscope is named

**What changed.** The text files of newer Hitachi models hold `TiltCompensation`. SEmProc gave "not recorded" as the reason for the blank `tilt_correction` (known issue 428). By its name it compensates the scan in Y for the tilt of the specimen, as the tilt correction of a Zeiss microscope does (entry 252); the one pixel size of the file would then not hold in Y. No public file has a value other than 0, so neither the meaning of such a number nor its effect is known. A picture with one gets a warning now, and a sentence in the methods text.

**What you see.** For example `TiltCompensation=45: by its name, the scan in Y was compensated for the tilt of the specimen, as Zeiss microscopes can do. What the number means is not known. Do not rely on the scale in Y before you have checked it`; `tilt_correction` stays blank, with the reason `ambiguous:TiltCompensation`. The public text files of the SU3800, SU8200, SU8600 and TM4000 all say 0: `tilt_correction` is `false` for them, and the methods text no longer adds "unless the microscope corrected the tilt".

**What to do.** For a picture with this warning, compare a known length in Y with the picture before you measure in Y.

### 209. vEmProc: `improc verify` names steps that did not end well

**What changed.** `python -m improc verify` compares files with their manifest. The files of a step that failed match, because the manifest lists what the step left, so the last line was `OK` and the exit code 0 (known issue 429). The command now reads `step_status` (entry 192) and the mark of a step that did not finish.

**What you see.** One line per step, for example `STEP     FAILED       mrc`, and at the end `the files match their manifests, but NOT EVERY STEP ENDED WELL`; exit code 1. A SEmProc run with one micrograph that cannot be read counts, too: its step ended as `FAILED`. Folders of earlier versions and of LmProc have no `step_status` and give the same result as before.

**What to do.** Run the step again after you have removed the cause. A script that takes exit code 1 of `verify` for damaged files should look at the last line: `DIFFERENCES FOUND` stands there only when files differ or are missing.

### 250. vEmProc: objects of one grid with different voxel sizes are named

**What changed.** `session-index`, `session-read`, `morpho` and `mesh` name the images, regions and label images that have the same number of columns, rows and slices but voxel sizes that differ by more than 0.1 % (known issue 370). The table of checks of `session-read` has a row for each such grid.

**What you see.** `WARNING: objects of 543 x 518 x 59 voxels have 2 different voxel sizes`, with the sizes and titles. No number and no exit code changes.

**What to do.** If the objects show the same volume, find out which size is right. All lengths, areas and volumes follow the size of the object that was measured; correct the wrong one in Dragonfly, save the session and run the steps again. Two different images that happen to have the same number of voxels need nothing.

### 251. vEmProc: 8-bit volumes with a minimum below 0 are read as signed

**What changed.** An MRC volume of mode 0 without the stamp of IMOD is read as signed when its header gives a minimum from -128 to -1 and a mean and a maximum that fit to it (known issue 371). Statistics can be left over from another volume, so three slices are read: if a voxel lies outside the range that the header gives, or if the header gives only the range of the type (-128, 127, mean 0), the volume is read as unsigned, as before, and a `WARNING` names it. The library `mrcfile` writes such files.

**What you see.** `voxel_mode` in `mrc_headers.csv` reads `8-bit, signed (the header gives a minimum below 0)`. The noise and grey values that `truez` measures in such a volume change.

**What to do.** Run `truez` again if its volume is one of these. Volumes from FIB-SEM programs, which hold unsigned bytes, are read as before.

### 252. SEmProc: micrographs taken with tilt correction are named

**What changed.** `micrographs.csv` has the new columns `tilt_correction` and `tilt_correction_deg` (Zeiss). When the correction was on and changes the scale in Y by more than 0.5 %, `catalog` prints a `WARNING`, `errors.csv` has a warning for the micrograph, and the methods text says so (known issue 372). The exit code stays 0. Pixel sizes, pictures and scale bars do not change; a scale bar lies along X, where the size holds.

**What you see.** The methods text no longer adds "unless the microscope corrected the tilt" when the headers say that it did not. Headers written with a German user interface no longer leave `mixing` empty.

**What to do.** Check lengths, areas and shapes that you measured in the named micrographs. Along a surface tilted by the angle of the correction they are right. Across the beam, multiply lengths in Y by the factor in `errors.csv`.

### 253. vEmProc: sessions with very many labels, and with regions only

**What changed.** Label numbers above 32767 are read (known issue 373), and `morpho` finds the boxes of all labels in one pass over the image. It took about 1 s for each label of a large image before. The key `morpho.multiroi_title` can be left out: then only the regions of `class_roi_titles` and `object_roi_prefixes` are measured (known issue 374).

**What you see.** `session-read` exports such an image, as 16-bit TIFF up to label 65535 and as 32-bit TIFF above. All numbers of other images are the same as before.

**What to do.** Nothing. Dragonfly images with labels above 32767 need about 8 bytes of memory per voxel while they are read, others 3.

### 254. vEmProc: tables list what was not compared

**What changed.** What a step did not check has a row in its table (known issue 375). `reader_vs_export_*.csv` has the result `not in the export (not compared)` for each object of the session without an exported file. `noise_regimes.csv` has a row with the first four columns for each piece shorter than 15 slices.

**What you see.** More rows in these tables, and a `WARNING` of `export-compare` when it did not compare all objects. The exit codes are the same as before.

**What to do.** A script that takes every row of these tables as a comparison has to look at the column `result`, or skip rows without `spearman_rho`.

### 255. vEmProc: an intensity scale of an image is named

**What changed.** Dragonfly can keep a slope and an offset for the values of an image. ImProc reads and exports the stored values, as before. `session-read` now prints a `WARNING` for such an image and adds a row to `reader_validation_*.csv` (known issue 376).

**What you see.** Nothing for images with slope 1 and offset 0, which are nearly all. The voxels, tables and exit codes are the same as before.

**What to do.** Before you use grey values in physical units, compare them with the program that made the image. Slope and offset are in `export_manifest.csv`.

### 256. vEmProc `truez`: slices with clipped pixels are named

**What changed.** Pixels at 254 or 255, where microscopes clip white, hold no noise, and the noise of a slice with many of them comes out too low. The step names slices with more than 1 % of them in a `WARNING` (known issue 377).

**What you see.** `noise_vs_blend.csv` has a last column `fraction_at_254_255`. The noise values and the exit codes are the same as before.

**What to do.** Do not compare the noise of the named slices with that of others.

### 257. SEmProc `analyse`: clipping at other values than 0 and 255

**What changed.** Microscopes do not always clip at 0 and 255 (known issue 378). `image_quality.csv` has six new last columns: `white_level`, the grey value at which bright pixels are clipped, `white_count` and `white_fraction`, and the same three for black. They are empty and 0 where no such value is found, which is no proof that nothing is clipped: of made-up pictures with 1 % of clipped pixels, nine in ten are recognized. `noise_sigma` leaves out the pixels at these values, as it always left out those at 0 and 255.

**What you see.** `noise_sigma` is another one for some pictures that are clipped at another value than 0 or 255: 18 of 445 public pictures, by up to 16 %, and in one by a factor of 3.2. It was too low where whole areas are clipped, and too high where their edges were counted as noise. All other values are the same as before.

**What to do.** Use `white_fraction` in place of `saturated_fraction` to see how much of a picture is clipped. Run `analyse` again before you compare the noise of new pictures with that of earlier ones.

### 258. vEmProc `traced`: calls that nothing could test are named

**What changed.** Where no object of the session has direct evidence, the calls of the slice-shape detector cannot be tested. The step says so in a `WARNING` (known issue 379). It also paints each object into a box of its own, which takes much less time and memory.

**What you see.** The tables and exit codes are the same as before.

**What to do.** Use such calls only for objects that you know to be traced on slices along z.

### 259. SEmProc: the scale in a Zeiss picture can contradict the pixel size
**What changed.** SmartSEM draws a line with a stroke at each end into the information bar. `catalog` measures it and compares it as in entry
195: its length must be near 1, 2, 3, 4 or 5 times a power of ten (within 1.5 pixels for each 1,024 columns, at least 1.5). Up to 1.4.1 only
the header was compared with itself, so a picture that was cut and enlarged back to its first raster got `ok` and a wrong scale bar.

**What you see.** `drawn_scale_px`, `drawn_scale_um` and `drawn_scale_check` for Zeiss pictures. A contradiction gives `scale_mismatch`,
`refused_drawn_scale`, no pixel size and exit code 1. A picture that was already refused, because its header and its columns disagree
(`refused_mismatch`), stays refused; a warning says whether the scale in the picture speaks for the pixel size of the header. In 298 public
Zeiss pictures (258 with an information bar that was found) the line was found in 253, and all 253 agree; no pixel size changed. Of 250 copies that
were enlarged on purpose, 210 were refused, 11 passed because the new length was near another round length, and in 29 the line was not found.
In another trial, with 255 copies, it was not found in 144. So an empty `drawn_scale_check` is no confirmation; `catalog` prints in how many pictures the scale was compared.

**What to do.** Look at a refused picture and take the one that the microscope saved. If you know that the pixel size is right, choose it for
that file (`catalog.on_calibration_mismatch_of`). An agreement is no proof: see entry 195. A picture without an information bar is not measured.

### 260. vEmProc `mrc`: two more voxel sizes that may be no sizes are named
**What changed.** Two kinds of header were listed without a word. (1) A grid sampling of 1 on every axis with several sections: some microscope
programs write tilt series in this way, and then the Z value is no distance. (2) X and Y that differ by more than 0.1 %.

**What you see.** A text in `voxel_size_note` of `mrc_headers.csv` and a `WARNING`. Of 429 public files, six tilt series get the first text, two of them with the ending
`.mrc`, which nothing had named before; one file with a damaged header gets the second one. Sizes and exit codes do not change.

**What to do.** Look up what the file holds, and check the two values against the settings of the microscope.

### 261. vEmProc: an index that is no text is named
**What changed.** Dragonfly writes the index of a session as UTF-8 text. Bytes that are no such text were replaced by the sign U+FFFD in titles and identifiers,
without a word. They are named now, because they are a sign of a damaged copy.

**What you see.** A `WARNING` from `session-index`, `session-read`, `traced`, `morpho`, `mesh` and `export-compare`, and the row "the index is whole text" in `reader_validation_<tag>.csv`.
None of 22 public files gets it.

**What to do.** Compare the SHA-256 of the file with that of the original. Do this with every copy: the file format has no checksum, so most damage of single
bytes cannot be seen by any reader ([SESSION_FORMAT.md](emproc/vem/SESSION_FORMAT.md), section 2).

### 262. vEmProc `session-read`: the label of every run is compared with a second record
**What changed.** Dragonfly keeps the runs of each label of a label image a second time, as lists. `session-read` compares them with the runs that it decodes. Before, the
file confirmed the number of labelled voxels only, so a run with a wrong label number passed.

**What you see.** The hard check "labels of the runs against the list of runs of each label" in `reader_validation_<tag>.csv`, or the same row as "not applicable" with the
label images that have no such lists. When the two differ, the step ends with exit code 1. In 53 label images of 11 public files all 27,357,489 runs agree.

**What to do.** After a failure, compare the SHA-256 of the file with that of the original, and open and save the session in Dragonfly again if they are equal.

### 263. vEmProc `traced`: thick pieces with gaps between them are no annotated slices
**What changed.** A label image that fills less than `sparse_below` of its slices was called "direct: sparse whole-slice labels", with every slice `traced = yes`. That is right for single slices
that a person labelled, and wrong for a shape with gaps, such as the two halves of a paired organ. The same rule was used for the state of an object before its last edit. Now the
slices must stand alone: pieces of at most 2 slices on average.

**What you see.** Such label images are no longer in `traced_slices.csv`; the screen and `traced_slices_detector_validation.csv` name them, and the objects whose earlier state is no evidence any more. An object whose undo buffer is such a
shape gets the calls of the slice-shape detector (`inferred`) if `object_roi_prefixes` names it, and no rows otherwise. In a public session, one label image with 132 slices in 6 pieces was called annotated by hand.

**What to do.** Run `traced` again, and do not use rows with "direct: sparse whole-slice labels" of earlier runs as ground truth before you have looked at the object.

### 264. SEmProc: exact histogram values, and SmartSEM pictures with another ending are named
**What changed.** The values in `<id>__hist.csv` of a picture of 64-bit floats have all their digits (10 before, so that different values could look the same). A SmartSEM TIFF
with an ending such as `.dat` was listed as `other` without a word; a warning in `catalog/errors.csv` names it now.

**What you see.** Longer numbers for such pictures only. Pictures of whole numbers and of 32-bit floats do not change.

**What to do.** Read a copy of a named picture with the ending `.tif`.

### 265. SEmProc and vEmProc: placeholders in names, and the hash of the settings
**What changed.** A `<placeholder>` that was left as a name in a mapping (`morpho.compare_roi_to_label`, `catalog.on_calibration_mismatch_of`) is refused before anything starts. In the
manifests of SEmProc, `settings_sha256` holds the default values, as PROVENANCE.md says: a default value that is written out does not change it any more.

**What you see.** Exit code 2 and the name of the key. The first run of SEmProc after the change has another `settings_sha256` than the run before it.

**What to do.** Nothing, or fill in the names.

### 266. vEmProc `session-read`: named labels without voxels have a row
**What changed.** A label that has a name in the session but no voxel was in no row of `session_objects_<tag>.csv`, so that a class that nobody had painted could not be told from
a class that does not exist. It has a row with 0 runs and 0 voxels now, as `morpho` lists it.

**What you see.** More rows for such labels; `z_first` and `z_last` are empty. The other rows do not change.

**What to do.** Leave out rows with 0 voxels where a script expects only painted labels.

### 267. vEmProc `inventory` and `versions`: one file is one copy, however many paths lead to it
**What changed.** With roots that lie inside each other, or with links to files, the same file was found more than once and each path was counted as a copy: `copies` and
`copies_outside_backup` in `session_history.csv`, `copies_same_name_size` in `inventory.csv` and the lines `ALL ROOTS` of the summary. A session that exists once could be listed with three
copies. The steps compare the identity of the files now.

**What you see.** Lower numbers in such cases, and a WARNING that names their reason; `inventory.csv` still has a row for each path. A WARNING, too, when the text of `backup_marker` is in the
path of no session file, and when a drive gives files no number, so that two paths may be one file. Without nested roots and links nothing changes.

**What to do.** If you deleted copies, or plan to, because of these tables: run the steps again first. A copy is the same name and size; compare a checksum before you delete anything.

### 268. SEmProc `catalog`: a file that two sources hold, or that a link leads to, is no duplicate
**What changed.** With `sources` that lie inside each other the same file was read twice and listed as a duplicate of itself; so was a link to a file. A file is listed once now, under the
first source that holds it. A link keeps its row in `files.csv`, with the role `same_file`, and is not named in `duplicate_of`.

**What you see.** Fewer rows in `files.csv` and `duplicates.csv` in such cases, and a line on the screen. The converted pictures do not change.

**What to do.** Do not delete files because an earlier `duplicates.csv` calls them duplicates before you have looked at both paths.

### 269. vEmProc `versions`: two versions with one name and one size have two rows
**What changed.** Files with the same name and the same number of bytes were counted as copies of one version. Two different saves can have the same size, and a copy that was stopped can have
its full size with zeros at its end. The step compares the start, the object index, which holds the time of saving, and the end of such files now (64 KiB each).

**What you see.** Nothing in most cases. Where such files differ, a row for each version and a WARNING. A file that cannot be read has a row of its own, too.

**What to do.** The middle of the files is not read: compare a checksum of the whole files before you delete one.

### 280. SEmProc and vEmProc: a second run into the same work_dir is refused
**What changed.** Two runs into one `work_dir` at the same time mixed their tables and pictures, also when they had different sources, and the second one could end with exit code 0. The
second run ends with exit code 2 now, before it writes anything. In vEmProc this holds for each step and tag: other steps, and sessions with other tags, still run side by side.

**What you see.** "another run is writing to ... at this moment". While a run works there is a file `_unfinished/run.lock` (vEmProc: `<step>/_unfinished/<step>.lock`); it goes at the end. A
run that was killed leaves the file but blocks nobody. A drive without locks gives a NOTE, and the run goes on without this protection.

**What to do.** Wait until the first run has ended, or give each run a `work_dir` of its own. If two runs may have overlapped in the past, run once more.

### 281. vEmProc: tables of two saves of one session are named
**What changed.** Each step reads the session file itself. When the session was saved again and only one step was run after that, the tables of the other steps stayed beside the new ones and
described the earlier state, and nothing said so. When Dragonfly saved the session while a run read it, the steps of one run could describe two states.

**What you see.** In the first case a WARNING that names the steps to run again. In the second case FAILED and exit code 1.

**What to do.** Run the named steps again before you compare or join their tables.

### 282. SEmProc: pictures with the former pixel size are named at once
**What changed.** When `catalog` was run alone after a change of a setting or of a source, the OME-TIFFs and pictures of the run before stayed under their names with the former pixel size.
The step `report` refuses that, but nothing said so until it was run. Every run without `report` makes the same comparison at its end now.

**What you see.** A WARNING with the number of such files and the two pixel sizes of the first. The exit code does not change.

**What to do.** Run all steps again.

### 283. SEmProc: very large pictures need much less memory
**What changed.** `analyse` needed 42 bytes for each pixel of a picture, `catalog` 17 and `render` 11. SmartSEM can store pictures of 32,768 x 24,576 pixels; one of them needed 34 GB, so the
step or the whole program ended for want of memory on most computers. Pictures of 8 and 16 bits are read in bands now: about 2 to 4 bytes for each pixel. A run of all steps on such
a picture took 4 GB and a minute and a half, most of the memory in `convert`, which reads each file back with two programs.

**What you see.** The same numbers and the same pictures (compared on 274 public and made-up pictures; the largest difference is 4 in the sixteenth digit, which no table shows), and a
faster `analyse`. Pictures of 32-bit numbers and of floats need as much memory as before.

**What to do.** Nothing. Run large pictures again that failed.

### 284. SEmProc `analyse`: no stripes in a constant picture
**What changed.** The stripe index is meant to be 0 when all rows have the same mean. Rounding in the fit of the line left a rest, whose spectrum was then measured: of 254 pictures of one grey
value (64 x 128 pixels) 230 had an index, up to 0.27, and a period of the stripes.

**What you see.** 0, and no period, for a picture whose row means are constant or lie on a straight line. All other values stay. The documents now also say what the measures do not tell: noise
without stripes has a stripe index of about 0.8, noise adds to the sharpness, and `noise_sigma` is too low where many pixels are clipped.

**What to do.** Nothing for ordinary pictures. Compare `stripe_index` and the two sharpness values only between pictures of like content and like noise.

### 285. vEmProc `morpho`: objects at the border and small objects are named
**What changed.** An object that the border of the image cuts had a row like any other, so a mean volume took parts of objects for whole ones. And the documents said that the surface area is too
large for smooth objects; for small ones in cubic voxels it is too small: 22 % for a sphere with a radius of 1 voxel, against 9 % too much for one of 20 voxels or more. In flat voxels small objects are off in both directions.

**What you see.** A new column `touches_border` in `morphometrics.csv`, and a `WARNING` with the number of such objects and with that of objects of fewer than 113 voxels. The numbers do not change.

**What to do.** Decide what to do with objects at the border before you average, and say so. Do not compare areas, or shapes made from them, between objects of very different size in voxels: the
table is in [`emproc/vem/WORKFLOW.md`](emproc/vem/WORKFLOW.md), under "Limits".

### 286. vEmProc `mesh` and `truez`: more digits, and the ratio that is expected
**What changed.** `mesh` wrote the area of a surface with 3 decimals and volumes with 6, whatever the size: 0.006 um2 for a vesicle of 42 nm that has 0.00554. In `truez` only 0.707, the value for two
equal halves, was named beside `ratio_half_to_pure`; the group near one half gives about 0.75 when the prediction holds.

**What you see.** Nine digits in `mesh_vs_voxels.csv`, and a column `ratio_predicted` in `noise_regimes.csv`. The verdicts do not change: they always used the full values.

**What to do.** Run `mesh` again when you use the area or volume of a very small object from its table.

### 287. SEmProc: averaging and time per pixel of Zeiss pictures
**What changed.** The methods text gave the "dwell time", the line count and the frame count of a SmartSEM header side by side, for example "dwell time 100 ns; line averaging 7; frame averaging 27;
noise-reduction mode Line Int. Done". Only the count of the mode took effect, here 7 lines, and the dwell time of the header is 50 or 100 ns at every scan speed: the line time allows 22.8 µs for each pixel.
312 public headers show both ([`emproc/sem/WORKFLOW.md`](emproc/sem/WORKFLOW.md), section 1).

**What you see.** "time per pixel at most 22.75 µs (calculated from the stored line or cycle time); line averaging of 7 (mode Line Int. Done)". Two new columns in `micrographs.csv` and `acquisition_table.csv`: `averaging_applied` and
`pixel_time_us`. The columns `dwell_time_ns`, `line_averaging` and `frame_averaging` hold the stored values as before.

**What to do.** If you used the methods text of an earlier version for Zeiss pictures, run `catalog` and `report` again and correct the dwell time and the averaging in your text.

### 288. SEmProc: a probe current of 200 nA is left blank
**What changed.** The headers of some instruments hold `I Probe = 200.0 nA` in every picture: 110 of 312 public headers, 10 of 25 instruments, at 1 to 20 kV and with every aperture. The data sheets of SUPRA and
ULTRA name 20 or 100 nA as the largest probe current, so it cannot be a measured value; why it is written is not known. It was taken for a
measured current, about a thousand times the usual one, and stood in the methods text.

**What you see.** `probe_current_a` is blank for such a picture, with the reason `placeholder:ap_iprobe` in `missing_fields.csv`; the methods text says "not recorded". The stored text stays in
`metadata_long.csv`.

**What to do.** Remove "200 nA" from a methods text of an earlier version, unless you measured this current.

### 289. SEmProc: 0 kV and a scan rotation that is off are left blank
**What changed.** SmartSEM stores the state of the microscope at the moment of saving. A picture that was saved after the high voltage had been switched off got an accelerating voltage of 0 kV, also in
the range of the methods text ("0–10 kV"). And the angle of the scan rotation stays in the header when the rotation is off: 23 of 312 public headers, with angles up to 359 degrees.
Hitachi tabletop microscopes without a motor stage write 0 for X and Y of the stage, and one microscope a probe current of 0 pA; both were taken for values.

**What you see.** They are blank, with the reason `beam_off:ap_actualkv` or `not_applicable:dp_scan_rot` in `missing_fields.csv`; so are the Hitachi values, with `placeholder:<key>`. The stored values stay in `metadata_long.csv`.

**What to do.** Look at `scan_rotation_deg` of an earlier run before you use it to compare directions in pictures: it holds only where `dp_scan_rot` is on.

### 290. SEmProc: a Hitachi stage tilt is named
**What changed.** Hitachi sidecars store the stage tilt without a unit, so `stage_tilt_deg` is blank, and the methods text did not say that a sample was tilted: 71 of 283 public pictures were, by up to 45.
Lengths along a tilted surface are longer than they measure in such a picture, up to 1.4 times at 45 degrees.

**What you see.** A sentence in the methods text with the stored tilt and the words "without a unit (degrees are likely)", and the number in the new column `stage_tilt_stored`.
`stage_tilt_deg` stays blank.

**What to do.** Check in earlier results whether a Hitachi sample was tilted (`StagePositionT` in `metadata_long.csv`) before you quote lengths along its surface.

### 291. SEmProc: the landing energy with tandem deceleration
**What changed.** The landing energy of a Zeiss picture was read only where the switch "Beam deceleration" was on. Newer headers have a second switch, for tandem deceleration; with that one, the
accelerating voltage stood alone in the methods text although the electrons met the sample with less energy.

**What you see.** `landing_energy_kv` also where the second switch is on. No public picture with a deceleration was found, so this was tested on made-up
headers only; in 273 public headers without one the two values are equal, and nothing changes.

**What to do.** If you use tandem deceleration, run `catalog` and `report` again and compare the landing energy with the information bar of a picture.

### 292. SEmProc: colours in the data bar do not refuse a picture

**What changed.** The microscope software can draw a green scale line or a coloured logo into its data bar, and then saves the whole picture in colour. SEmProc refused such a picture with `a colour image: N of M pixels are not grey` and advised to use the file "as the microscope software wrote it", which it was (known issue 416). Now it is read when every coloured pixel lies in the rows of an opaque data bar that SEmProc finds. The coloured pixels get their luminance; red, green and blue are equal in all others, so no value of the micrograph changes. One coloured pixel above the bar still refuses the picture.

**What you see.** The picture is in all tables, with a note in `catalog/reader_notes.csv` that gives the number of coloured pixels and the first row of the data bar.

**What to do.** Run `--steps all` over a folder with such failed items.

### 293. SEmProc: a hole of zeros in a picture file is named

**What changed.** A copy that was stopped, or a bad part of a disk, can leave a part of a file as zeros while its length and its header are right. Such a picture was `ok` without a word (known issue 417). `catalog` now names a part of the file that is zero when it begins and ends at a multiple of 4,096 bytes and has other values on both sides. Black areas of a picture do not end at such places: there was no such part in 2,831 public pictures. Of 400 public pictures into which a hole of 65,536 bytes was put at a random block, 373 were named.

**What you see.** A `WARNING` with the place and the length of the hole. The picture is still converted and measured.

**What to do.** Compare the file with the original, for example by its SHA-256. Zeros up to the end of the file: entry 370. Not named are a hole beside pixels that are zero themselves, and a hole that is exactly a number of whole rows of the picture. vEmProc does not look for holes.

### 294. vEmProc `mrc`: a voxel size that is the number of voxels is named

**What changed.** A public tomogram of 128 x 128 x 128 voxels of a nanoparticle says in its header that a voxel is 128 nm long, which makes the volume 16 µm wide: the program that wrote it has probably put the size of the grid in the place of the voxel size. `mrc` listed 128 nm without a word (known issue 418). Now a text in `voxel_size_note` names a header whose voxel size, in nanometres or in Angstrom, is the number of voxels on all three axes.

**What you see.** The text and a `WARNING`, for one of 390 public headers. The size is listed as it is stored.

**What to do.** Take the voxel size from the description of the data, not from this header.

### 295. SEmProc: a Zeiss probe current below 1 pA is not given

**What changed.** All eight public pictures of one microscope hold a probe current of `0.1 pA`, with an aperture of 60 µm. The manual of this model names 3 pA as the smallest probe current, so the value was not measured. SEmProc listed it as 1e-13 A and the methods text named it (known issue 419). Now `probe_current_a` is empty below 1 pA, as it is for `0.0 pA` and `200.0 nA` (entry 288).

**What you see.** An empty `probe_current_a`, the reason `placeholder:ap_iprobe` in `missing_fields.csv`, and no probe current in the methods text.

**What to do.** Remove a probe current below 1 pA from a methods text that you have used.

### 296. SEmProc: the drawn scale is looked for in the data bar alone

**What changed.** SmartSEM can leave rows of the picture below its data bar. SEmProc searched them for the drawn scale, too. A shape like a scale there made two, and with two none is measured; if the scale itself was not found, the shape would have been taken for it (known issue 420). Now the search ends with the last row of the bar.

**What you see.** Of 666 public Zeiss pictures, 520 are compared with their drawn scale, 508 before. All 12 new ones agree with the pixel size; no other result changed.

**What to do.** Nothing. After `--steps catalog` the columns `drawn_scale_px`, `drawn_scale_um` and `drawn_scale_check` are filled for more pictures.

### 297. vEmProc: the class table counts the objects of the file

**What changed.** The table counted identifiers in the elements `GUID`, `ChildGUID` and `ParentGUID` of the index. These are references: many are to objects that were deleted from the session, and many objects of the file have none. Identifiers that are not 32 digits long were not counted at all (known issue 421). Now each object is counted by its own identifier, the attribute `GUID`.

**What you see.** Of 25 public sessions and object files, 16 had a wrong number of images, ROIs or multi-ROIs in this table. One listed 13 images where the file holds 1, another 2 where it holds 43, and several object files had an empty table. The new numbers equal the objects that an XML parser finds. Classes such as `CxvLookupTable` and `CxvArrayDouble` have higher numbers than before, because their objects are seldom referred to. The first line on the screen gave a number of XML elements as "objects with data records", 0 for some files that hold an image; it now gives the number of data records, where the file declares it.

**What to do.** If you used numbers from `session_index_classes.csv`, run `--steps session-index` again. `session_index_objects.csv` and the tables of `session-read`, `morpho` and the other steps never used these counts and do not change.

### 298. vEmProc: a file with nothing that can be read is named

**What changed.** vEmProc reads three kinds of objects of a Dragonfly file: images (`CxvChannel`), ROIs (`CxvVolume_ROI`) and multi-ROIs (`CxvLabeledMultiROI`). A file with none of them, such as the exported vector field of an orientation analysis, gave empty tables, and the step ended with "ok" and no reason (known issue 422). Now both steps print a `WARNING` that names the classes in the file.

**What you see.** For example: `WARNING: the file holds no image, ROI or multi-ROI, the only objects that are read here; it holds CxvVectorField: nothing was decoded`. The step still ends with "ok", because nothing in the file is damaged. Files with at least one of the three kinds give the same output as before.

**What to do.** Nothing. If you expected an image or a segmentation, export that object from Dragonfly.

### 299. SEmProc: the true reason for text files of another form

**What changed.** The transmission microscope Hitachi HF5000 writes a text file beside each picture that begins with `[SemImageFile]`, like that of a Hitachi scanning electron microscope, but with other keys and units. SEmProc does not read this form. Up to 1.4.2 it said that the text file names no image, which is not so: it names it in the key `File name` (known issue 423). Now the message says that the form is another one and is not read, and names the instrument.

**What you see.** `WARNING: 6 image(s) left out, because the text file with their name has a form that is not read`, and the reason for each file in `errors.csv`. The files are left out as before; the text files keep the kind `hitachi_sidecar_orphan`.

**What to do.** Nothing. The text file holds the magnification and a `PixelSize`; its unit was not compared with a second source, so check it with the scale bar before you use it elsewhere.

### 320. SEmProc: micrographs that were not converted are named

**What changed.** `render` and `analyse` work on what `convert` made. A micrograph that was added after `convert` had run, or that a stopped `convert` had not reached, was missing from every result when these steps were run without `convert`: the screen said `1 of 1`, `summary.md` said `Errors and warnings: none`, and the exit code was 0 (known issue 463). It is an error now.

**What you see.** `render: ERROR: 1 micrograph(s) of the catalogue are not converted, so this step left them out`, and `1 of 2 rendered`. `report` names in the same way the micrographs that a step has not seen that was run earlier; a step that was never run is not looked at.

**What to do.** Run `convert` and the steps after it, or all steps. To see whether an earlier output folder lacks something, compare the number of rows with status `ok` in `catalog/micrographs.csv` with the first lines of `report/summary.md`, or run all steps (since the change of entry 333, `report` alone refuses a catalogue of an earlier version).

### 321. SEmProc: text files of equal copies that say different things are named

**What changed.** Two byte-identical Hitachi pictures count as one micrograph, and the text file of the first is used. When the text files gave different sizes, SEmProc refused the pixel size; when they named another sample, voltage or date, the second was dropped without a message (known issue 465).

**What you see.** `WARNING: 1 image(s) with equal copies whose text files say different things`, and in `errors.csv` each key with both values and both files. `ImageName` and `Directory`, which differ in every renamed or moved copy, are not compared. The first text file is used as before.

**What to do.** One picture cannot show two samples: look which text file belongs to it, and take the other one out of the source folder.

### 322. SEmProc: a report that would describe another run is an error

**What changed.** `METHODS_sem.md` is made from the present catalogue. After a change of `databar.method`, `--steps catalog,report` wrote that the rows of the information bar "were excluded" from pictures and measured values that still held them. After a correction of a Hitachi text file, `--steps catalog,render,analyse,report` left the former sample name and voltage in the OME-TIFF without a message (known issue 464). `report` compares both now.

**What you see.** `another data bar: catalog/micrographs.csv has 200 rows without it, and the picture shows 256 rows`, or `its text file was changed after the conversion`; exit code 1 of `report`, and a `WARNING` of `render` and `analyse` for the second case. For a `conversion.csv` of 1.4.2 or earlier the text files cannot be compared, and nothing is said.

**What to do.** Run all steps after a change of the settings or of a text file.

### 323. SEmProc: pictures that were stored as JPEG are named in the results

**What changed.** A JPEG does not hold the grey values of the detector: noise measured from it is too low (a made-up picture with noise 12 gave 11.9 from the TIFF and 0.7 from a JPEG of quality 30). Only `reader_notes.csv`, the column `source_format` and the OME-TIFF said that a picture was a JPEG, and the methods text said "converted losslessly" (known issue 466). For a TIFF that holds its picture as JPEG, as some converters write it, nothing said so. A TIFF with JPEG 2000, JPEG XR, JPEG XL, WebP or LERC inside can have loss as well, and the file does not say whether it has: it gets a warning.

**What you see.** In the methods text, for example `2 of the micrographs were stored as JPEG before they were converted, so the grey values are not exactly those of the detector`; in `summary.md` the row `stored as JPEG, with loss`; `TIFF with JPEG` in `source_format`; `WARNING: 1 TIFF(s) stored with a compression that can lose grey values`. The conversion itself is the same.

**What to do.** Do not compare noise or sharpness between JPEG and TIFF pictures. Save as TIFF at the microscope where you can.

### 324. SEmProc: a TIFF marked as turned or mirrored is named

**What changed.** Image programs can mark a TIFF as turned or mirrored (tag `Orientation`) and leave the pixels as they are. A viewer then shows the picture turned; SEmProc converted the stored pixels and dropped the mark without a message (known issue 468). It converts them as before and says so now. None of the public SEM TIFFs that were looked at has such a mark. A JPEG with such a mark is refused (since 1.5).

**What you see.** `WARNING: 1 TIFF(s) marked as turned or mirrored: a viewer shows them in another position than the converted files`.

**What to do.** Use the file as the microscope wrote it. Where that is lost, find out which position is right before you say anything about left and right.

### 325. SEmProc: pictures that are left out or damaged are named on the screen

**What changed.** Some files were left out, or were read although they are damaged, and only a table said so (known issue 467): a TIFF that cannot be opened, a SmartSEM file with several images, and a picture with a hole of zeros. A JPEG or BMP whose Hitachi text file is missing had the kind `other` and was named nowhere, and so was a SmartSEM TIFF with the ending `.jpg`, `.jpeg` or `.bmp`, although entry 264 says that such files are named.

**What you see.** For example `WARNING: 1 TIFF(s) left out, because they could not be opened (reasons in catalog/errors.csv): ...`, and `2 JPEG or BMP file(s) are not named by a Hitachi sidecar, so they are not read`. The exit code is the same as before.

**What to do.** Copy the text file of a Hitachi picture together with the picture. Give a SmartSEM TIFF its ending back.

### 326. vEmProc: the names of the labels are compared

**What changed.** The macro that runs in Dragonfly writes the name of each label into the manifest of the export. The step compared the voxels of a label image and not the names, so exchanged names were `identical` (known issue 469). A wrong name would put right volumes under a wrong class. Where the names lie in a session file is an assumption of the reader ([`SESSION_FORMAT.md`](emproc/vem/SESSION_FORMAT.md), section 7), and an export is the check that does not depend on it.

**What you see.** For each label image the number of names that were compared, or `DIFFERENT: the names of the labels differ: label 1 is 'nucleus' in the export and 'cell' in the session; the voxels are identical`. A label without a name on one side is not compared. No export with other names is known.

**What to do.** Run the step again if you use the names of labels. When names differ, trust neither before you have looked in Dragonfly.

### 327. vEmProc: an image or region without data is named in newer sessions, too

**What changed.** A region that is empty, or an image whose data are missing, has no data record in the session file. In sessions of the older forms (ORSD, ORSZ) such an object is listed, in the newer form (CAIFZ) it was in no table and no message (known issue 470). It is listed in both now. The hidden undo buffers of Dragonfly, which are often empty, stay out: apart from them, no object without data was found in three public sessions of the newer form.

**What you see.** A region without voxels has a row with 0 voxels in `session_objects_<tag>.csv` and in `morphometrics.csv`. An image without data is a failed check of `session-read`, exit code 1.

**What to do.** For an image without data, open the session in Dragonfly and look whether the image is there.

### 328. vEmProc: a stack of volumes is named

**What changed.** An MRC file can hold several volumes one behind the other (space group 401 to 630 of the MRC2014 standard). It was listed as one volume, so its depth looked several times too large (known issue 471).

**What you see.** `the header calls the file a stack of volumes (space group 401): 32 sections are 4 volumes of 8 slices, not one volume`. None of the public files that were looked at is such a stack; averages of small parts of tomograms can be.

**What to do.** Take the number of slices per volume from the message when you compute a depth.

### 329. vEmProc: a repeated export does not keep files with a former voxel size

**What changed.** The macro left every TIFF that was already in the folder. When the voxel size was corrected in Dragonfly and the macro run again, the TIFFs kept the former size, the manifest got the new one, and `export-compare`, which looked at the manifest only, called them `identical` (known issue 484). A second run also emptied the voxel counts of the first one, so a mismatch that had been found was no longer told, and a second run that was stopped lost the rows of the objects it had not reached. The macro now leaves a file only when the manifest of the run before has the same object with the same grid, voxel size, label names and number of voxels of every label, and, for an image, when the file holds the same values. A change that keeps the number of voxels of every label, such as an object that was moved, is not seen: export into a new folder after painting. `export-compare` compares the size inside the TIFF, too.

**What you see.** In the console of Dragonfly, `written again, because the manifest does not say that the file holds the object as it is now`. In `export-compare`, for a folder of an earlier version, `DIFFERENT: the TIFF says [10.0, 10.0, 20.0] nm and the manifest [5.0, 5.0, 6.0] nm for a voxel`.

**What to do.** If you ran the macro twice into one folder and changed the voxel size in between, do not measure in these TIFFs: export again into a new folder with the new macro (`python -m improc templates dragonfly-macro --out <folder>`).

### 330. vEmProc: one annotated slice, and every second one, are listed

**What changed.** The step lists label images that hold only a few single slices, such as the slices that were painted to train a model. An image with labels on exactly one slice, or on every second slice, was in no table and in no message (known issue 485): one slice fills all of its own range. Both are listed now. A label image with gaps that fills half or more of its slices, some of which touch, is still not taken for annotated slices, and is named now. So is one with labels on two neighbouring slices only.

**What you see.** More rows with the evidence `direct: sparse whole-slice labels`; `1 multi-ROI(s) with gaps along z fill 0.5 or more of their slices, and some of these touch`; a new row in the validation table.

**What to do.** Run `traced` again when you count annotated slices.

### 331. vEmProc: Windows paths are taken apart on every system

**What changed.** The sidecar of a true-Z volume holds paths of the microscope PC. On Linux and macOS a path with `\` was not taken apart: `source_dir` was empty, and `src1` and `src2` of `noise_vs_blend.csv` held the whole path with the names of its folders (known issue 486). `PROVENANCE.md` did not name `truez/` among the outputs with folder names. And the step accepts a slice spacing of the MRC header that is smaller by one step in the number of slices, because some programs write it; in a volume of 20 slices this can hide a wrong size of 5 %. It is accepted as before, with a `WARNING` when it is more than 1 %.

**What you see.** File names only in `src1` and `src2`; `WARNING: the spacing of the MRC header is 5.0% smaller than that of the sidecar`.

**What to do.** If you shared a `noise_vs_blend.csv` that was made on Linux or macOS, check it for folder names.

### 332. vEmProc: size and date are those of the file that was read

**What changed.** `mrc` took `GiB` and `modified` from the table of the step `inventory`. When a volume was replaced after that and `mrc` was run alone, the former size and date stood beside the grid of the new file, without a message (known issue 487). They are read from the file now.

**What you see.** `WARNING: 1 file(s) have another size than when the step inventory ran, so files can have been added as well`.

**What to do.** Run `inventory` again after files were replaced or added.

### 333. SEmProc: a catalogue made with other settings is refused

**What changed.** `sources`, `exclude_globs` and the settings of the sections `catalog` and `databar` take effect in the step `catalog` only. When one was changed and only the later steps were run, they used the former catalogue without a word (known issue 490): `on_calibration_mismatch: pixel_size` had no effect although the message had asked for it, with another source folder and the same `work_dir` the pictures were those of the former folder, and `report/run_info.json` named the new settings all the same. `catalog` now writes its settings to `catalog/settings.csv`, and the later steps refuse a catalogue that was made with others. They also refuse one without this table, of 1.4.2 or earlier (known issue 491): this version refuses pixel sizes that 1.4.1 used, and a scale bar with such a size was drawn again with the message `Errors and warnings: none`.

**What you see.** `error: the catalogue was made with other settings than this run has, and they take effect in the step catalog only: catalog.on_calibration_mismatch was "refuse", is "pixel_size". Nothing is made from it: run all steps again (--steps all)`, and exit code 1. The outputs of the run before are left as they are.

**What to do.** After the update run all steps once, with the source folders connected. If you changed a setting of `catalog` or `databar` before and did not run `catalog` again, do so and compare `catalog/micrographs.csv`.

### 334. SEmProc: the methods text counts pictures, copies and tilted micrographs as they are

**What changed.** The paragraph of a folder left out files that are copies of files in another folder, and nothing said so (known issue 492): a folder with two micrographs at 5 kV and two copies of others at 2 kV was "2 micrographs, 5 kV". The copies are named now, with the folder where they are described. An annotated file and its `_raw` file, or two files with equal pixels, are still two micrographs, because each is converted; the text now says how many different pictures they hold. Known issue 493: three pictures at 54 degrees were "1 micrograph" when two had no pixel size; a Zeiss picture with beam deceleration and no landing energy in its header was described with the accelerating voltage alone; a Hitachi picture with `TiltCompensation=0` kept the words "unless the microscope corrected the tilt"; `Vacuum=High` and `Vacuum=Low` were "vacuum not recorded"; the time per pixel "at most" was worked out from a rounded cycle time and could be 5 % too low; and `summary.md` counted a pixel size that was accepted against the drawn scale under the wrong heading.

**What you see.** `7 micrographs were recorded (files; they hold 4 different pictures, because an annotated file and its raw file, or files with equal pixels, show the same one)`; `Not described here: 2 more micrograph files of this folder, each a byte-identical copy of a file described with source 0, folder ...`; `beam deceleration on for 1 micrograph (landing energy not known)`.

**What to do.** If you took the number of micrographs, a voltage range or a tilt from `METHODS_sem.md`, run all steps again and compare.

### 335. SEmProc: pictures and rows that a step passed over are named

**What changed.** Four cases ended with exit code 0 and without a word. `render` and `analyse`, run after a `convert` that had failed for one of three pictures, said "2 of 2" (known issue 494); they say "2 of 3" and name it. After a source was removed, its measured values stayed in `image_quality.csv` until `analyse` ran again, and `summary.md` counted them (known issue 495); `report` calls that an error, as it does for an OME-TIFF or a scale bar, and also a data bar that the OME-TIFF does not know. A JPEG or BMP with the name of a TIFF that has a text file was called "a copy in another format" without a look at it (known issue 496); the grey values are compared now, and a picture that differs in size or in grey values is named as left out. And files with equal pixels whose headers name different samples get a warning, as byte-identical ones do.

**What you see.** `render: ERROR: convert failed for 1 micrograph(s), so this step left them out`; `analyse/image_quality.csv has a row of an earlier run for a picture that is not in catalog/micrographs.csv`; `left out (no OME-TIFF, no picture): its grey values are not those of a.tif (correlation 0.31)`; `2 files hold equal pixels under different samples in their metadata`.

**What to do.** Give a picture that was left out its own text file or name. Of two samples with one picture, find out which is right.

### 336. vEmProc: the file of a renamed object does not stay beside the new one

**What changed.** The macro names a TIFF by the place of the object in the list, its title and its identifier. When an object was renamed, or another one was loaded or removed before it, the next export into the same folder wrote a file with a new name, and the former one stayed beside it, perhaps with a former voxel size (known issue 497). The manifest listed only the new one. The macro now moves the former file into the folder `_superseded/`, with the time in its name. Files with the names of the macro that belong to no object of the run, as after an export in parts, are left and named in the log.

**What you see.** In `export_log.txt`: `1 file(s) of an earlier run hold objects of this run under another name; they are now in _superseded/: ...`, or `WARNING: 2 TIFF(s) in the folder are in no row of export_manifest.csv: this run could not tell that they hold an object as it is now. Look what they are before you use them: ...`.

**What to do.** In folders into which you exported more than once, use only the files that `export_manifest.csv` lists. The corrected macro takes effect after you copy it into Dragonfly again.

### 337. vEmProc: the build number of a session has all its digits

**What changed.** Newer Dragonfly programs write a build number of five digits. The first was left out, so 12473 stood as 2473 on the screen and in the column `format` of `versions` (known issue 498). It was read from public files of two depositors. Nothing else depends on this number.

**What you see.** The full number. Numbers of four digits are as before.

**What to do.** Nothing. If you wrote such a number into a methods text, correct it.

### 338. vEmProc: the warnings count every object and every region

**What changed.** A class with more objects than `morpho.max_objects` has one row for the class and none for its objects. The two warnings, on objects cut by the border and on objects too small for a comparable area, looked at the rows only. So 300 vesicles below 113 voxels, 50 of them cut, passed without a word (known issue 499). The warnings count these objects now, and a line names such classes. The warning on voxels that are no cubes looked at the regions only when no label image was measured; it now looks at everything that is measured. A region of `object_roi_prefixes` in several pieces counts as one object. The size of the error in the warning was given as 22 to 28 %; measured on spheres it is 10 % at 10 x 10 x 16 nm, 21 % at 10 x 10 x 50 nm and 24 % at 4 x 7 x 31 nm. The numbers in the tables are the same.

Two notes were made complete (known issues 499 and 500). When the volumes that a session stores differ from the decoded ones and no common factor can be shown, as with a single label, `session-read` and `morpho` now say that the voxel size may have been another one, and give the ratio. And a region or label image that does not lie on the grid of an image, for example after cropping in Dragonfly, is named, because `z_first` and `z_last` count from its own first slice.

**What you see.** `WARNING: 51 of 301 single objects touch the border ...`, `1 class(es) hold more objects than morpho.max_objects (200), so their objects have no rows of their own and are only counted: 'vesicle' (300)`, and `WARNING: 1 object(s) lie on a grid of their own, not on that of an image ...`.

**What to do.** Run `morpho` again on sessions with classes above `max_objects`, and read the warnings before you compare areas or count whole objects. Do not compare slice numbers of a cropped region with those of the image.

### 339. vEmProc: four small numbers and notes

**What changed.** Four small faults (known issue 501). `traced`: an object that reaches the last pixel of a slice and the first of the next, such as resin around a cell, was counted as different from its undo buffer, so `final object identical to undo-buffer outline on traced slices` was too low (0 of 4 where 4 of 4 are the same). `inventory`: the line `ALL ROOTS, unique by name+size` counted a file again for every link to it, and could be larger than `ALL ROOTS`. `mrc`: an image stack with the ending `.mrcs` whose header counts it as one volume had no note that its Z value is no distance. `python -m improc provenance --explain` did not name `step_status`, nor say that the text file of a Hitachi micrograph enters `conversion_id`.

**What you see.** The corrected count and line, and `an image stack by its ending: Z counts the images, its value is no distance` in `voxel_size_note`.

**What to do.** Nothing. Run `traced` again if you quoted that count.

### 360. SEmProc: file names exchanged after the conversion are named

**What changed.** The identifier of a micrograph is made from its content, so it goes with the picture when the file gets another name. When files were renamed after a first run and the steps were repeated without `convert`, `catalog/micrographs.csv` had the new names and `convert/conversion.csv` kept the former ones, without a word (known issue 504). After an exchange, for example because WT.tif and KO.tif had been mixed up, each of the two pictures stood under the name of the other one in that table. The pictures, their pixel sizes and the other tables were right.

**What you see.** `catalog: WARNING: convert/conversion.csv lists 2 micrograph(s) under a former file name ... Run all steps again`, and in `catalog/errors.csv` and `report/summary.md` the former and the present name of each. `report` ends with exit code 1 when the former name now belongs to another micrograph; a plain new name is a warning. A further copy of a file, while the former name still holds it, is neither.

**What to do.** If you ever renamed source files and then repeated only some steps, run all steps again, and check lists that you made from `conversion.csv`.

### 361. SEmProc: a refused step leaves the outputs of the run before as they were

**What changed.** A step that is refused before it does anything, because the catalogue was made with other settings (entry 333) or because `inventory` had not finished (known issue 305), left a mark in its folder that its last run did not finish. The outputs of the run before were whole and unchanged, but `python -m improc verify` ended with 1 for them, and `report` called them perhaps cut short (known issue 505). The mark is taken away again. One that was there before stays.

The comparison of the settings no longer refuses a catalogue when the patterns of `exclude_globs` stand in another order, when a source folder is reached through a link, or, on Windows, when its path is written with other capital letters (simulated, not run on Windows). A source folder that was moved is still refused, and so is a link that leads to another folder now.

**What you see.** After a refusal, `verify` and `report` say the same as before it.

**What to do.** Nothing. If a trial version of 1.5 left such a mark, run the step again.

### 362. vEmProc: an export in parts, and one with thousands of labels, keep the manifest

**What changed.** Two faults of `export_manifest.csv`, the table that says what each exported file holds (known issue 506).

- An export in parts into one folder, one kind of object or one title at a time, deleted the rows of the parts before. The number of voxels, the names of the labels and a difference in the counts that a part had found were gone, and `export-compare` left those files out. A file of an earlier part now keeps its row when its object is still in the session and has not changed since, with the status `skipped (file exists)`. An object that could not be exported keeps its row with `ERROR` until a later run exports it.
- In a session with some thousand labels the names of all labels make a cell of more than 131072 characters, which Python does not read by default. The macro then took the manifest for missing: a second run wrote every file again with an untrue reason, and when it was stopped, the rows of the files that it had not reached were lost. Such cells are read now.

**What you see.** After the last part, a manifest that lists the files of all parts, and `export finished: ... 1 voxel-count mismatch(es)` also when an earlier part found it.

**What to do.** Copy the new macro into Dragonfly. If you exported in parts before, run the export once without filters into a new folder.

### 363. vEmProc: a region without a grey level of its own does not fail a right session

**What changed.** One layout control compares the grey values inside and outside a region, as read and with x and y exchanged. Since the change of known issue 322 an exchanged order that fits better fails only when it does so by more than chance, and chance was taken as 0.05 standard deviations of the image. That is right for large regions in plain noise only. In made-up right sessions with regions of 91 to 17000 voxels that have no grey level of their own, up to 17 of 20 failed (known issue 507). The limit is now measured: the contrast that the same outline has at all other places of the image plane. Four times its standard deviation counts as chance. None of 180 right sessions failed then.

Where a region alone does not decide, up to 100 regions of the image are judged together as one region, in a row of its own. This is for an image of many like cells: read in the wrong order, one cell stands out no more than any other place does. In made-up sessions of 3 to 57 regions with x and y exchanged, which stood out by 1 to 6 standard deviations of the texture, all 72 were found, and 5 of 12 where the image also had a strong gradient. A wrong order of regions without a grey level of their own cannot be found by this control. The control on the image itself is as before.

With several images on one grid the control uses the first in the file; the row now names it.

**What you see.** Rows `not applicable` with `not decisive` instead of `[FAIL]`, `1419 voxels, in image 'day 0'` in the note, and perhaps a row `57 ROIs together: grey level inside minus outside, assumed vs swapped`.

**What to do.** If you set `session_read.controls: report` because of such failures, you can remove it.

### 364. SEmProc: pairs, sentences and one side tool

**What changed.** Six smaller faults (known issue 508).

- An annotated file and its `_raw` file were no pair any more when the annotated file had also been copied into a folder that sorts earlier, for example `best`. `twins.csv` was empty and the summary counted no pair. The pair is found now, and named once.
- Hitachi tabletop microscopes (TM3000, TM4000) have modes and no high vacuum. A file with `Vacuum=High` was described as taken in high vacuum, and `Vacuum=1` as a chamber pressure of 1 Pa, below the range of these models. The table and the text now give the setting as it is: `setting High (pressure not recorded)`. An empty entry of such a model gives no vacuum mode. That these entries are names of settings is a likely reading; no document of the maker about them was found.
- A micrograph with the tilt correction of the microscope and without a pixel size was described as plainly tilted, with the advice that lengths along the surface are longer than they measure. The correction has put that right.
- A copy of a picture that could not be read was "described with" the folder of that picture, which has no paragraph. The text now counts, for each folder, the files that could not be read as micrographs.
- A picture with the name of a micrograph in another format is taken for its copy when the grey values of both rise and fall together. Two recordings of one place, taken one after the other, can be as alike as that. `catalog` now names the pictures that it left out for this reason.
- `python -m emproc.sem.tools.calibration_agreement` counted one file of each pair, the one with the smaller identifier. When only the other one contradicted itself, because it had been cropped, the verdict was `AGREE`. A file with another outcome than its twin counts now.

**What you see.** `catalog: 2 picture(s) left out as copies in another format of the micrograph of the same name (...): a.jpg, b.jpg`, and the texts above.

**What to do.** Look at the pictures that `catalog` names there. Read the methods paragraphs of folders with tabletop micrographs again before you use them.

### 365. vEmProc: files that may not be opened are no copies, and five small ones

**What changed.** Six faults (known issue 540).

- `versions`: session files of one name and size that may not be opened, as in folders of other persons, counted as copies of each other. They have a row each now, with `UNREADABLE`, and stand in `versions_errors.csv`; a `WARNING` says that it is not known whether they are copies.
- `inventory` listed such files as readable and ended ok, although its description promises a failure. On Windows this is still not found out.
- A link with another name than its file counted as one more version, and as one more file in `ALL ROOTS, unique by name+size`.
- `morpho` with `compare_session`: the row of the labels that were not compared left out labels without a name.
- `truez` named a change of the field of view at the right edge only, not at the other three. The region that is measured was right.
- `export-compare` called a flipped image with NaN values `unexplained` and not, for example, `flip y`.

**What you see.** The rows and messages above.

**What to do.** Before you delete a "copy" because of an earlier `session_history.csv`, look at the column `magic`: `UNREADABLE` means that the content was never compared.

### 366. vEmProc: edges, shading and scan lines do not decide the order of x and y

**What changed.** `session-read` tests whether the regions and label images fit the image better when x and y are exchanged, and fails if they do. Exchanged, a row becomes a column. Right sessions failed when a whole strip of the image was brighter or darker than the rest (known issue 541):

- a region along the lower edge, and resin or the black padding of an aligned stack at the right edge;
- two label classes of like grey value, and shading from left to right;
- an empty slice with scan lines in the middle of the volume.

The control now looks at the image a second time, without the median of each row and column. It does not fail when most of the advantage of the exchanged order goes with them. The other way round, it fails when only an edge or shading hides that the exchanged order fits better.

In made-up sessions, 0 of 360 right ones without decisive regions failed, and 120 of 120 with exchanged regions did. The readers of the file did not change.

**What you see.** Rows `not applicable` with `the swapped order fits better only because whole rows or columns of the image differ`.

**What to do.** Nothing for results: no voxel, volume or voxel size was wrong. A session that ended with exit code 1 only for such a control can be read again.

### 367. SEmProc: files of two versions, left out pictures and three small faults

**What changed.** Six faults (known issue 542).

- After an update, `--steps catalog,report` accepted the OME-TIFFs, pictures and measured values of the earlier version, and the methods text said that the new version had made them. `convert`, `render` and `analyse` now write their version to `made_by.csv`. `report` names files of another version in the methods text and ends with 1.
- The methods text did not count pictures that `catalog` leaves out, for example because their text file names another image, or a SmartSEM TIFF with several images. In one public set these were 6 of 58.
- A picture whose text files were mixed up was read in place of its byte-identical copy with the right text file, and both were lost. The right copy is read now, and a `WARNING` names the other.
- A pixel size that contradicts the field width and also the scale drawn into the picture was counted only for the second (version after 1.4.2 only).
- The sentence on tilt correction gives the angles that are known when one of them is not.
- The same `sidecar_encodings` in another order made the later steps refuse the catalogue (version after 1.4.2 only). `report` called its warnings errors on the screen. It now also ends with 1 when the OME-TIFF names the region of a data bar and the catalogue was made without the search for bars.

**What you see.** The files, rows and sentences above.

**What to do.** After an update, run `--steps all`. In a methods text that you took from an earlier version, compare the number of micrographs with your folder.

### 368. SEmProc: pictures without a text file are named, and a control that decides nothing says so

**What changed.** Five points (known issue 544).

- The methods text of SEmProc did not name TIFF, JPEG and BMP files beside the described micrographs that have no metadata of a microscope and no text file. Perhaps a text file was lost. A sentence counts them now. PNG exports of Hitachi pictures and the `._` files that macOS writes on some drives are not counted (versions after 1.4.2 counted them as not described).
- `report` compares the versions that made the OME-TIFFs, pictures and measured values with the version that made the catalogue, and the methods text names that one. Before, it took the version that ran `report`.
- `session-read` gives a `WARNING` when it looked at regions or a label image and none decided whether x and y are in the right order, although the image did.
- `session-read` also compares the outlines of the regions in both orders: read in the wrong one, a region falls into thin strips. This finds an exchange of x and y for layers across the image, too, which have no grey value of their own once the median of each row is taken away. In made-up sessions with such layers, 180 of 180 exchanged ones failed and 0 of 180 right ones.
- The second look of `session-read`, without the lines and edges of an image, takes at most 32 slices. It could be slow for large volumes (version after 1.4.2 only).

**What you see.** The sentence `N further picture files of this folder have no metadata of a microscope and no text file`, and the `WARNING`.

**What to do.** Look for lost text files when the sentence counts pictures that you took as micrographs.

### 369. A session whose order of x and y cannot be tested does not end with ok

**What changed.** `session-read` tests on the picture whether x and y are read in the right order. In some sessions nothing shows it clearly enough: the image has as many columns as rows, there is no image, every control fits both orders, or the image is very noisy (known issue 692). The step ended with `ok` and a `WARNING`. It now ends as `NOT DECIDED`. When the image decides and no region or label image does, the step still ends with `ok`, with a `WARNING`.

**What you see.** `NOT DECIDED` in the summary and exit code 1. All tables and exports are written as before. The rows `not applicable` of `reader_validation_<tag>.csv` say why no control decided.

**What to do.** Export one object from Dragonfly and compare it (step `export-compare`). When it is equal, set `session_read.controls: report`, and the step ends with `ok` and the `WARNING`. With `report` a control that fails is counted only, so read the table.

### 370. half-written pictures, patterns that fit nothing, and a folder that 1.4.2 used in between

**What changed.** A picture whose end is zeros from a block of 4,096 bytes on is named (known issue 660). So is a pattern of `exclude_globs` that fits no file (known issue 663). A table of `catalog`, `convert` or `analyse` that 1.4.2 wrote into a folder of this version is known as such (known issue 619).

**What you see.** A row in `errors.csv` with the byte at which the zeros begin. `WARNING: ... pattern(s) of exclude_globs fit no file`.

**What to do.** Compare a picture that is named with the original. Use one version for one work folder.

### 371. The order of x and y is tested more strictly

**What changed.** A control of a region must be above what noise gives, and the outlines are always compared (known issue 661). Black padding on two sides of a stack fails no session (known issue 662).

**What you see.** The `WARNING` that only the image was tested comes also when no region could be tested. `morpho`, `traced` and `mesh` say in one `WARNING` when no control of the last `session-read` showed the order, or a check failed (known issue 664). `versions` names a `damaged_marker` that fits nothing.

**What to do.** Compare one object with an export from Dragonfly when a `WARNING` comes (entry 369).

### 372. An empty source folder, tables saved again, and padded stacks

**What changed.** SEmProc: a source folder without a file or one that cannot be read, is an error, and nothing is moved to `_superseded/` in such a run (known issue 677). A table that a spreadsheet program saved as "CSV UTF-8" is read, and the report says so when a cell was changed; one with `;` between its columns is refused (known issue 682). vEmProc `session-read`: padding does not count in the controls of regions, and the outlines of regions can decide the order of x and y (known issue 675).

**What you see.** `catalog: ERROR: ...: this source folder holds no file`. The row `outlines of the regions and labels` in `reader_validation_<tag>.csv`, with a `WARNING` that the image itself was not tested.

**What to do.** Connect the disk and run all steps again. Look at tables in a copy.

# From 1.4.1 to 1.4.2

Less memory for `lmproc.qc intensity-metrics`, and messages where there were none or where they were wrong. No image that 1.4.1 converted rightly, no pixel size, scale bar, measured value
or file name changes, no setting was added, removed or renamed, and the environment is the one of 1.4.1. Outputs of 1.4.1 are taken as done.
Only in an archive of 1.2.0 or earlier, images can be made again one run earlier than with 1.4.1 (entry 167), and a long `.oir` that was held for a copy of an incomplete one is converted now (entry 169). A `.czi` or `.lsm` that lost bytes among its pixels is refused now (entry 210).

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 160 | `lmproc.qc` `intensity-metrics` | [One plane at a time in memory](#160-lmprocqc-intensity-metrics-one-plane-at-a-time-in-memory) | | | the same numbers |
| 161 | LmProc `convert`, `render` and the steps after them | [Files that cannot be read are named](#161-lmproc-files-that-cannot-be-read-are-named) | | | new `WARNING` lines; a longer `range_source` where the number of bits is not known |
| 162 | LmProc `catalog`, `convert` | [Copies are found although `content_hashes.csv` cannot be written](#162-lmproc-catalog-copies-are-found-although-content_hashescsv-cannot-be-written) | | | a copy that was converted beside its original is a duplicate |
| 163 | LmProc | [Words of messages, and `crosscheck_lif`](#163-lmproc-words-of-messages-and-crosscheck_lif) | 1 → 2 with `crosscheck_lif` without Java or Bio-Formats | | other texts in `run.log` and in columns with a reason |
| 164 | SEmProc | [`errors.csv` first, and steps that failed in `summary.md`](#164-semproc-errorscsv-first-and-steps-that-failed-in-summarymd) | | | more lines in `errors.csv` and `summary.md` |
| 165 | LmProc and SEmProc `report` | [Methods texts](#165-methods-texts-of-lmproc-and-semproc) | | | more sentences |
| 166 | vEmProc `session-index` | [A box that is no whole number of voxels is named](#166-vemproc-session-index-a-box-that-is-no-whole-number-of-voxels-is-named) | | | a new `WARNING` |
| 167 | LmProc `convert` | [An archive of 1.2.0 or earlier: all questions in the first run](#167-lmproc-convert-an-archive-of-120-or-earlier-all-questions-in-the-first-run) | 0 → 1 in the first run when such an image cannot be converted again | | images that 1.4.1 made again in the second run are made again in the first |
| 168 | LmProc `catalog` | [Copies with another pixel size are named](#168-lmproc-catalog-copies-with-another-pixel-size-are-named) | | | a new `WARNING`, and its text in `duplicate_check` |
| 169 | LmProc `catalog`, `convert` | [Long `.oir` recordings are compared with all their files](#169-long-oir-recordings-are-compared-with-all-their-files) | | one more image, with names of its own, for a recording that was held for a copy | the whole recording is converted |
| 210 | LmProc `convert`, `check_sources` | [A `.czi` or `.lsm` that lost bytes among its pixels is refused](#210-a-czi-or-lsm-that-lost-bytes-among-its-pixels-is-refused) | 0 → 1 for such a file | | no image is made of it, and one that an earlier version made is set aside |
| 211 | LmProc `catalog` | [Images filed under the name of another folder are named](#211-lmproc-catalog-images-filed-under-the-name-of-another-folder-are-named) | | | a new `WARNING` |

### 160. `lmproc.qc intensity-metrics`: one plane at a time in memory

Known issue 259.

- What you see: the step needs a fraction of the memory. In a test with 5 channels of 45 planes, 1,900 x 1,900 pixels, 16 bits, and one worker it took 0.23 to 0.30 GB, where 1.4.1 took 3.1 to 6.4 GB. An
  image that can need more than 1 GB is named before it is read, with the need: "`<image>`: X x Y pixels, N channel(s): needs up to about G GB of memory". If the run ends after such a line without a message, use fewer `--workers`.
- The numbers are the same, to the last digit: 4,400 random images gave the same result in both versions (about 7 % of them the same refusal). To repeat it: [tools/compare_intensity_metrics.py](../tools/compare_intensity_metrics.py) says how.
- What to do: nothing. Tables of 1.4.1 stay as they are.

### 161. LmProc: files that cannot be read are named

Known issues 260 and 262. `run.log` has a `WARNING` for each of the first four now:

- A source file is in its place and cannot be read: whether it is still the file that was converted is not known, and its images are taken as they are, as before. Make the file readable and run the same steps once more.
- The conversion record of an image in the output folders that the catalogue does not hold cannot be read. Do not use the image before its source file was converted again.
- A run manifest of the output folder cannot be read, so records and images that somebody changed may not be found. If there is a copy of the manifest, put it back.
- PNGs of an earlier run cannot be read, so what they show is not known.
- `original_metadata.json` of a colour picture of more than 8 bits cannot be read: no line in `run.log`, but `range_source` in `display_ranges.csv` says that the number of bits is not known.

### 162. LmProc `catalog`: copies are found although `content_hashes.csv` cannot be written

Known issue 261. When the table is write-protected or open in another program, such as Excel, the files are compared all the same, and a `WARNING` names the table.
This holds for a table that can be read. One that is closed for reading, too, still stops a run over a finished output folder, as in 1.4.1: with `content_hashes.csv` nothing is run (exit code 2), with
`source_hashes.csv` `convert` and `render` end with a traceback and exit code 1. Give yourself the right to read it, or close the program that locks it, and run the same steps again.

- What you see: a file that is a copy of another one has the class `duplicate` in `catalog_files.csv`, where an earlier version, in this case only, converted it beside its original.
- What to do: close the table. If `run.log` of an earlier run has the words "cannot hash", run `catalog` again and look at `duplicates.csv`.

### 163. LmProc: words of messages, and `crosscheck_lif`

Known issue 263. Only for programs that read these texts:

- "ImProc refuses it" in place of "Bio-Formats cannot open it", for a file that Bio-Formats opens but reads wrongly; where the file is also cut short, its reason in `catalog_files.csv` no longer gives the words of ImProc as those of "Bio-Formats:".
- "none belongs to occurrence 2 of that name" in place of "for occurrence 1", for an image of a `.lif` that liffile does not have.
- The message for a path that is too long names one more way out: a short link to the whole folder.
- `python -m lmproc.tools.crosscheck_lif` without Java or Bio-Formats says so in one line and ends with exit code 2. It was a traceback, with exit code 1.

### 164. SEmProc: `errors.csv` first, and steps that failed in `summary.md`

Known issue 264.

- `errors.csv` is the first table that a step writes. When another table cannot be written, because it is open in another program, the step ends with `FAILED` as before, and `errors.csv` is the one of this run.
- `errors.csv` names every earlier file that must not be used, not only the first ten. The screen shows ten.
- `summary.md` lists each step of the run that ended with `FAILED`, with its error. When `catalog` itself cannot finish, no later step runs, `report` neither: `summary.md` is then still that of the earlier run, and only the screen and the
  exit code 1 show the failure.
- What to do: nothing, unless a run of an earlier version ended with exit code 1 while a table was open: run its steps again, with `catalog`.

### 165. Methods texts of LmProc and SEmProc

Known issue 266. If you copied a methods text into a document, compare it with the new one:

- LmProc `report`: a new note gives the number of images for which it was not checked whether the source file is complete, the possible reasons, and the columns of `conversion_log.csv` that hold the reason of each image.
- SEmProc `METHODS_sem.md`: a folder that holds only copies has a paragraph. When the stage was tilted by 1 degree or more, a sentence gives the tilt, and says that lengths along a surface that was tilted with the stage can be up to
  1/cos(tilt) times as long as they measure in the image. The pixel size is the same as before.

### 166. vEmProc `session-index`: a box that is no whole number of voxels is named

Known issue 268. `nx`, `ny` and `nz` in `session_index_objects.csv` are rounded, as before; a `WARNING` names the objects of which the box is more than 0.01 voxels from a whole number.

### 167. LmProc `convert`: an archive of 1.2.0 or earlier: all questions in the first run

Known issue 267. The records of these versions hold no SHA-256 of the OME-TIFF. The first run of a later version takes it from the manifest of the run that converted the image (entries 19 and 50). Up to 1.4.1 it then took the image as done without
the other questions of [From 1.4.0 to 1.4.1](#from-140-to-141) and earlier parts: times, projections, names and pixels that can be wrong. The next run asked them. The pixel size is no part of this fault: the first run compared it, too, and made an image with a wrong one again.

- What you see: `NOT ACCEPTED AS DONE` with the reason, and the image is made again, in the first run. Images without such a fault are `ACCEPTED AS DONE`, as before.
- What to do: if a version from 1.3.0 to 1.4.1 ran only once over an archive of 1.2.0 or earlier, run all steps once more.

### 168. LmProc `catalog`: copies with another pixel size are named

Known issue 269. Two files with the same pixels count as copies, also when they state different pixel sizes. One of them is converted, as before, with the size that it states.

- What you see: `WARNING <file> series N is not converted: same pixels, but another pixel size than <other file> series M, which is converted: X 0.17 um here, 0.76 um there`. The same text stands in `duplicate_check` of
  `catalog_series.csv` and in `duplicates.csv`.
- What to do: find out which size is right. When it is that of the file that was not converted, add the other file to `exclude_files` and run `--steps catalog,convert`, then the other steps. The images made of the file that is excluded now stay in the output folder: do not use them. For `.vsi` and `.oif` files with the relation
  `same-pixels-different-header` in `duplicates.csv` the sizes are not compared: look at them yourself if one of the files was calibrated again (after 1.4.2 they are compared: entry 233).

### 169. Long `.oir` recordings are compared with all their files

Known issue 265. An `.oir` that goes on in files `<name>_00001`, `<name>_00002` and so on counts as a copy of another one only when all these files are equal, too.

- What you see: a recording that `duplicates.csv` held for a copy, although its further files are not the same, is converted. `WARNING: 2 .oir recordings begin with the same file, but the files in which they go on ... are not the same` names both.
  `convert` asks for `catalog` when one of these files changed since `catalog`.
- What to do: copy the incomplete recording again, or add it to `exclude_files`, then run all steps. Do not use the image of the incomplete one: it has black rows, black planes or fewer planes, and its status is `ok` (after 1.4.2, `convert` refuses one that has a file that was cut short, and names missing planes and rows in a `WARNING`: entries 63 and 64). The images made of a file before it came into
  `exclude_files` stay in the output folder.

### 210. A `.czi` or `.lsm` that lost bytes among its pixels is refused

Known issue 336. The check of the source file finds bytes that are missing in the last tile of a `.czi`, or among the pixels of an uncompressed `.lsm`.

- What you see: `the source file is incomplete: attachment 1 of 3 does not stand at byte ..., where the file names it`, or `... 48 bytes should follow them: 16 bytes of the file are missing`. The status is `REFUSED_INCOMPLETE_SOURCE` and the exit code 1. An image that an earlier version made of the file is moved to `_superseded/` by the
  next `convert`, without `--force`.
- What to do: copy the file again from where it was first saved, and compare the two. A `.czi` that lost only its attachments is refused, too: with `convert.on_incomplete_source: convert` it is converted.

### 211. LmProc `catalog`: images filed under the name of another folder are named

Known issue 473. An image whose session folder has another day in its name gets the name of the one folder that is named for its day. This is right for an image in the wrong folder, and wrong for the later days of a time course, for work after midnight and for dates with the month first. The rule has not changed; a `WARNING` names the images now.

- What you see: `WARNING: 3 image(s) in the folder '2020_11_04_growth' were recorded on 2020-11-08 and are filed under the name of another folder, '2020_11_08_treatment', because it is the only one named for this day: ...`. The exit code does not change.
- What to do: when the images belong to their own folder, take the date out of the name of that folder and run all steps again. The images under the former name stay in the output folder: do not use them.

# From 1.4.0 to 1.4.1

Corrections of pixel sizes, scale bars and pictures. No setting was removed or renamed, and the environment is the one of 1.4.0.

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 76 | LmProc `catalog`, `convert`, `verify` | [Pixel size of Zeiss `.czi`: checked, right for PALM images, and none for photos of the label](#76-pixel-size-of-zeiss-czi-checked-right-for-palm-images-and-none-for-photos-of-the-label) | 0 → 1 with `render`, `analyse` or `report` alone for an image with another size than its file states | | a smaller pixel size, and another scale bar, for PALM images; none for the photos of the label and the slide; `pixel_size_check` is `ok` where it was `not_checked` |
| 77 | LmProc `render`, `analyse`, `lmproc.qc` | [Scale bars lie wholly in the picture](#77-scale-bars-lie-wholly-in-the-picture) | | | another place of the bar, or none, on flat, narrow and very small images; other contact sheets |
| 78 | LmProc `convert`, `render`, `report`, `verify` | [Every pixel size is confirmed or named, and wrong ones of earlier versions are made again](#78-every-pixel-size-is-confirmed-or-named-and-wrong-ones-of-earlier-versions-are-made-again) | 1 when an image with a wrong size cannot be made again | | new columns, a new status, new lines in `run.log`; no scale bar where the file states no length |
| 80 | SEmProc | [Pixel sizes are confirmed, or named](#80-semproc-pixel-sizes-are-confirmed-or-named) | 0 → 1 where a file contradicts itself, and with `report` where table, OME-TIFF and bar differ | | no size and no bar for a cropped, resized or renamed picture; column `calibration_basis`; other `instrument` and `serial` for older Zeiss instruments |
| 81 | vEmProc | [Voxel sizes and large regions](#81-vemproc-voxel-sizes-and-large-regions) | 0 → 1 where sizes or grids contradict each other, and for some label images above 2³² voxels | | new columns; other numbers for regions on grids of more than 2³² voxels |
| 82 | LmProc `convert`, `render`, `analyse` | [Values below 0 and pixels without a number are drawn as they are](#82-values-below-0-and-pixels-without-a-number-are-drawn-as-they-are) | 1 when `render` runs alone over such images of an earlier version | | other PNGs and display ranges for signed and floating-point images with such values; column `not_finite_px` |
| 83 | LmProc `render` | [Colour-camera images of more than 8 bits are drawn on their full range](#83-colour-camera-images-of-more-than-8-bits-are-drawn-on-their-full-range) | | | another `__rgb.png`, and another `hi` and `range_source` in `display_ranges.csv` |
| 84 | LmProc `analyse` | [Intensity figures without a scale bar have a grey image panel](#84-intensity-figures-without-a-scale-bar-have-a-grey-image-panel) | | | such figures are made again |
| 85 | all | [`improc verify` counts tables with `_log_` in the name of the image or folder](#85-improc-verify-counts-tables-with-_log_-in-the-name-of-the-image-or-folder) | 1 where a changed table was passed over | | |
| 86 | LmProc `qa_full_run`, `verify` | [`qa_full_run` and `verify` name what nothing confirmed](#86-qa_full_run-and-verify-name-what-nothing-confirmed) | 0 → 1 with `qa_full_run` when a PNG is gone; 0 → 1 with `verify` for an `.ims` without a calibration that 1.4.0 or earlier converted with a size | | new keys in `qa_summary.json` |
| 87 | LmProc `catalog`, `convert` | [`.vsi`: refused when a stack folder is missing or the file is cut short, and compared with the size in the file](#87-vsi-refused-when-a-stack-folder-is-missing-or-the-file-is-cut-short-and-compared-with-the-size-in-the-file) | 1 for such a file | | `REFUSED_INCOMPLETE_SOURCE`; `unreadable`; no pixel size for small previews |
| 88 | LmProc `catalog`, `convert`, `verify` | [`.nd2`: compared, and no size for an image that is not calibrated](#88-nd2-compared-and-no-size-for-an-image-that-is-not-calibrated) | | | no `PhysicalSize` and no scale bar for an image that is not calibrated; the right size in X where the file also holds a former calibration |
| 89 | LmProc `catalog`, `convert`, `verify` | [Pixel size of `.lsm`, `.oif`, `.oib` and `.oir`: checked, and none for an axis that is no length](#89-pixel-size-of-lsm-oif-oib-and-oir-checked-and-none-for-an-axis-that-is-no-length) | | | `pixel_size_check` is `ok` where it was `not_checked`; no `PhysicalSizeY` for a line scan, no `PhysicalSizeZ` for one plane of an `.lsm`, `.oif` or `.oib` |
| 90 | LmProc `analyse` | [Scale bars of FLIM maps](#90-scale-bars-of-flim-maps) | | | FLIM figures with a bar are made again |
| 91 | LmProc `convert` | [`convert` moves the pictures of an earlier conversion away](#91-convert-moves-the-pictures-of-an-earlier-conversion-away) | | | PNGs, figures, tables and the combined PDF of an earlier conversion are in `_superseded/` |
| 92 | LmProc `convert`, `verify` | [Time between the time points of `.lsm`, `.oif` and `.oib`](#92-time-between-the-time-points-of-lsm-oif-and-oib) | | | another `TimeIncrement` in the OME-TIFF of a time series, and none for an image of one time point; `verify` fails for a time series of an earlier version whose interval is another one than this version gives |
| 93 | LmProc `analyse` | [Several FLIM images in one series](#93-several-flim-images-in-one-series) | | `<base>__<name of the FLIM image>__flim_...` for such a series | complete figures and tables |
| 95 | LmProc `catalog`, `convert`, `verify` | [`.ims` of Andor Fusion: the distance between the planes is the step](#95-ims-of-andor-fusion-the-distance-between-the-planes-is-the-step) | | | a larger `PhysicalSizeZ` for these stacks; X, Y and scale bars as before |
| 96 | LmProc `catalog`, `convert`, `verify` | [Smaller resolution levels of an `.ims`: 2, 4, 8 and so on times the size of the full image](#96-smaller-resolution-levels-of-an-ims-2-4-8-and-so-on-times-the-size-of-the-full-image) | | | a pixel size up to 1.5 % smaller in X and Y for a smaller level |
| 97 | LmProc `catalog`, `convert`, `verify` | [A cut photo of a slide in a `.czi` is refused](#97-a-cut-photo-of-a-slide-in-a-czi-is-refused) | 0 → 1 for a file with such a photo; 0 → 2 with `python -m lmproc verify`; no `TypeError` for a `.czi` with a small colour photo | | `REFUSED_CUT_PHOTO` for the photo; the scans of the file are converted as before |
| 98 | LmProc `catalog`, `convert`, `verify` | [An `.ims` without a known pixel size gets none](#98-an-ims-without-a-known-pixel-size-gets-none) | | | no `PhysicalSize` and no scale bar |
| 99 | LmProc `convert` | [Tile scans and wavelength scans of a `.lif` are compared with the second decoder](#99-tile-scans-and-wavelength-scans-of-a-lif-are-compared-with-the-second-decoder) | 0 → 1 for an image that Bio-Formats reads wrongly | | such an image has no output; earlier ones that can be wrong are made again |
| 100 | LmProc `catalog`, `convert` | [The date and time of a Zeiss `.lsm` are those of the microscope's computer](#100-the-date-and-time-of-a-zeiss-lsm-are-those-of-the-microscopes-computer) | | another day, and so another folder, for images taken late in the day (in Tokyo after 10:00) or, west of New York, in its first hours | other dates and times; `acq_utc` empty; some rows of `sessions.csv` have to be confirmed again |
| 101 | LmProc `convert` | [An `.oir` file that was cut short is refused](#101-an-oir-file-that-was-cut-short-is-refused) | 0 → 1 for such a file | | such a file has no output |
| 102 | LmProc `catalog`, `convert` | [Divided `.czi` recordings and `.nd2` files that are TIFF files inside](#102-divided-czi-recordings-and-nd2-files-that-are-tiff-files-inside) | 0 → 1 for such a file | | such a file has no output |
| 103 | LmProc `verify` | [`python -m lmproc verify` looks at the source file first](#103-python--m-lmproc-verify-looks-at-the-source-file-first) | 0 → 2 for a source file that was cut short | | |
| 104 | SEmProc `catalog` | [Micrographs whose grey values run from light to dark are refused](#104-semproc-micrographs-whose-grey-values-run-from-light-to-dark-are-refused) | 0 → 1 for such files | | no output for them |
| 105 | LmProc `catalog`, `render` | [Channel names that can be read in two ways](#105-channel-names-that-can-be-read-in-two-ways) | | other PNG names for such a channel | the role `UNKNOWN` where it was `TL` |
| 106 | LmProc `analyse` | [Histograms of colour-camera images of more than 8 bits](#106-histograms-of-colour-camera-images-of-more-than-8-bits) | | | such figures are made again; new column `drawn` |
| 107 | LmProc `render`, `analyse` | [Settings under `render:` and `analysis:` that changed](#107-settings-under-render-and-analysis-that-changed) | 0 → 1 when members of a display group are on two ranges; 0 → 2 for percentiles in the wrong order or another word in `render.time_mode` | | new `WARNING` lines |
| 108 | SEmProc | [Float micrographs, methods text, Hitachi files and linked folders](#108-float-micrographs-methods-text-hitachi-files-and-linked-folders) | 0 → 1 for a Hitachi TIFF with several images and for a sidecar that cannot be read | | other `min`, `max` and histograms for float micrographs; more vendor keys; other sentences in `METHODS_sem.md` |
| 109 | LmProc `render` | [PNGs of thin line scans and of further colour channels](#109-pngs-of-thin-line-scans-and-of-further-colour-channels) | 1 → 0 for a line scan of one or two rows | `<base>__rgb_c1.png` for images with several colour channels | more PNGs; another `<base>__rgb.png` for images with several colour channels |
| 110 | LmProc `convert`, `verify` | [Times of `.oir` time series, and exposure times of `.czi` images](#110-times-of-oir-time-series-and-exposure-times-of-czi-images) | 0 → 1 with `python -m lmproc verify` for such an image of an earlier version | | other `DeltaT` and time axes for an `.oir`; another `ExposureTime` for a `.czi`, or none |
| 111 | LmProc `catalog`, `convert`, `verify` | [A `.czi` of which Bio-Formats gives wrong images is refused](#111-a-czi-of-which-bio-formats-gives-wrong-images-is-refused) | 0 → 1 with `catalog` where `sources` hold such a file; 0 → 2 with `python -m lmproc verify` | | such a file has no output |
| 112 | LmProc `catalog`, `convert` | [A `.czi` with an enlarged image that Bio-Formats does not read as such is refused](#112-a-czi-with-an-enlarged-image-that-bio-formats-does-not-read-as-such-is-refused) | 0 → 1 for such a file | | such a file has no output |
| 113 | LmProc `convert` | [An `.nd2` that Bio-Formats cuts otherwise than the file says is refused](#113-an-nd2-that-bio-formats-cuts-otherwise-than-the-file-says-is-refused) | 0 → 1 for such a file | | such an image has no output |
| 114 | `lmproc.qc` `review-select`, `review-sheets`, `consolidate`, `avg-thumbnails`, `avg-build`, `avg-summary` | [The blinded sheets show the channel of the flag, and the averaged documents say only what the tables hold](#114-the-blinded-sheets-show-the-channel-of-the-flag-and-the-averaged-documents-say-only-what-the-tables-hold) | 1 → 0 for images with transmitted light, for few scores in round 2, for several expected channels and for a summary of tier D only; 0 → 1 for a render list of 1.4.0 or earlier | `render_list*.csv` and `render_log*.csv` have no item and no file name | visual scores of a label that is not green; averages of a group whose images have two expected channels of the same colour; pictures and texts of the averaged documents |
| 115 | `lmproc.qc`, all steps | [Unknown words, unfilled configurations and unchecked tables are refused](#115-lmprocqc-unknown-words-unfilled-configurations-and-unchecked-tables-are-refused) | 0 → 1 for a word that is not known and after a failed check; 0 → 2 for a configuration with a placeholder or a wrong lifetime rule | `checked_tables` in `qa_checks.json` | |
| 116 | `lmproc.qc` `intensity-flags`, `flim-flags`, `consolidate`, `avg-build`, `avg-summary` | [Copies are no references, and every image is counted](#116-lmprocqc-copies-are-no-references-and-every-image-is-counted) | 1 → 0 for a study with one fluorescence channel per image; 0 → 1 in `avg-build` for an image without a session | column `ph_px_planes`; group `(not recorded)` | other flags and limits where a copy of a reference was counted; other counts where a cell of table 04 is empty |
| 117 | LmProc, all steps and `verify` | [A configuration, `sessions.csv` and what is left out are checked, and nothing is passed over in silence](#117-a-configuration-sessionscsv-and-what-is-left-out-are-checked-and-nothing-is-passed-over-in-silence) | 0 or 1 → 2 for a configuration with a wrong value; 1 → 2 in `qa_full_run` for a configuration that is not there, cannot be read or has no `work_dir`; 1 → 2 for `crosscheck_lif` without its catalogue; 0 → 1 for a `sessions.csv` with a date that can be two days or with two confirmed rows that contradict one another, for a linked folder, for a link that leads to nothing, for a source inside `output_root`, and for `verify` when a colour, an emission wavelength, the magnification or the date differs; 1 in place of a run that never ends, for an `.nd2` whose end was never filled | folders with the confirmed organism and description in place of `Xx`, where `sessions.csv` was saved by a spreadsheet program or had two rows for one session and date | other FLIM maps where a `flim` block was not read; the rest unchanged |
| 118 | LmProc `analyse`, `report` | [Figures of `analyse` as the methods document says, and a methods text of what was done](#118-figures-of-analyse-as-the-methods-document-says-and-a-methods-text-of-what-was-done) | 0 in place of 1 for some 32-bit images | no `__t_profile` for wavelength scans; new keys in `summary.json` | other histograms and image panels; other sentences and gigabytes in the methods text |
| 119 | vEmProc | [Nothing is left out, and a comparison of nothing is no success](#119-vemproc-nothing-is-left-out-and-a-comparison-of-nothing-is-no-success) | 0 → 1 for a comparison, a prefix or an export title that finds nothing, a surface that does not fit its voxels, files of an earlier export that differ, a link to a folder outside the source folders in `inventory`, a margin that leaves nothing; 0 → 2 for a step folder that is a source folder, and for a `--tag` that no file name can hold; 1 → 0 for a region that fills its slices, a folder called `NA`, and grids of one or two slices | with `--session` or `--tag`: `_<tag>` at the end of the tables of `session-index`, `export-compare`, `morpho`, `traced` and `mesh` | more rows (labels without a name, regions of one title, the class of the regions); in `traced`, `uncertain` for `yes` beside an erased slice; new columns `tag`, `source_session`, `objects`, `zero_slices_at_end` |
| 120 | all; SEmProc | [Records that were damaged count, and images are read back twice](#120-records-that-were-damaged-count-and-images-are-read-back-twice) | `improc verify`: 0 → 1 for a changed `<image>.conversion.json`; SEmProc: 0 → 1 without a micrograph | | new column `pixel_sha256_readback_2`, new field `settings_sha256`, DOI in the citation |
| 122 | LmProc `render`, `analyse`, `report` | [No scale bar by a catalogue of an earlier version](#122-no-scale-bar-by-a-catalogue-of-an-earlier-version) | 0 → 1 without `catalog` over an output of 1.4.0 or before | | nothing is drawn until `catalog` and `convert` have run once |
| 123 | LmProc | [Source files that change between two steps](#123-source-files-that-change-between-two-steps) | 0 → 1 for such a file | | `RECORD_OF_ANOTHER_SOURCE` where the tables said `ok`; new column `source_stamp` |
| 124 | LmProc `analyse` | [Lifetime maps of FLIM z-stacks](#124-lifetime-maps-of-flim-z-stacks) | | | other lifetimes for such images |
| 125 | LmProc `catalog` | [Dates and raw images of deconvolved files](#125-dates-and-raw-images-of-deconvolved-files) | | another folder, for a deconvolved file that had the date of another image | another `raw_parent` |
| 126 | all | [Manifests of earlier runs that are gone](#126-manifests-of-earlier-runs-that-are-gone) | `improc verify`: 0 → 1 when `_superseded/` was deleted | | new field `replaces` in the manifest |
| 127 | LmProc `catalog` | [Small colour images are converted](#127-small-colour-images-are-converted) | | an image that was the only one of its file gets the number of its series in its name | more images |
| 128 | LmProc `catalog`, `convert` | [`.czi` files that are not numbered from 0](#128-czi-files-that-are-not-numbered-from-0) | 0 → 1 for such a file | | such a file has no output |
| 129 | LmProc `convert` | [Data types in `.ims` and `.nd2` files](#129-data-types-in-ims-and-nd2-files) | 0 → 1 for an image whose values Bio-Formats changed | | |
| 130 | LmProc | [No network connection through an image file](#130-no-network-connection-through-an-image-file) | | | |
| 131 | `lmproc.tools.check_sources` | [`check_sources --out` beside the source files is refused](#131-check_sources---out-beside-the-source-files-is-refused) | 0 → 2 for `--out` in a folder that is checked | | |
| 132 | LmProc `catalog` | [Files that LmProc does not read, and unused rows of `sessions.csv`, are named](#132-files-that-lmproc-does-not-read-and-unused-rows-of-sessionscsv-are-named) | | | `reason` in `catalog_files.csv` |
| 133 | `lmproc.qc`, `improc quickstart` | [`--identical-bytes` leaves the time out of the reference tables](#133---identical-bytes-leaves-the-time-out-of-the-reference-tables) | | | with the switch, no time in the files of `references` |
| 134 | LmProc `convert` | [An `.oif` or `.nd2` file that was cut short is refused in two more cases](#134-an-oif-or-nd2-file-that-was-cut-short-is-refused-in-two-more-cases) | 0 → 1 for such a file | | such a file has no output |
| 135 | SEmProc | [Tables of earlier versions, and Hitachi sizes that contradict the magnification](#135-semproc-tables-of-earlier-versions-are-refused-and-a-hitachi-size-that-contradicts-the-magnification-gives-no-bar) | 0 → 1 with `convert`, `render`, `analyse` or `report` alone on such a table, and for such a size | | columns `mixing`, `calibration_decision`; other sentences in `METHODS_sem.md` |
| 136 | vEmProc | [A tag stands for one session](#136-vemproc-a-tag-stands-for-one-session) | 0 → 2 for a used tag and for a tag of the configuration that no file name can hold | | new file `session_tags.csv` |
| 137 | vEmProc | [Layout controls, and files of the own reader](#137-vemproc-session-read-and-export-compare-what-a-control-decides-and-files-of-the-own-reader) | 1 → 0 for a control that is not decisive; 0 → 1 for an export made by `session-read` | | |
| 138 | vEmProc `mesh` | [A label may lie anywhere in the grid](#138-vemproc-mesh-a-label-may-lie-anywhere-in-the-grid) | 1 → 0 for such labels | | new row `label_box_um` |
| 139 | vEmProc | [A search that finds nothing is no success](#139-vemproc-a-search-or-a-comparison-that-finds-nothing-is-no-success) | 0 → 1 for `morpho` and `versions`, 0 → 2 for an empty list of folders | | more rows in `inventory_summary.csv` |
| 140 | LmProc `analyse` | [Three tables of figures hold every plotted value](#140-three-tables-of-figures-hold-every-plotted-value) | | new columns and rows in three tables | |
| 141 | LmProc `catalog` | [`olympus_oif.enabled: false` leaves `.oif` files out](#141-olympus_oifenabled-false-leaves-oif-files-out) | | | only with this setting |
| 142 | LmProc, `improc verify` | [What a check could not see is no success](#142-what-a-check-could-not-see-is-no-success) | 0 → 1 for `report` and `qa_full_run` in a copy of an archive, for changed, empty and missing files, and for a failed `render` | status `OUTPUT_CHANGED` | another last line of `improc verify` when files are in no manifest |
| 143 | `lmproc.qc` `avg-build` | [Averaged documents: one for each group, with the values of the flags](#143-averaged-documents-one-for-each-group-with-the-values-of-the-flags) | 1 → 0 for a FLIM image without a laser line | a code in the names of groups that shared a file name; one document per sampling date and organism | other reference values, ratios and labels in some documents |
| 144 | `lmproc.qc` | [Marked images, copies and studies without FLIM](#144-marked-images-copies-and-studies-without-flim) | 1 → 0 for a study without a FLIM image or without `duplicate_sets.csv`; `flim-flags flags` 0 → 2 without `--config`; `validate` 0 → 1 for an expected channel without fluorescence | names of the `_sensitivity_*` folders when the repetition rate is not 80 MHz | other flags where table 04 marks images as `not assessable`; other counts of FLIM acquisitions where there are copies |
| 145 | LmProc `convert`, `report` | [Planes that hold nothing but zeros are named](#145-planes-that-hold-nothing-but-zeros-are-named) | | | text in `source_check_note` of `conversion_log.csv` |
| 146 | `lmproc.qc` `review-sheets`, `avg-thumbnails`, `avg-build`, `avg-summary` | [Scale bars of flat, narrow and uncalibrated images](#146-scale-bars-of-flat-narrow-and-uncalibrated-images) | 0 → 1 for `review-sheets` when an OME-TIFF states no pixel size, or another one than table 01 | | bar inside or below the picture, or "no scale bar" with a reason |
| 147 | SEmProc `render` | [The scale bar does not cover the scale of the microscope](#147-the-scale-bar-does-not-cover-the-scale-of-the-microscope) | | new column `place` in `scale_bars.csv` | bar at the top right in such pictures |
| 148 | LmProc `analyse` | [The label of the scale bar can be read in the figure](#148-the-label-of-the-scale-bar-can-be-read-in-the-figure) | | | larger letters on flat images; no bar where it does not fit |
| 149 | LmProc `catalog`, `convert`, `verify` | [A divided `.czi` recording without one of its files](#149-a-divided-czi-recording-without-one-of-its-files) | 0 → 1 for such files; 0 → 2 with `python -m lmproc verify` | | such files have no output |
| 150 | LmProc `convert`, `analyse`, `verify` | [Times of the planes of a `.czi` that are no times](#150-times-of-the-planes-of-a-czi-that-are-no-times) | 0 → 1 with `python -m lmproc verify` for such an image of an earlier version, and with `--steps convert` alone when its source file is not there | | no `DeltaT`, and another time axis, for such a time series |
| 151 | LmProc `analyse` | [The phases of a `.czi` are no time course](#151-the-phases-of-a-czi-are-no-time-course) | | no `__t_profile` for a `.czi` with several phases | |
| 154 | LmProc `catalog`, `convert`, `report` | [A table of the images that have another folder or name now](#154-a-table-of-the-images-that-have-another-folder-or-name-now) | | new table `earlier_images.csv` | another reason in a `WARNING` |
| 155 | LmProc `report` | [Only the PNGs of the present images are counted](#155-only-the-pngs-of-the-present-images-are-counted) | | | smaller numbers in the methods text and `summary.json` where images had got another folder |
| 156 | LmProc `convert`, `verify` | [Every file of a divided `.czi` recording is checked](#156-every-file-of-a-divided-czi-recording-is-checked) | 0 → 1 for a recording with a file that was cut short; 0 → 2 with `python -m lmproc verify` | | no output for such a recording, where it was `ok` and black in part |
| 157 | SEmProc | [No later step runs when `catalog` could not finish](#157-semproc-no-later-step-runs-when-catalog-could-not-finish) | | | `NOT RUN` in the last line on the screen |
| 158 | LmProc | [A replaced source file is found also when `source_hashes.csv` cannot be written](#158-a-replaced-source-file-is-found-also-when-source_hashescsv-cannot-be-written) | 0 → 1 for `report` without `convert` over such an image | | `convert` makes the image again; a `WARNING` names the table |
| 159 | LmProc | [A `.vsi` with several pictures inside and no `.ets` file is refused](#159-a-vsi-with-several-pictures-inside-and-no-ets-file-is-refused) | 0 → 1 for such a file; 0 → 2 with `python -m lmproc verify` | | no output for such a file |

### 76. Pixel size of Zeiss `.czi`: checked, right for PALM images, and none for photos of the label

**What changed.**
- `convert` compares X, Y and Z of every `.czi` image with the size that the file states, read without Bio-Formats, as it does for `.lif`, `.vsi` and `.ims`, and
  refuses an image for which they differ (`convert.on_pixel_size_mismatch`). With the corrections named here, all 119 images of 80 public files are equal. `python -m lmproc verify`
  compares with the stated size too.
- The calculated image of a localization microscope (PALM) is stored with smaller pixels than those of the camera, for which the file states the size.
  Bio-Formats gives it the size of the camera pixels, so 1.4.0 and earlier wrote a pixel size and a scale bar that are too large: 10 times in one of
  three public files, and 2.4 times in the two others (known issue 128). It has the right size now: 0.01 µm for an image that covers 256 x 256 camera pixels of 0.1 µm with
  2,560 x 2,560 of its own. When the file does not tell how much the image is enlarged, it has no pixel size in X and Y and no scale bar.
- The photos of the label and of the whole slide, which a slide scanner stores in the `.czi`, have no pixel size any more. Bio-Formats gives them the
  pixel size of the scan, and their own is much larger: 15 to 268 times in the 67 public files that state it (known issue 127).
- With Bio-Formats 9.0.0, which 1.4.1 and 1.4.2 do not install (`LMPROC_BF_JAR` names a jar of your own), the scenes of some files got another size than the file states (known issue 126).
  Every scene has the stated size now, with every release of Bio-Formats from 8.0.0 to 9.0.0.

**What you see.** `verification.pixel_size_check` in `meta/<base>.conversion.json` and `pixel_size_check` in `conversion_log.csv` are `ok` for the images of a `.czi` that
states a pixel size. The photos (`..._label_image`, `..._macro_image`) have no `PhysicalSize` in the OME-TIFF, no scale bar, and a row in `scale_bar_missing.csv`.
What was corrected or taken out is in `reports/metadata_corrections.csv`, and `physical_size_x_source` in `scale_bars.csv` is `bioformats_corrected` where it was corrected.
`python -m lmproc verify` fails for a photo that has the pixel size of the scan, and for a PALM image that has that of the camera.

**What to do.** Run all steps over the output folder of the earlier version, with the source files in their place. `convert` compares the pixel size of each image that is already done with the one that the
file states, makes those with a wrong one again, and names them in `run.log`; their PNGs are made again too. Correct every length and area that you measured on a PALM image, in Fiji for example (known issue
128 says how), and do not use the scale bars that 1.4.0 and earlier drew on the photos.

The pixel sizes and scale bars of all other `.czi` images that 1.4.0 and earlier wrote are right.

### 77. Scale bars lie wholly in the picture

**What changed.** On flat, narrow or very small images, bar and label are drawn where they fit; without room (about 20 pixels high or 40 wide) there is no bar, and the reason is in `scale_bar_missing.csv` (known issue
129). Labels have every digit (known issue 130). Contact sheets show images in their own shape. The bar stands in the lower right corner of the square panel there, so beside or below an image that is not square, and on the image when it is square or nearly so; its length is right. The bars of `lmproc.qc` need a pixel size on which table 01 and the OME-TIFF agree within 1 %; else the picture says
"no scale bar" (known issue 131). Every bar that was right has the same length as before. Where the pixels are not square, "(X)" stands behind the unit, because the bar holds along X only.

**What you see.** Other PNGs and figures for such images. A `WARNING` of `render` names the images whose pixels are not square.

**What to do.** Run all steps over the earlier folder, with the source files in their place (entry 122), and `avg-thumbnails`, `avg-build`, `avg-summary` and `review-sheets` of `lmproc.qc`. Replace such pictures where you have used them. To know which:
images less than 128 pixels high or wide, or more than 6 times as long as wide; the length in `scale_bars.csv` was right. Heights that you measured on a contact sheet of an image that is not square are wrong by
width / height.

### 78. Every pixel size is confirmed or named, and wrong ones of earlier versions are made again

**What changed.**
- `convert` reads the pixel size of every image a second time, and compares it with that of Bio-Formats, for each microscope format (known issue 5; the entries 76, 87, 88 and 89 give the details of a format). What
  the comparison says is no longer in the conversion record alone.
- An axis that is no length gets no size, and an image without a size in X gets no scale bar: a Leica snapshot, which states its size in pixels; the rows of a line scan, which are times (known issue 132); and a
  size that is the resolution of a screen, 72 or 96 dots per inch (known issue 133). With `convert.on_pixel_size_mismatch: ome`, which keeps the size of Bio-Formats, these sizes stay and the bar is drawn (known issue 5). A `WARNING` then names the images
  whose size in X nothing could confirm, but not the line scans, whose `PhysicalSizeY` is wrong.
- `convert` looks at the images that an earlier version converted, too. One whose pixel size is not the one that the file states is not taken as done: it is converted again, and its earlier files are moved to `_superseded/`. The one exception is below, at `ome`.

**What you see.**
- `run.log`: `convert: pixel size of the N series ok or already done: confirmed by a second reading of the file A, not compared B, no pixel size C` (after A, when there are any: how many of these images come from an `.ims` that names no unit). A `WARNING` names the images that nothing could confirm, those of
  exactly 1 µm per pixel, and those that keep another size than the file states because of `convert.on_pixel_size_mismatch: ome`. An image of an earlier version is made again once also with this setting when that version had not compared the size. Where 1.4.0 had found the difference and kept the size because of this setting, the image and its scale bar stay as they are, also when you
  set `refuse` now: the `WARNING` names it, and `--steps catalog,convert` with `--force` and `--match` makes it again. (An image that this version made with `ome` stays, too, when you go back to `refuse`: run `convert --force` after such a change.) Where Bio-Formats and the file still give different sizes, `refuse` then refuses it (`FAILED_VERIFICATION`, exit code 1), and the earlier image is in `_superseded/`.
- `NOT ACCEPTED AS DONE <image>: its pixel size is not the one that the file states: X 0.1 um, stated 0.01 um` for an image that is made again.
- `conversion_log.csv` has the columns `pixel_size_x_check` (`confirmed`, `NOT COMPARED`, `no pixel size`, `replaced`, `MISMATCH` or `not recorded`) and `pixel_size_x_note` (by what, or why not); `scale_bars.csv` and
  `scale_bar_missing.csv` have the first of them, and each PNG has the text `PixelSize_check`. The older column `pixel_size_check` keeps what the conversion itself compared: it can be `not_checked` for an image of an earlier version that is `confirmed` now.
- An image with a wrong size whose source file is not there, or is refused as incomplete, cannot be made again. It gets the status `WRONG_PIXEL_SIZE`, also in its `meta/<base>.conversion.json` (with `status_before` and `status_reason`), no later step uses it, a `WARNING` names it, and the exit code is 1.
- An image of an earlier version that the catalogue no longer holds, because its source file is gone or it has another name or folder now, is compared with nothing, and its record still says `ok`. A `WARNING` names such images. The exit code is 1 only when
  the record says `WRONG_PIXEL_SIZE`.
- With `--match`, `--match-base` or `--limit`, a `WARNING` names the images with a wrong size that the run did not select.
- `python -m lmproc verify` compares the size in the file with the second reading for every format, and fails when they differ.

**What to do.** Put the source files in their place, and run all steps over each output folder that an earlier version made, once, with the new version. Images whose size was right are not converted again for this reason. Then
look in `run.log` for `NOT ACCEPTED AS DONE` with `its pixel size is not the one that the file states`: do not use the earlier pictures of these images, and correct every length that you measured in them. When another reason stands in the same line, such as the time of an `.lsm` (entry 100), the words about the size stand behind it. A line that names a changed file does not say whether the size was right: then compare `PhysicalSizeX` of the earlier file in `_superseded/` with that of the new one. For an image that the `WARNING` calls not compared (`NOT COMPARED` in the tables), compare a scale bar with
the software of the microscope. A program that reads the statuses in `conversion_log.csv` has to know `WRONG_PIXEL_SIZE`; it is not `ok`.

### 80. SEmProc: pixel sizes are confirmed, or named

**What changed.**
- Every pixel size is compared with a second value of the file (known issues 134 and 135). The new column `calibration_basis` in `micrographs.csv` says with which one. A size that nothing confirms is used as stored, and named. Where two values
  contradict each other, there is no size and no scale bar.
- `catalog.calibration_tolerance` must be above 0 and at most 0.1. A configuration file with a larger value is refused with exit code 2.
- A Hitachi image belongs to the sidecar with its own name. An image is left out and named when its own sidecar names another image; one that is named only by the sidecar of another picture beside it fails.
- The model and the serial number of older Zeiss instruments are split at the right place (known issue 172).

**What you see.** The line `pixel size confirmed by a second reading of the file: N of M image(s)`, `WARNING` lines with names, and exit code 1 where a file contradicts itself. Pictures whose size is confirmed keep their pixels and their bar; the
record inside them has the new version and the new citation.

**What to do.** Run `--steps all` again on finished archives: SEmProc makes every OME-TIFF and picture again. Read the names in the warnings, and compare these images with the bar in the picture before you measure. Replace the pictures of images that
get another size now, or none.

### 81. vEmProc: voxel sizes and large regions

**What changed.** Known issues 136 and 173. New columns: `voxel_size_note` in `mrc_headers.csv`, and `voxel_x_nm`, `voxel_y_nm` and `voxel_z_nm` at the end of `morphometrics.csv`. An MRC size of 0 is an empty cell now.

**What you see.** Warnings that name files and objects. `session-read`, `traced`, `truez`, `mesh`, `export-compare` and `morpho` can end with exit code 1 where they passed before: when two sizes of one object, or the header and the sidecar,
contradict each other, when two grids are not the same, when several objects have the title that you named, and for a label image on a grid of more than 2³² voxels whose file stores the limits of its runs a second time.

**What to do.** Run the steps again on finished sessions, first of all where an image has more than 4,294,967,296 voxels (nx × ny × nz in `session_index_objects.csv`): `session-read`, `morpho` and `traced`. Compare the sizes that a warning names with
the record of the acquisition. Run `truez` again on every finished volume: in a table of 1.4.0 or earlier the milled spacing (median, `p95` or `max`) can be too large, and the table does not always show it. The new column `n_physical_dz_left_out` is above 0 where this was so; it counts the distances that are not used, because the
sidecar does not name the slices between.

### 82. Values below 0 and pixels without a number are drawn as they are

**What changed.** The projection that `render` and the image panels of `analyse` are drawn from is the maximum of the planes. Up to 1.4.0 it started at 0, so every value below 0 became 0 (known issue 137). Pixels without a finite number are
left out of the display range, the percentiles and the means; NaN is drawn black.

**What you see.** For signed and floating-point images with such values: `NOT ACCEPTED AS DONE` in `run.log`, other PNGs, and other values of `lo` and `hi` in `display_ranges.csv`, which has the column `not_finite_px` when an image holds such
pixels. After `catalog` of this version has run, `--steps render` alone ends with exit code 1 for them and moves the wrong PNG to `_superseded/`, because only `convert` can make the projection again.

**What to do.** Run all steps over the earlier output folder, with the source files in their place. To find the images without a run: `pixel_type` is `int8`, `int16`, `int32`, `float` or `double` in `meta/<base>.conversion.json`. Do not use
their earlier PNGs when the image has values below 0. All other images keep their files.

### 83. Colour-camera images of more than 8 bits are drawn on their full range

**What changed.** `__rgb.png` shows 0 to 2^bits − 1 as 0 to 255, one linear scale for red, green and blue. Up to 1.4.0 the values were cut at 255 (known issue 138). The PNGs of 8-bit images are the same.

**What you see.** Another PNG for these images, and in `display_ranges.csv` a `hi` of 4095, 16383 or 65535 with `full range of N bits (colour camera)` in place of 255 with `native values (colour camera)`. A file can state 16 bits for a camera
of 14; the picture is then darker than it could be.

**What to do.** Run all steps over the earlier folder, with the source files in their place (entry 122). In such a folder these images have the `range_source` `native values (colour camera)` and a high `saturated_fraction` in `display_ranges.csv`.

### 84. Intensity figures without a scale bar have a grey image panel

**What changed.** The panel is grey, on the display range that the colour bar beside it shows, as in the figures with a scale bar. Up to 1.4.0 it went from purple to yellow (known issue 139).

**What you see.** `analyse` makes such figures of an earlier version again; the tables beside them keep their numbers. Until then the status of the analysis is `ANALYSIS_PANEL_IN_FALSE_COLOURS`.

**What to do.** Run all steps over the earlier folder, with the source files in their place (entry 122). Replace such figures where you have used them.

### 85. `improc verify` counts tables with `_log_` in the name of the image or folder

**What changed.** Only the logs of a run themselves are left out of the count, by their whole names (known issue 140).

**What you see.** `CHANGED` and exit code 1 for a folder whose tables were changed, where 1.4.0 said `OK`.

**What to do.** Run `python -m improc verify` again on folders with such names. Nothing has to be made again.

### 86. `qa_full_run` and `verify` name what nothing confirmed

**What changed.** `python -m lmproc.tools.qa_full_run` compares the PNGs that are there with those that `render` listed, and asks for every image whether a second reading of the file confirmed its pixel size. `python -m lmproc verify` prints a line
`pixel size X: NOT CONFIRMED` where only one reading gives the size (known issue 141), and `pixels of the source: NOT CONFIRMED` where only Bio-Formats read the pixels (every format but `.lif`, `.nd2` and `.ims`).

**What you see.** `qa_full_run` ends with exit code 1 when a PNG that `render` listed is gone, and names it. It names converted images without any PNG and images whose size nothing confirmed; the exit code stays 0 for these. `qa_summary.json` has the new
keys `pixel_size_x_check`, `pixel_size_x_not_confirmed`, `png_listed_and_not_there` and `converted_series_without_png`. `verify` says `NOT VERIFIED` for an `.ims` without a calibration whose OME-TIFF has the pixel size that Bio-Formats gives (as 1.4.0 or earlier wrote it); another size gets a line `NOT CHECKED`.

**What to do.** After an update from an earlier version, run all steps once before `qa_full_run`: the tables of an earlier version do not say what was compared. When a PNG is gone, run `--steps render`.

### 87. `.vsi`: refused when a stack folder is missing or the file is cut short, and compared with the size in the file

**What changed.** A `.vsi` names its images, and the pixels of each lie in a folder of its own, `_<name>_/stack<number>/`. Bio-Formats 8.0.0 does not look at the number: when one folder is missing, it gives the later images the
width, the height and the pixel size of others (known issue 146). Now the list in the `.vsi` is read, and a file whose folders are not those that it names is refused. The pixel size in X, Y and Z is compared with the
one that the list states for the image, with its unit. A small preview, for which the file states no size, gets none. An `.ets` file that holds an image of another width and height than the `.vsi` names for its folder,
for example from another recording with the same name, gets no pixel size. Where only the number of tiles shows it, and for one image alone, the size stays with a WARNING that it was not compared.
A `.vsi` that was itself cut short, while its folders are whole, is refused too, when it names a place behind its own end: Bio-Formats then gives the images that it read until there, and the others were missing without a word (known issue 232).
When a copy that was cut short lies in the sources beside the whole file, the whole one is converted, whichever path is shorter; the reason in `catalog_files.csv` ends with `canonical rule: this copy is incomplete; pixel files identical, header file differs` (known
issue 209). A cut `.vsi` alone, of which only the overview can be read, has the class `unreadable` and no longer `header_only`: `the source file is incomplete: ...; only its overview picture can be read`. When a file with the same pixel files as another one gives no
image, the other one is converted, with the reason `taken in place of ...`.

**What you see.** `REFUSED_INCOMPLETE_SOURCE`, exit code 1, and the names of the missing folders. A complete file is converted as before.

`python -m improc verify` reports an output that an earlier version made of such a file, and that is in `_superseded/` now, as `MISSING` with its new place, and ends with exit code 1 until the complete file was converted.

**What to do.** Copy the `.vsi` again together with the whole folder `_<name>_`, and run all steps again. For what an earlier version converted, compare the number of images with the software of the microscope, or run `python -m lmproc.tools.check_sources`
over the `.vsi` files. If the folder does not exist any more, `convert.on_incomplete_source: convert` writes what is there, without a pixel size
where it is not certain. Do not use what 1.4.0 or earlier made of such a file: the width, the height and the scale bar can be those of another image.

### 88. `.nd2`: compared, and no size for an image that is not calibrated

**What changed.** The pixel size and the Z step of an `.nd2` are read a second time with the library nd2, and compared (known issue 147). When the file says that the image was never calibrated, the OME-TIFF has no `PhysicalSize`
and the PNGs have no scale bar; up to 1.4.0 it had 1 µm per pixel. A file that NIS-Elements wrote again, for example when a field was recorded with another zoom under the same name, can hold the former calibration too. Bio-Formats then takes X from
it, and Y from the valid one. The valid size is put in for X when nd2 reads the same value in X and Y as Bio-Formats in Y; every other difference is refused. Where Bio-Formats gives no step in Z and the file states one, it is put in. An image that an
earlier version made without it is not made again; use `--force` for it.

**What you see.** A row in `reports/metadata_corrections.csv` for a size that was put right. `pixel_size_check` in `conversion_log.csv` is `ok` where it was `not_checked`. An image without a calibration has a row in `scale_bar_missing.csv`.

**What to do.** Run all steps over the output folder of the earlier version, with the source files in their place: `convert` finds the images with a wrong size, names them in `run.log` and makes them again (entry 78).

### 89. Pixel size of `.lsm`, `.oif`, `.oib` and `.oir`: checked, and none for an axis that is no length

**What changed.**
- `convert` compares X, Y and Z of every image of these formats with the size that the file states, and refuses an image for which they differ
  (`convert.on_pixel_size_mismatch`). An `.lsm` and an `.oir` are read without Bio-Formats; for an `.oif` or `.oib` the value comes from another entry of its text
  than the one that Bio-Formats takes for X and Y, and from the same one for Z. In 584 images of 570 public files all are equal.
- The rows of a line scan are times. Bio-Formats gives them the height of a pixel, so 1.4.0 and earlier wrote a `PhysicalSizeY` in µm for them (known issue 148). It is left out now (not with `convert.on_pixel_size_mismatch: ome`, entry 78),
  as is that of an x-z scan of an `.oif`, `.oib` or `.lsm`, whose rows are planes: Bio-Formats does not give it their distance.
- The distance between planes is left out for an image of one plane when the file states none (`.oif`, `.oib` and most `.lsm`): 1.4.0 and earlier wrote the 1 µm or
  10⁻¹³ µm of Bio-Formats.
- An image gets no pixel size, and so no scale bar, on an axis for which an `.lsm` states two different sizes (in its first entry and in its scan settings), in X and Y when an `.lsm`
  holds the mean of regions or a point scan, and where the two settings texts of an `.oir` differ and the image cannot be compared with the last one. None of the 380 public `.lsm` and
  `.oir` is so; `reports/metadata_corrections.csv` gives the reason for each axis.

**What you see.** `pixel_size_check` in `conversion_log.csv` is `ok`, and `pixel_size_x_check` is `confirmed`. The OME-TIFF of a line scan has `PhysicalSizeX` only, and its scale bar is as before. What was left out is
in `reports/metadata_corrections.csv`. `python -m lmproc verify` fails for a line scan that has the `PhysicalSizeY` of Bio-Formats.

**What to do.** Run all steps over the output folder of the earlier version, with the source files in their place. `convert` makes the line scans again and names them in `run.log`;
images of one plane stay as they are. Do not use a length in Y, or an area, that you measured in the OME-TIFF of a line scan. All scale bars of these formats that 1.4.0 and earlier drew are right; for
strongly zoomed `.oif` and `.oib` images see known issue 151.

### 90. Scale bars of FLIM maps

**What changed.** A map with fewer pixels than the image has the bar of its own pixels, when the `.lif` states their size; else it has no bar, and the reason stands in the notes of the figure (known issue 149). The maps follow the settings
of `render.scale_bar`.

**What you see.** `analyse` makes the FLIM figures of an earlier version again when they have a bar.

**What to do.** Run all steps, with the `.lif` files in their place (entry 122). In an earlier figure the length of the bar is its label times (columns of the image / columns of the map).

### 91. `convert` moves the pictures of an earlier conversion away

**What changed.** When `convert` writes another OME-TIFF for an image that was converted before, it also moves the PNGs, the figures and tables of `analyse` and the combined PDF of the earlier one to the `_superseded/` folder beside
them (known issue 150). It does so before the new conversion when the earlier image is known to be wrong, and also when its source file is refused as incomplete. Up to 1.4.0 they stayed until `render` and `analyse` ran again. Nothing is deleted.

**What you see.** A line for each source file in `run.log`: `N picture(s) and table(s) of the earlier conversion of M image(s) are moved to _superseded/`. After `--steps convert` alone, such an image has no
PNG. On Windows, a file that another program holds open stays, and a `WARNING` names it.

**What to do.** After `--steps convert`, run `render` and `analyse` as well, or all steps.

### 92. Time between the time points of `.lsm`, `.oif` and `.oib`

**What changed.** The time between two time points in the OME-TIFF (`TimeIncrement`, which other programs show as the frame interval) was the number of Bio-Formats, which is not the time
that passed (known issue 152). It is now the mean time between the time points, from the times that the microscope wrote for each plane.
- A time series of an `.oif` or `.oib` had an interval that was too long by one part in n − 1, for n time points: 1 % for 100 time points, a factor of 2 for two.
- A time series of an `.lsm` had the interval that was set at the microscope, for example 20 s where 20.8 s passed, or 0 s for "as fast as possible" where 1.94 s passed.
- An image with one time point had an interval of 1 s. It has none now; nor has a time series whose time points are not at equal intervals (more than 10 % from the mean), or whose
  planes have no times.
- In an `.oif` or `.oib`, planes without a time of their own (images of the reference scan) had the times 0 s, 1 s, 2 s and so on (`DeltaT`). They have none now.

**What you see.** A row in `reports/metadata_corrections.csv` for each image that is converted. The `.lsm` images of an earlier version are converted again, because of their date (entry 100); one whose file states no date is not. The `.oif` and `.oib` images of an earlier
version stay as they are: `convert` names those with a wrong interval in a `WARNING`, also when their source files are not there. These have a `WARNING` of their own, because the new catalogue does not hold them. `python -m lmproc verify` fails for a time series of these formats whose interval is another one than this version gives (`time_increment_s`). Where this version gives none (time points that are not at equal intervals, or planes without times), a line
`NOT CHECKED` below the result gives the interval in the file, and the exit code does not depend on it.
The time of each plane (`DeltaT`) was right, except in the images of the reference scan above, and `analyse` takes it for `t_profile.csv`, so no table or figure of a time course changes: an image of the reference scan has one time point. For an image with one time point the time between time points does
not make `verify` fail either; lines below the result name it (`NOT CHECKED`) and the first of the plane times that the source does not state. (An `.lsm` of an earlier version fails because of its date, entry 100.)

**What to do.** If you read the interval of such a time series from the OME-TIFF in another program, take it from this version: run `--steps catalog,convert --match "[.](lsm|oif|oib)$" --force`, then the other steps. Without the source files, take the interval
of a time series from the times of its planes (`DeltaT`) in the same OME-TIFF; an image with one time point has none. Speeds, rates and
time axes that were calculated from the interval of an earlier OME-TIFF are off by the factor above.

### 93. Several FLIM images in one series

**What changed.** Each has files of its own, `<base>__<name of the FLIM image>__flim_...`; up to 1.4.0 the last one replaced the others (known issue 153). Series with one FLIM image keep their names.

**What you see.** More figures and tables for such a series.

**What to do.** Run all steps (entry 122): such series are recognized. `lmproc.qc flim-flags` reads only the names of series with one FLIM image.

### 95. `.ims` of Andor Fusion: the distance between the planes is the step

**What changed.** Fusion (the software of the Dragonfly) states the first and the last focus position of a stack. For 51 planes these are 50 steps apart, and Bio-Formats divides by 51, so the OME-TIFF had 0.196 µm where the
step was 0.2 µm (known issue 155). `PhysicalSizeZ` is now the step that the settings in the same file state (`ResolutionZ`), when that and the two positions agree. Without these settings nothing is changed.

**What you see.** A larger `PhysicalSizeZ` for these stacks, by n / (n − 1) for n planes, a row in `reports/metadata_corrections.csv`, and `pixel_size_check` `ok`. X, Y and the scale bars are as before.

**What to do.** Run all steps over the output folder of the earlier version, with the source files in their place: `convert` names these stacks in `run.log` (`NOT ACCEPTED AS DONE`) and makes them again. Heights, volumes and
three-dimensional views that you made from the earlier OME-TIFF are too small in Z by the same factor.

### 96. Smaller resolution levels of an `.ims`: 2, 4, 8 and so on times the size of the full image

**What changed.** Imaris makes a smaller level from the means of two pixels and leaves an odd last one out, so a pixel is exactly twice as large as one of the level before. Bio-Formats divides the full length by the number of
pixels that remain, which is up to 1.5 % too much in X and Y and more in Z (known issue 156). The size is now that of the full image times 2, 4, 8 and so on, by the numbers of pixels of the two images. Where the numbers of
pixels do not fit that, nothing is changed, and the size counts as `NOT COMPARED`. An `.ims` that Imaris made from a Zeiss `.lsm` gets the pixel size with all its digits, where Bio-Formats takes one with three decimals.
Where the file states no length, a level is compared with 2, 4, 8 and so on times the size that Bio-Formats gives for the full image: one of an earlier version that does not fit is made again, and one that fits is `NOT COMPARED`.
Without h5py the length cannot be read. A level that no run of this version has compared with it is then `NOT COMPARED`, and for X the reason gives the size that follows from the full image when it is another one. Only a level of
1.3.1 or earlier that is wrong by more than about 40 %, as one with the size of the full image is, is made again. Run `--steps catalog,convert` with h5py to put the others right. The step of entry 95 is not known without h5py, either.

`convert` and `verify` accept no difference any more between the pixel size of an `.ims` and the length that the file states (tolerance 10⁻⁶); 1.4.0 accepted 5 %.

**What you see.** Another pixel size for a level (`__s01_` and higher) of an image with an odd number of pixels, and a row in `reports/metadata_corrections.csv`. The full image, `__s00_`, is as before, but for one from an `.lsm`.

**What to do.** As in entry 95. Measure on the full image, not on a smaller level.

### 97. A cut photo of a slide in a `.czi` is refused

**What changed.** A slide scanner stores a photo of the label and one of the whole slide in the `.czi`, and ImProc converts them like the scans (`..._label_image`, `..._macro_image`). When such a photo is stored
in several tiles, Bio-Formats can give a part of it only (known issue 157). `convert` compares the size of the image with that of the photo in the file, and does not write an image that is not the whole photo.
The scans and the other photo of the file are converted as before.

**What you see.**
- `ERROR ...: Bio-Formats gives a part of the photo of the whole slide only: 422 x 2030 pixels. The file holds 2900 x 2030 pixels in 8 tile(s)` in `run.log`, the status `REFUSED_CUT_PHOTO` with this reason in
  `meta/<base>.conversion.json` and in the tables, and exit code 1, on every run. The same status is given to a photo with several planes (channels, or scenes that lie
  over each other), of which Bio-Formats gives the first one only, to one that gets a border that is not in the file, and to one whose size in the file cannot be read.
- `catalog` gives the reason in `catalog_files.csv` and as a `WARNING`. It also names a photo of which Bio-Formats gives no image at all (`the file holds the photo of the whole slide ..., of which Bio-Formats gives no
  image`); this is no failure, because nothing wrong is written.
- The picture that an earlier version wrote of such a photo is moved to `_superseded/`, its PNGs too when `render` runs.
- `python -m lmproc verify` refuses such a photo as a source (exit code 2).
- A photo in 8-bit colour of at most 1,024 pixels on its longer side is skipped by `catalog` as a thumbnail, as before, so it gets no status and does not change the exit code; the `WARNING` and the reason
  in `catalog_files.csv` are there. In 1.4.0 a `.czi` with such a photo ended the run after `convert` with `TypeError: expected str, bytes or os.PathLike object, not float`; the later steps run now.

**What to do.** Look at the photo in ZEN, and export it there if you need it as a file. The scans need nothing. When you used the `..._macro_image` of an earlier version, compare its width and height with those of the photo in ZEN.

### 98. An `.ims` without a known pixel size gets none

**What changed.** A program that makes an `.ims` from pictures without a pixel size states the number of pixels as the length, and that reads as 1 µm on every axis. The image and its smaller levels have no `PhysicalSize` and no
scale bar now (known issue 158). An `.ims` with 1 µm on one or two axes only keeps its size, and is named in `run.log` when these are X and Y (entry 78).
An `.ims` whose unit is no length, such as `Pixel`, has no size either; an image that 1.3.1 or earlier made of it, with the number as micrometres, is made again.

**What you see.** A row in `scale_bar_missing.csv`; the reason is in `reports/metadata_corrections.csv` and in `pixel_size_x_note` of `conversion_log.csv`. `convert` makes such images of an earlier version again.

**What to do.** Take the pixel size from the record of the microscope. If it is truly 1 µm on all three axes, convert this image with
`convert.on_pixel_size_mismatch: ome`, `--force` and `--match`; the size of Bio-Formats then stays.

### 99. Tile scans and wavelength scans of a `.lif` are compared with the second decoder

**What changed.** `convert` compares every tile of a tile scan, every plane of a wavelength scan and line scans over time with liffile, as it does with the other images of a `.lif` (known issues 159 and 160). 1.2.0 to 1.4.0 left the first two out
and accepted them (`not compared`), and refused line scans.

**What you see.** `identical` in `second_decoder` of the conversion record. An image of an earlier version that can be wrong is named in `run.log` (`NOT ACCEPTED AS DONE`) and converted again, and so is one that has the channel names of another image of the same name (known issue 166). With liffile 2026.10.3 or later, 1.4.1 and 1.4.2 do not ask that second question (known issue 331); 1.5.0 does. When its pixels are wrong, it ends with
`FAILED_VERIFICATION` and exit code 1, and its earlier files are in `_superseded/`.

**What to do.** Run all steps over the earlier output folder, with the source files in their place. Do not use the OME-TIFF, the pictures or the numbers of an image that fails, and replace them where you have used them.
A tile scan or wavelength scan of an earlier version that is not in doubt stays as it is, and a `WARNING` says that it was not compared. To have it compared, too, run `--steps catalog,convert --match "[.]lif$" --force`, then the other steps.

### 100. The date and time of a Zeiss `.lsm` are those of the microscope's computer

**What changed.** The time of acquisition is the one in the file, to the second, and the day is the one of this time; your `timezone` changes nothing for these files. Before, the time was 5 hours later, and LmProc took it as UTC and converted it to your `timezone` for the day (known issue 164).
A number in the file that is no date gives no date now; Bio-Formats made one of it, such as one in the year 27380970. What was converted with such a date is made again too.

**What you see.** Another `AcquisitionDate` in the OME-TIFF, 5 hours earlier. In the tables, `date_source` is `metadata(Zeiss Sample0Time, local)` and `acq_utc` is empty. Some images get another date and another output folder:
those taken before 3:00 in Vancouver, for example, now have the next day, and those taken after 18:00 in Berlin, 13:30 in India, 10:00 in Tokyo or 9:00 in Sydney the day before (an hour earlier
where summer time was in force). Earlier conversions are named in `run.log` (`NOT ACCEPTED AS DONE`) and made again. An
image that belongs to another day now is converted into its new folder; a `WARNING` names the earlier folder and the new one, and the earlier files stay where they are.
A `WARNING` of `render` names the images that `render.display_groups` still has under the earlier folder: write the new names there and run `--steps render,analyse`, or their pictures are not on the range of the group (known issue 570).

What was confirmed in `sessions.csv` goes with the images to their new day, and no image gets names that were confirmed for others, but for one case that `catalog` does not name: a deconvolved image whose raw `.lsm` is away in a later run goes to the row of its own time, and gets the names of that row (known issue 250). In its first run, `catalog` compares image by image with the catalogue that the earlier version left in `work_dir`. A row is confirmed when all its images had the same names;
`run.log` names the rows that got their names from another day. Where that is not certain, nothing is confirmed in the row any more: its images had different names, or one had none, is new in this run or comes from another folder, or a file that shows it was changed or is missing. A `WARNING` names such
rows, and their images get the folder of the proposed names (with `Xx` for the organism when `naming.organisms` names none for them) and the status `TODO`. This can happen to a row that was right, because a row that you confirm again costs a minute and a wrong name does harm.

- An image that is not there in the first run, on a disk that is not connected for example, is compared when it comes back. The row of its day can then lose its names, also when you have confirmed it in the meantime: when the image had other names, or none, and the row does not say so yet. Write the names again; they stay.
- An image that is new after the first run gets the confirmed names of the row of its session and day, as in every version, unless the earlier version would have put it into a row with other names and the row does not say so yet, or the row is still one of the earlier version, whose images were not there until now: then nothing is confirmed in the
  row any more, and the `WARNING` names it. If the new image shows another sample, put it into a session folder of its own (step 3).
- While neither the last run of the earlier version nor a run of this one has found an `.lsm` image, there is nothing to compare: the rows of the earlier version keep their names, and `catalog_version` stays empty in them. The first `.lsm` image takes the names out of these rows of its session, once, with the same `WARNING`. When another session has an `.lsm` image, the rows count as compared: names that were confirmed for an `.lsm` image that was away both in the last run of the earlier version and in the first run of this one then stay in the row, also for a new image, without a message (step 1 prevents it).
- An image whose session folder was renamed, or that was moved to another one, before a run of this version had found it is known again by the name of its file and by its time (an image without a time only at its place, and an `.oib` or `.oif` only when its day is the same, too). The column gives its names of before, but they are not confirmed for the new folder. An image that you
  move later, or whose session folder you rename later, counts as new in its new folder: it gets the confirmed names of the row there, if there are any, and no message gives its names of before.

The new column `confirmed_up_to_1.4.0` says what the images of a row had:

| In the column | Meaning |
|---|---|
| `2021-11-18: Ab leaf` | images that stood in the row of that day had these names |
| `leaf_2 on 2021-11-18: Ab leaf` | the same, in the row of another session |
| `row of 2021-11-18: Ab leaf` | calculated from the time of an image: the earlier version would have put it into that row. The image was not in the last run of the earlier version or stood in a session without `.lsm` images, or you moved it since, or the list below or the catalogue of the earlier version is missing |
| `2021-11-18: nothing`, `new images: nothing` | nothing was confirmed for them |
| `2021-11-18: not known` | it is not certain what these images had: rows of `sessions.csv` had been changed by hand, the list below was changed or is missing, the earlier version was used again, or another configuration uses the same table and has a session of the same name |
| `this row: Ab leaf` | the row itself had these names before they were taken out |

Two files lie beside `sessions.csv`. `lsm_names_up_to_1.4.0.csv` lists each image of a session with `.lsm` images, with the row and the names that it had. `sessions_up_to_1.4.0.csv` is the table as it was; it is written only when something that you wrote into a row is not there any more or went into another row, and later copies have a number.
A row whose images all stand in other rows now is removed from the table: its names are in the column `confirmed_up_to_1.4.0` of the new row, and a row in which you had written something is in the copy. When the column says `not known`, the names are only in the copy.

**What to do.**
1. Before you install this version, connect all your disks and run `--steps catalog` once more with the earlier version, because only the images of its last run are known with their names. Until the first run of this version is over, rename no folder, change no day in `sessions.csv`, add no rows for the right days, and keep
   `<work_dir>/catalog_series.csv`. Otherwise rows have to be confirmed again.
2. Run `--steps catalog` with this version, with the same configuration (also the same `timezone`) and the same disks. It writes the list `lsm_names_up_to_1.4.0.csv` beside `sessions.csv` and, when names go to other rows, a copy of the table: when you may make no file in that folder, the run stops before it changes anything, and a person who may has to run it. The same
   holds for a later run in which images come back or a row loses its names. Then make a copy of the list. When several people share `config_dir`, give all of them the right to write `sessions.csv` and the list, by a group to which each of them belongs, and use a symbolic link, not a hard one, for a table that has two names: `catalog` puts a new file in the place of the table.
3. Look into `sessions.csv`. The rows to fill in have the `status` `TODO: organism not confirmed by owner`; the `WARNING` names ten of them at most, and only in the run that took their names out. Write `organism_confirmed` and `description_confirmed` before you convert. One row holds the names of one session and day. Images of the
   same day that need different names need session folders of their own. The name of such a folder holds no date, or the day that these images have now; with another day in it, the images can stay in the row of a folder that is named for their day. Move their files, run `catalog` again, look that each new folder has a row of its own,
   and write the names into the new rows.
4. Run all steps over the earlier output folder. Look at the new images. Then delete the earlier ones that have the `image_now_status` `ok` in the table `earlier_images.csv` in `work_dir`, with their pictures and tables, and a whole folder only where the table says `True` (entry 154). From then on
   `improc verify` names their files as `MISSING` and ends with exit code 1; nothing else is wrong.
5. Correct dates and times of `.lsm` images that you took from ImProc.

Keep the list `lsm_names_up_to_1.4.0.csv` and the columns `catalog_version` and `confirmed_up_to_1.4.0` afterwards. Do not save the list with a spreadsheet program, which changes its days. When one of the two columns is missing, rows that you have confirmed can lose their names in the next run, with the same `WARNING`: write the names again.
When the list is missing or was changed, a row that you have confirmed can lose its names when another image comes into it, and an image for which nothing was confirmed can get the names of its row: put the copy of the list back and run `catalog` before you write names again, otherwise the row can lose them once more. Do not put `sessions_up_to_1.4.0.csv` in the place of `sessions.csv`:
names that the `WARNING` took out can be confirmed again then. Do not run 1.4.0 or earlier with the same `config_dir` again: it files the images under the wrong days, and in the next run of this version rows that you have confirmed can lose their names.

### 101. An `.oir` file that was cut short is refused

**What changed.** `convert` compares the length that the head of an `.oir` gives with the size of the file (known issue 161).

**What you see.** `REFUSED_INCOMPLETE_SOURCE`, exit code 1 and an `ERROR` line with the number of missing bytes for a file that was cut short. The output of an earlier version goes to `_superseded/`.

**What to do.** Copy the file again from where it was first saved. `python -m lmproc.tools.check_sources <folder>` finds such files without a conversion.

### 102. Divided `.czi` recordings and `.nd2` files that are TIFF files inside

**What changed.** They are checked for missing parts (known issue 162).

**What you see.** `REFUSED_INCOMPLETE_SOURCE` with the name of the missing file. What an earlier version made of such a file is moved to `_superseded/`. A later file without the first one (`Exp (1).czi` without `Exp.czi`) can be `unreadable` in `catalog_files.csv` instead, with the same reason and exit code 1. What an earlier version made of it then stays where it is, and a `WARNING` of `convert` names it (`were not compared with anything`, or, when the first file is there again, `were made by an earlier run without a file of their recording`): do not use it, and move it away as in entry 111. A `WARNING` for a `.czi` that holds fewer channels, Z positions, time points, scenes or tiles than its
metadata state, for one in which some planes of a mosaic lack tiles that others have, and for one that was stopped within a stack, with the number of planes that were never recorded and are black.

**What to do.** Copy all files of the recording into one folder, and run all steps again. An image that was made without a file that is there now is made again; what was made of a later file without the first one has to be deleted (entry 149).

### 103. `python -m lmproc verify` looks at the source file first

**What changed.** A source file that is not complete ends with exit code 2 and nothing is verified (known issue 163). A file that ends in zeros or was not closed gets a `WARNING` and a row.

**What to do.** If you verified OME-TIFFs against copied files with an earlier version, run it once more.

### 104. SEmProc: micrographs whose grey values run from light to dark are refused

**What changed.** A TIFF that says that 0 is white, or whose colour table runs from light to dark, is a failed item. Until now its negative was written (known issue 165).

**What you see.** Exit code 1, and a row in `catalog/errors.csv`.

**What to do.** Use the file as the microscope software wrote it. If an earlier result came from such a file, its OME-TIFF and PNGs show light and dark exchanged: replace them.

### 105. Channel names that can be read in two ways

**What changed.** A channel whose name holds a fluorophore and also a word for transmitted light, such as `GFP trans-Golgi`, has the role `UNKNOWN` (known issue 167). `pH` in a name is no such word any more:
a channel `Alexa Fluor 660 goat anti-mouse IgG antibody/pH 7.2` of a Nikon `.nd2` has the role `FL` and a colour, and is in the merges.

**What you see.** A channel that is `UNKNOWN` is drawn in grey and is in no merge. PNGs with other names or more merges; the earlier ones go to `png/_superseded/`.

**What to do.** No setting changes this. Use the grey PNG or the OME-TIFF of the channel, or give the channel another name in the software of the microscope, save the file, and run all steps again.

### 106. Histograms of colour-camera images of more than 8 bits

**What changed.** The curves are pixels per grey value. Earlier they were counts of bins that grow in width with the grey value (known issue 168).

**What you see.** `analyse` makes such figures again and says so in `run.log`; their CSV has a new column `drawn`.

**What to do.** Run all steps over the earlier folder, and replace such figures where you have used them.

### 107. Settings under `render:` and `analysis:` that changed

**What changed.** `render` with `--match` or `--limit` names the members of a display group that stay on an earlier range. `render.time_mode` is followed: with `first` there is no maximum over time. A changed `render.max_png_px` gets a `WARNING`
with the command that applies it. `analyse` compares the settings of the figures that are there with those of the run, and names them in one `WARNING analyse` when they differ. After a change of the percentiles or of a display group under `render:` it makes the figures again; after any other change `--force` does (known issues 122 and 169).

**What to do.** Over the output of an earlier version, run all steps once first (entry 122). Then run `render` without `--match` and `--limit`. For the figures, run `--steps analyse --force`, with `--match` for some images.

### 108. Float micrographs, methods text, Hitachi files and linked folders

**What changed.** (1) `min`, `max` and the histogram of float micrographs hold the values of the image. (2) The methods text names only the steps that ran, says for how many micrographs no date was read, and gives the chamber pressure of Zeiss
micrographs that were not recorded in high vacuum, and says for how many. (3) A Hitachi TIFF with several images is a failed item. A text file that begins with `[SemImageFile]` is always treated as a sidecar. Lines of vendor text that are no key of their own are kept
as `<key> (line <number>)`. A folder below a source that is a link gets a warning; it is not scanned, as before (known issue 170).

**What you see.** Exit code 1 and a row in `catalog/errors.csv` for (3), and perhaps more micrographs.

**What to do.** Run all steps again for folders with float micrographs, or whose methods text you used. Save each image of a Hitachi TIFF as a file of its own with a sidecar of its own. For a sidecar that could not be read, save it as UTF-8 text under the same name in a copy
of the folder (SEmProc reads UTF-16, UTF-8 and cp1252 only), or leave the file out with `exclude_globs`. Give the folder that a link points to under `sources`.

### 109. PNGs of thin line scans and of further colour channels

**What changed.** Line scans of one or two rows get their PNGs, and so does every colour channel of an image that has several (more than one image of a colour camera in one). Up to 1.4.0 `<base>__rgb.png` of such an image showed the highest value of all its colour channels (known issue 171).

**What you see.** PNGs that were missing. `convert` makes images with several colour channels again (`NOT ACCEPTED AS DONE` in `run.log`), and each table `<base>__rgb_histogram_c<N>.csv` holds its own channel only. `png_skipped.csv` can have the variant `all` for a series that ended with an error.

**What to do.** Run all steps once over an earlier output that holds such images. When `render` then says that the projection of an image `has no pixels` (a line scan of one or two rows that is much longer than `render.max_png_px`), the exit code is still 1: run `--steps catalog,convert,render,analyse,report --match "<part of its path>" --force` for it.

### 110. Times of `.oir` time series, and exposure times of `.czi` images

**What changed.**
- `.oir`: `DeltaT` of the planes of a time series is the time that the microscope wrote into the frames, counted from the first time point (known issue 105). Bio-Formats 8.0.0 gives multiples of the time that one scan takes, so the times were too short
  when the microscope waited between the scans. All planes of one time point, also those of a stack, have the time at which it began. When the frames do not hold their times, or these do not fit the dates of the frames, the planes get no `DeltaT`.
- `.czi`: `ExposureTime` of the planes is the time that the file records for the channel (known issues 93 and 104). Bio-Formats 8.0.0 gives the milliseconds in the settings of the experiment as seconds, and also counts the tracks that were switched
  off. When the file records no time for the channel, or the planes of a channel have different times, they get none. Where Bio-Formats gave no exposure time, there is still none, also when the file records one.

**What you see.**
- `Plane.DeltaT(corrected)`, `Plane.ExposureTime[C0](corrected)` and so on, or `(removed)`, with the old and the new times or the reason, in `reports/metadata_corrections.csv`.
- For an `.oir` with pauses, another `time_s` in `<base>__t_profile.csv`, and another time axis in its figure. For a `.czi`, another `exposure_s` in the tables of `analyse`, or an empty one.
- Images that an earlier version converted stay as they are. While their source files are there, `convert` names them in a `WARNING`, and `python -m lmproc verify` ends with a `FAIL` and exit code 1 for them.

**What to do.** Run `--steps catalog,convert --match "[.](oir|czi)$" --force` over the earlier output folder, then the other steps. The pixels do not change, so images, scale bars and intensities stay as they were. Correct a time course of an `.oir` that you
have used. If you copied exposure times of `.czi` images into an input table of `lmproc.qc`, replace them and run its steps again. An image whose source file is not there now is not named. Its right times are in
`meta/<base>.original_metadata.json`: for a `.czi`, under `global`, `Information|Image|Channel|ExposureTime #1`, `#2` and so on, in nanoseconds, in the order of the channels (without a number when there is one channel); for an `.oir`, under `series`,
`axis step #N` with the number N for which `axis axis #N` is `TIMELAPSE`, the interval that was set, in seconds (`0.0`: none was set, and the earlier times are right).

### 111. A `.czi` of which Bio-Formats gives wrong images is refused

**What changed.** For rare files Bio-Formats 8.0.0 puts blocks of a `.czi` at the wrong place, leaves them out or does not decode them, without a message (known issues 110 and 174). `catalog`, `convert` and `python -m lmproc verify` compare every block with the list of
blocks in the file, and refuse a file in which they differ. `convert` does this for the images that it converts, and not for those that are done already: so run it with `catalog`. Three of 891 public files are refused for this: a line scan over Z and time with 1,920 of 2,000
planes black, a slide scan of which the file holds smaller copies only, and raw data of an ApoTome, of which the image was the first of three exposures. A mosaic of which one channel lies a few pixels beside the others is converted as before, and says so (known issue 207).

**What you see.**
- The file is `unreadable` in `catalog_files.csv`, with a reason that begins with `Bio-Formats reads this file wrongly:`, and the exit code is 1. A reason that begins with `the file is damaged, or a program changed a part of it only:` says that the
  blocks themselves and the list of blocks do not agree. `python -m lmproc verify` ends with exit code 2 and the same reason.
- The images that an earlier version made of such a file stay where they are; no step moves them. Every run with `catalog`, `convert` or `report` names them in `run.log`: `WARNING convert: ... image(s) that an earlier version converted were not compared with
  anything: their source file is there, but the catalogue has no image of it`. The same line names the images of every other file that is `unreadable` now, for example because of its name (entry 71) or because one tile only of a mosaic is read (entry 74);
  `catalog_files.csv` gives the reason of each.
- `WARNING ...: the tiles of a mosaic do not begin at the same place in all channels, ...` names a channel that lies beside the others, and by how many pixels: in `run.log`, also for images that an earlier version converted, in the column `source_check_note` of
  `conversion_log.csv`, and as a TODO in the methods text. The status stays `ok`, and the exit code does not change.

**What to do.**
1. Do not use the images that the first `WARNING` names before you have compared each of them with what ZEN shows. Keep their names.
2. Export the images of the file from ZEN, or save each of them there at its full size as a file of its own. This was not tried in ZEN itself. Of a damaged file, take a new copy from where it was recorded. **Raw data of an ApoTome** (the reason names compression 121) have to be
   calculated first: the three exposures, with the grid at three places, give one image without its stripes. ZEN has the function `ApoTome RAW Convert` for this. Save its result as a new `.czi`, convert that, and note the settings of the function. What
   an earlier version made of such a file is one exposure with the stripes of the grid: do not measure intensities in it.
3. Move the refused file out of the folders of `sources`, or name it under `exclude_files`, with every exact copy of it (class `duplicate` in `catalog_files.csv`): else the copy is refused next. Then run all steps; the exit code is 0 again.
4. Move away the images of step 1 as in step 4 of entry 74. While they are there and the refused file is not, `run.log` says that their source file is missing: do not put it back.
5. Move a channel that lies beside the others back by the pixels that the `WARNING` names, before you compare channels pixel by pixel. Merged pictures that you made of such an image with an earlier version show the channels beside each other, too.

### 112. A `.czi` with an enlarged image that Bio-Formats does not read as such is refused

**What changed.** The calculated image of a localization microscope (PALM) covers, for example, 256 x 256 pixels of the camera and is stored with 2560 x 2560. Bio-Formats takes the stored size only when the file has the mark of such a microscope and
at most two images. Otherwise it reads the first bytes as if the image were stored small, and the rows come out displaced (known issue 175).

**What you see.** The file is `unreadable` in `catalog_files.csv`, with the reason (`a tile that covers ... pixels is stored with ... pixels`), and the exit code is 1. `convert` names the images that an earlier version made of such a file.

**What to do.** Do not use those images. Export the calculated image from ZEN, or save each image of the file as a file of its own.

### 113. An `.nd2` that Bio-Formats cuts otherwise than the file says is refused

**What changed.** The numbers of planes, time points, positions, pixels and values per pixel that the library nd2 reads in an `.nd2` have to be those that Bio-Formats gives (known issue 176). Up to 1.4.0, an image with other numbers was
recorded as `not compared` and passed. A recording that was stopped before its end states more steps of its outermost loop than it holds, mostly time points: this number is left out, and those of the loops inside it are compared. An
`.nd2` of the older kind (JPEG 2000) and a file that nd2 cannot open are still `not compared`. One kind of file is compared for the first time and stays `ok`: where Bio-Formats gives each time point of one position as an image of its own,
each image is a whole time point, and the column `second_decoder_reason` of `conversion_log.csv` says which one.
`python -m lmproc verify` compares the planes of a `.lif`, `.nd2` or `.ims` with those of the second decoder too. Before, it said `VERIFIED` for an OME-TIFF with the same mixed stacks.

**What you see.** `FAILED_VERIFICATION` with `second decoder: the file holds 11 time point(s), 7 plane(s) in a stack, 1 position(s), and Bio-Formats gives 1, 11, 7` in `run.log`, the image in `tif/_failed/`, no pictures, and exit code 1. An image that an
earlier version made is named (`NOT ACCEPTED AS DONE`) and goes to `_superseded/` with its pictures. `lmproc verify` ends with exit code 2 and `are not confirmed by a second reader`; it decodes these sources twice and takes longer.

**What to do.** Do not use the earlier image, its projection or numbers measured in it. Read the file with NIS-Elements, or with the library nd2 in Python (`nd2.imread`).

### 114. The blinded sheets show the channel of the flag, and the averaged documents say only what the tables hold

**What changed.** The blinded sheets show the channel that the intensity flag of an image rests on. Before, they showed the green channel in most studies, also for a label in another channel. A reference is shown in the channel in which it was compared, on the same control
scale, so that its row looks like the others (known issue 178). The averaged documents show fluorescence only, give the range of each group, and name no microscope, no plants and no quality of fits that the tables or the configuration do not hold. A document
describes one channel. An image whose flag rests on another of its expected channels is named on the cover, and has no value on the pages with signal (known issue 179).

**What you see.** `consolidate` prints a `WARNING` with the images that were scored in another channel, and says so in the column `visual_basis` of `treatment_flags.csv`. The scores of these images, and of the derived images that take them over, still count as evidence until they are made again; the averaged documents and the summary name the images. A second `WARNING`
says that round 1 was not fully blind, when only the references had a grey middle panel: this is so for nearly all sheets of 1.4.0 or earlier. `review-select --check` ends with exit code 1 for a stored key with such images, or with references that were compared in another channel than the one shown. The codes and the images
that are drawn stay the same with the same seed. `render_list.csv`, `render_log.csv` and those of round 2 no longer hold `item_id`, `tif_path` and `expected_channel`: the key joins them by `code`. `review-sheets` needs the key beside the render list, and refuses a render list of
1.4.0 or earlier. The tables of the averaged documents have new rows (`group minimum`, `group maximum`, `references minimum`, `references maximum`). `avg-build` prints the name that it uses for each acquisition family.

**What to do.** Run `consolidate` again. When it names images that were scored in another channel, run `review-select` and `review-sheets` again, have the named images scored again, put the new keys and scores in `<qc>/visual_review`, and then run `consolidate`, `avg-thumbnails`, `avg-build` and `avg-summary`. Without such images, run the last three steps
again: they make all documents anew. A configuration that was copied from the template of 1.4.0 or earlier still holds the names of the microscopes. Write your own names under `averages.family_names` and `averages.family_short_names`, or delete these lines for neutral names, and
look at the item "Replication" under `summary.open_items`. When `consolidate` says that round 1 was not fully blind, say so with the scores, or have round 1 scored again. Give the scorer the folder with the sheets only.

### 115. `lmproc.qc`: unknown words, unfilled configurations and unchecked tables are refused

**What changed.** The words that a person types into the input tables are checked before a step starts: `em_class`, `series_class`, `unit_role`, `channel_map_status`, `assessability`, `expected_colour`, `control_tier`, `flim`, `reference_class`, `visual_score`, `action`, and the item ids in table 03, `control_items`, `parent_item`, `duplicate_sets.csv` and the tables of visual scores. A `ch_family` or `treatment` that differs only in case or spaces from its name in the configuration is refused too.
Before, "Red" was not `red`, and nothing said so (known issue 180). A configuration in which a `<placeholder>` of the template is left, or in which a rule of `flim.reference_rules` has an unknown key or mode, is refused. The steps after `intensity-report` refuse tables whose check failed, and tables that were made after the last
`intensity-report` (known issue 182). `review-sheets` (with `--qc`) and `avg-summary` look at this result now, too.

**What you see.** Exit code 1 and a line such as `refused: 03_acquisition_settings_per_channel.csv: column em_class, 1 cell(s) with a word that is not known: IT-04 (row 5): 'Red', write 'red'`. Row 1 is the header. Nothing is computed. `validate` lists the same cells as errors. A word in `em_class` that is no fluorescence class is allowed (it marks a channel without fluorescence); `validate` lists such words in a warning, except `transmitted` and `none`. For a configuration, exit code 2 and the name of the setting.
After a failed check, or when a table was made after the last `intensity-report`, a line that begins with `refused:` and says which step to run again. When `intensity-report` has never been run, the steps go on, and a line that begins with `note:` says so. Tables of 1.4.0 or earlier are accepted, with a note that their record does not say which tables were checked.

**What to do.** Run `validate` first. Correct the cells that it names, and run the steps from `intensity-metrics` on again. Results that were made with such a cell have to be made again. Always run `intensity-report` after `intensity-flags`.

### 116. `lmproc.qc`: copies are no references, and every image is counted

**What changed.** A copy of a reference, or an image derived from it, is not counted beside it, neither in `intensity-flags` nor in `flim-flags`. Images with an empty date, session, organism, family or treatment are counted in the group `(not recorded)`. The projection of a duplicate takes the visual score of the original. An empty list of laser lines
means "not recorded" (known issue 181). `flim-flags` says "not assessable" where the references are so alike that no region can be computed. After a corrected rule or published lifetime it says "pending". It uses all planes of a z-stack for the per-pixel phasor (known issue 182).

**What you see.** In studies without copies among the references and without empty cells, the tables stay the same. In others, `baseline_n`, `n_control`, limits and flags can differ. `references_excluded` names the copy ("the same acquisition as ..."), and in `flim_flags.csv` its `flag_reason` says that it is not used. When only `flim-flags flags` or `reference` is run on tables of an earlier version, a `WARNING` says that their baselines still count the copy. A copy is used in place of its original when the original cannot be used in `intensity-flags`. A group that has fewer than three different
references is no longer used by `flim-flags`. The summaries can have a new row `(not recorded)`. `avg-build` ends with exit code 1 when an image has no `session_folder`, because its document has no folder to go to. Per-pixel phasors of an earlier version are read again from the `.lif`; when that file is not there, a `WARNING` names them.

**What to do.** Run `validate`, then `intensity-flags`, `intensity-report`, `consolidate`, `avg-thumbnails`, `avg-build` and `avg-summary` again; they compute everything anew. In a study with lifetimes, run `flim-flags all` and then, when it says "pending", `flim-flags reference` before `consolidate`. Compare `flim_flags.csv` and `treatment_flags.csv` with
the earlier ones when table 04 holds a copy of a reference.

### 117. A configuration, `sessions.csv` and what is left out are checked, and nothing is passed over in silence

**What changed.** LmProc checks more before it starts, and names more in `run.log` (known issues 183 and 184).

- Configuration: each value must have the right type, and a word must be one that LmProc knows. A pair of limits, such as `render.fl_percentiles`, must have the lower number first. The colours of `render.merges` must be known ones. Windows with a `no_match_label` need names of their own. A single number is checked for its type only. The keys inside lists are checked too, and so are the file in `analysis_config` and the one in `render.scale_bar.font_path` (in a configuration for several computers, write `font_path: null` for the built-in font). `phasor.harmonic` takes only 1. A `flim` block belongs under `analysis`, and each part of it is used.
- `sessions.csv`: a table with semicolons or tabs, and dates that a spreadsheet program wrote in another form, are read. Of two rows for one session and date, the confirmed one counts, and what the other holds in columns that you added yourself is added to it. A session folder named `2030-01-18` that stands in the table as `1/18/2030` is found again. Where the changed name has no `/`, as `18.01.2030`, or is a number, as `7` for `007`, a `WARNING` names the row and the folder. A date that can be two days, two confirmed rows that contradict one another, and a table that is not in UTF-8 are refused.
- `catalog`: linked folders, which are not searched, links that lead to nothing, for example to a drive that is not connected, a source inside `output_root`, paths in `exclude_paths` and `exclude_files` that do not exist, and files that take longer than one minute are named. An `.nd2` whose end was never filled is not opened, unless `convert.on_incomplete_source` is set to `convert`.
- `convert`: images without a date, and images that no second decoder compared, are named.
- `verify`: the colours of the channels, the emission wavelengths, the magnification and the date must agree where both the source and the file state them. A fact that only one of them states, a differing excitation wavelength and the emission wavelength of a `.vsi` are listed as `not compared`.

**What you see.** Exit code 2, and a list of the wrong values with the allowed ones, for a configuration that 1.4.0 took. Exit code 1 for a `sessions.csv` that cannot be used, before anything is converted, and for a source that is left out as a link or inside `output_root`.
New lines `NOT CONVERTED` (images without a date) and `WARNING` (images that were not compared, or analysed with other settings) do not change the exit code. `verify` can say `NOT VERIFIED` for a file that 1.4.0 verified. An OME-TIFF that 1.4.0 or earlier made of a Zeiss `.lsm` is such a file, because its date is 5 hours late (entry 100). Images, figures and tables of a right configuration do not change.

**What to do.** Correct the values that the message names. When a setting had been passed over until now, run `--steps catalog,convert --force` after a correction under `constructs`, then all steps, and `--steps analyse --force` after a correction under `analysis` or in the file of `analysis_config`.
Write the dates of `sessions.csv` as `YYYY-MM-DD`, and format the columns `session` and `date` as text in the spreadsheet program. When a confirmed row is used for the first time, the images go into a new folder with the confirmed name; the earlier folder with `Xx` stays.
Once you have checked the new images, delete the earlier ones that have the `image_now_status` `ok` in the table `earlier_images.csv` in `work_dir`, with their pictures and tables, and a whole folder only where the table says `True` (entry 154). `improc verify` then names the deleted files as `MISSING`.
Give the place that a linked folder leads to under `sources`, or name the link in `exclude_paths`. A link that leads to nothing goes into `exclude_files`. Put `output_root` beside the source folders, not above them.

### 118. Figures of `analyse` as the methods document says, and a methods text of what was done

**What changed.** A wavelength scan of a Leica `.lif` has no time profile and no bleaching ratio. All bins of a histogram of whole numbers have one width. The histogram of a colour camera is divided by the width of its bins. The
image panel of a member of a display group has the range of the group, like its PNG (known issue 185). The methods text and `summary.json` take their facts from the tables and records of the archive (but for the rule for the length of the scale bars and `render.time_mode`, which are those of the configuration; known issue 186). All other numbers in
the tables of `analyse` are the same.

**What you see.** The first `analyse` over an earlier folder makes these images again, says why in `run.log`, and moves the earlier files to `_superseded/`: wavelength scans with a time profile, colour images with values above 1023,
images of 32-bit whole numbers, members of a display group (also those that `render` refuses, because their panels did not say that they have their own range), and images whose panels were drawn with other percentiles than `render` uses now. Until then the status of their analysis is `ANALYSIS_DRAWN_OTHERWISE`. When the `.lif`, or the PTU export from which its decays were fitted, is not in its place, or the
saved metadata of a `.vsi` cannot be read, the figures stay and a `WARNING` names them and the reason. A `NOTE` names the images whose histograms still have bins that grow in width; they are right and are not made again. Neither are figures `__spectral_windows` in which two channels have one colour (known issue 185, g). For most images of 12 to 16
bits the histogram then looks coarser at low grey values. After a change of the display range of a FLIM image its decays are fitted again, too, which can take minutes.
The methods text has fewer sentences when the archive holds no `.lif`, no `.vsi`, no cellSens projection or no PNG, and new lines `NOT ANALYSED` and `NOT CONVERTED` when they hold. When you run `report` before `analyse`, a `TODO` line gives the
number of images whose figures the next `analyse` makes again. When PNGs are there and the tables of `render` hold none of them, the text has a `TODO` in place of the display ranges and scale bars.

**What to do.** Run all steps over the earlier folder, with the source files in their place. Do not use time profiles and bleaching ratios of wavelength scans. To have all histograms with bins of one width, run
`--steps analyse --force`. For narrower bins set `analysis.intensity.histogram_max_bins` higher. Read the new methods text before you use it, and compare it with a text that you copied from an earlier one.

### 119. vEmProc: nothing is left out, and a comparison of nothing is no success

**What changed.** Known issues 21 and 187. `morpho` measures labels without a name and all regions that share a title. `morpho`, `mesh`, `session-read` and `export-compare` fail when they could not compare or write what the configuration asks for. `mesh` fails when the volumes of surface and voxels
differ by more than 5 %, or when the lower corner of the surface lies more than one voxel from the lower corner of the voxels of the label (entry 138). A surface with gaps or with turned triangles has no volume, and is `NOT VERIFIED`. The tables name their session. In `traced`, a slice inside an object that has an empty slice on one side only is `uncertain`, not `yes`. `mrc` names volumes that end in slices of zeros.

**What you see.** New rows and columns. `class_name` is empty for a label without a name. Regions that share a title have the beginning of their identifier behind it, as in `mito 1 [4B43B0AE]`. With `--session` or `--tag` the tables of `session-index`, `export-compare`, `morpho`, `traced` and `mesh` have the tag at the end of
their names, such as `morphometrics_friday.csv`. Exit code 1, with a line that names the reason, where a step passed over something before. A run whose results were complete gives the same numbers as before.

**What to do.** Run `morpho` again on finished sessions that can have labels without a name or regions with the same title. Run `traced` again when slices of an object were erased after the interpolation. Read the row `result` of `mesh_vs_voxels.csv`. Run `export-compare` again when `export_manifest.csv` holds `skipped (file exists)`. A script that reads
`morphometrics.csv` after a run with `--session` has to read the name with the tag. A table without the tag that an earlier version made with `--session` stays in the folder and has no column `tag`: move it away. A script that takes the last three columns for the voxel size has to use the names `voxel_x_nm`, `voxel_y_nm` and `voxel_z_nm`. A `--tag` with `/`, `:` or another character that no file name can hold is refused (exit code 2): choose another one. Add the target of a linked folder to `inventory.roots` (and to `versions.roots`): it is then read, and the link is no longer named. When you use `--session` for two files of the same name, give each a `--tag` (entry 136).

### 120. Records that were damaged count, and images are read back twice

**What changed.** Known issues 188 and 189. `python -m improc verify` counts every changed file, but for `run.log` and other files `*.log`, `source_hashes.csv` and `run_config.used.yaml`, which later commands change. An empty one of these counts too. The manifest holds the hash of all settings, and the citation has the DOI.
SEmProc reads every OME-TIFF back with a second program and fails when it finds no micrograph.

**What you see.** `CHANGED  run-record  <image>.conversion.json  (not as the last run that wrote it left it)` and exit code 1, when such a file was edited, damaged or emptied after the run. A finished folder that nobody changed gives exit code 0, as before. New images differ in their bytes from those of 1.4.0, because
the citation inside them has the DOI. The pixels are the same.

**What to do.** Run `python -m improc verify` on finished folders. Where an `<image>.conversion.json` is `CHANGED`, run all steps of LmProc again (`catalog,convert,render,analyse,report`). `convert` then makes the image and its record again when the record is empty or cannot be read, and the pictures and figures of that image are made again too. A record that can still be read is taken as done: `convert` names it in a `WARNING`, with the command that makes the image and the record again; run the other steps after it. For a `.json` in `intensity/_cache/` run `python -m lmproc.qc intensity-metrics` with `--force`. Where you edited a record by hand on purpose, nothing else is
wrong, and `improc verify` goes on naming it. For this change alone SEmProc folders of earlier versions need no new run; for the pixel sizes they do (entries 80 and 135).

### 122. No scale bar by a catalogue of an earlier version

**What changed.** 1.4.0 and before did not compare every pixel size with the one that the source file states. `catalog` of 1.4.1 reads the stated size, and `convert` makes an image with another one again. A run of `render`, `analyse` or
`report` without `catalog` over an output of an earlier version could do neither, and drew a wrong scale bar again (known issue 192). It stops now, before it writes anything. `convert` alone runs as before (entries 71 and 74): images that are done stay as they are, also with a wrong size, unless `convert` makes them again for another reason, such as their projection, and a `WARNING` names them as not compared. For the size, an `.ims` image is the exception, when its size is seen to be another one than in the file: its earlier output goes to `_superseded/`, and it is made again, or refused when that catalogue holds another size (entries 95 and 96; exit code 1). With `catalog` it is made. For SEmProc see entry 135.

A pixel size that only 1.4.0 had confirmed by a second reading is called `NOT COMPARED` in `run.log`, in the tables, in the PNGs and in the methods text, until `catalog` of this version has read it, because that reading could be wrong itself (up to 1.5 % in smaller copies of public `.ims` files). It stays so when `catalog` cannot read it, for example because h5py is not installed; the reason stands beside it. The PNGs and `scale_bars.csv` say it of the images that `render` has drawn again: run without `--match`.
One that 1.4.0 had replaced or kept (`convert.on_pixel_size_mismatch: vendor` or `ome`) keeps the words `replaced` or `MISMATCH`; a replaced one that `catalog` of this version cannot read is `NOT COMPARED`, too.

The quality-control steps did the same: `review-sheets` and `avg-thumbnails` compare the size of table 01 with that of the OME-TIFF, and both hold the same wrong number then. They ask the catalogue now, too.

**What you see.** `STOPPED: ImProc 1.4.0 or an earlier version wrote the catalogue in ...` in `run.log`, the number of images, and exit code 1 with `catalogue_of_an_earlier_version`. New column `catalog_version` in `catalog_series.csv`.
`review-sheets` writes `no scale bar` on such an image, the reason into `render_log.csv` (`ImProc 1.4.0 did not compare this pixel size: run all steps of this version first`), and ends with exit code 1; `avg-thumbnails` names the images,
and makes the thumbnails of 1.4.0 again. `avg-build` and `avg-summary` draw no bar on a thumbnail that 1.4.0 made.

**What to do.** Run `--steps catalog,convert,render,analyse,report` once, with the source files in the folders that `sources` names. An image whose pixel size is right is not converted again for this reason; an `.lsm` with a date is, because of its time (entry 100).
Then run the quality-control steps again, with the sizes of the present files in table 01. If `work_dir` is not in `output_root`, give it to `review-sheets` and `avg-thumbnails` with the new option `--work-dir`.

Without the source files: do not run `catalog`, which finds no image then and leaves an empty catalogue. Set `render.scale_bar.enabled: false` in the configuration and run `--steps render,analyse,report --force`: the pictures, the figures and the combined PDFs are made again without a
scale bar (without `--force`, the figures of the earlier version stay, with their bars). An image whose size is seen to be wrong without the source gets the status `WRONG_PIXEL_SIZE` and no picture, its earlier ones go to `_superseded/`, and the exit code is 1 (entry 78).
For a `.lif`, `analyse` also reads the source file. Without it, the image ends with the status `partial` and exit code 1: its PNGs and intensity figures are made again; its spectral and FLIM figures with their tables, and its combined PDF, are not, and the earlier ones are in `_superseded/`. The pixel size in the tables and on the first page of a combined PDF can still be a wrong one. If you did run
`catalog`, the images are still in `tif/`, `convert` names them, and the earlier catalogue is the newest `_pipeline/_superseded/<time>/catalog_series.csv` with rows; copy it back to `_pipeline/`.

### 123. Source files that change between two steps

**What changed.** `catalog` keeps the size and the time of change of each source file (new column `source_stamp` of `catalog_series.csv`). `convert` compares them, and the later steps compare the SHA-256 in the records (known issue 142).

**What you see.** Exit code 1 and "run catalog" when a file was changed after `catalog`; the status `RECORD_OF_ANOTHER_SOURCE` for an image of an earlier file. No picture, figure or table is made of such an image. A file that was only copied again,
with another time of change, needs `catalog` again too, because nothing shows that its content is the same.

**What to do.** Run `--steps catalog,convert`, then the other steps. If you ever changed `sources` in one output folder, run all steps once.

### 124. Lifetime maps of FLIM z-stacks

**What changed.** The lifetime images of LAS X with several planes are averaged over the planes, weighted by the photons, in place of added (known issue 144).

**What you see.** The notes of the figure give the number of planes. Figures of an earlier version are not made again by themselves.

**What to do.** If your LAS X lifetime images have several planes in Z, or if `__flim_lasx_mapstats.csv` says `mismatch` in `unit_check` (but for the rows `FlimAmplitude` of a z-stack, known issue 254), run all steps once (entry 122), then `--steps analyse,report --force --match "<name>"`, and replace the lifetimes that you used.

### 125. Dates and raw images of deconvolved files

**What changed.** The raw image of a deconvolved file is looked for in the folder of that file first (known issue 145).

**What you see.** Some deconvolved files move to the folder of another day; `convert` names both places. Such a file gets the names that are confirmed in `sessions.csv` for the day of its raw image (in a session with `.lsm` images see entry 100).
Where it is not certain which raw image is the right one, the file is filed under the day of the deconvolution, with the names of that day, and a `WARNING` of `catalog` names it, when the sources hold an image of that name.

**What to do.** Run all steps and compare. When the names of the session are confirmed in `sessions.csv` for the other day, copy them into the row of the new day and run all steps again. Once you have checked the new images, delete the earlier ones that have the
`image_now_status` `ok` in the table `earlier_images.csv` in `work_dir`, with their pictures and tables, and a whole folder only where the table says `True` (entry 154). `improc verify` names the deleted files as `MISSING` from then on.

### 126. Manifests of earlier runs that are gone

**What changed.** A manifest names the one that it replaces, and `python -m improc verify` looks for it (known issue 193).

**What you see.** `MISSING  manifest` and exit code 1 when `_superseded/` was deleted.

**What to do.** Keep `_superseded/`, or run all steps once with `--force`, and then `python -m lmproc.tools.qa_full_run` once more if you had used it: its tables are listed in a manifest of their own.

### 127. Small colour images are converted

**What changed.** Only the overview pictures of `.vsi` files and the pictures of the label and the slide of `.czi` files are left out (known issue 194).

**What you see.** New images, and other names for images that were the only one of their file. A `WARNING` names both names.

**What to do.** Run all steps and look at the new images. Then delete the earlier ones that have the `image_now_status` `ok` in the table `earlier_images.csv` in `work_dir`, with their pictures and tables (entry 154). `improc verify` names the deleted files as `MISSING` from then on.

### 128. `.czi` files that are not numbered from 0

**What changed.** They are refused (known issue 195).

**What you see.** `unreadable` in `catalog_files.csv` with "do not run from 0". `convert` names the images that an earlier version made of such a file.

**What to do.** When the reason says that the metadata state more time points, Z planes or channels, a file of a divided recording can be missing (`Exp (1).czi`): copy it beside the others. Else export the image from ZEN, or save it as a new file, and convert that one. Do not use the earlier image.

### 129. Data types in `.ims` and `.nd2` files

**What changed.** The second decode compares the values also when the data types differ (known issue 196).

**What you see.** `FAILED_VERIFICATION` for images with values that Bio-Formats changed. `convert` makes images of an earlier version that were not compared for this reason again.

**What to do.** Export such an image from its own program in a data type without negative numbers.

### 130. No network connection through an image file

**What changed.** Java is started with a proxy that leads nowhere and looks up no name of a computer, so that no address (http, https or ftp) in the XML of an image is asked for (known issue 197).

**What you see.** Nothing for ordinary files. A file whose XML names such an address can be `unreadable` now, when it could be read before only because the address answered.

**What to do.** Nothing. If you open an image of a person whom you do not trust with an earlier version, or on Windows, do it without a network.

### 131. `check_sources --out` beside the source files is refused

**What changed.** `--out` in a folder that is checked, or in one inside it, is refused (known issue 199).

**What you see.** Exit code 2 and the reason, before anything is read.

**What to do.** Give `--out` a file in another folder.

### 132. Files that LmProc does not read, and unused rows of `sessions.csv`, are named

**What changed.** `catalog` counts the files of microscope formats that it does not read in a `WARNING`, and names the confirmed rows of `sessions.csv` that fit no session (known issue 200).

**What you see.** The endings and the numbers in `run.log`, or the rows. The exit code and the other outputs are as before.

**What to do.** Export such files from the program of the microscope in a format that LmProc reads. Correct the name of the folder in `sessions.csv`.

### 133. `--identical-bytes` leaves the time out of the reference tables

**What changed.** With `--identical-bytes`, the files that `lmproc.qc references` writes hold no time, and `improc quickstart` makes the same source file each time (known issue 19).

**What you see.** `"generated": null` in place of the time. Without the switch nothing changes.

**What to do.** Nothing. The time is in `improc_manifest.json`.

### 134. An `.oif` or `.nd2` file that was cut short is refused in two more cases

**What changed.** Every `.tif` file in the folder `<name>.oif.files` of an `.oif` is compared with its own tables (known issue 208). An `.nd2` without its index is refused when the block with the width, the height and the channels of its images is
missing too (known issue 54).

**What you see.** `REFUSED_INCOMPLETE_SOURCE`, exit code 1 and an `ERROR` line that says what is missing. For an `.oif` and a `.vsi` it also names the `.tif` or `.ets` file, and says how many others are so; the columns `reason`, `warning` and `source_check_note` of the tables say the same. The output of an earlier version goes to `_superseded/`. An `.oif` whose last pixels are black can get the mark `ends in zeros`, as
other formats do.

**What to do.** Copy the file again, for an `.oif` with its whole folder, from where it was first saved. `python -m lmproc.tools.check_sources <folder>` finds such files without a conversion.

### 135. SEmProc: tables of earlier versions are refused, and a Hitachi size that contradicts the magnification gives no bar

**What changed.** (1) `convert`, `render`, `analyse` and `report` stop when `catalog/micrographs.csv` was written by a version before 1.4.1, because that version did not say when nothing confirmed a pixel size. (2) A Hitachi pixel size that is
more than 5 % away from the field width of the instrument (127 mm / Magnification; TM3000 164 mm) is a contradiction, for the models that were measured in public files (known issue 134). A smaller difference, and any difference of a model that was not among the public files, is named as not confirmed, and the size is used. No size is taken from the magnification: `catalog.on_calibration_mismatch: field_width` gives none for such an image, because the file stores no field width. (3) An OME-TIFF that fails its check is removed.
Without Pillow the files are named as not read with a second reader; that is no failure. (4) The methods text and `summary.md` name refused sizes (known issue 210). `acquisition_table.csv` has two more columns, `mixing` and
`calibration_decision`.

**What you see.** For (1) one line that begins with `error: catalog/micrographs.csv was written by a version before 1.4.1`, and exit code 1. For (2) a `WARNING` with the name of the image and exit code 1.

**What to do.** Run `--steps all` over the finished archive, with the source files in their place. A script that takes the columns of `acquisition_table.csv` by number has to use their names.

### 136. vEmProc: a tag stands for one session

**What changed.** The folder of each step that reads a session holds `session_tags.csv`, which says which tag belongs to which session file. A second session file with a used tag is refused before anything is written. `session.tag` and
`export_compare.tag` in the configuration are checked in the same way as `--tag`. With `--session` or `--tag`, a tag that is `summary`, `comparison` or `detector_validation`, or one of these words followed by a character that is no letter or digit (`comparison_1`), is refused, because other tables have these names. All tables hold `tag` and `source_session`, as columns, or as rows in the tables of the form measure, value.

**What you see.** Exit code 2 and a sentence that asks for another `--tag`. A tag of more than 100 characters is refused, too. When `session.path` in the configuration names another session than in the last run, a `NOTE` says that its tables are replaced, as before.

**What to do.** Give each session file a `--tag` of its own. A session that was saved again in its place, or moved without a change, is recognized. When it was moved and saved again, delete the row of its tag in `session_tags.csv`.

### 137. vEmProc `session-read` and `export-compare`: what a control decides, and files of the own reader

**What changed.** A layout control fails only when the exchanged order of x and y fits the picture better. Where the right order fits better, but not clearly, the row says `not applicable` and `not decisive`. `export-compare` does not compare
files that `session-read` wrote: their result is `written by this reader (not compared)` (known issue 212).

**What you see.** Sessions that ended with exit code 1 only because of such a control pass now. When no control decided, a `WARNING` says so. `export-compare` is `NOT VERIFIED` with exit code 1 when the folder holds only files of
`session-read`.

**What to do.** Give `export_compare.export_dir` a folder that the export macro wrote inside Dragonfly.

### 138. vEmProc `mesh`: a label may lie anywhere in the grid

**What changed.** The unit and the place of a surface are tested against the box of the voxels of its label, no longer against the box of the grid. Each side of the two boxes has to agree within 2 voxels or 1 %. The boxes
lie along the axes of the grid, so that a turned grid can be compared. A surface that does not fit such a grid is `NOT VERIFIED`, because it was not tested in which coordinates Dragonfly writes it. A label of many small objects is also compared
with the marching-cubes surface of the same voxels, because such a surface cuts their corners off. `mesh_vs_voxels.csv` has the new row `label_box_um`. The table of an earlier run goes to `_superseded/`. (Known issue 213.)

**What you see.** Labels that stopped with "unit unknown" are compared. A surface that was smoothed or thinned out can be `does not agree`, with exit code 1 (known issue 187).

**What to do.** Run `mesh` again for labels that stopped before.

### 139. vEmProc: a search or a comparison that finds nothing is no success

**What changed.** `morpho` fails when `compare_roi_to_label` is given and nothing could be compared; `versions` fails when no session file has the name that was asked for (known issue 216). An empty `inventory.roots` or `versions.roots` is refused.
`truez` names the slices without a value, and stops; it reads volumes with signed bytes of IMOD (known issues 187 and 215): their grey values are the stored value + 128. `inventory_summary.csv` has a row for every folder of `inventory.roots`.

**What you see.** Exit code 1 for the first two, 2 for an empty list, 1 for `truez` on a volume with empty slices.

**What to do.** Correct the name or the list. Compare a volume that ends in empty slices with the original: the copy may have been stopped.

### 140. Three tables of figures hold every plotted value

**What changed.** Known issue 220. `<base>__flim_fit_ch<k>.csv` has `irf_scaled` (the response as it is drawn) and, when LAS X stored a fit, `lasx_fit_t_ns` and `lasx_fit`. `<base>__flim_phasor_ch<k>.csv` has one row `phasor2d` for each bin of the
phasor plot that holds photons, and the rows `phasor_summed_decay`, `phasor_fitted_tau1` and so on with `G` and `S`; the row `phasor2d_G_edges` is gone. `<base>__rgb_histogram.csv` has `saturation_value`.

**What you see.** New analyses have them. An analysis of an earlier version is not made again for this. The figures are the same.

**What to do.** Nothing, unless you need these values: then `--steps analyse --force` for the images.

### 141. `olympus_oif.enabled: false` leaves `.oif` files out

**What changed.** The setting did nothing (known issue 221). `.oif` files and the files of their folders are left out now, and named in `run.log` and `catalog_files.csv`.

**What to do.** Only when your configuration has `olympus_oif.enabled: false` and you want the images: set it to `true`.

### 142. What a check could not see is no success

**What changed.** Known issue 222.

- `--steps report` alone and `python -m lmproc.tools.qa_full_run` stop when the catalogue gives another place than `output_root` for the images, as `convert`, `render` and `analyse` do since 1.4.0.
- An OME-TIFF that has another number of bytes than its record says gets the status `OUTPUT_CHANGED` in the tables of `report`, and counts as failed.
- `qa_full_run` fails when an analysis was refused, when a PNG is empty or in no table of `render` (such as one of an earlier version that could not be replaced because it was open in another program), and when `render` failed for an image.
- `analyse` makes the figures and tables of an image again when a file that `<base>__analysis.json` lists is empty. The other tables are not looked at ([known issue 333](../KNOWN_ISSUES.md)).
- `python -m improc verify` ends with `OK for the files checked; n file(s) NOT CHECKED` when the folder holds files that no manifest lists. The exit code stays 0.
- `python -m lmproc verify` lists the times of the planes that differ in the other formats as `not compared`, takes a file that holds the number of bits stated by the source as right, and refuses `--source` and `--ome-tiff` that are the same file (exit code 2).

**What you see.** Exit code 1 and a line that names the folder or the files. The checks of an archive that is whole, and in its place, end as before.

**What to do.** For a copy of an archive use `python -m improc verify <folder>`, which compares each file with the manifests that lie in the copy. For `OUTPUT_CHANGED`, put the file back or run `convert` again. A script that looks for `: OK` at the end of the last line of `improc verify` has to
read the exit code.

### 143. Averaged documents: one for each group, with the values of the flags

**What changed.** Known issues 223 to 226. The flags do not change, only the averaged documents and the tables made from them.
- Two groups of a session folder that would get the same file name each get a code of eight characters in the name, for example `..__dye-1a2b3c4d__analysis_AVG.pdf`. All other names stay. There is one document per sampling date and organism, also within one session folder.
- `avg_build_log.csv` has two new columns, `sampling_date` and `group_organism`, and `treatment_flag_summary_ratios.csv` has `sampling_date` and `organism`. The index of the summary has a heading for each date and organism.
- Each reference is read as the flags compared it: in all voxels or in the maximum projection. An image without an exposure time has no value in counts per second and no channel ratio, and the cover names it. Channel ratios are corrected for the exposure times; where no image of the group, or no reference, has both times, the title and the column `note` of the CSV say "raw grey values". An image that table 04 marks as `empty`, `not assessable` or `not converted` is not averaged.
- "Permitted" and "matched settings" stand only where the flags made an absolute comparison for every image of the group. A group of single planes and stacks says that its medians pool both and are descriptive only.
- The document of a reference class describes the channel in which the flags compared these references most often. Up to 1.4.0 it was always green, if there was a green channel.
- The lifetime page uses `flim.rep_rate_mhz` and `flim.minor_pulse_fraction`.

**What you see.** Other numbers for groups that mix single planes and stacks, for groups with an image without an exposure time, and for channel ratios of images with different exposure times. `avg-build` prints a `NOTE` with the documents of an earlier run whose name belonged to several groups, and with those that have such a code when the name belongs to one group again (look at the title on their first page: the name of a treatment can end like a code).

**What to do.** Run `avg-build` and `avg-summary` again. Delete the documents that the `NOTE` names, and the `.csv` beside each. Compare numbers that you took from an averaged document or from `treatment_flag_summary_ratios.csv` with the new ones.

### 144. Marked images, copies and studies without FLIM

**What changed.** Known issues 227 to 230. An image with `not assessable: <reason>` (or `empty`) in the column `assessability` of table 04 gets no intensity flag and no evidence class, and it is no reference. The same holds for its copies and derived images; one of these can also be marked by itself. The summary counts only independent FLIM acquisitions, and says of identical images what `dup-hash` has found.
A study without a FLIM image needs no `flim-flags`: `consolidate` writes the lifetime tables without rows. `duplicates/duplicate_sets.csv` is needed only when `dup-hash` has found identical images. `validate` refuses an expected channel that is no fluorescence channel in table 03 when the image is compared, and names FLIM images with an empty `excitation`. The texts of `flim-flags` name the configured repetition rate. `flim-flags flags` needs `--config`, as `flim-flags all` does.

**What you see.** Where table 04 marks images: `not assessable according to table 04: <reason>` in `intensity_flags.csv`, fewer references, and often a lower threshold, so that flags of other images can change. In the summary: smaller numbers of FLIM acquisitions where there are copies, and a sentence that names sets of identical images that nobody has decided.
`avg-summary` says in a `WARNING` when `dup-hash` was not run. `consolidate` ends with exit code 1 and one sentence when the study has FLIM images and the tables of `flim-flags` are missing, or have no row for one of them. `review-sheets` prints each reason for an image that was not drawn.

**What to do.** Look in table 04 for `not assessable` or `empty` in the column `assessability`. If an image has one of these words, run `intensity-flags` and the steps after it again. When a study has copies among its FLIM images, or `comparison_strength` says "at most 'candidate'", run `flim-flags all`, `flim-flags reference`, `flim-flags sensitivity`, `consolidate`, `avg-build` and `avg-summary` again. The fits are not computed again for this.
In all other studies `consolidate` and `avg-summary` are enough, if you want the new sentences. With another repetition rate than 80 MHz, you can delete the folders `_sensitivity_*12p5ns` after the next `flim-flags sensitivity`.

### 145. Planes that hold nothing but zeros are named

**What changed.** A recording that was stopped can hold planes that were never recorded; they are black in every program (known issue 231). `convert` finds them by the SHA-256 of each plane, which it has always kept.

**What you see.** `WARNING convert: in <n> image(s) some planes hold nothing but zeros: ...` at the end of `convert`, and in the column `source_check_note` of `conversion_log.csv`, for example, `3 of the 63 planes hold nothing but zeros (Z 21 C 1 T 1, ...)`. For an `.ims`, planes without any data in the file are in the column `second_decoder_reason`. Images
that an earlier version converted get both from their records, without a new conversion. Pixels, records, statuses and exit codes are as before.

**What to do.** Leave planes that were never recorded out of measurements over Z, time or channels. Zeros can also be real, as in a channel without a signal or at the dark end of a computed stack; they are values then.

### 146. Scale bars of flat, narrow and uncalibrated images

**What changed.** The pictures of `lmproc.qc` have a scale bar only when the OME-TIFF states a pixel size and table 01 has the same one. Before, a size that only table 01 had was enough (known issue 233). In `avg-build` and `avg-summary`,
the bar and its label lie wholly inside the picture; where they do not fit, they are drawn in black below it. A picture that is too narrow on the page for a bar has the words "no scale bar". On the review sheets, a line scan or a very
narrow image is shown with a short side of a third of the panel, so that it can be read. It is stretched along that side, and its bar has the label "(X)", because it holds along X only. The bar is calculated from the columns
that the picture really has.

**What you see.** `review-sheets` ends with a `NOTE` that names the sheets of an earlier, longer draw that are still in the folder (known issue 238). `avg-thumbnails` names each image without a pixel size and says why. New column `no_scale_bar` in `avg_build_log.csv`, and the same reason in the output of `avg-build` and `avg-summary`. `avg-build` also names the documents
`nan__...` of an earlier version, which it now writes as `date-not-recorded__...` and does not delete.

**What to do.** Run `review-sheets`, `avg-thumbnails`, `avg-build` and `avg-summary` again. Delete the documents `nan__...` and the sheets that the `NOTE` names yourself.

### 147. The scale bar does not cover the scale of the microscope

**What changed.** Where the microscope drew its own scale into the image at the bottom right, without an information bar behind it, and the box of ImProc's scale bar would cover it, the box is drawn at the top right. The bar has the same
length and label as before (known issue 234). This is done in Hitachi pictures only. The scale was found in all 142 public pictures that have one, but it can be missed in a copy that was made smaller or smoother, or saved as a JPEG of low quality.
Pictures without such a scale are the same as before, unless the specimen shows eleven equal white lines or dots at this place ([docs/emproc/sem/WORKFLOW.md](emproc/sem/WORKFLOW.md), step render).

**What you see.** New column `place` in `render/scale_bars.csv` (`bottom right`, `top right`, or empty without a bar), and the reason in the column `reason`.

**What to do.** Run SEmProc again with `--steps all`; it makes these pictures again. `--steps render` alone does it only over a catalogue of 1.4.1.

### 148. The label of the scale bar can be read in the figure

**What changed.** The intensity figure shows an image panel that is wider than about 560 pixels smaller than it was drawn, and leaves out rows and columns of it. Small letters lost whole strokes, so that "50 µm" could look like
"30 µm" (known issue 237). The letters are now as large as the figure needs them. Where the bar with such a label does not fit into the image, no bar is drawn.

**What you see.** Larger labels in the intensity figures of images that are wider than high, and of these only: mosaics, tile scans, and pictures of many cameras (1,388 x 1,040 pixels, for example). `analyse` makes those of an earlier version again, and
`run.log` says why for each. For some very flat or narrow images "no scale bar", with the reason in `analysis_index.csv` and in the side file. These words are in black beside or below the
panel where they do not fit into it. Bars, lengths and the figures of other images are the same as before; the PNGs of `render` are not concerned.

**What to do.** Run `analyse` and `report` again, and use the new figures of these images. If you had changed `render.scale_bar.label_height_fraction` or `min_label_px`, run `--steps analyse --force`, because the record of an earlier version does not hold these
settings. Without a new run, take the length from `scale_bar_um` in `analysis_index.csv`.

### 149. A divided `.czi` recording without one of its files

**What changed.** ZEN can divide a recording into `Exp.czi`, `Exp (1).czi`, `Exp (2).czi` and so on. A file that is missing between those that are there is now also found by the numbers of the parts, which each file states, and by the tiles of each scene (known issue 240). Bio-Formats
says nothing about it, and the check of entry 102 counted the tiles of all scenes together, so that one scene could hide what another one lacked.

**What you see.** Exit code 1 and `the recording was divided into several files, and 1 of them is not there: Exp (1).czi`. When the files do not state their numbers, the reason is, for example, `one is not there: scene 2 holds tile 4, but not tile 3 (counted from 1)`. The status is `REFUSED_INCOMPLETE_SOURCE`,
and `convert` moves what an earlier version made of these files to `_superseded/`. Where Bio-Formats would also give black time points or a black scene, the files are `unreadable` in `catalog_files.csv`, with the same reason first; the earlier images then stay where they are, and a `WARNING` of `convert` names them
(`were not compared with anything`). One file alone whose tiles have such a gap is converted with a `WARNING`, because a part of a recording can be exported; every run of `convert` says so, also for an image of an earlier version, which it does not make again.
Files that were merged from others can have such a gap and be whole. Tiles that are numbered on from scene to scene are no gap; of such files that do not state their numbers a `WARNING` asks to see that all are there.
When such a recording of several files also has several phases, views, illuminations, rotations or acquisitions, it is refused, even if it is whole, because the file of a phase could be missing (none of 805 public files is numbered on in this way). The
same recording in one file is converted, with the `WARNING` of a gap.
When the missing file is there again, `convert` makes the images that were made without it again, once: `NOT ACCEPTED AS DONE <image>: it was made without a file of its recording that is there now (known issues 162 and 240): Exp (1).czi`. The earlier image and its pictures go to `_superseded/`.
It is different when the first file (`Exp.czi`) was the missing one. An earlier version then made images of the later files, `Exp_1` and `Exp_2`; the image of the whole recording has the name `Exp`, so nothing takes their place. They stay, and each run names them: `image(s) of .czi files were made
by an earlier run without a file of their recording that is there now`. The `WARNING` then says one of two things: `The image of the whole recording is there now` (it was made of the same files and more), so that these can be deleted; or `There is no image now that holds their planes`, because
the recording is not converted yet, or is refused since another file is missing: keep them until it is converted.

A later file is also refused, with the class `unreadable`, when Bio-Formats reads it alone although the first file is beside it: `because of its name, Bio-Formats reads this file without Exp.czi, the first file of the same recording`. This happens when the name goes on after the number (`Exp (1) 63x.czi`), has
two spaces before it, or when the name of the first file has brackets of its own (`Exp (63x)(1).czi` beside `Exp (63x).czi`). Earlier versions made an image with a part of the recording of such a file, with the status `ok`; the same `WARNING` names it. When the reason says that the image of the first file holds this
part, too, that image is whole.

With 1.4.1 on Linux, when the names end with `.CZI` in capitals, each later file (`Exp (1).CZI` and so on) also gives an image of its own, with its part only, and no message says so; the image of the first file is whole. Rename such files to `.czi`. Later versions refuse them (entry 183).

**What to do.** Copy all files of the recording into one folder and run all steps again; it does not matter whether you copy them before or after the first run of this version. Give the files of a recording that is refused because of its names other ones: the same name without brackets for all, and only the number behind it (`Exp 63x.czi`,
`Exp 63x (1).czi`). Do not use the earlier images: a part of a scene is black or cut off in them, or time points are black or missing. Where the `WARNING` still names an earlier image and says that the image of the whole recording is there, delete the earlier one with its pictures. Keep one for which it says that there is no image now.
If the files are no divided recording, but tiles that were exported one by one, give them names without brackets, or move each into a folder of its own.
Count the files of a divided recording yourself, too: a missing file that held only tiles at the end of a scene is not found when another scene has all its tiles. This can be the last file or, when each file has an identifier of its own, another one.

### 150. Times of the planes of a `.czi` that are no times

**What changed.** The planes of a `.czi` image have no `DeltaT` when the time that Bio-Formats gives for one of them is more than two days before the start of the recording, more than ten years after it or not a finite number, or when a time series has the same times at all time points (known issue 241).
In one public file the blocks hold a placeholder, which gave -63,891,976,353.559 s for all planes of 60 time points. In another (Zenodo 22090339) the list `TimeStamps` holds `NaN`; its blocks state the times of the planes that were projected (`AcquisitionTimes`), which
Bio-Formats and ImProc do not read. A smaller negative time stays as Bio-Formats gives it, because the two times can come from two clocks or two time zones. The time between two time points (`TimeIncrement`) comes from another place
in the file and is not changed. Files with several phases are time series for Bio-Formats, and keep
times that are the same for all phases. Of 22 public time series, two are concerned; the others keep their times.
The start of a recording can be a placeholder, too. A date in the year 1 or 9999 is no date now: `catalog` holds such an image as undated (`hold:NODATE`), instead of making a folder `1_01_01_...` for it or ending with an `OverflowError`. No public file is so; shown with files made for the test.

**What you see.** `convert` makes such images of an earlier version again, once, and `run.log` names them (`NOT ACCEPTED AS DONE`). The source file has to be in its place. A row `Plane.DeltaT(removed)` with the first of the earlier times and the reason is in
`reports/metadata_corrections.csv`. `analyse` makes the figures again. In `<base>__t_profile.csv`, `time_s` is then the number of the time point times `TimeIncrement`, and the label of the axis says so; when the file states no `TimeIncrement` either, `time_s` is empty and the figure shows the
numbers of the time points. `python -m lmproc verify` ends with a `FAIL` and exit code 1 for an OME-TIFF that still has such times.
`--steps convert` alone, over the catalogue of the earlier version, names an image whose source file is not there (`NOT ACCEPTED AS DONE`, `could not be converted again`), keeps its files and ends with exit code 1, each time; with 1.4.0 it was 0. An image with the same time at all time points is not named without its source file, because only the `.czi` shows whether these are phases.

**What to do.** Run all steps over the earlier output folder, with the source files in their place. The images, the means and the bleaching ratios do not change. Correct a time axis that you have used. An image whose source file is not there now is not converted again: a `time_s` far below zero, or one
value in all rows of a channel, in `<base>__t_profile.csv` shows it. `NaN` stands in the OME-TIFF only (`DeltaT="NaN"`): the tables and figures of such an image need no correction.

### 151. The phases of a `.czi` are no time course

**What changed.** A `.czi` with several phases (axis H in the list of its blocks, for example the exposures of structured illumination) has no time profile and no bleaching ratio (known issue 242). Bio-Formats counts the phases as time points, so 1.4.0 and earlier drew the mean of each phase
"over time" and gave the last divided by the first as bleaching ratio. This holds also when the file has time points besides the phases, because the two are mixed on one axis.

**What you see.** The first `analyse` over an earlier folder makes the figures of these images again without `<base>__t_profile.*`, says why in `run.log`, and moves the earlier files to `_superseded/`; until then the status of their analysis is `ANALYSIS_DRAWN_OTHERWISE`. A row in
`analysis_skipped.csv` gives the reason. When the source file is not in its place any more after `catalog` of 1.4.1 has run, the number of phases is taken from the metadata that `convert` saved. The OME-TIFF, the PNGs (with `Tmax` in the name) and the numbers in `<base>__intensity_stats.csv` are the same as before; the histogram in
`<base>__chNN_intensity.csv` can have other bins (entry 118).

**What to do.** Run `analyse` and `report` again. Do not use time profiles and bleaching ratios of such images. An image whose source file is not there now is not in the new catalogue: it keeps its earlier `<base>__t_profile.*` files, and no message says so.
`Information|Image|SizeH` above 1 in `meta/<base>.original_metadata.json` shows it, unless `Information|Image|SizeT` is the number of its time points. For a time course of a `.czi` with phases, export the calculated image from ZEN and convert that.

### 154. A table of the images that have another folder or name now

**What changed.** A `WARNING` names the images of an earlier run that have another folder or name now. Two reasons were not given before: the source file or its folder was renamed or moved, or other files were put into the folder of the source files, or taken out of it. The name of the output folder is made of what the names of the files have in common and the organism that they give, so it can change with them, and the images are then converted again into the new folder (known issue 245). `run.log` names 20 images at most; the new table `earlier_images.csv` in `work_dir` has no such limit.

**What you see.** One row for each image: `earlier_image` and `image_now`, both as folder and name; `image_now_status`, which is `ok` when the new image is there, and otherwise says why it is not, in the words of `conversion_log.csv` (`NOT_RUN`: not
converted yet); and `earlier_folder_can_be_deleted`. This is `True` only when each image in the earlier folder has a new one with the status `ok`, the folder holds no other file, and the present catalogue puts no image into it. It is `False` for a
folder with an image whose source file is gone or was refused, with an earlier OME-TIFF in `tif/_superseded/`, or with a file of your own, because these can be the only ones. A file of your own is known by its name, a PNG by the text in it that says from which OME-TIFF it was made, and an OME-TIFF by its size. A figure
or table of ImProc that you changed and saved under its own name is not noticed, and neither is an OME-TIFF that you changed so that it kept its size.
- Only the same recording counts as the same image: the two conversion records hold the same SHA-256 of the source files or of the planes. An image of another recording whose source file has the same name, `Image0001.oib` of another day for
  example, is not in the table once the new image is there. Before that, nothing shows which of the two it is: it is in the table, with `False`.
- An image whose source file, or the folder of it, was renamed or moved is in the table once its new image is there: the SHA-256 of the source files shows that it is the same one.
- Not named and not in the table is an earlier image when the source file was saved again since, and the image has another number in it, or the file was renamed or moved as well (a `.lif` from which
  the first image was taken out, for example): an OME-TIFF in a folder `tif/` of `output_root` that is not in the column `out_tif` of `catalog_series.csv` is one of an earlier run. It can be the only image of its recording,
  when the source file is gone or cannot be read now: look for the new image before you delete it.
- `convert` moves the table to `_superseded/` when it begins, and writes it again at its end, also with `--match` and `--limit`. A run that is stopped leaves none, and `improc verify` names it as `MISSING` until the next run. When the table is open in a spreadsheet program on Windows,
  `convert` does nothing, says so (`STOPPED: earlier_images.csv`) and ends with exit code 1: close it, and run again. After `catalog` alone
  no folder has `True`. When there is no such image any more, there is no table.

**What to do.** Look at the new images. Then delete the files of each `earlier_image` whose `image_now_status` is `ok` in its folder: `tif/<name>.ome.tif`, the files of this name in `meta/`, and those that begin with `<name>__` in `png/`, `analysis/` and
`analysis_ALL/`, but not those of another image in the folder whose longer name begins in the same way (`a__s00_Series_1__ch00_grey.png` belongs to the image `a__s00_Series_1`, not to `a`), and not your own files. Delete a whole folder only where the last column says `True`. Keep every other earlier image. `improc verify` then names the deleted files as `MISSING`. To keep the folder of a session when files
are added later, write its organism into `organism_confirmed` (`Xx` when the folder has `Xx`) and its description into `description_confirmed` in `sessions.csv`.

### 155. Only the PNGs of the present images are counted

**What changed.** `report` counts the PNGs of the images that are in the present catalogue. Before, those that an image had under an earlier folder or name were counted too, because their rows stay in the tables of `work_dir` (known issue 246).

**What you see.** Smaller numbers of PNGs with and without a scale bar in `METHODS_batch_conversion.md` and in `summary.json`, and fewer rows in `scale_bars.csv`, `scale_bar_missing.csv`, `display_ranges.csv` and `png_skipped.csv` of `reports/`, when images had got another folder or name, or when their source files are not there in this run (a disk that is
not connected). The tables of the same name in `work_dir` keep every row.

**What to do.** When you took such a number from ImProc after images had got another folder, run all steps of this version once and take the number from the new `summary.json`. `--steps report` alone stops over an output of 1.4.0 or earlier (entry 122).

### 156. Every file of a divided `.czi` recording is checked

**What changed.** Of a recording that ZEN divided into `Exp.czi`, `Exp (1).czi` and so on, `convert` asked only the first file whether it is complete. Bio-Formats fills one image from all of them and says nothing about a file that was cut short: its part was black, with the status `ok` (known issue 251). Now every file of the recording is checked (the known issue names one case that is left).

**What you see.** Exit code 1 and `Exp (2).czi, another file of the same recording, is incomplete`, with the reason. The status of the image is `REFUSED_INCOMPLETE_SOURCE`, and what an earlier version made of it is moved to `_superseded/`. When only the last block of such a file ends with zeros, the image is converted, and a `WARNING` and the
column `source_check` (`ends in zeros`) name the file, as for a recording in one file. With `convert.on_suspect_source: refuse` it is refused, too.

**What to do.** Run all steps once with the source files in their place. Copy the file that the message names again from where it was first saved, and run them again. Do not use the earlier image. Without a whole copy, export what is left from ZEN.

LmProc can convert a part of it: with `convert.on_incomplete_source: convert`, what is there is converted, the part of the damaged file is black or left out, and a `WARNING` says so. When the list of the blocks of that file is gone, as in most files that were cut short, `catalog` calls all files of the recording `unreadable`, and this setting has no effect.
Then move the damaged file out of the folder, keep this setting, and run `--steps catalog,convert --force --match "<name>"` and the other steps. Note that a part is missing: the tables can call this image `complete`, and a `WARNING` names the gap only when the files state how many planes or tiles the whole recording has. (Without `--force` the image of an earlier version stays: up to 1.4.0 a recording with a file whose end was never filled was converted, with a black part and the status `ok`. For every image that 1.4.0 made of several files and called complete, the column `source_check` says `not checked` now, because that version looked at one of them only. It does so, too, when this version finds zeros at the end of one of these files: then the line `convert: LOOK AT ...` says it, and `source_checks.csv` has the file.)
This helps when the damaged file is the last one, or when the parts are tiles of one mosaic. When the first or a middle file of a recording divided by its time points, Z planes, channels, scenes or angles is gone, the files that are left mostly stay `unreadable`. Where they are converted, a plane behind the gap can have the number of one that is gone, or each file
gives an image of its own: do not use these images. When the damaged file is the first one (`Exp.czi`) of a mosaic, each of the others gives an image of its own, too, and the image of an earlier version can stay in its old folder: do not use it.

When the sources hold a second, whole copy of the recording, its image is the right one. It can have another name now, and the one that an earlier version made of the whole copy stays beside it under the earlier name.

### 157. SEmProc: no later step runs when `catalog` could not finish

**What changed.** When `catalog` ends with an error, for example because one of its tables is open in Excel or write-protected, `convert`, `render`, `analyse` and `report` do not start. Up to 1.4.0 they used the tables of the run before: after a corrected pixel size, or another `catalog.on_calibration_mismatch`, new pictures got the old scale bar (known issue 255).
A run in which `catalog` finishes and names single pictures as failed goes on as before.

**What you see.** `catalog did not finish`, with the reason above it, and `NOT RUN` in the last line. The exit code is 1, as before.

**What to do.** Close the table and run the same steps again, with `catalog`. Do not run a later step alone after such a run: it takes the catalogue as it is. If a run of an earlier version ended with `catalog FAILED` and a traceback, for example a `PermissionError` or `No space left on device`, do not use its pictures: run all steps again with this version.

### 158. A replaced source file is found also when `source_hashes.csv` cannot be written

**What changed.** LmProc notes the SHA-256 of every source file in `source_hashes.csv` of the work folder. When a source file had been replaced under its name and this table could not be written, for example because it was open in Excel, the image of the earlier file counted as done: new pictures showed it, with its scale bar, with the status `ok` and the exit code 0 (known issue 256).
Now the files are compared all the same. With `convert.jobs` above 1, a good conversion is no longer counted as failed when the table cannot be written.

**What you see.** A `WARNING` that `source_hashes.csv` cannot be written, and `NOT ACCEPTED AS DONE` for each image whose source file was replaced. It is converted again. In a run without `convert`, a `WARNING` names the image instead: `render` and `analyse` make no picture of it, and `report` gives it the status `RECORD_OF_ANOTHER_SOURCE` and ends with exit code 1, until `catalog` and `convert` have run.
A replaced file that is there but cannot be read at that moment, for example because another program holds it open, is not compared: run all steps, with `catalog`, when it can be read again.

**What to do.** If you ever replaced a source file under its name, run all steps once with this version and with the tables of the work folder closed. When `run.log` says `NOT ACCEPTED AS DONE`, do not use the earlier pictures of that image.

### 159. A `.vsi` with several pictures inside and no `.ets` file is refused

**What changed.** A cellSens `.vsi` can hold pictures in itself, without a folder of `.ets` files. With one picture behind its preview it is converted as before. When there are several, Bio-Formats can make one image of them although they are different ones (other images, planes in Z or time; one of another size or kind of number is scrambled), or leave some out, without a message (known issue 258). `convert` refuses such a file now.
This holds also for several channels of one image: they can be right, but no file of a microscope was found that shows how cellSens stores them in this way.

**What you see.** Exit code 1, the status `REFUSED_INCOMPLETE_SOURCE`, and `the source file cannot be converted as it is: the .vsi has no .ets file and holds 2 pictures behind its preview`. What an earlier version made of the file is moved to `_superseded/`. With `convert.on_incomplete_source: convert` it is converted, with a `WARNING`; an image that Bio-Formats makes of several pictures then has no pixel size and no scale bar.
When Bio-Formats gives nothing but 8-bit colour pictures with no side above 1,024 pixels, the file is taken for one that holds its preview only, as before: class `header_only`, a row in `missing_pixel_data.csv`, no image, and no part in the exit code. `python -m lmproc.tools.check_sources` lists every `.vsi` with several pictures and no `.ets` file as `INCOMPLETE`, with this reason, and ends with exit code 1.

**What to do.** Save or export each image as a file of its own with the software of the microscope, so that its pixels lie in `.ets` files or in a TIFF. Another copy of the file does not help: it is whole. When you made images of such a file with an earlier version, compare each channel with the software of the microscope before you use it.

# From 1.3.1 to 1.4.0

Changes in LmProc, two new lines of `python -m improc verify` (entry 54), what every command shows of a name (entry 55), one
check in SEmProc (entry 56), and the version (entry 57). No setting was removed or renamed. The one new setting, `convert.on_suspect_source`, has the default `convert`, which is what
1.3.1 does, so a configuration file of 1.3.1 is accepted as it is. **The LmProc environment has one more package, h5py**
(entry 41).

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 35 | LmProc | [Files under an output name are used only for the series they were made from](#35-files-under-an-output-name-are-used-only-for-the-series-they-were-made-from) | 0 → 1 with `report` for such a series | | no PNG, figure or `ok` for another image |
| 36 | LmProc `report`, `qa_full_run` | [A series whose OME-TIFF is gone is not `ok`](#36-a-series-whose-ome-tiff-is-gone-is-not-ok) | 0 → 1 for such a series | | `OUTPUT_MISSING` where the tables said `ok` |
| 37 | LmProc | [PNGs and analysis files that are not made again are moved](#37-pngs-and-analysis-files-that-are-not-made-again-are-moved) | | earlier files in `png/_superseded/`, `analysis/_superseded/` and `analysis_ALL/_superseded/` | a combined PDF without figures of an earlier image |
| 38 | LmProc | [`--force` moves an output that is not accepted first](#38---force-moves-an-output-that-is-not-accepted-first) | | the output is in `_superseded/` earlier | failed in the tables, where they said `ok`, when the new conversion fails |
| 39 | LmProc `render` | [Two channels of one name in a display group](#39-two-channels-of-one-name-in-a-display-group) | 0 → 1 for a member with another number of such channels | | other PNGs for the first of these channels |
| 40 | LmProc `convert` | [Identifier of a source with two files of one name](#40-identifier-of-a-source-with-two-files-of-one-name) | | | other `conversion_id` and OME UUID, same planes |
| 41 | LmProc `convert` | [Imaris `.ims`: a second decoder, a check for cut files, a new package](#41-imaris-ims-a-second-decoder-a-check-for-cut-files-a-new-package) | 0 → 1 for a wrong plane, an image of the wrong size or a wrong pixel size; 1 as before for a cut file | | a failed series where the image or its scale bar was wrong; no scale bar for an image without a calibration |
| 42 | LmProc `report` | [The methods paragraph names the versions of the conversions](#42-the-methods-paragraph-names-the-versions-of-the-conversions) | | | other versions in the text after an upgrade |
| 43 | LmProc `analyse` | [`fit.source: ptu` requires a PTU export](#43-fitsource-ptu-requires-a-ptu-export) | | no `<base>__flim_fits.csv` without an export | no lifetimes where they came from another decay than the one asked for |
| 44 | LmProc `catalog` | [A series with too long output paths is held, the others are converted](#44-a-series-with-too-long-output-paths-is-held-the-others-are-converted) | 1 as before; 0 → 1 for a series whose paths below a long `analysis.output_root` pass 250 characters | | the other series are converted |
| 45 | LmProc `verify` | [Damaged pixel data and renamed files](#45-damaged-pixel-data-and-renamed-files) | 1 as before for damaged pixel data; 2 → 0 or 1 for a renamed file; 0 → 1 for an `.ims` with another pixel size than the file states | | a record where there was a traceback or a refusal |
| 46 | LmProc `render`, `analyse`, `qa_full_run` | [Series of one name in two output folders](#46-series-of-one-name-in-two-output-folders) | 1 → 0 where no FLIM acquisition has a decay | | complete tables, other counts; new column `out_folder` |
| 47 | LmProc | [Smaller corrections](#47-smaller-corrections) | 0 → 1 for `check_sources` on one file of another kind; 1 → 0 for `report` without a series to convert | | |
| 48 | LmProc `catalog` | [Session folders whose names are only numbers](#48-session-folders-whose-names-are-only-numbers) | | the number in place of `images` in the output folder, for sessions that no catalogue holds yet | |
| 49 | LmProc `catalog` | [An `.oif` without its folder](#49-an-oif-without-its-folder) | 1 → 0 when it is the only fault and there are other files | | `header_only`, in `missing_pixel_data.csv` |
| 50 | LmProc `convert` | [Series of 1.0.0 to 1.1.0 are not converted again](#50-series-of-100-to-110-are-not-converted-again) | | no second copy in `_superseded/` | |
| 51 | LmProc `analyse`, `qa_full_run` | [Combined PDFs hold only the figures of the present image](#51-combined-pdfs-hold-only-the-figures-of-the-present-image) | 0 → 1 with `--combine` or `qa_full_run` for a series that was converted again and not analysed again | | no combined PDF where it had the figures of an earlier image |
| 52 | LmProc `analyse`, `qa_full_run` | [The tables of `analyse` after a run that was stopped](#52-the-tables-of-analyse-after-a-run-that-was-stopped) | 0 → 1 with `--combine` alone or `qa_full_run` for a series with a figure that is gone, and with `qa_full_run` for one with a figure that is not in the table | | complete tables; a series with a missing figure is analysed again |
| 53 | LmProc | [A conversion that ends with an error is failed, not `NOT_RUN`](#53-a-conversion-that-ends-with-an-error-is-failed-not-not_run) | 1 as before; 0 → 1 with `report` alone for such a series | an OME-TIFF without a record is in `_superseded/` | `FAILED_NOT_CONVERTED` where the tables said `NOT_RUN`; no PNG of an image without a record |
| 54 | LmProc, `lmproc.qc`, `improc verify` | [Finished files of a run that was stopped are checked by `improc verify`](#54-finished-files-of-a-run-that-was-stopped-are-checked-by-improc-verify) | 0 → 1 for a file of a stopped run that was changed; 1 → 0 for files that a stopped run had made again; 0 → 1 with `qa_full_run` when its manifest cannot be written, and with `dup-apply` when the copy of table 04 was cut short or changed, or table 04 was changed since; 0 → 2 for `lmproc.qc` with a shortened option; 1 → 0 for a table or a cache that was cut short or damaged | | a line `NOT CHECKED` where files are in no manifest |
| 55 | all | [Names with letters that the output cannot show](#55-names-with-letters-that-the-output-cannot-show) | 1 → 0 on Windows with the output in a file | | a complete run where there was a traceback |
| 56 | LmProc, `lmproc.qc`, SEmProc | [A file that was changed after `convert` is not used](#56-a-file-that-was-changed-after-convert-is-not-used) | 0 → 1 with `analyse` or `render` alone, and with `avg-thumbnails`, for such a file | | no figure, table or PNG of a changed file; figures that 1.3.1 or earlier made of an image that was converted more than once, and thumbnails, are made again once |
| 57 | all | [The version, and the identifiers made from it](#57-the-version-and-the-identifiers-made-from-it) | | | other file SHA-256, same planes |
| 70 | LmProc `convert`, `analyse`, `verify` | [Bits, dyes and laser lines that the source file states](#70-bits-dyes-and-laser-lines-that-the-source-file-states) | 0 → 1 with `--combine` alone or `qa_full_run` until `analyse` has run once; 0 → 1 with `python -m lmproc verify` for an OME-TIFF of a `.lif` with wrong channel names, until it is converted again | | saturated voxels of 12-bit and 14-bit `.lif`, `.czi` and `.vsi` images are counted; in `.lif` images dye names, excitation wavelengths and laser lines of the right channel; tables of 1.3.1 or earlier with a wrong value are made again once |
| 71 | LmProc `catalog`, `convert`, `verify` | [A `.czi` that Bio-Formats confuses with another file because of its name is refused](#71-a-czi-that-bio-formats-confuses-with-another-file-because-of-its-name-is-refused) | 0 → 1 for such a file; 0 → 2 with `python -m lmproc verify` | | the file is `unreadable`, with the reason, where the output was `ok` with the image of another file, or the file was called a `duplicate` |
| 72 | LmProc `analyse`, `lmproc.qc flim-flags` | [Lifetimes: one of two solutions with the same curve, and the decay of the whole image](#72-lifetimes-one-of-two-solutions-with-the-same-curve-and-the-decay-of-the-whole-image) | 0 → 1 with `--combine` alone or `qa_full_run` for FLIM images of a `.lif` until `analyse` has run once | | other lifetimes for some FLIM images; those of 1.3.1 or earlier are fitted again once |
| 73 | LmProc `convert`, `verify` | [An `.ims` that was not compared is refused with another release of Bio-Formats](#73-an-ims-that-was-not-compared-is-refused-with-another-release-of-bio-formats) | only with another Bio-Formats than 8.0.0: 0 → 1 for such a file, 0 → 2 with `python -m lmproc verify` | | `FAILED_VERIFICATION` where it was `ok` without a second reading |
| 74 | LmProc `catalog`, `convert`, `verify` | [A `.czi` of which Bio-Formats gives one tile only is refused](#74-a-czi-of-which-bio-formats-gives-one-tile-only-is-refused) | 0 → 1 for such a file; 0 → 2 with `python -m lmproc verify` | | the file is `unreadable`, with the reason, where the output was `ok` with one tile, or black |
| 75 | LmProc `analyse`, `lmproc.qc flim-flags`, `intensity-metrics` | [Results are made again after a change in LAS X, in table 03 or of a label](#75-results-are-made-again-after-a-change-in-las-x-in-table-03-or-of-a-label) | 0 → 1 with `--combine` alone or `qa_full_run` for the images of a `.lif` that was changed, until `analyse` has run | | figures, fits, metrics and covers of an earlier state are made again; every combined PDF and every fit of `flim-flags` of 1.3.1 or earlier once |

### 35. Files under an output name are used only for the series they were made from

**What changed.** Output names come from the folder, the date and the names in the file. After a change of the sources or
of `sessions.csv`, a new catalogue can give a name to another source file or series. Until `convert` ran again, every other
step of 1.3.1 and earlier took the OME-TIFF, the projections and the record under that name for the new series (known
issue 58). Now a record counts only for the source file and series that it names.

**What you see.** When `render`, `analyse` or `report` run in this state: no PNG and no figure for the series, the status
`RECORD_OF_ANOTHER_SOURCE` in `conversion_log.csv` and `qa_series_status.csv` and in the reasons of `png_skipped.csv` and
`analysis_skipped.csv`, the reason in the new column `status_reason` of `conversion_log.csv`, and exit code 1 from
`report`. A record that cannot be read is `UNREADABLE` in the same places; `report` ended in a traceback before. An
archive that was moved to another drive or folder, or that was converted on Windows and is read on Linux, is recognized;
its source files are compared there too, and the tables give the paths where the files are now.

**What to do.** Run `convert`. **If you ever ran `--steps render`, `analyse` or `report` after a new `catalog` and without
`convert`,** run all steps once more with this version before you use these PNGs, figures and tables: a wrong PNG cannot be
told by its text, which names the new source.

### 36. A series whose OME-TIFF is gone is not `ok`

**What changed.** The tables of `report` and of `qa_full_run` take the status `ok` of a record only while the OME-TIFF is
there.

**What you see.** `OUTPUT_MISSING` in `conversion_log.csv` with the reason in `status_reason`, and in
`qa_series_status.csv`; the series in `worked_up_images_not_ok.csv`; and exit code 1 from both. This is also what you see
when you moved the OME-TIFFs away on purpose. When `analyse` runs while an OME-TIFF, or the whole folder of a session, is
away, the rows of the series in `analysis_index.csv` stay, because its figures do; up to 1.3.1 they were dropped, and did
not come back with the file.

**What to do.** Put the file back, or run `convert`. If an earlier version dropped such rows, run `--steps analyse --force` for
these series. A script that reads the column `status` has to count every value but `ok`
as not converted.

### 37. PNGs and analysis files that are not made again are moved

**What changed.** Under the name of a series, only what the last `render` and the last `analyse` made stays in `png/` and
`analysis/` (known issues 31 and 60). Before, a PNG of a channel that the image no longer has, of an image that is not
verified any more, or on another range than its display group's stayed and looked like a current output; and an earlier
figure went into the combined PDF of the new image.

**What you see.** Lines such as `render: 3 earlier PNG(s) of these series moved to png/_superseded/`. A series whose
analysis ends with an error has `<base>__analysis.json` with the status `FAILED`, and no new combined PDF. On Windows a
PNG that another program holds open cannot be moved: a `WARNING` names it; an analysis file held open makes the analysis
of the series fail with its name in the message. A PNG counts as one of the series only when its text says so
(`OME-TIFF`), so a picture that you put there yourself stays. An analysis file counts as one of the series when its name
is one that `analyse` gives (`<base>__ch01_intensity.pdf`, for example); any other file stays. `improc_manifest.json` has
the new list `moved_aside`, with the earlier and the present place of every file that the run moved. `python -m improc
verify` does not look for a PNG or an analysis file in the place from which a later run moved it, also with
`analysis.output_root`. A run that only moved files writes a manifest too, without files.

A run that is stopped before its end writes no manifest. What it moved is MISSING for `improc verify` until the next complete
run of that step for the same series, which makes the file again or lists it as moved. It is listed only when the very file
that the last manifest names, with its size and SHA-256, lies in `_superseded/`; a file that was lost in another way stays
MISSING. What a stopped run had already made again is CHANGED until that next complete run at the latest; entry 54 has the
exceptions.

**What to do.** Figures that 1.3.1 or earlier left of an earlier image lie in `analysis/` until the series is analysed again.
They do not go into a combined PDF any more (entry 51), and `--steps analyse --force` moves them. A script that takes
every PNG below `png/`, with its subfolders, has to leave out `_superseded/`. Check a folder with `improc verify` of this
version or a later one once this version has written into it: 1.3.1 and earlier report the moved files as MISSING, and end
with exit code 2 at a manifest without files.

### 38. `--force` moves an output that is not accepted first

**What changed.** `convert --force` looks at the present output as a run without `--force` does. An output that is not the
image of this series, or not the file of its record, is moved to `_superseded/` before the new conversion, and the record
`FAILED_NOT_CONVERTED` stands in until one passes (entry 30; known issue 59). A good output stays until the new one
replaces it, as before.

**What you see.** With `--force`, the line `NOT ACCEPTED AS DONE` for such an output. `--force` now reads each present output
once for its SHA-256, which takes time for large files.

**What to do.** Nothing.

### 39. Two channels of one name in a display group

**What changed.** The range of a channel in a display group is found by name, role and, new, by its number among the channels
with that name and role in the order of the file (known issue 30). Up to 1.3.1 such channels all got the range of the last
one.

**What you see.** Other PNGs of the group, and other values in `display_ranges.csv`, when the reference has two channels with
the same name and role. A member with another number of such channels than the reference is not rendered: its row in
`png_skipped.csv` names the channel as `<name> (<role>) no. 2`, and the exit code is 1. A `fixed` range given by name still
applies to every channel of that name.

**What to do.** Render these groups again.

### 40. Identifier of a source with two files of one name

**What changed.** The conversion identifier and the OME UUID made from it count every companion file (known issue 29). A file
name that occurs twice, such as `frame_t_0.ets` in two `stack` folders of a `.vsi`, is listed with its folder.

**What you see.** Another `conversion_id` and OME UUID for these sources, and `source_sha256` in the embedded record with one
entry per file. The identifiers of all other sources are those of 1.3.1, apart from the version in them (entry 57). Series
that are done stay done.

**What to do.** Nothing.

### 41. Imaris `.ims`: a second decoder, a check for cut files, a new package

**What changed.** `convert` decodes every plane of an `.ims` a second time with h5py, which shares no HDF5 code with
Bio-Formats, and both must be equal, as for `.lif` and `.nd2`. An `.ims` that is shorter than its head says is refused like
the files of entry 27. The environment files, the lock files and the pip extra `bioformats` have h5py 3.16.0.

**What you see.**
- `second_decoder` = `identical` for an `.ims`, where it was `not compared`. A plane that differs fails the series
  (`tif/_failed/`, exit code 1).
- An image of another size than the file states in all of its places fails too. Bio-Formats 8.0.0 can take the size of a
  second data set in the file for the first one, and then the output is a part of the image, or has pixels that the file
  does not hold (known issue 27). When the places that state the size do not agree with one another, nothing is compared,
  and the reason is recorded; when Bio-Formats does not have the size of the data sets either, a `WARNING` says that a
  part of the image can be missing.
- An acquisition that was stopped, also inside a time point, has planes that the file does not hold. The recorded planes
  are compared. A `WARNING`, the column `second_decoder_reason` and `planes_not_recorded` in the record say how many planes,
  of which time points and channels, were never recorded and are zeros in the output. When Bio-Formats gives anything but
  zeros for one of them, the series fails.
- A part of an image that Imaris never stored is returned as zeros by both readers. A `WARNING` and the column
  `second_decoder_reason` then give the number of missing chunks.
- A smaller resolution level of the image, which Bio-Formats lists as series 1 or higher when it has fewer Z planes than the
  image, is `not compared`, with this reason. Its pixel size is compared all the same (next point).
- The pixel size of every series, in X, Y and Z, is compared with the length of the image that the file states, in the
  unit that the file states, / the number of pixels. The two may differ by 5 %. A wrong size, which was `ok` in 1.3.1 with
  a wrong scale bar (known issues 64 and 65), fails the series (`convert.on_pixel_size_mismatch`, entry 6), and the line
  `FAIL` in `run.log` and `status_reason` name the axis with both values.
- An image whose unit is no length, such as `Pixel`, was never calibrated. It has no pixel size in the OME-TIFF and no
  scale bar, where 1.3.1 took the number for micrometres; `scale_bar_missing.csv` lists it, and the record has the reason
  under `Pixels.PhysicalSize(removed)`.
- **In an environment without h5py** the planes of an `.ims` are not decoded a second time (`not compared`, with the reason
  `h5py is not installed`), and the pixel size of the image itself is not checked (`pixel_size_check` = `not_checked`), so
  the wrong sizes of 1.3.1 stay. A smaller level is compared with the size of the image, and can fail.
- One line `WARNING convert: 3 .ims file(s) are ok without the second decode or the check of the pixel size` in `run.log`
  says for how many files a check is missing: files that were converted without h5py, and files that 1.3.1 or earlier
  converted and that count as already done. It comes back with every `convert` until they are converted again as below.

**What to do.** Install the environment again, or add the one package to it: `python -m pip install h5py==3.16.0`. Series
that are done are not compared again; `--force` does it. For the pixel size, run `--steps catalog,convert --match
"[.]ims$" --force`, because `catalog` reads the length, and then `--steps render,analyse,report`. These steps make the
PNGs and the figures again whose scale bar has changed, also when 1.3.1 or earlier made them (entry 51), and move those of
a series that failed, with its combined PDF, to `_superseded/`; until then they lie there with the wrong bar.

### 42. The methods paragraph names the versions of the conversions

**What changed.** `METHODS_batch_conversion.md` takes the versions of ImProc, Bio-Formats, JPype, liffile, tifffile and
imagecodecs from the records of the series that were converted, not from the run that writes the report (known issue 48).

**What you see.** After an upgrade, the versions that made the files. When there are several, each with its number of series,
for example `1.3.0 (12 series) and 1.3.1 (3 series)`. `summary.json` has them under the new key `versions_of_conversions`;
`versions` stays that of the report.

**What to do.** Run `--steps report` again for an archive that an earlier version converted, before you quote the text.

### 43. `fit.source: ptu` requires a PTU export

**What changed.** With `analysis.flim.fit.source: ptu` and without a PTU export that can be used, no decay is fitted and no
phasor is made of the summed decay (known issue 23). Up to 1.3.1 the decay that LAS X stored was fitted instead, with exit
code 0, and only the column `decay_source` said so.

**What you see.** A row for each channel in `analysis_skipped.csv` with the reason, and no `<base>__flim_fits.csv`.

**What to do.** Put the export into a folder of `ptu.search_dirs` and run `--steps analyse --force` with `--match` for the image, or set
`fit.source` to `auto` or `lasx_stored_decay`. If you used `ptu` before, look at `decay_source` in the tables that you have:
`LAS X whole-image decay histogram` is the stored decay. FLIM images of a `.lif` that 1.3.1 or earlier fitted are analysed again once (entry 72), so with `ptu` and without an export
these fits are then gone: set `fit.source` before you run `analyse`. Later, fits stay after a change of this setting, and after an export
was added or replaced, until `--steps analyse --force`, because a series that is analysed counts as done.

### 44. A series with too long output paths is held, the others are converted

**What changed.** A series that would write a path longer than 250 characters (Windows allows 260) gets the action
`hold:PATH_TOO_LONG` in `catalog_series.csv` and is not converted; every other series is (known issue 61). Up to 1.3.1 one such
series stopped the run. The length is that of the longest name that the series will really have, where an assumed channel
name of 30 characters was counted, so some series that were refused are now converted. Paths below `analysis.output_root`
are counted too (known issue 72): with a folder there that is longer than `output_root`, a series can be held that was not.

**What you see.** A line `NOT CONVERTED` in `run.log` with the folder to shorten and the number of characters, the table
`path_too_long.csv` in `<work_dir>` and in `reports/`, `series_held_path_too_long` in `summary.json`, and exit code 1 as
long as the run selects such a series. When every series to convert is too long, the run stops before `convert`, as before.

**What to do.** Shorten the folder that the line names (`output_root`, `analysis.output_root` or both) by the number that
it gives, or the descriptions of these sessions in `sessions.csv`, and run all steps again. A shorter
`analysis.output_root` changes the place of the figures only: the converted images stay where they are and in use, so do
not delete them. **Another description gives a new output folder to every series of these sessions, and a shorter
`output_root` to every series**, so those that are converted already are converted again, and their files in the earlier
folder stay. To keep them: change the description, run `--steps catalog` alone, rename the earlier folder to the name that
`out_folder` in `catalog_series.csv` has now, and then run the other steps. These series are then `already done`, and
`python -m improc verify` reports their files as MISSING under the earlier folder name, because the manifest of the
earlier run lists them there. With `analysis.output_root`, rename the folder of the session there too. If you let them be
converted again, delete the earlier folder when the new one holds every image of it. In both cases the tables of figures keep the rows
of the earlier folder. To make them again, move `scale_bars.csv`, `display_ranges.csv` and `png_skipped.csv` out of
`<work_dir>`, and `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv` and `qa_combined_pdfs.csv` out of
`<work_dir>/reports/`, and run `--steps render,analyse,report` without `--match`.

### 45. Damaged pixel data and renamed files

**What changed.** `python -m lmproc verify` writes a record with the outcome `not verified` and exit code 1 when the
header of the file can be read and its pixel data cannot, by tifffile or by Bio-Formats (known issue 33); up to 1.3.1 it
ended with a traceback, also with exit code 1. A single-file OME-TIFF that was renamed is compared, because the UUID that
stands beside the earlier name is its own (known issue 35); it was refused with exit code 2.

**What you see.** A row `pixel data can be decoded` with `FAIL` and the message of the reader; `renamed_from` in the
layout of the record. A renamed file is refused only when a file with its earlier name lies beside it, because Bio-Formats
would read that one in its place. When the Java heap or the memory of the computer runs out while the file is read,
nothing is said about the file: the command refuses with exit code 2 and names the memory, where it ended with a
traceback. When the memory was asked for by a damaged number in the file, such as a page of 2,147,483,647 columns, the
file is `not verified`, with exit code 1.

For an `.ims`, the pixel size that the source states is expected in the file, as in `convert` (entry 41), where Bio-Formats
gives another one. A row `pixel size X (um) that the source states` says so, and the record has the comparison under
`expected.pixel_size_check`. An OME-TIFF of an `.ims` with another size, which was verified in 1.3.1, is `not verified`.
For an image whose unit is no length (`Pixel`) the source states no size: a size in the OME-TIFF is listed as `not
compared` and does not fail. This needs h5py; without it the size of Bio-Formats is expected for the image itself, as
before.

**What to do.** In the case of a file with the earlier name beside it, check a copy in a folder of its own. When the heap
ran out, run the command again with a larger `--jvm-heap`.

### 46. Series of one name in two output folders

**What changed.** The base name of an output is unique in its folder only. `render`, `analyse` and `qa_full_run` now tell
such series apart by the folder, and so does the combined PDF (known issues 50 and 62). Up to 1.3.1, `render` or `analyse`
of one of them alone (`--match`, or a series converted again) dropped the rows of the other from the tables of the step,
and `qa_full_run` with `--match`, `--match-base` or `--limit` counted the figures, FLIM fits and skipped items of both.
The cover page of a combined PDF could give the pixel size, date and annotation of the image of the other folder. The
other files were not concerned.

**What you see.** A last column `out_folder` in `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv`,
`png_skipped.csv` and `flim_fit_summary.csv`, and `out_folder` in the lists of `qa_summary.json`. A run in which no FLIM
acquisition has a decay to fit ends with its tables, where it ended with `AttributeError`.

Tables of 1.3.1 and earlier do not have the column. The folder of such a row is taken from the path of its file, or,
where the row has none, from the catalogue when only one folder holds the name. This works too when the archive was moved, and
for names that are only digits, which a table can hold as `7` for `007`. After a move, run all steps once: the catalogue
and the tables of the PNGs hold the paths of the earlier place until `catalog` and `render` have run. A row whose file
belongs to a series that the catalogue does not convert any more stays as it is, with an empty `out_folder`.

**What to do.** If your archive holds one name in two folders, run `--steps render,analyse,report --force` once, so that the
tables list every series and the combined PDFs are built again, then `qa_full_run`.

### 47. Smaller corrections

- A record of 1.2.0 is taken as done on the evidence of a run manifest only when that run started before the second in which
  the series was converted (known issue 51; entry 19). In the rare other case the series is converted again.
- With `second_decoder.enabled: false`, a series of a `.lif` without a LAS X identifier does not fail when the name of another
  series cannot be read (known issue 51).
- When Bio-Formats cannot open a file and the file itself shows that it was cut short, the reason in `catalog_files.csv` begins
  with `the source file is incomplete`, and `run.log` has a line `INCOMPLETE` (known issue 54). It was only the message of
  Bio-Formats. The class `unreadable` and exit code 1 are as before. A script that searches this column for the
  message of Bio-Formats still finds it, behind the new text. The same holds for a `.lif` in which whole blocks of pixel data
  are missing. There it is the package liffile that cannot read the file (`KeyError('MemBlock_...')`), although the
  text names Bio-Formats.
- The images of a `.lif` that could not be compared with a copy in another `.lif` have a row in `<work_dir>/duplicates.csv`
  (`duplicate-check-not-done (kept)`) and a reason in the new column `duplicate_check` of `catalog_series.csv` (known issue 22).
  They are kept and converted, as before. Of a LAS X tile scan only tile 1 is compared; the rows of
  the other tiles say so.
- `python -m lmproc.tools.check_sources <file>` ends with exit code 1 when the file is not of a vendor format; it ended with 0
  (known issue 57). An `.ets` file that is named is checked, as before.
- An output that was made from an incomplete file and that another program held open is moved to `_superseded/` by the next
  run (known issue 57). It stayed in `tif/`.
- `report` on a catalogue in which every series is held or skipped writes its tables without a row and ends with the exit code
  of the run (known issue 63). It ended with a `KeyError`.
- The copies of the tables of `catalog` and `render` in `reports/` keep names that are only digits as they are: `007` became `7`
  (known issue 63).
- A cellSens projection whose parent was converted before the archive was moved gets the channel names of the parent
  (known issue 63). Its conversion failed, because the parent was looked for in its earlier place.
- `flim_fit_summary.csv` gives the recorded reason for each acquisition without any fit, also when `fit.source: ptu` found
  no export (entry 43). The text named another reason. The reason of a single channel is in `analysis_skipped.csv`.
- `worked_up_images.csv` and the cover page of a combined PDF give the pixel size that `convert` wrote into the OME-TIFF
  (known issue 65). With `convert.on_pixel_size_mismatch: vendor` they gave that of Bio-Formats. If you use this setting,
  run `--steps report` and then `--steps analyse --combine --force`.
- The cover page of a combined PDF takes the source format, the construct and the acquisition date from the catalogue
  (known issue 70). It took them from the tables of the run before, so after a source file was replaced they were those of
  the earlier file. The next `--combine` makes every combined PDF of 1.3.1 or earlier again, so that every cover is right, and later
  each one whose cover would say something else (entry 75).
- **`convert`, `render` and `analyse` without `catalog` are refused in an archive that was copied or moved, or after `output_root` was
  changed to a folder that does not hold the images** (known issue 124): `STOPPED: the catalogue in ... gives ... as the place of converted
  images`, exit code 1, and nothing is done. The catalogue holds the full paths of the images. In a copy, such a run changed the files of the
  original, and `improc verify` there said CHANGED; in an archive that was moved, `--combine` made nothing and ended with exit code 0. Run all
  steps, or `catalog` before these steps, with the source files in the folders that `sources` names: without them `catalog` finds no image
  and writes an empty catalogue (the earlier one goes to `_pipeline/_superseded/`).
- `analyse` draws no scale bar when the OME-TIFF gives its pixel size in a unit that is no length, such as `pixel` (known
  issue 69), as `render` does. It took the number for micrometres. The same holds for a time in an unknown unit, and Å, dm,
  ps and d are known now. The next `--steps analyse` makes the figures of an earlier version that have such a scale bar again.
- `conversion_log.csv` has the check of the pixel size in Z as well: `pixel_size_z_bioformats_um`,
  `pixel_size_z_vendor_um` and `pixel_size_z_relative_difference`, behind those of Y. For `.lif` and `.vsi` only the value of
  Bio-Formats is given, because Z is not compared there. A script that reads the columns by their number has to be
  changed. `status_reason` and the line `FAIL` in `run.log` now say why a verification failed.
- On Linux, `analyse` makes the workers of the FLIM fit as new interpreters (known issue 71). A run could wait there for ever.
  Values do not change. The workers end with the run, also after Ctrl+C. A script of your own that calls `lmproc.flim`
  needs `if __name__ == "__main__":`, as on Windows, because each worker loads the script.
- `analyse` ends with a `WARNING` when it left series out because no converted image is where the catalogue says, for example
  after an OME-TIFF was deleted. The exit code is 0 as before; `analysis_skipped.csv` lists them.
- An image inside a `.lif` that is called `NA`, `None`, `null` or a similar word gets its spectral and FLIM analysis (known issue
  82). `analysis_skipped.csv` said `LIF image 'nan' occurrence 1 not found`. When it was analysed before, run
  `--steps analyse --force --match <file>` once.
- A worker process that was ended from outside while it waited is given no file. Its next file was counted as failed (known
  issue 42).
- When `analyse` fails for a series, the combined PDF of an earlier run is moved to `analysis_ALL/_superseded/`, as the other
  figures are to `analysis/_superseded/` (known issue 74). It stayed, and no line said so. When another program holds the PDF
  open, it stays and `run.log` has a `WARNING` with its path. Close it and run `--steps analyse`.
- `run.log` ends with `run ended: every requested step ran`, or, as before, with a line that begins with `exit code 1:`,
  also when a run manifest could not be written, which only the console said, or when an exception stopped the run (known
  issue 74). A run that was stopped with Ctrl+C has the exit code 130 and neither of these lines; its last line begins with
  `run stopped (Ctrl+C`. It ends 5 seconds after Ctrl+C at the latest. When Java needs longer than that, for example to
  open a large file, the line is missing. In an interactive session (`python -i`, Jupyter) there is no such limit. A run that
  is stopped after its last step, while it writes the run manifests, has one of the other two before that last line; an
  `improc_manifest.json` can then still be that of the run before, or be missing, with the one before in `_superseded/`. The
  same command again, to its end, writes it. In the first second, while Python starts, and in the last moment, when the run
  is over, Ctrl+C ends the process as it ends any Python program, sometimes with a traceback: a shell of Linux or macOS gives
  the exit code 130 then too, Windows gives 3221225786 (or -1073741510, the same number).
  `convert` without `--force` goes on in the next run with the series that are not done. A stopped run with `--force` has
  to be repeated with `--force`: the series that it did not reach keep their earlier output and count as done (`--match`
  selects them).
- The line `render: ... PNGs` counts the PNGs that were written, and `scale_bars.csv` and `scale_bar_missing.csv` have a new row
  only for these (known issue 74). A PNG that another program held open was counted with a scale bar.
- `qa_full_run` finds the scale bars of an archive that was moved (known issue 74): `png_without_bar` in `qa_summary.json` gave
  each PNG as `NOT IN scale_bars.csv` until `render` had run on the new place.

### 48. Session folders whose names are only numbers

**What changed.** The description in the name of an output folder is taken from the name of the session folder, without dates.
Where nothing was left it was `images`, so several folders named by a number (`20453349`) shared one output folder (known
issue 28). Now the number is the description, for example `2030_01_05_Ab_20453349`. A dated series in a folder that is
named by a date only keeps `images`; an undated one gets the name of its folder.

**What you see.** Other proposals in `description_proposed` of `sessions.csv`, for sessions that are new. A proposal
`images` that is already in `sessions.csv` stays, so an archive that is catalogued keeps its output folders.

**What to do.** Nothing. To rename the folder of an earlier session, write a description into `description_confirmed`.

### 49. An `.oif` without its folder

**What changed.** An Olympus `.oif` whose folder `<name>.oif.files` is not beside it has the class `header_only` and a row in
`missing_pixel_data.csv`, as the documents said and like a `.vsi` without its pixels (known issue 57). It was `unreadable`
with a message of Java.

**What you see.** The reason `no .oif.files companion folder`. As for a `.vsi`, such a file does not fail the run: exit code 0
where it was 1, when nothing else is wrong and the sources hold other images. A source folder with nothing but such files
still gives exit code 1, because no series was found.

**What to do.** Look at `missing_pixel_data.csv` after a catalogue, and copy the folder beside the `.oif`.

### 50. Series of 1.0.0 to 1.1.0 are not converted again

**What changed.** A series without a SHA-256 in its record is taken as done on the evidence of its run manifest (entry 19). The
manifests of 1.0.0 to 1.1.0 give the start of the run in another place, which is read now (known issue 49). Up to 1.3.1
these series were converted again.

**What you see.** `ACCEPTED AS DONE` once for each such series, and its SHA-256 in the record.

**What to do.** Nothing. `--force` converts them again, with the checks that were added since.

### 51. Combined PDFs hold only the figures of the present image

**What changed.** `<base>__analysis.json` holds the SHA-256 of the planes that were analysed. `--steps analyse --combine`
and `qa_full_run` now compare it with the conversion (known issue 62). Up to 1.3.1, when a series was converted again from
a replaced source file and `analyse` had not run since, `--combine` made a combined PDF of the figures of the earlier
image and named the present source on its cover, with status `ok`. A figure that the last analysis did not make, such as
that of a channel that is gone, went into the combined PDF as well, and so did the figures of an analysis that was stopped
before its end. The record holds the pixel size and the channel names of the image too, because a conversion can change
them and leave the planes as they are. For an image of a `.lif` that was saved again, see entry 75.

**What you see.** For such a series, also when only the pixel size or a channel name is another one: no new combined PDF,
the status `not-verified` in `qa_combined_pdfs.csv` with `ANALYSIS_OF_ANOTHER_CONVERSION, run the step analyse`, the same
word in `qa_series_status.csv`, and exit code 1. For figures without `<base>__analysis.json`, which `analyse` writes last:
`not-verified` with `NOT_ANALYSED`, and exit code 1. The same with `NOT_CONVERTED, run the step convert`, for figures of a
series without a record of its conversion, because `convert` was stopped (known issue 66). For a figure that was left out:
its name in the column `detail` and in `run.log`, status `ok` and exit code 0. `--steps analyse` without `--combine`
analyses such a series again, as before, and now also after a change of the pixel size or of a channel name; `run.log`
says why.

**What to do.** Run `--steps analyse`. **If you ever used `--combine` after a `convert` that converted series again,**
build the combined PDFs once more with this version: `--steps analyse --combine --force`. Records of `analyse` that 1.3.1
or earlier wrote do not hold the pixel size and the channel names. The pixel size is then taken from the files
`<figure>.json` beside the figures, so another pixel size, in X, Y or Z, is seen for them too. The size in Z of an image
with one Z plane, and that in Y of an image with one row, are not compared: no figure uses them. For an `.lsm` with one Z
plane, 1.3.1 wrote a wrong size in Z (0.0001) into `<figure>.json`; ignore it. Other channel names are not seen: if you gave
channels other names since, run `--steps analyse --force`.

### 52. The tables of `analyse` after a run that was stopped

**What changed.** `analyse` writes `analysis_index.csv`, `analysis_skipped.csv` and `spectral_missing.csv` after the last
series. When a run was stopped, the next one took the series that were done as done and left them out of these tables for
good (known issue 66). Now `<base>__analysis.json` holds the rows of its series, and every run writes those of all series
that it was asked for.

**What you see.** The new keys `index` and `spectral_missing` in `<base>__analysis.json`. The last line of `analyse`
counts the rows of all these series, not only of those that were analysed now. A series with a record of 1.3.1 or earlier
keeps its rows; when `analysis_index.csv` does not have a row for each of its figures, or has one with another scale bar
than the figure, the series is analysed again, and `run.log` says why. So is a series of which a figure that its record
lists is gone, as PNG or as PDF. When a run is stopped while it analyses a series again, the record is the first file that
is gone, so the series never looks complete.

`--combine` alone, and `qa_full_run`, do not analyse. They give such a series as `ANALYSIS_FILES_MISSING` with the names of
the files, where a combined PDF was made without them or `ok` was given; `qa_full_run` gives a series whose figures have no
row in the table as `ANALYSIS_NOT_IN_INDEX`; and both give a record that cannot be read as `UNREADABLE`. The exit code is 1,
and the other tables of `qa_full_run` are written.

**What to do.** Run `--steps analyse` once without `--match`, and then `qa_full_run`, whose `flim_fit_summary.csv` can have
lacked fits. If a run of `analyse` of 1.3.1 or earlier was ever stopped, `--steps analyse --force` is safer: it can have left
a PDF that is not complete, which `--combine` names (`input-unreadable`, exit code 1) and does not repair.

### 53. A conversion that ends with an error is failed, not `NOT_RUN`

**What changed.** When the conversion of a series ended with an error (a line `ERROR` in `run.log`, exit code 1), no record was
written (known issue 73). `conversion_log.csv` and `worked_up_images_not_ok.csv` gave the series as `NOT_RUN`, like one that no
run had tried, and `summary.json` counted it in `series_not_run`. The same held for a source file that could not be opened
for the conversion, and for the series that a worker process had left when it stopped. When the error came after the OME-TIFF
had its name, this file stayed in `tif/` without a record, and `render` made PNGs of it. Now each such series has a record
with the status `FAILED_NOT_CONVERTED`, the step that failed and the error. An OME-TIFF that lies under the name without a
record is moved to `tif/_superseded/`, and `render` makes no PNG of an image without a record. A good output of an earlier
run stays with its record when a new conversion ends with an error, also when another program holds the OME-TIFF open.
There is one exception: when the error comes in the last step, in which the files are moved and the record is written (the
disk is full, or another program holds the record or the new file open), the earlier output, its record and what was made of
it can be in `_superseded/`. The next `convert` makes the output again. And with `--force`, a new file that does not pass its
checks makes the series failed, also when the earlier OME-TIFF is held open and has to stay under its name.

**What you see.** The status `FAILED_NOT_CONVERTED` with the error in `status_reason`, and the series in `series_failed`
of `summary.json`. After another error in a later run, both are those of the last one. The record of an earlier failure of
another kind (for example `FAILED_VERIFICATION`), or one that cannot be read, stays as it is when the source file cannot
be opened, when a worker process stops, and when the error comes early while an OME-TIFF or a failed file of 1.3.0 still
lies in `tif/` for the series; `run.log` names the error. `NOT_RUN` now means that `convert` has not run for the series,
or was stopped before its end: what a run that is stopped with Ctrl+C had not finished is not recorded as failed (only an
output that it had not accepted as done, a line `NOT ACCEPTED AS DONE`, stays `FAILED_NOT_CONVERTED` until its new
conversion passes). A disk that is so full that the record of an error cannot be written either also leaves `NOT_RUN`, or
the error of an earlier run, and `run.log` says so. A series whose record says `ok` and whose OME-TIFF is gone stays
`OUTPUT_MISSING` (entry 36) when its new conversion fails; the error is in `run.log`. `--steps report` alone ends with
exit code 1 for a failed series, where it ended with 0 for `NOT_RUN`. The next `convert` tries it again, as before.

**What to do.** A script that looks for `NOT_RUN` to find conversions that failed has to look for `FAILED_NOT_CONVERTED` too. If a
run of 1.3.1 or earlier had a line `ERROR` of `convert` and no later run converted the series, run `--steps
convert,render,analyse,report` once: PNGs that `render` made of an image without a record are moved or made again.

### 54. Finished files of a run that was stopped are checked by `improc verify`

**What changed.** A run writes `improc_manifest.json` at its end and lists what it made itself. When a run was stopped
(Ctrl+C, a power cut, a process that was ended from outside), the next one took the series that were finished as done, so
their files were in no manifest for good, and `python -m improc verify` never checked them and did not say so (known issue
75). And when the stopped run had made a series again (`--force`, a source file that was replaced, or an output that was not
accepted as done), `improc verify` gave its new files as CHANGED for good, with exit code 1, although they are right.

Now a run notes the size and the SHA-256 of what it has finished, in the folder `_unfinished/` of the output folder: the files
of each series that `convert` or `analyse` has done, a table or a cache as soon as it is written, and the PNGs when `render`
has made all of them. It deletes these notes when it has written its manifest. When it was stopped, the next run in that
folder first writes the manifest of the stopped one from them.

The notes also show when something else changed or damaged a file between the moment when the run had made it and the end of
the run: then the file is CHANGED for `improc verify`. Up to 1.3.1 it was listed as it was at the end, so as right (known
issue 79, which also names the files for which this is still so). For the same reason, a table that a run takes over from the
run before is used only when it is as the last run manifest lists it.

**What you see.** After a run that was stopped: a folder `_unfinished/` in the output folders until the next run. Do not
delete it. The next run begins with a line `provenance manifest: ... (of a run that was stopped: the 12 file(s) that it had
finished)`. That manifest has `"stopped": true`. After a usual run there is no such folder and no such line.

`improc verify` of a folder has a line `NOT CHECKED: 8 file(s) that no manifest below this folder lists: ...` when there are
such files. It also counts what a tool without a manifest wrote there and what somebody put there. Before the next run it also
has a line `NOTE: a run in ... was stopped, or goes on` for each output folder with such notes, also when there is no manifest
yet, because the first run there was stopped (exit code 2, as before). The last line and the exit code are as before.

When a run that was ended from outside, and not with Ctrl+C, had `--jobs 2` or more, its worker processes first finish the
image that they hold, which can take half a minute or more. Start the next run after that. What a worker finishes later is
listed by the run after the next one, and until then the folder and the line `NOTE` stay.

A line `improc: WARNING: ... was changed by something else after this run had finished it` (or `while this run went on`) on the
console names a file that is CHANGED for `improc verify` from then on. It was opened and saved in another program, damaged,
or written by another run in the same folder at the same time (known issue 80). `was deleted by something else` names one that
is MISSING from then on.

The first run after one of 1.3.1 or earlier that was stopped can say `(also lists 8 file(s) of a run that was stopped or wrote
no manifest)`, and the new list `from_earlier_runs` in `improc_manifest.json` names these files. It is empty otherwise.

`python -m lmproc.tools.qa_full_run` writes a manifest in `work_dir` too, which lists its tables. When it cannot be written,
the exit code is 1.

`python -m lmproc.qc dup-apply` stops with exit code 1, and changes nothing, when the copy of table 04 from which it makes
table 04 lacks rows of it, when its last row is not complete, or when the copy is not as the last run manifest lists it. It
stops too when there is no copy yet and the last row of table 04 itself has too few cells and no line end, when table 04 was
changed or made again after the last run and this would be lost (known issue 84), and when a decision takes its labels from an
item that is not in table 04 (before: a `KeyError`). The message says what to do.

An option of `python -m lmproc.qc` that is not written in full, such as `--q` for `--qc`, or `--out` for the `--out-dir` of
`flim-flags`, ends the command with exit code 2, before the step starts. Up to 1.3.1 a step with a shortened option for a
folder, such as `--q`, ran without a run manifest and did not say so (known issue 85); only `--out` of `flim-flags` had one.
A command that is refused still writes the manifest of a run that was stopped in the same folder before.

**What to do.** If a run of this version was stopped: run the same command again. If a run of 1.3.1 or earlier was stopped,
run the same steps once with this version, to the end. In both cases use `--force` when the stopped run had it: the series
that it did not reach still have their earlier files, and `improc verify` cannot tell you that. Without `--force`, a series
that is done is not converted or analysed again, with these exceptions: a series that a stopped `analyse` had finished is
analysed again when `analysis_index.csv` lacks its rows (entry 52, which also says when `--force` is safer), one whose new
OME-TIFF has another size, other planes, another pixel size or other channel names than the one that was analysed is analysed
again, an image of a `.lif` that was saved again since its analysis is analysed again (entry 75), and an OME-TIFF of 1.2.0 or
earlier that no manifest lists is converted again, as in 1.3.1. Then run `qa_full_run` once
more if you used it. From then on `improc verify` checks every file that these commands made.

A file can still be CHANGED after that although it is right: the stopped run of 1.3.1 or earlier had made a series again, also
without `--force`, for example because its source file had been replaced, and the run after it took the series as done. Run
its step once more with `--force` and `--match` for this series, to the end.

If a step of `lmproc.qc` of 1.3.1 or earlier was stopped, it can have left a file that is cut short, and the next run, also
one of this version, takes it as complete. Before you run the step again, delete these files, which it makes again:

- `flim-flags`: `_cache_two_pulse_fits.csv` and `_cache_perpixel_phasor_spread.csv`
- `avg-thumbnails`: `averages/_thumbs/*.npz`
- `references`: the documents in `_source_cache/`, with the options with which they got there (`--refresh-open-sources`, and
  `--snapshot-from` with the folder that you gave)

`intensity-metrics --force` can have left an `intensity/_cache/<item>.npz` that is cut short beside a complete `.json`: run it
again with `--force`.

`dup-apply` stops with a message when its copy was cut short (known issue 77). But when 1.3.1 or earlier ran it once more after
that stop, it has made table 04 from the cut copy, and both lack the same rows, which no message says. If `dup-apply` was ever
stopped, run `python -m lmproc.qc validate --qc <folder>`: it names the items of the other tables that are not in
`04_control_assignment.csv`. Compare the last row of table 04 with that of your own table too: it can lack its last cells. If
something is gone, put your own table 04 back, delete `04_control_assignment_v1_before_duplicate_resolution.csv`, and run
`dup-apply` again.

What a run of 1.3.1 or earlier had finished is listed as it is at the first run of this version. `convert` compares each
OME-TIFF with the SHA-256 in its record at every run, and converts the series again when they differ. The files in `meta/` and
the figures have no such record: what was changed in them before that run is not seen when no manifest lists them.

A file that a manifest lists and that was changed or damaged later stays CHANGED. To make it again, run the step with
`--force`, to its end (`--match` selects one image). The caches of `lmproc.qc` are made again when they are deleted, or with
the option of the step (`intensity-metrics --force`, `flim-flags --refit` and `--recompute-pixel-spread`). A cache of
`intensity-metrics` that was changed or cannot be read, and one of `flim-flags` that was changed, is made again without this,
and a line `WARNING` names it.

`catalog` and `convert` keep the SHA-256 of files that they have read in `content_hashes.csv` and `source_hashes.csv`. When such
a table is not as the last run manifest lists it, a line `WARNING: content_hashes.csv is not as the last run manifest lists it`
says so, the table is moved to `_superseded/`, and the files are hashed again (known issue 78). This takes as long as reading
them, once. It happens to a table that was saved with Excel. After a run that was stopped, and most often one of 1.3.1 or
earlier, the table can have rows behind those that the manifest lists: only these rows are not used, a line `content_hashes.csv:
the rows behind those that the last run manifest lists are not used` says so, and only their files are hashed again. There is
nothing to do in either case.

The same holds for the tables that keep the rows of images which a run with `--match` or `--limit` does not make again:
`source_checks.csv` (`convert`), `display_ranges.csv`, `png_skipped.csv`, `scale_bars.csv` and `scale_bar_missing.csv`
(`render`), and, in `reports/`, `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv` and `qa_combined_pdfs.csv`
(`analyse`). A table of them that was changed, or that cannot be read, is moved to `_superseded/` with a line `WARNING` when
the step begins (known issue 79). A run without `--match` and `--limit` makes the rows of every image of the catalogue again;
after one with these options, run the step once without them. When `analysis_index.csv` was moved aside, each series with a
record of 1.3.1 or earlier is analysed again, because only that table holds its rows (entry 52). When it was
`spectral_missing.csv`, the rows of such a series come from the file `<name>__spectral_windows.json` beside its figures, or,
when it has no such figure, from its record; when neither holds them, the series is analysed again. This also happens to the
tables of a run of 1.3.1 or earlier that was stopped after the step. `report` only reads such tables: it names one that it
cannot read, makes its reports without it, and writes no number for it in `summary.json` (`null`).

### 55. Names with letters that the output cannot show

**What changed.** On Windows, Python writes what a command prints into a file or to another program (`> log.txt`, a scheduler) in the
code page of the system. A letter that is not in it, for example a Greek one with the code page 1252, ended the command
(known issue 76). Now every command writes such a letter as its number, `\u0394` for `Δ`.

**What you see.** Exit code 0 and a complete run where there was a traceback with `UnicodeEncodeError` and exit code 1. This was so
for every line with such a path: those that name the folder of the settings or of the outputs, the one that `--jobs 2` or
more writes for each source file, and warnings. The window of a console shows every letter, as before, and so does `run.log`, which is
always UTF-8.

**What to do.** Nothing. A program that reads paths from such output can set `PYTHONUTF8=1` for the command: every letter is
written as UTF-8 then.

### 56. A file that was changed after `convert` is not used

**What changed.** `convert` writes the SHA-256 of each OME-TIFF that it has verified into the conversion record, and compares it on
every run. The steps after it did not, when they ran without `convert` (known issues 86 to 89):
- LmProc `analyse` compares the OME-TIFF and its projection (`meta/<base>.proj.npz`) with the conversion record before it
  analyses an image, and before it keeps figures that 1.3.1 or earlier made of it. `render` compares the projection, and
  `convert` both. The record has the SHA-256 of the projection too (`projection.sha256`).
- SEmProc `render` and `analyse` compare the OME-TIFF with `out_sha256` of `convert/conversion.csv`.
- `lmproc.qc avg-thumbnails` compares the OME-TIFF with the conversion record when it makes a thumbnail. An existing one is kept
  only while the image, the channels, their classes and the pixel size are those that it was made from, or while the OME-TIFF
  that table 04 names is not there.

**What you see.**
- For a changed file, a line in `run.log` and exit code 1. In LmProc, `analyse ERROR <folder>/<image>: the OME-TIFF is not the file
  that convert verified (...): not analysed, run convert`, with the size or both SHA-256. The figures and tables that the
  image has stay; the line says when 1.3.1 or earlier made them, because they can then be those of the changed file. For the
  projection, the same line with `the projection (proj.npz) is not the file that was written with the output`, or
  `render ERROR <image>: ... is not the file that convert wrote (...): run convert`; the PNGs of the image go to
  `png/_superseded/`. In SEmProc, the status `failed` with the reason in `render/display_ranges.csv` or
  `analyse/image_quality.csv`; an earlier PNG or histogram of the micrograph stays.
- A run with all steps repairs it, as before: `NOT ACCEPTED AS DONE`, the image is converted again, exit code 0.
- Once, for an image that 1.3.1 or earlier analysed and that `convert` of any version has made more than once (its OME-TIFF was
  changed, gone or could not be compared, or `--force`): `analyse <folder>/<image>: its figures can be those of a changed OME-TIFF
  that convert has made again since (version 1.3.1 or earlier): analysed again`. 1.3.1 left such figures in place, with the status
  `ok`. Nothing tells whether the file had been changed, so this comes for an unchanged one too, as for every image of an archive
  of 1.2.0 that a later version converted again. Until `analyse` has run, `qa_full_run` gives exit code 1 with
  `ANALYSIS_OF_A_CHANGED_FILE`, and `--combine` makes no combined PDF of them. The same holds for such figures after `analyse`
  found the changed file beside them (`... that was replaced since`). For an archive of 1.2.0 all this holds from the first run with
  `convert` on, which writes the SHA-256 into the record.
- In an archive that 1.3.1 or earlier converted, `render` and `analyse` say for how many images the projection could not be
  compared, because the record has no SHA-256 of it. For a record of 1.2.0 or earlier without a SHA-256 of the OME-TIFF,
  `analyse` says the same of the image. Nothing is refused or made again for that.
- `--steps analyse` without `convert` now reads every OME-TIFF whose figures 1.3.1 or earlier made, each time, which takes time in a large
  archive. A run with `convert` reads each file once, as before.
- The first `avg-thumbnails` makes every thumbnail of 1.3.1 or earlier again whose OME-TIFF is there. One that cannot be made, because
  the OME-TIFF was changed or its conversion record cannot be used, is an error (exit code 1); the earlier thumbnail stays, and
  `avg-build` and `avg-summary` use it.

**What to do.**
- Run `python -m improc verify <output_root>` once on an archive of 1.3.1 or earlier, then a run with all steps. A projection that
  is CHANGED is not made again by that run: run `--steps convert,render,analyse --force` with `--match` for this image.
- Did `analyse` of 1.3.1 or earlier ever run without `convert`, and was an OME-TIFF replaced by a good copy after that? Then nothing
  shows that its figures are those of the changed file, and `improc verify` is OK. Run `--steps analyse --force` once, with
  `--match` for the image.
- SEmProc: when `render` or `analyse` of 1.3.1 or earlier ran without `convert`, run all steps once.
- When an image was converted again, or table 01 or 03 changed, after the thumbnails had been made, run `analyse` for it and then
  `intensity-metrics`, `intensity-flags`, `intensity-report`, for FLIM images `flim-flags all`, `reference` (when you use it) and
  `sensitivity`, and then `consolidate`, `avg-thumbnails`, `avg-build` and `avg-summary` again, in this order. When one of them is left
  out, `avg-build` puts an earlier picture beside new numbers, or the reverse (known issue 121).

### 70. Bits, dyes and laser lines that the source file states

**What changed.** Three values that Bio-Formats or LmProc did not read right are taken from what the source file itself states. Up to
1.3.1 they were wrong in some files, without a message (known issues 100 to 102). The pixels and every other number of the tables were
right. So were the names, roles and colours that LmProc gives the channels in its PNGs, figures and tables, but for confocal `.lif`
images that LmProc could not match with their entry in the file, mostly because of a letter beyond Latin-1 in their name, such as a Greek
one or a typographic apostrophe: these could be those of another channel too.
- **Saturation** (`.lif`, `.czi`, `.vsi`, and a TIFF file of NIS-Elements with the ending `.nd2`). For images of 12 or 14 bits,
  `analyse` takes 4095 or 16383 as the saturation value, not 65535, unless the image holds a higher value or the file states different
  bits for its channels.
- **Dye names and excitation wavelengths inside the OME-TIFF** (`.lif`), which Fiji, napari or QuPath show. Bio-Formats gives them to
  the wrong channels in many confocal images, mostly in sequential scans, or takes them from a stored setting that was not used, also in
  an image with one channel. `convert` replaces them by those of the file. It
  leaves both out where the file does not show which channel is which, and a wavelength also where more than one laser line was
  on, as in many STED images. The link to a laser with its attenuation (`LightSourceSettings`) is taken out with a wrong wavelength.
- **Laser lines** in `<base>__spectral_windows.*` (`.lif`): each channel of a sequential scan has those of its own sequence. Files that
  name no sequence beside a channel, as most of LAS X 3 and older, had the lines of the first sequence for every channel. Some
  older files have no lines in this table, as before (known issue 103).

**What you see.**
- `saturation_value` 4095 or 16383 in `<base>__intensity_stats.csv` and in the intensity figures of such images, with the reason in
  `saturation_rule`; `saturated_n` and `saturated_fraction` are higher when the image has saturated voxels.
- `WARNING analyse <folder>/<image>: the bits that the source file states are not known ...` when
  `<base>.original_metadata.json` is gone or damaged and Bio-Formats gives no smaller number. The saturation value is then that of the
  storage type, and `saturation_rule` says why.
- In `run.log`, `note <folder>/<image>: channel names or excitation wavelengths of Bio-Formats were replaced ...` or `... left out ...`;
  each change is in `metadata_corrections.csv` and under `enriched` in the conversion record.
- Once, for an image that 1.3.1 or earlier analysed with one of these wrong values, and for a `.lif`, `.czi` or `.nd2` image with the
  saturation value of the storage type whose `<base>.original_metadata.json` is gone or damaged: `analyse <folder>/<image>: version 1.3.1 or
  earlier did not read the bits or the laser lines that its source file states, or fitted its FLIM decays (known issues 100, 102, 108 and
  109), or ...: analysed again`. Until
  then `qa_full_run` gives exit code 1 with `ANALYSIS_OF_AN_EARLIER_READING`, and `--combine` makes no combined PDF of them. When a `.lif` is not there, is
  damaged or is not the file that was converted, or when the saved metadata of a `.vsi` cannot be read, the tables stay as they are. `--steps
  analyse` then has a line `WARNING analyse: N series keep a saturation value, laser lines or lifetimes ...`, and `--combine` one of the same kind;
  it names the images and says what to do. A run of all steps leaves an image whose source file is gone or cannot be opened out of the catalogue, and has no such line for it.
- In an archive that 1.3.1 or earlier converted, `convert` leaves the OME-TIFFs as they are and says so: `WARNING convert: N .lif
  file(s) were converted by an earlier version ...`, on every run until they are converted again. Until then
  `METHODS_batch_conversion.md` has a line `TODO` for these files. A second line, `WARNING convert: the PNGs, figures and tables of N
  .lif image(s) too can show the names, roles and colours of other channels ...`, names the images that `catalog` of the earlier version
  could not match with their entry in the `.lif`, mostly those with such a letter in their name. Run `catalog`
  once after the update for this: with the catalogue of the earlier version, `convert` names them only when it makes their OME-TIFF again.
- `python -m lmproc verify` compares the channel names of an OME-TIFF with the corrected ones. A file with other names, written by
  1.3.1 or by another converter, gives `NOT VERIFIED` and exit code 1, although its pixels are right. Where the setting in the `.lif`
  does not confirm the names of Bio-Formats, or states no dye, or where Bio-Formats gives no name, they are not compared: the file can be
  `VERIFIED` with names of other channels, and a line below the result says `channel names: channels [...] not compared` and why. Where
  Bio-Formats gives no name, this line lists the dyes that the file states. The wavelengths are never compared.

**What to do.**
- To have the right names inside the OME-TIFFs of an earlier archive, run `--steps catalog,convert --match "[.]lif$" --force` once, then
  the other steps. This is needed if you use these names or wavelengths outside ImProc, and for the images that the second `WARNING convert`
  names: their PNGs, figures and tables are made again with the names that the file states, and without names and colours where it does not
  confirm them.
- If you excluded or compared images by their saturated fraction, look at 12-bit and 14-bit `.lif`, `.czi` and `.vsi` images again.
- After `analyse`, run `lmproc.qc intensity-metrics` and the steps after it again for these images.

### 71. A `.czi` that Bio-Formats confuses with another file because of its name is refused

**What changed.** Bio-Formats opens `Exp.czi` when `Exp (control).czi` is asked for and both are in one folder. It reads `Exp.czi`,
`Exp (1).czi`, `Exp(2).czi`, `Exp (3) 63x.czi` ... as one image: every file whose name begins with `Exp (` or `Exp(` and whose last
brackets hold a number. LmProc now compares the file that was asked for with those that Bio-Formats opened. Parts of one recording
are accepted: their metadata state no other time or size, and no two of them hold the same tile. An exact copy beside a single file is
accepted too, but not where Bio-Formats can put the tiles together wrongly with it (PALM images, line scans, and mosaics without
smaller copies in which some scenes or planes have fewer tiles). An exact copy that Bio-Formats reads beside several parts, or in the
place of another part, is refused.

**What you see.**
- `catalog` ends with exit code 1, and in `catalog_files.csv` the file has the class `unreadable`. The reason begins with `because of its
  name, Bio-Formats reads Exp.czi instead of this file` or `because of the names, Bio-Formats reads this file and Exp (1).czi as one
  image`, and then says what is wrong and what to do; for some pairs it is only an error text of Java, such as `Invalid C index`. No image is converted from the file. An output that an earlier version made
  of it stays where it is, and nothing marks it. Since 1.4.1 every run with `catalog`, `convert` or `report` names it in `run.log` (entry 111).
- `WARNING convert: N .czi image(s) were made from other files too, or from another file, because Bio-Formats goes by the names ...` names
  the images of an earlier version that are in the catalogue, with their output folders. A new `catalog` leaves out the images of a file
  that it refuses, so only `--steps convert` with the earlier catalogue names all of them. The exit code does not change for them. Where
  the source file or one of the others is not there, or has another name now, the parts of one recording are named too.
- `python -m lmproc verify` refuses such a source with exit code 2 and the same reason. Earlier it could say `VERIFIED` for a wrong image that
  was made from it.

**What to do.**
1. Before anything else, run `--steps convert` and keep the names that the `WARNING` gives. If you have run `catalog` already, look for
   the images of the refused files, and of the files that the reasons name, in `tif/`.
2. Give the files names without brackets (`Exp control.czi`), or move each into a folder of its own. Take an exact copy out of the folder.
   When a file is damaged, copy it again. Leave the names of the parts of one recording as they are, and keep all parts together.
   A folder of its own is best made inside the folder of the session: the output folder of a session can change with its files and
   their names.
3. Run all steps. Then run `--steps catalog,convert --match "[.]czi$" --force`, or `--force` with `--match-base` for each image that the
   `WARNING` names (without the folder; a regular expression: write `+` as `[+]`), and the other steps after it. This is needed for the
   file without brackets: its name is the same as before, so `convert` takes its earlier output, which can hold both images, as done.
4. Move away every image of step 1 whose output folder and name are not together in a row of `catalog_series.csv` now (columns
   `out_folder` and `out_base`), with its files in `tif/`, `meta/`, `png/`, `analysis/` and `analysis_ALL/` of that folder. These are the
   outputs under the earlier names (`Exp_1`) or in an earlier output folder, and scenes that only the other file has: they can stand
   under the name of the file without brackets (`Exp__s02_...`). `python -m improc verify` then reports them as MISSING, and tables such
   as `analysis_index.csv` keep their rows. The earlier output of an image that is still in the same folder of the catalogue was moved to
   `_superseded/` by `convert`.

1.3.1 and earlier called many such files a `duplicate` with identical pixels (`catalog_files.csv`, `duplicates.csv`) and did not convert
them. They are no copies: do not delete a `.czi` with brackets in its name because of these tables.

### 72. Lifetimes: one of two solutions with the same curve, and the decay of the whole image

**What changed.** Two things in the fits of the FLIM decays of a `.lif`; the pixels, the maps of LAS X and the tables
that do not come from these fits are as before. `<base>__flim_phasor.csv` comes from them.
- The model whose IRF has an exponential tail gives the same curve for two sets of lifetimes (known issue 108;
  [FLIM_METHODS.md](lmproc/FLIM_METHODS.md), section 3). `analyse` now always reports the one with the shorter IRF tail. Up to 1.3.1 it was the one in which the search ended, which rounding can decide.
- When regions were drawn in LAS X, the decay of the whole image is fitted, not that of the last region (known issue 109).

**What you see.**
- Other lifetimes, amplitudes, phasors and headline values for the images that one of the two concerns.
- The new column `other_solution` in `<base>__flim_fits.csv` and in the summary: the other lifetimes that the decay cannot tell from the
  reported ones, or nothing. The text of the fit figure names them too.
- `not fitted: the decays of N region(s) drawn in LAS X` at the end of `decay_source`.
- Once, for every FLIM image that 1.3.1 or earlier fitted: `analyse <folder>/<image>: ... (known issues 100, 102, 108 and 109) ...
  analysed again`. This takes as long as the first time, one to several minutes for each image. The conditions are those of entry 70: without
  the `.lif`, the tables stay, and a `WARNING` names the images; so they do when the decays were fitted from a PTU export that cannot be found
  or read now, for instance because the optional package `ptufile` is not in the new environment. Put the export back and install `ptufile`
  before you convert the `.lif` files again (entry 70) or use `--force`: the image is analysed again in any case then, with the decay
  that LAS X stored, and a `WARNING` says so. To fit that decay on purpose, set `flim.fit.source` to `lasx_stored_decay`. Until `analyse` has run, `--combine` alone and `qa_full_run` give these images the status
  `ANALYSIS_OF_AN_EARLIER_READING` and exit code 1. Later, an image whose table of fits is damaged is analysed again too.
- `lmproc.qc flim-flags` kept its own fits and the spread of the phasor in two caches and used them also after `analyse` had written
  another decay or another IRF. Now it computes them again then, and a line of its output says so. `flim-flags qcplot` alone does not
  draw the model of an earlier decay.

**What to do.** Run `--steps analyse` once, then `lmproc.qc flim-flags all`, `flim-flags reference` with its `--table` when you use it, and
what you made from their tables. Compare lifetimes that you reported before with the new ones. Where
`other_solution` is not empty, the choice between the two rests on the assumption that the IRF is faster than the sample; only a measured IRF can confirm it.

### 73. An `.ims` that was not compared is refused with another release of Bio-Formats

**What changed.** ImProc installs Bio-Formats 8.0.0 and is tested with it. You can give it another jar (`LMPROC_BF_JAR`, or another version of
`bftools` in the environment). From 8.1.0 to 9.0.0 Bio-Formats can give planes of zeros for an Imaris `.ims`, without an error (known issue
27). The second decoder (entry 41) finds them, but it does not read every series. With any release other than 8.0.0, an `.ims`
series that it did not compare is not accepted now. With 8.0.0 nothing changes.

**What you see,** only with another release:
- `FAILED_VERIFICATION` and exit code 1 for such a series, in `tif/_failed/`, with the reason in the column `second_decoder_reason`:
  `not compared (...), and Bio-Formats 9.0.0 is not the release that this version of ImProc is tested with (8.0.0) ...`. This is
  so for files packed with LZ4, for the smaller resolution levels that Bio-Formats lists as series of their own, and without h5py.
  Of 45 series in 24 public `.ims` that 9.0.0 reads well, 26 are refused for this reason.
- `python -m lmproc verify` refuses such a source with exit code 2, because it would compare the file with planes that can be zeros.

**Not found:** an output that 1.3.1 or earlier made with such a release. It stays `ok` and counts as already done, also when you use 8.0.0
again, and its planes can be zeros. The line `WARNING convert: N .ims file(s) are ok without the second decode ...` (entry 41) counts it, but
in 1.4.0 speaks of scale bars only.

**What to do.** If you ever converted `.ims` files with a release from 8.1.0 to 9.0.0, run `--steps catalog,convert --match "[.]ims$" --force`
with the Bio-Formats of the environment files, and then `--steps render,analyse,report`.

**For a file packed with LZ4 this does not help in 1.4.0.** 8.0.0 cannot open the file: `catalog` calls it `unreadable`, the exit code is 1, no line
`WARNING` names the earlier output, and that stays as it is, with status `ok`. Do not use it. Move its files out of the archive, or convert the
file again with 1.5.0, where the same command gives the right planes, or refuses the file (known issue 91).

From now on, use the Bio-Formats of the environment files. For files packed with LZ4, which 8.0.0 cannot open, `pip install
hdf5plugin` in the lmproc environment lets the second decoder read the image itself. With `second_decoder.enabled: false` these series are
accepted, each with a `WARNING`: then look at every image.

**After 1.4.2** the tested release is 9.0.0. The environment files do not hold it: `python -m lmproc.tools.get_bioformats` fetches it, ImProc
switches off the part of it that gives the zeros, and the environment has `hdf5plugin`. The rule of this entry then concerns every other release,
8.0.0 too (entries 59 and 60). With `second_decoder.enabled: false` a series of which every plane is zeros is refused as well.

### 74. A `.czi` of which Bio-Formats gives one tile only is refused

**What changed.** A `.czi` can hold several tiles in a plane and no smaller copies of its image (pyramid). When it has as many scenes as tiles
in a scene, for example 4 regions of 2 × 2 tiles, Bio-Formats usually keeps one tile, the last one of the last scene, and gives it as the
image of the first scene; the images of the other scenes are black. It also keeps one tile in some files without a pyramid whose channels or
Z planes do not begin at 0 or have gaps in their numbers, in a mosaic whose tiles have no number (axis M), and in most mosaics without a pyramid whose tiles are
not all of one size and whose first tile is stored last in the file. LmProc now compares the size that Bio-Formats gives with the places of
the tiles in the file. This is rare: one of 805 public files is concerned.

**What you see.**
- `catalog` ends with exit code 1, and in `catalog_files.csv` the file has the class `unreadable`. The reason begins with `Bio-Formats gives an
  image of ... pixels, which is one tile, and leaves the others out`, and then says what to do. No image is converted from the file. An output
  that an earlier version made of it stays where it is, and nothing marks it. Since 1.4.1 every run with `catalog`, `convert` or `report` names it in
  `run.log` (entry 111).
- `WARNING convert: N .czi image(s) hold one tile only of a mosaic, or are black ...` names the images of an earlier version that are in the
  catalogue, with their output folders. A new `catalog` leaves out the images of a file that it refuses, so only `--steps convert` with the
  earlier catalogue names them. The exit code does not change for them. Images whose `.czi` is not there now, or has another name, are not
  named.
- `python -m lmproc verify` refuses such a source with exit code 2 and the same reason. Earlier it could say `VERIFIED` for a wrong image that
  was made from it.

**What to do.**
1. Before anything else, put the `.czi` files back where they were, run `--steps convert`, and keep the names that the `WARNING` gives. If you
   have run `catalog` already, the images are the rows of the refused files in an earlier catalogue: the newest
   `_pipeline/_superseded/<time>/catalog_series.csv` that lists them (columns `path`, `out_folder` and `out_base`).
2. Open each file in ZEN, run on it what the reason names, `Split Scenes (Write files)` or `Generate Image Pyramid`, and save the result under a
   new name. This was not tried in ZEN itself: it follows from how Bio-Formats reads files with one scene, and files with a pyramid. When the
   new file is refused too, do what its reason names: the other way, or an export of the image from ZEN. Look at every new image once:
   with a pyramid, a narrow scene after a wide one can be black (known issue 110), and then only `Split Scenes (Write files)` helps.
   Since 1.4.1 such a file is refused (entry 111).
3. Move the file that was refused out of the folders of `sources`, with every exact copy of it (class `duplicate` in `catalog_files.csv`):
   else the copy is refused next. Then run all steps.
4. Move away the images of step 1, with their files in `tif/`, `meta/`, `png/`, `png/_superseded/`, `analysis/` and `analysis_ALL/`.
   `python -m improc verify` then reports them as MISSING, and tables such as `analysis_index.csv`, `display_ranges.csv` and
   `qa_combined_pdfs.csv` keep their rows: leave these rows out. Do not use figures or numbers that were made of these images.

### 75. Results are made again after a change in LAS X, in table 03 or of a label

**What changed.** Four steps kept results that no longer belonged to their inputs, with the status `ok` and without a message (known issues
115 to 118). They now compare what the result was made from:
- `analyse` compares the SHA-256 of the `.lif` that the image was converted from with that of the `.lif` that its figures were made from. A new
  FLIM fit or phasor analysis that LAS X saves in the file changes the lifetimes, the maps and sometimes the laser lines, but not the pixels.
- `lmproc.qc flim-flags` compares the decay, the laser lines with their power in table 03, and the settings under `flim` that a fit depends on
  (repetition rate, bin width, longest lifetime, first value and limits of the delay), with those that the cached fits were made with. The cache
  `_cache_two_pulse_fits.csv` has one more column for it, `p2_inputs_sha256`. It also compares each lifetime, baseline and treatment with those
  that the step `flim-flags reference` used.
- `lmproc.qc intensity-metrics` compares the name, the emission class and the exposure time of each channel in table 03 with those that the
  cached result was made with.
- `--combine` compares what the cover page says of the image: output folder, series, instrument, organism, construct, date and pixel size.

Two more faults of `flim-flags` are corrected (known issue 125): `reference` takes the baseline of the same objective, and
`flag_differs_between_settings` of `sensitivity` compares the class of the shift (`part_a_class`), not the text of the flag.

**What you see.**
- For each image of a `.lif` that was saved again since its analysis: `analyse <folder>/<image>: its .lif was changed since (laser lines, lifetimes and
  maps of LAS X are read from it): analysed again`. This concerns all images of the file, because nothing tells which of them LAS X
  changed. Until `analyse` has run, `--combine` alone and `qa_full_run` give `ANALYSIS_OF_ANOTHER_CONVERSION` and exit code 1 for them. The images of
  a `.lif` that is unchanged, also when it lies in another folder now, are not analysed again.
- When such a `.lif` is not there, or cannot be read, while `analyse` runs, or the PTU export that the lifetimes came from cannot be found or
  read: `analyse ERROR <folder>/<image>: its .lif was changed since its figures were made, and it cannot be analysed again now`, and exit
  code 1. The figures and tables stay as they are.
- `flim-flags` says how many acquisitions `were fitted there from another decay, other laser lines or other settings`, and fits all decays again.
  When the new lifetime of an image, its baseline or its treatment is not the one that `flim-flags reference` used, a `WARNING` says so, and the
  columns of the published lifetimes are `pending` for it. `flim-flags all` does not run the step `reference`, and 1.3.1 kept the earlier flag.
- After the change of version, once: every decay in `flim-flags all`, because the cache of 1.3.1 or earlier does not say what it was made from
  (`flim-flags sensitivity` alone fits them at every run until `all` has run); and every
  combined PDF with the next `--combine`, because the cover of an earlier one can be wrong (entry 47). No image is converted or
  analysed again for this. The earlier PDFs go to `analysis_ALL/_superseded/` and need the same space once more.
- The results of `intensity-metrics` of 1.3.1 or earlier are kept when they agree with table 03.

**What to do.**
- Before the first run, close the combined PDFs that are open in another program. On Windows such a PDF stays the earlier one, with
  `write-failed` and exit code 1; the next run makes it.
- When LAS X has saved a `.lif` again, have it in its place, and a PTU export and the package `ptufile` too when lifetimes came from one, and run
  all steps. To fit the decay that LAS X stored in place of the export, set `flim.fit.source` to `lasx_stored_decay`.
- After a change under `constructs`, run all steps, or `--steps catalog,analyse --combine`: the label comes from the catalogue. After a change
  in `sessions.csv`, run all steps: the organism and the description are part of the name of the output folder, so the images get another one and are
  converted again. In a copied or moved archive too, run `catalog` first (entry 47).
- When you use `flim-flags reference`, run it again with its `--table` after `flim-flags all`. It writes the flags too. Then run `flim-flags
  sensitivity` and the later steps. When untreated images were taken with two objectives, do this once after the change of version, also when no
  flag is pending.
- After a change of table 03, or after images were analysed again, run the later steps of `lmproc.qc` too, in the order of entry 56: they do not
  notice it themselves (known issue 121). When you have used `lmproc.qc` after LAS X changed a `.lif`, or after a correction in table 03, run
  all its steps once more.

### 57. The version, and the identifiers made from it

**What changed.** The version in every record is 1.4.0. As in entries 17 and 33, the `conversion_id` of a conversion (LmProc
and SEmProc) and the OME `UUID` of an LmProc file are computed from it, so both differ from those of 1.3.1.

**What you see.** An OME-TIFF, PNG or PDF that 1.4.0 writes never has the same SHA-256 as the one that 1.3.1 wrote from the
same source, also with `--identical-bytes`. The planes are the same. A re-run with 1.4.0 takes an output of 1.3.1 as
done by the SHA-256 in its record, as before.

**What to do.** Compare the planes, not the files: `plane_sha256` in the `<name>.conversion.json` of both versions holds
one SHA-256 per plane.

# From 1.3.0 to 1.3.1

Five changes in LmProc `convert`, two messages, and smaller corrections of the checks (entry 34). No setting was removed or renamed, and the one new setting,
`convert.on_incomplete_source`, has the default `refuse`, so a configuration file of 1.3.0 is accepted as it is. The
environment files and the lock files are those of 1.3.0.

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 27 | LmProc | [An incomplete source file is refused](#27-an-incomplete-source-file-is-refused) | 0 → 1 for such a file | an output made from it is moved to `_superseded/` | no output instead of one with wrong planes |
| 28 | LmProc | [A replaced source file is converted again](#28-a-replaced-source-file-is-converted-again) | | the earlier output is moved to `_superseded/` | the images of the present file |
| 29 | LmProc | [Files that failed a check are in `tif/_failed/`](#29-files-that-failed-a-check-are-in-tif_failed) | | `tif/_failed/<base>.ome.tif` instead of `tif/<base>.FAILED.ome.tif` | |
| 30 | LmProc | [An output that is not accepted is moved before it is converted again](#30-an-output-that-is-not-accepted-is-moved-before-it-is-converted-again) | | the output is in `_superseded/` earlier | failed in the tables, where they said `ok`, when the new conversion fails |
| 31 | LmProc | [Nothing to read: a message in place of a traceback](#31-nothing-to-read-a-message-in-place-of-a-traceback) | 1 as before | | |
| 32 | LmProc | [A compressed `.lsm` with an unfilled block is refused](#32-a-compressed-lsm-with-an-unfilled-block-is-refused) | 0 → 1 for such a file | an output made from it is moved to `_superseded/` | no output instead of one with wrong planes |
| 33 | all | [The version, and the identifiers made from it](#33-the-version-and-the-identifiers-made-from-it) | | | other file SHA-256, same planes |
| 34 | LmProc, `improc verify` | [Smaller corrections of the checks](#34-smaller-corrections-of-the-checks) | 0 → 1 for a `.vsi` with a cut `.ETS` file that Bio-Formats can open; 1 → 0 for one case of `verify` | an output with the record of another series is moved to `_superseded/` | failed in the tables, where they said `ok`, in two rare cases |

### 27. An incomplete source file is refused

**What changed.** Before a `.lif`, `.lsm`, `.czi`, `.nd2` or `.vsi` is opened, `convert` compares the positions and lengths
that the file itself holds with its size. 1.3.0 and earlier converted a file that was cut short with status `ok`, and planes
could be black, scrambled or missing (known issue 54).

**What you see.**
- For such a file one line `ERROR <path>: the source file is incomplete: ...`, no output for any of its series, a
  `conversion.json` with the status `REFUSED_INCOMPLETE_SOURCE`, and exit code 1.
- On a re-run of a folder that 1.3.0 or earlier wrote: `SET ASIDE` for each output that was made from the same incomplete
  file. The OME-TIFF is moved to `tif/_superseded/`; its PNG and analysis files stay where they are. `python -m improc
  verify` then reports that OME-TIFF as MISSING, with the place where it is now, until the series is converted from a
  complete file.
- For a file whose data end with 4096 or more zero bytes, a `WARNING` and a last line `convert: LOOK AT ...`, and `ends
  in zeros` in the column `source_check`. It is converted as before, with status `ok` and exit code 0: the zeros can be
  black pixels or the unfilled end of a copy that stopped. Look at the last planes of these series. The same, with `not
  closed`, for an `.nd2` that the recording program did not finish.
- `source_check` in every new `conversion.json`; the new table `source_checks.csv` in `work_dir`; the columns
  `source_check`, `source_check_note` and `second_decoder_reason` in `conversion_log.csv`; a count in `summary.json`;
  and a `WARNING` line where a second decoder exists but could not read the image.
- **A file that Bio-Formats cannot open does not reach this check in a run with the step `catalog`.** `catalog` opens every
  file before `convert` does. It lists such a file as `unreadable` in `catalog_files.csv`, with the message of Bio-Formats,
  writes the line `catalog FAILED: ... vendor file(s) could not be read` and gives exit code 1, as 1.3.0 did. `convert`
  then has no series of the file: there is no output, no status `REFUSED_INCOMPLETE_SOURCE` and no row in
  `source_checks.csv`, no message says that the file was cut short, and `convert.on_incomplete_source` changes nothing.
  The other files are converted. **Expect this for a `.vsi` with an `.ets` file that was cut short:** in the `.ets` files
  that were looked at, the table of the tiles is at the end, so a copy that stopped early has lost it. Two real `.vsi` were
  tried; the messages were `EOFException` and `newPosition > limit`. It was also so for 4 of 17 damaged copies of an `.nd2`
  and 2 of 21 of three `.lif`. A `.vsi` is refused as described above when Bio-Formats can still open it, or when it was cut
  short after the catalogue was made and `convert` runs without `catalog`.

**What to do.** When `catalog` calls a file `unreadable`, run `python -m lmproc.tools.check_sources` on it or on its
folder: the line `INCOMPLETE` says that it was cut short, also for a `.vsi`. Copy the file again from where it was first
saved, compare the two with a checksum, and run again. To look through sources that you converted earlier, use
`python -m lmproc.tools.check_sources <folder>`, which converts nothing, or run `convert` once more: every source file
that is still there is checked, also where the series are already done. If no complete copy exists,
`convert.on_incomplete_source: convert` converts what is there. Do not use the planes at the end of such a file without
looking at them.

### 28. A replaced source file is converted again

**What changed.** A re-run compares the source files of a finished series with the SHA-256 in its record. 1.3.0 and earlier
compared only the output (known issue 55).

**What you see.** `NOT ACCEPTED AS DONE ...: the source file is not the file that was converted`, then a new conversion. A
source file that has a new time of change and the same content is read once and stays done. An archive that was not
touched is not read.

**What to do.** Nothing. `--force` is still needed for a file that was replaced by one of the same size and the same time
of change. `--force` now reads every selected source file again for its SHA-256, which takes time for large files; up to
1.3.0 it used the SHA-256 of an earlier run when path, size and time were the same.

### 29. Files that failed a check are in `tif/_failed/`

**What changed.** The OME-TIFF of a series that failed a check keeps its name and is put into the folder `tif/_failed/`.
Up to 1.3.0 it was `tif/<base>.FAILED.ome.tif`, which is also the name of the output of a source file called
`<base>.FAILED` (known issue 53).

**What you see.** No new file ends in `.FAILED.ome.tif`. One that an earlier version wrote stays until its series is converted
again; it is then moved to `tif/_superseded/`. `python -m improc verify` does not report it as missing, also when the
series fails again. The `verify` of 1.3.0 does: use the version that converted the folder last.

**What to do.** A script that looks for `*.FAILED.ome.tif` has to look in `tif/_failed/`. A script that takes every
`*.ome.tif` below `tif/`, with its subfolders, has to leave out `_failed/`, as it leaves out `_superseded/`.

### 30. An output that is not accepted is moved before it is converted again

**What changed.** When a re-run does not take a series with status `ok` as done (the output or the source file is not
the file of the record, or the record holds no SHA-256), the OME-TIFF and its record are moved to `_superseded/` before
the new conversion begins, and a record with the new status `FAILED_NOT_CONVERTED` takes the place of the record. A
conversion that passes writes the usual record. An output whose record holds no SHA-256 (1.2.0 or earlier) is moved only
when its source file can be opened: a folder whose source files are not there keeps its files and records, and the
exit code is 1. Up to 1.3.0 the file and its record stayed until the new file was
written, so a new conversion that failed left the series as `ok` in every table (known issue 52).

**What you see.** Nothing new when the new conversion passes, except that the line `NOT ACCEPTED AS DONE` gives the path
that the file was moved to. When it fails, or the run is stopped: no file under the name in `tif/`, the status
`FAILED_NOT_CONVERTED` in `conversion_log.csv` and in `meta/<base>.conversion.json` (with `reason`, `output_moved_to`
and, after a failure, `error`), the series counted as failed in `summary.json`, no new PNG and no analysis for it,
and exit code 1 as before.

On Windows a file that another program holds open cannot be moved. It then stays under its name, `run.log` says that it
could not be moved, the new conversion fails with exit code 1, and the tables do not give the series as `ok`.

**What to do.** Make the source readable, close the program that holds the output open, or give more Java heap, and run
again. The file as it was is at the path under `output_moved_to`; nothing is deleted. A script that reads the column
`status` has to count the new value as failed.

**`python -m improc verify`.** While a series has the status `FAILED_NOT_CONVERTED`, `verify` on the output folder
gives the line `MISSING  data  .../tif/<base>.ome.tif`, `DIFFERENCES FOUND` and exit code 1: the manifest of the
earlier run lists the file, and it is no longer under its name. The line ends with the path in `_superseded/` that the
file was moved to. It does not give the cause; the record and `conversion_log.csv` do. After a run that converts the
series, `verify` finds no difference and the exit code is 0.

### 31. Nothing to read: a message in place of a traceback

**What changed.** `catalog` on sources without one readable file, and `python -m lmproc.tools.qa_full_run` on a
`work_dir` without `catalog_series.csv`, `scale_bars.csv` or `reports/analysis_index.csv`, ended in a Python traceback
(known issue 46 for `catalog`). Both now end with one line that gives the cause.

**What you see.** `catalog FAILED: no image series was found ...` in `run.log`, and `catalog_no_series` under `failed` in
the last lines. The other steps that were asked for are not run (`NOT VERIFIED: the catalogue has no image series`).
`qa_full_run: NOT VERIFIED: ...` with the table that is missing and the step that writes it. The
exit code is 1 in both cases, as it was. `qa_full_run` writes none of its tables then.

**What to do.** For `catalog`, read the column `reason` of `catalog_files.csv` and check `sources` in the
configuration. For `qa_full_run`, run the step that is named. A script that looked for `Traceback` or
`FATAL: run stopped by an exception` in these two cases has to look for the new lines.

### 32. A compressed `.lsm` with an unfilled block is refused

**What changed.** For a `.lsm` with compressed pixel data (LZW or Deflate) the check of entry 27 looked only for the
first byte of each block of pixel data, because the file gives the length of a compressed block only for the first
plane. It now reads the first 16 bytes of each block, and counts the last block up to the end of the file. A `.lsm`
without compression is checked as before.

**What you see.**
- A file in which a block of pixel data begins with 16 zero bytes is refused as in entry 27: `ERROR <path>: the source
  file is incomplete: the compressed pixel data of image ... begin with 16 zero bytes ...`, the status
  `REFUSED_INCOMPLETE_SOURCE` for its series, and exit code 1. Before, it was converted with status `ok`, and the
  planes of that block could be black or scrambled.
- A file whose last block ends with 4096 or more zero bytes is marked `ends in zeros`, with the `WARNING` and the line
  `convert: LOOK AT ...` of entry 27. It is converted as before, with status `ok` and exit code 0.
- In `source_checks.csv` and under `source_check` in the records, the reason of a complete compressed `.lsm` reads
  `the last pixel data begin at byte ...` in place of `... end at byte ...`.
- The OME-TIFF of a complete file is the same as before.

**What to do.** As in entry 27. A compressed `.lsm` that is cut inside its last block is still converted with status
`ok` and without a warning (known issue 54): only a checksum of the original file finds it.

### 33. The version, and the identifiers made from it

**What changed.** The version in every record is 1.3.1. As in entry 17, the `conversion_id` of a conversion (LmProc and
SEmProc) and the OME `UUID` of an LmProc file are computed from it, so both differ from those of 1.3.0.

**What you see.** An OME-TIFF, PNG or PDF that 1.3.1 writes never has the same SHA-256 as the one that 1.3.0 wrote from the
same source, also with `--identical-bytes`. The planes are the same. A re-run with 1.3.1 takes an output of 1.3.0 as
done by the SHA-256 in its record, as before, unless one of the entries 27 to 32 or 34 applies.

**What to do.** Compare the planes, not the files: `plane_sha256` in the `<name>.conversion.json` of both versions holds
one SHA-256 per plane.

### 34. Smaller corrections of the checks

**What changed.** Eight faults that a review of the code found (known issue 56). None was seen in use.

**What you see.**
- **An output name that the catalogue now gives to another source file or series** (for example after files were
  added or removed and `catalog` was run again). When the record under that name has status `ok`, the OME-TIFF and
  the record are moved to `_superseded/` before the new conversion, with the line `NOT ACCEPTED AS DONE ... the record
  belongs to a different source or series: it is the conversion of series N of <file>` in `run.log`, as in entry 30.
  When the new conversion passes, the result is as before. When it fails, the series has the status
  `FAILED_NOT_CONVERTED` in the tables; before, they gave it as `ok` with the record of the other series. When the new
  source file is incomplete, the line is `SET ASIDE ...: this output is the image of another source file or series` and
  the status `REFUSED_INCOMPLETE_SOURCE` (entry 27).
- **A `.vsi` of which one recorded `.ets` file is gone and another was replaced** is converted again, as in entry 28.
  Before, it was "already done".
- **A `.vsi` with pixel files called `.ETS`, or in a deeper folder of `_<stem>_`:** these files are now part of the check
  of entry 27. `check_sources` gives such a `.vsi` with a file that was cut short as `INCOMPLETE`, and `convert` refuses
  it (`REFUSED_INCOMPLETE_SOURCE`, exit code 1) when `catalog` could open it; when it could not, the `.vsi` is
  `unreadable` in the catalogue (entry 27). Without this change the check would give it as complete. A file whose name
  begins with a dot (`._frame_t_0.ets`, which macOS writes on some disks) is no pixel file. When one `.ets` file cannot be
  read or a folder cannot be listed, the others are still checked: the `.vsi` is `incomplete` when one of them was cut
  short, and `not checked` otherwise.
- **A folder with a failed file of 1.3.0, `tif/x.FAILED.ome.tif`, and a series with the output name `x.FAILED` in the
  catalogue:** the conversion of `x` leaves that file. The conversion of `x.FAILED` moves it to `_superseded/` and
  writes its own output. Before, with `--jobs` above 1, the new output of `x.FAILED` could be moved away.
- **`python -m improc verify`** on a folder with sources called `x.FAILED` and `x.FAILED.FAILED`: no line `MISSING
  ... tif/_failed/x.FAILED.ome.tif`, and exit code 0, when a later run converted the series; before, exit code 1.
- **`python -m lmproc.tools.qa_full_run`:** the line `qa_full_run: NOT VERIFIED: ...` and exit code 1 in place of a
  traceback when the catalogue holds only its header; no traceback when `scale_bars.csv` is empty. The line about a
  missing table names every step that has to run, for example `--steps convert,render,analyse`.

**What to do.** Nothing, except in the fourth case when the series `x.FAILED` is not converted (a duplicate, or held):
then move `tif/x.FAILED.ome.tif` away by hand if it is the failed file of `x`. The record of `x` written by 1.3.0 names
it under `output`, with the status `FAILED_VERIFICATION`.

# From 1.2.0 to 1.3.0

No setting of 1.2.0 was removed or renamed, and the one new setting (`convert.jobs`, default 1) leaves a run as it was,
so a configuration file of 1.2.0 is accepted as it is. The environment files and the lock files are the same as in
1.2.0: an environment made for 1.2.0 can be used, and needs no change. vEmProc and SEmProc give the results of 1.2.0; for
them only entries 17 and 25 apply.

A safe way to upgrade: run the new version on a source you processed with 1.2.0, into a new output folder, and
compare the two folders with the entries below in hand.

## What changes at a glance

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 17 | all | [The version, and the identifiers made from it](#17-the-version-and-the-identifiers-made-from-it) | | | same planes, other bytes |
| 18 | LmProc | [Java and Bio-Formats only from the running environment](#18-java-and-bio-formats-only-from-the-running-environment) | 0 → 2 in named cases | | |
| 19 | LmProc | [A re-run checks the content of every output](#19-a-re-run-checks-the-content-of-every-output) | | changed files moved to `_superseded/` | changed files converted again; longer re-run |
| 20 | LmProc | [Tiles of a `.lif` tile scan and a later image of the same name](#20-tiles-of-a-lif-tile-scan-and-a-later-image-of-the-same-name) | 1 → 0 in this case | no longer `.FAILED.ome.tif` | |
| 21 | LmProc | [Series that run out of Java heap](#21-series-that-run-out-of-java-heap) | 1 → 0 where the second attempt passes | a `conversion.json` for a failed series | up to twice the time for such series |
| 22 | LmProc | [Duplicates among series with large planes](#22-duplicates-among-series-with-large-planes) | | fewer files where a duplicate is now found | |
| 23 | LmProc | [Series that no second decoder compared are counted apart](#23-series-that-no-second-decoder-compared-are-counted-apart) | | | new column, key and log line |
| 24 | LmProc | [The git commit in the records](#24-the-git-commit-in-the-records) | | | commit recorded where it was `null` |
| 25 | all | [`python -m improc verify <folder>` checks more files](#25-python--m-improc-verify-folder-checks-more-files) | 0 → 1, 0 → 2 or 2 → 0 in named cases | | |
| 26 | LmProc | [The report no longer names a microscope](#26-the-report-no-longer-names-a-microscope) | | | other text in the methods paragraph and in one column |

### 17. The version, and the identifiers made from it

**What changed.** The version in every record is 1.3.0. The `conversion_id` of a conversion (LmProc and SEmProc) is computed
from the source, the series and the version, and the OME `UUID` of an LmProc file from the `conversion_id`, so both
differ from those of 1.2.0.

**What you see.** An OME-TIFF, PNG or PDF that 1.3.0 writes never has the same SHA-256 as the one that 1.2.0 wrote from the
same source, also with `--identical-bytes`. The planes are the same.

**What to do.** Compare the planes, not the files: `plane_sha256` in the `<name>.conversion.json` of both versions holds
one SHA-256 per plane.

### 18. Java and Bio-Formats only from the running environment

**What changed.** LmProc takes the Bio-Formats jar and the JVM only from the environment whose Python runs, unless
`LMPROC_BF_JAR` and `LMPROC_JVM` name the files. 1.2.0 also searched the activated environment, the installation a
virtual environment was made from, and the folders around the interpreter, and could take the jar or the Java of
another environment without a warning (known issue 36). In an environment created from `environment-lmproc.yml` and run
with its own Python nothing changes.

**What you see.**
- Exit code 2 before anything runs, in an environment without `bftools` or `openjdk` that ran 1.2.0 with those of
  another conda environment, and in a virtual environment made from a conda environment.
- Exit code 2 when `LMPROC_BF_JAR` or `LMPROC_JVM` names no file; 1.2.0 passed over it.
- A Java outside every conda environment (a system Java) is still used; one line on standard error now names it.
- New keys `jvm`, `jvm_found_by` and `java_home` under `versions` in `run_config.used.yaml` and `<name>.verify.json`.

**What to do.** Run LmProc in an environment created from `environment-lmproc.yml`, or install `bftools` and `openjdk`
into the environment you use, or set `LMPROC_BF_JAR` and `LMPROC_JVM` to the files you mean ([INSTALL.md](INSTALL.md),
"Java and Bio-Formats for a pip installation"). To see what an earlier run used, read `bioformats_jar` in its
`run_config.used.yaml`.

### 19. A re-run checks the content of every output

**What changed.** `convert` takes a series as done only when its OME-TIFF has the size and the SHA-256 that its record
holds (`output_sha256`, new). 1.2.0 compared the size only (known issue 38). A record of 1.2.0 or earlier holds no
SHA-256; such a series is taken as done only when the run manifest of the run that converted it lists the record and the
OME-TIFF as they are now. This works for folders written by 1.2.0. The manifests of 1.0.0 to 1.1.0 hold the time of the
run in another place and are not accepted, so series that those versions converted are converted again (known issue 49).

**What you see.**
- A re-run reads every output once, so it takes as long as reading them.
- For each series of 1.2.0 that is accepted, a line `ACCEPTED AS DONE`, once: its SHA-256 is then written into the
  record, and the record as it was is moved to `meta/_superseded/`.
- For each series that is not accepted, a line `NOT ACCEPTED AS DONE` with the reason; the series is converted again and
  the present file and its side files are moved to `_superseded/`, which needs the disk space of both.
- If the new conversion fails, the present file stays in its place. `run.log` names it and the exit code is 1, but the
  tables still give the series as `ok` (known issue 52; changed in 1.3.1, entry 30).
- A folder can hold files of both versions; the record in each file names its version.

**What to do.** Keep `improc_manifest.json` and the `_superseded/` folder of `output_root` until the first re-run with
1.3.0 has ended: without them the series of 1.2.0 are converted again. Look at every file named in a
`NOT ACCEPTED AS DONE` line whose reason is that the output is not the file that was verified, because something
changed it after the conversion.

### 20. Tiles of a `.lif` tile scan and a later image of the same name

**What changed.** When a `.lif` file holds a tile scan and, after it, another image of the same name, the second decode of
1.2.0 could compare a tile with that later image (known issue 32). Every tile is now paired with its own tile scan.

**What you see.** Such a tile, which 1.2.0 wrote as `<base>.FAILED.ome.tif` with exit code 1 although nothing was wrong with
it, is written as `<base>.ome.tif`, with the second decode recorded as `not compared`.

**What to do.** Run `convert` again on such a file. If you set `second_decoder.enabled: false` for it, you can remove
that setting.

### 21. Series that run out of Java heap

**What changed.** For a file whose metadata is not expected to fit `jvm_heap`, `convert` writes a `WARNING` line before it
converts the series. A series that runs out of Java heap is converted once more in the same run, and one that fails
again gets a record (known issue 45).

**What you see.** Lines that begin with `WARNING` and `RETRY` in `run.log`; `ok 18 (2 after a retry for Java heap)` in the
line that counts the series, where there was such a series; an `ERROR` line that names `jvm_heap` and the value to set;
and, for a series that failed, a `<name>.conversion.json` with `status: FAILED_JAVA_HEAP` and without `output`. A run in
which 1.2.0 failed a few series can now end with exit code 0. A run with a heap that is far too small takes longer than
with 1.2.0, because each failing series is converted twice.

**What to do.** When the `WARNING` line appears, stop the run, raise `jvm_heap` to at least the value it names and run
again. A script that takes every `conversion.json` for a converted series has to read `status`.

### 22. Duplicates among series with large planes

**What changed.** The decoded-hash pass of `catalog` (`duplicates.decoded_series`) no longer reads more planes at one moment
than a quarter of the Java heap holds, and reads a series that still ran out of heap again alone (known issue 41).

**What you see.** Series that 1.2.0 logged as `cannot read` and kept are compared. A duplicate among them is found,
marked `skip:duplicate-series` in `catalog_series.csv`, and not converted a second time.

**What to do.** Run `catalog` again on sources whose `run.log` holds `decoded series dedupe: cannot read`.

### 23. Series that no second decoder compared are counted apart

**What changed.** A second decoder exists for `.lif` and `.nd2` only. Which series pass is unchanged; the counts now say how
many of them no second decoder compared (known issue 40).

**What you see.** One more line after `convert: ok ...` in `run.log`; `second_decode_of_series_converted_ok` in
`reports/summary.json`; the column `second_decoder` in `reports/conversion_log.csv`.

**What to do.** Nothing. A script that reads `conversion_log.csv` should take its columns by name.

### 24. The git commit in the records

**What changed.** For a run from a clone, a commit that was read is always recorded. 1.2.0 lost it when `git status` took
longer than 20 s (known issue 44). A difference of line endings alone (CRLF for LF) no longer counts as a local change.

**What you see.** A commit in `git_commit` where 1.2.0 wrote `null` on a slow file system; a commit without `-dirty` in a
clone that differs from it by line endings only; and the new key `git_check` in `run_config.used.yaml` (`clean`,
`local changes` or `not checked: <reason>`).

**What to do.** Nothing. If 1.2.0 left a file `.git/index.lock` in a clone, delete it once no git process is running.

### 25. `python -m improc verify <folder>` checks more files

**What changed.** Given a folder, `verify` checks every file that any run manifest below it lists, against the newest
manifest that lists it. 1.2.0 checked the current manifests only and so left out the files that an earlier run had
written (known issue 43). Folders written by 1.2.0 are covered.

**What you see.**
- Exit code 1 where such a file has changed or is missing; 1.2.0 printed `OK`. A `<base>.FAILED.ome.tif` that a later run
  replaced by `<base>.ome.tif` does not count as missing.
- Exit code 2 where a manifest in `_superseded/` cannot be read or lists no file; 1.2.0 did not open it.
- A folder that holds manifests in `_superseded/` only is checked; 1.2.0 ended with exit code 2.
- More lines and other counts in the output ([PROVENANCE.md](PROVENANCE.md), "Checking a folder").

**What to do.** Run it once on the folders you keep. A script that reads the printed lines has to accept the new ones;
the exit codes mean the same as before.

### 26. The report no longer names a microscope

**What changed.** The methods paragraph and the column `instrument` name the format of the source files. Up to 1.2.0 they
named the Evident SpinSR, the Olympus BX53 or the Leica Stellaris 8 for every file, whatever microscope had taken it
(known issue 47).

**What you see.** In `reports/METHODS_batch_conversion.md`, the number of source files per format in the first sentence, and
at the end a `TODO` line that asks for the microscope. In `worked_up_images.csv` and `worked_up_images_not_ok.csv`,
"not determined (Leica .lif)" in the column `instrument`; a combined PDF that is built after these tables shows the same
on its first page. In `summary.json`, the new key `source_formats_of_series_converted_ok`.

**What to do.** Check every text, table or PDF that you took from the report of an earlier version, and correct the
microscope if it is another one. From 1.3.0 on, write its name yourself; `meta/<base>.original_metadata.json` holds what
each file records. `--steps report` writes the tables and the paragraph again without converting anything; the versions in
that paragraph are then those of the report run (known issue 48), so take them from `<base>.conversion.json`.

# From 1.1.0 to 1.2.0

This part is for anyone who ran ImProc 1.1.0 (the section "1.2.0" of [CHANGELOG.md](../CHANGELOG.md)). It lists every change
between 1.1.0 and 1.2.0 of the kinds named above.

No setting of 1.1.0 was removed or renamed, and every new setting has a default, so a configuration file of
1.1.0 is accepted as it is, unless it places an output folder inside a source folder (entry 5). The defaults are
stricter than 1.1.0 in three places (a pixel-size mismatch, the second decode of `.lif` and `.nd2` sources and the
`session-read` controls); each section below names the setting that restores the earlier behaviour where one
exists.

## At a glance

| # | Arm | Change | Exit code | Output names | Result |
|---|---|---|---|---|---|
| 1 | all | [Run identifier and time in the embedded record; identical bytes on request](#1-the-embedded-record) | 2 for an unknown switch value | some columns and stamps removed | record keys reordered, new schema name |
| 2 | all | [A run manifest that cannot be written ends the run with exit code 1](#2-a-manifest-that-cannot-be-written) | 0 → 1 | | |
| 3 | all | [The run manifest: `run` block and file classes](#3-the-run-manifest) | | | manifest layout |
| 4 | LmProc | [Output folder names for files directly in a source folder](#4-files-directly-in-a-source-folder) | | changed | |
| 5 | LmProc, vEmProc | [Output folders inside a source folder refused](#5-output-folders-inside-a-source-folder) | 0 → 2 | | |
| 6 | LmProc | [A pixel-size mismatch refused by default](#6-a-pixel-size-mismatch-is-refused) | 0 → 1 | `.FAILED.ome.tif` | |
| 7 | LmProc | [Second decode of `.lif` and `.nd2` sources on by default](#7-the-second-decode-of-lif-and-nd2-sources) | 0 → 1 on a disagreement | | longer run (TODO) |
| 8 | LmProc | [The read-back covers the whole OME-XML](#8-the-read-back-covers-the-whole-ome-xml) | 0 → 1 on a difference | | |
| 9 | LmProc | [One pixel size for the scale bar and the OME-XML](#9-one-pixel-size-for-the-scale-bar-and-the-ome-xml) | | | two corner cases |
| 10 | LmProc | [Tile scans, image names, missing images](#10-tile-scans-image-names-and-missing-images) | | | channel metadata, analysis tracks |
| 11 | LmProc | [`lmproc.qc` and `lmproc.tools.crosscheck_lif`](#11-lmprocqc-and-lmproctoolscrosscheck_lif) | 0 → 1 in named cases | one column removed | |
| 12 | vEmProc | [`session-read` controls enforced](#12-session-read-controls-are-enforced) | 0 → 1 | | |
| 13 | vEmProc | [MRC byte order, voxel modes, `traced`, `.caifz` labels](#13-mrc-files-traced-and-caifz-labels) | 0 → 1 in named cases | | big-endian files read correctly |
| 14 | SEmProc | [SmartSEM pixel size scaled where `ap_image_pixel_size` is absent](#14-the-smartsem-pixel-size-is-scaled) | 1 → 0 for some runs | | pixel size and scale bar |
| 15 | SEmProc | [Unreadable source files named; records embedded](#15-unreadable-source-files-and-embedded-records) | | new kinds in the catalogue | |
| 16 | SEmProc | [The valid-region PNG keeps the stored grey levels](#16-the-valid-region-png-keeps-the-stored-grey-levels) | | one column added | PNG brightness, contrast and bit depth |

## All arms

### 1. The embedded record

**What changed.** The record that ImProc embeds in its PNG, OME-TIFF and PDF outputs carries the run identifier,
the install identifier, the start time of the run and the hash of the settings (`run_id`, `install_id`,
`created_utc`, `config_sha256`) by default, as in 1.1.0. Its schema name is now `improc-provenance/2`
(1.1.0: `improc-provenance/1`); these four keys now come at the end of the record instead of after `step`, and a
conversion adds `conversion_id` (SHA-256 of the source files' SHA-256, the series and the version) before them.
The OME `UUID` of an LmProc OME-TIFF is name-based (UUID version 5 of the `conversion_id`) instead of random.
A switch, off by default, leaves the four run keys out, so that two runs of one version on the same source with
the same settings write the same bytes into every data file: the option `--identical-bytes`, which every command
line of the toolkit takes (where a command embeds nothing, it changes nothing), or the environment variable
`IMPROC_IDENTICAL_BYTES=1`, which worker processes inherit. `0`, empty or unset leaves the switch off; any other
value ends the run with exit code 2 before anything starts. The manifest's `run` block says whether the switch was
on (`identical_bytes`).

Some columns and stamps that changed from run to run are no longer written, with or without the switch:

| Output | Removed |
|---|---|
| `lmproc.qc`: `per_image_mask.csv` | column `seconds` (run times per item are in `intensity_metrics_log.csv`) |
| `lmproc.qc`: `verification_summary.json` | `created_utc` and `seconds` |
| `lmproc.qc`: `flag_counts.json` | `created_utc` |
| `lmproc.qc`: `INTENSITY_METHODS.md`, CSV tables of `flim-flags` | the time (and, in the first, the run time) |
| LmProc OME-TIFF, annotation `lmproc/provenance` | `converted_utc` (still in `<name>.conversion.json`) |
| PDFs of every arm | the creation date, unless `SOURCE_DATE_EPOCH` is set |
| LmProc analysis and FLIM figure side files | `created_utc` |
| LmProc `combine` cover page | the time of combining |

The start time of the run is in the `run` block of `improc_manifest.json`.

**What you see.** A reader that looks up the record by key name finds every key it found in 1.1.0, and
`conversion_id` besides. The readers in `improc.provenance` read records of both schemas.
`python -m lmproc.qc references` still writes the time into five of its outputs (known issue 19).

**What to do.** A script that checks the schema text, or relies on the order of the keys, has to accept
`improc-provenance/2`. A script that reads one of the removed columns or stamps reads the start time from the
manifest's `run` block, and run times per item from `intensity_metrics_log.csv`. To compare two runs byte for byte, run both with `--identical-bytes`. Details:
[PROVENANCE.md](PROVENANCE.md).

### 2. A manifest that cannot be written

**What changed.** When `improc_manifest.json` cannot be written (a full disk, a folder without write
permission), the run ends with exit code 1 in every arm (LmProc, its step `verify` included, `lmproc.qc`,
vEmProc, SEmProc), also when every step succeeded. 1.1.0 printed the reason and ended with the exit code of the
steps (known issue 13).

**What you see.** Exit code 1 and a line on the error stream naming the folder whose manifest could not be
written, with the reason.

**What to do.** Make the output folder writable and run again. A scheduler or script that treated exit code 0 as
"outputs complete" now catches this case; nothing else changes.

### 3. The run manifest

**What changed.** `improc_manifest.json` has the schema `improc-manifest/2`: the run keys are in a new block
`run` (with whether the switch of entry 1 was on), and every file entry has a `class`, `data` or `run-record`
(a log, a file with a clock time or the command line). `improc.provenance.verify_manifest` no longer
reports a changed `run-record` file (such as `run.log`, which a later run in
the same folder appends to) as a problem; a missing file of any class still is. `python -m lmproc.qc <step>`
now writes a manifest into each folder it writes into (known issue 14).

**What you see.** New keys in the manifest; fewer problems reported for folders in which a later run appended
to a log; a manifest file in the folders of `lmproc.qc`.

**What to do.** A script that reads `run_id` or `created_utc` from the manifest's `record` reads them from `run`.
Nothing else.

## LmProc

### 4. Files directly in a source folder

**What changed.** A file that lies directly in a folder of `sources` (not in a session folder) is its own
session: its output folder is named after the file's stem, and column `name_session_rule` of the catalogue reads
`own-file`. In 1.1.0 every such file went to one output folder named `root` (known issue 3).

**What you see.** For these files, new output folder names, and one row per file in `sessions.csv` in place of
the row with an empty session. Files in session folders keep their names.

**What to do.** A run into an existing output folder converts these files again under the new names; the outputs
under `root` stay where they are. Move or archive the old `root` folder, and update any script or figure that
reads from it.

### 5. Output folders inside a source folder

**What changed.** LmProc refuses `work_dir`, `output_root`, `config_dir` or `analysis.output_root` inside (or
equal to) a folder of `sources`; vEmProc refuses a `work_dir` inside (or equal to) a folder of `inventory.roots`
or `versions.roots`. SEmProc already did (known issues 6 and 11). LmProc also refuses an
`analysis.combined_dir` that is not a plain folder name (a path separator, a drive, an absolute path, `.` or
`..`).

**What you see.** Exit code 2 and a line naming the setting, before anything is written. A layout that worked in
1.1.0 because `catalog` skipped the output folder is now refused.

**What to do.** Move the output folder out of the source folder and set the new path in the configuration. Give
`analysis.combined_dir` a plain name.

### 6. A pixel-size mismatch is refused

**What changed.** For every series of a Leica `.lif` or cellSens `.vsi` file, `convert` compares
the X and Y pixel size that Bio-Formats gives with the value the catalogue reads from the vendor metadata
(relative tolerance 1e-9 for both formats; [WORKFLOW.md](lmproc/WORKFLOW.md), section 3.2, step 3 (f)). With the
default `convert.on_pixel_size_mismatch: refuse`, a series whose two values differ is converted and its pixels
verified, but the result is not verified.

**What you see.** `<base>.FAILED.ome.tif`, exit code 1, and in `conversion.json` the block
`verification.pixel_size_check` with both values and their difference; new columns in `conversion_log.csv`.
FLIM-analysis images of class `lasx_derived` (phasor plot, pattern-matching scatter plot, phasor mask) differ by a
factor of 10 to 1,000 and are refused when `lasx_derived.convert: true`; they are not converted by default. A
catalogue written by 1.1.0 holds no vendor value, so its series read `not_checked` until `catalog` runs again.

**What to do.** Look at both values in `conversion.json`. If you know which one holds, set
`convert.on_pixel_size_mismatch: ome` (the Bio-Formats value stays in the OME-XML and the scale bar) or
`vendor` (the vendor value is written into the OME-XML and used for the scale bar); with either, a difference
no longer refuses the series. Run
`catalog` again for a work folder catalogued by 1.1.0.

### 7. The second decode of `.lif` and `.nd2` sources

**What changed.** For every `.lif` series, `convert` decodes each plane a second time with liffile, a decoder
written separately from Bio-Formats, and compares it with the Bio-Formats plane by SHA-256, data type and sizes.
Since 1.2.0 it does the same for every `.nd2` series with the nd2 package (a new dependency, pinned in
`environment-lmproc.yml`). The setting `second_decoder.enabled` is `true` by default.

**What you see.** A new block `verification.second_decoder` in `conversion.json` (`identical`, `MISMATCH` or
`not compared` with the reason). Where the two decoders disagree: `<base>.FAILED.ome.tif` and exit code 1. Images
liffile does not give as the same planes (FLIM histograms, a dimension such as M, the tiles of a tile scan) are
`not compared`, which neither passes nor fails; for `.nd2`, so are series that nd2 does not cut as Bio-Formats
does (other sizes, loops other than T, position and Z, several RGB channels in one file, another data type).
A `.nd2` file that 1.1.0 converted and verified can now fail where Bio-Formats 8.0.0 decodes it differently from
nd2 (known issue 25: 8-bit and 32-bit multichannel files, RGB included). Every `.lif` and `.nd2` series is read
once more from disk, so `convert` takes longer on those sources. TODO: the cost in time has not been measured; it
is to be stated here once it is.

**What to do.** Nothing, for a run that passes. A `MISMATCH` names the planes and both digests: keep the file and
report it. `second_decoder.enabled: false` switches the second decode off (each record says so), for example
when the time matters more than the check.

### 8. The read-back covers the whole OME-XML

**What changed.** After writing, `convert` reads the OME-XML block back from disk byte for byte
(`verification.ome_xml_write_check`); both read-backs compare the dimension order, the significant bits, the
time increment and the units of the physical sizes and of the time increment with the source
(`checks.pixel_facts`); the Bio-Formats read-back counts the image file directories (`checks.ifd_count`); the
tifffile read-back checks the number of channel names (`checks.channel_count`).

**What you see.** A conversion whose written file differs from its source in one of these facts fails
(`<base>.FAILED.ome.tif`, exit code 1); in 1.1.0 it passed. A fact a reader does not expose is recorded as not
compared. Conversions that passed in 1.1.0 and are written correctly pass unchanged.

**What to do.** Read the failed check in `conversion.json`; keep the file and report it.

### 9. One pixel size for the scale bar and the OME-XML

**What changed.** The scale bar takes its pixel size from the value written into the OME-XML (known issue 5).
Two cases change: (1) when Bio-Formats gives a Y and no X pixel size and the vendor metadata give both, the
anisotropy note of the bar uses the Bio-Formats Y; (2) when Bio-Formats gives a pixel size in a unit without a
length (for example `pixel`) and the vendor metadata give one, no scale bar is drawn from the vendor value (1.1.0
drew one), and the conversion no longer fails on that value (1.1.0 expected it on read-back although it was never
written).

**What you see.** In these two cases, another bar or none; everywhere, new records of where the value came from
(`physical_size_written` in `conversion.json`, `physical_size_x_source` in `scale_bars.csv`, PNG text
`PixelSize_source`). PNGs rendered from a projection written by 1.1.0 say `not recorded`.

**What to do.** Nothing, unless you used a bar from case (2): such an image now has no bar, and
`scale_bar_missing.csv` gives the reason. Running `convert` again records the source of each value.

### 10. Tile scans, image names and missing images

**What changed.** (a) Tiles 2 to N of a LAS X tile scan now take the channel descriptions of tile 1 where the
channel counts are equal (channel rule `lif-tile(...)`); `catalog_series.csv` gains `lif_entry` and `lif_tile`
(known issue 1; checked on synthetic tile scans only). (b) `catalog`, the spectral detection windows and the
lifetime track find an image with one rule that ignores leading and trailing spaces of each part of its LAS X
path; an image with a trailing space in its name is now found. (c) `analyse` no longer uses the last image of
the same name when the k-th one does not exist: the series gets a row in `analysis_skipped.csv` (kinds
`spectral_windows`, `emission_profile`, `flim`) and is analysed without that track (known issue 2). (d) A
sequential acquisition whose `SequentialSettingIndex` has no sequence definition gets `band_confidence`
`master_setting_only` and a missing-metadata row (1.1.0: the master setting, as `exact`).

**What you see.** Channel metadata on tiles 2 to N; spectral and lifetime tracks for images that were missed
before; rows in `analysis_skipped.csv` where 1.1.0 analysed another image. The exit code does not change.

**What to do.** Run `catalog` again before `convert` and `analyse`, so that the new columns exist. Check
`analysis_skipped.csv` for series whose track came from another image in 1.1.0.

### 11. `lmproc.qc` and `lmproc.tools.crosscheck_lif`

**What changed, and what you see.**
- `intensity-report` checks `thresholds_ratio.csv`, `per_image_channel_ratios.csv`, `sensitivity.csv` and
  `reference_leave_one_out.csv` (readable, required columns, row keys that match their source tables, not empty
  where rows are expected). A problem is a failed hard check: exit code 1, `input_table_problems` in
  `qa_checks.json`, one line per table on the error stream (known issue 9).
- `avg-summary` ends with exit code 1 when `avg_build_log.csv` holds a group with status `ERROR`, after writing
  its report; page 1 and the index page name every group not built.
- `flim-flags`: no longer stops with `KeyError` or `IndexError` on runs with few or no comparisons; new column
  `ph_px_note`, and rows for an expected channel that no FLIM detector recorded.
- `per_image_mask.csv` has no column `seconds` (entry 1).
- `crosscheck_lif` pairs an image without a UniqueID by its LAS X path and occurrence, as the catalogue does
  (1.1.0: by name among the series to convert), and a FLIM image or an image with a dimension such as M reads
  `not compared`, which ends with exit code 1, as every status other than `identical` does.

**What to do.** Fix the tables that `intensity-report` names, or rebuild them with the steps that write them.
Read the groups not built from the `avg-summary` report. Scripts that read `seconds` read
`intensity_metrics_log.csv`.

## vEmProc

### 12. `session-read` controls are enforced

**What changed.** A failed layout control (a check of kind `control` in the validation table) ends `session-read`
with exit code 1, after the tables are written. New setting `session_read.controls`: `enforce` (default) or
`report` (the behaviour of 1.1.0: written and counted, exit code unchanged); any other value is refused with exit
code 2 (known issue 10).

**What you see.** Runs whose layout controls failed, which ended with exit code 0 in 1.1.0, end with exit code 1.

**What to do.** Read the `control` rows of the validation table ([SESSION_FORMAT.md](emproc/vem/SESSION_FORMAT.md),
section 4). If the failure is understood and accepted, set `session_read.controls: report`.

### 13. MRC files, `traced` and `.caifz` labels

**What changed, and what you see.**
- `mrc` reads the byte order from the machine stamp of each file (bytes 212 to 215); 1.1.0 read every header as
  little-endian, so **big-endian MRC files give other (correct) sizes and voxel values**. A header plausible in
  neither byte order is unreadable (exit code 1). New columns of `mrc_headers.csv`: `byte_order`,
  `byte_order_source`, `machine_stamp`, `mode_supported`, `voxel_mode`.
- Volumes of modes 0, 1, 2 and 6 are read; any other mode ends `mrc` with exit code 1 and a line naming the
  file and its mode (1.1.0 reported such a file as incomplete).
- `traced` ends with exit code 1, after writing its tables, when an entry of `traced.object_roi_prefixes` matches
  no named ROI.
- Reading `.caifz` label names ends the step with exit code 1 for a label-name frame whose decoded length differs
  from the declared one, a frame shorter than its label number, or a label number that occurs twice.

**What to do.** Re-run `mrc` on big-endian files and replace results taken from them. Correct a prefix that
matches nothing. Report a `.caifz` file whose labels are refused.

## SEmProc

### 14. The SmartSEM pixel size is scaled

**What changed.** Where a SmartSEM micrograph has no "Image Pixel Size" (`ap_image_pixel_size`), its pixel size
is "Pixel Size" (`ap_pixel_size`) × 1024 / columns, because SmartSEM defines that value for a 1,024-pixel raster
(known issue 12). The new column `pixel_size_scaling` of `micrographs.csv` says so. 1.1.0 used the value as
stored. `ap_image_pixel_size` and the Hitachi `PixelSize` are unchanged.

**What you see.** On frames not 1,024 pixels wide, another pixel size in `micrographs.csv` and the OME-TIFF and
another scale bar (twice the 1.1.0 value on a 512-column frame). Micrographs that 1.1.0 refused as a
calibration mismatch (no pixel size, no scale bar, exit code 1) now pass when their field width agrees with
the scaled value. Where `catalog.on_calibration_mismatch` was `pixel_size` or `field_width`, such micrographs now
take the scaled header value instead of the stored value or the value from the field width. Where no field width
is stored, nothing checks the scaled value (known issue 12).

**What to do.** Re-run SEmProc on SmartSEM micrographs without `ap_image_pixel_size` on frames other than 1,024
pixels wide, and replace measurements and figures taken from them. Check one micrograph per instrument and frame
width against its data bar; `python -m emproc.sem.tools.calibration_agreement` shows, per micrograph, how far the
header and the field width differ with and without the scaling. Since 1.4.1 this scaling rests on 398 public SmartSEM
headers of 41 instruments (field width / value is 1023.6 to 1024.4 columns). The tolerance of 0.5 % is unchanged:
in the public files, headers that agree differ by at most 0.13 %, and headers that contradict each other by 0.97 %
or more.

### 15. Unreadable source files and embedded records

**What changed, and what you see.** `catalog` lists a `.txt` file it cannot read as kind `text_unreadable`, and a
SmartSEM TIFF whose CZ_SEM tag cannot be read as kind `zeiss_tag_unreadable` (vendor `zeiss`), each with a
warning in `errors.csv`; 1.1.0 listed the image as `tiff_other` without a reason. These micrographs are not
processed, as before, and the exit code does not change. SEmProc now embeds the provenance record in its
OME-TIFF (a second `MapAnnotation`) and PNG outputs (known issue 17), so their bytes differ from 1.1.0.

**What to do.** Read the warnings in `errors.csv` and replace damaged files where you can.

### 16. The valid-region PNG keeps the stored grey levels

**What changed.** `render/png/<id>__valid.png` of an 8- or 16-bit micrograph holds the stored grey levels at the
stored bit depth. 1.1.0 stretched the valid rows linearly between their 0.1 and 99.9 percentiles to 8 bits.
`render/display_ranges.csv` gains the column `mapping`; for stored grey levels `display_low` and `display_high`
are 0 and the dtype maximum, and `p_low` and `p_high` are empty. A float micrograph is mapped as before.

**What you see.** Valid-region PNGs with the brightness and contrast that the instrument stored: darker or
flatter than in 1.1.0 where a micrograph uses only part of its grey range, without the stronger grain that the
stretch gave such micrographs. A 16-bit micrograph gives a 16-bit PNG. The scale bar, `__frame.png`, the
OME-TIFF and the measures of `analyse` are unchanged.

**What to do.** Nothing for measurements. Re-render figures taken from `__valid.png`, and set display
brightness and contrast in the program that shows or prints the PNG if a micrograph needs it.

---

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
