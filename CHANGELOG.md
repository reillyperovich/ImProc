# Changelog

All notable changes to ImProc are recorded here, newest first.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## 1.5.0 - unreleased

What a user of 1.4.2 sees and has to do is in [docs/UPGRADING.md](docs/UPGRADING.md), under "From 1.4.2 to 1.5.0".

### Added
- LmProc: a TIFF file with the ending `.nd2`, as ImageJ saves one, is decoded a second time with tifffile, and its pixel size is read a second time (known issue 440, UPGRADING entry 311). Tests in `tests/lmproc/test_tiff_named_nd2.py`.
- **Second decoders in `convert` for Zeiss `.czi` (czifile) and `.lsm` (tifffile) and Olympus `.oib`, `.oif` (oiffile) and `.oir`
  (ImProc's own code)** (UPGRADING, entry 63; new module `lmproc/second_decode.py`). Every plane is decoded again and must have the SHA-256
  that Bio-Formats gave. The planes are paired by their place in the file, put together from its blocks, strips and tiles, and
  compared in bands of rows. A plane that is wrong, empty, in another place, or left out fails the series, with the cause
  where it is known; what the file does not hold is named in a `WARNING`; what cannot be decoded is `not compared`, never passed.
  No reader has code in common with Bio-Formats; JPEG and JPEG XR in a `.czi` are decoded by the same libraries in both, and the
  record says so. On 644 public files, 35,464 of 37,385 planes were equal; the others are faults of Bio-Formats that are now
  found (known issue 95; so are four more faults on mosaics and scenes, seen in made files). At its end `convert` names
  the files that were not compared because a package was missing or an earlier version converted them, and says what to do.
  A mosaic of which one channel lies a few pixels beside the others stays converted with a `WARNING`, as in 1.4.1 (known issue 207):
  the pixels are compared, and the record counts such planes (`planes_displaced`).
- `lmproc verify` asks the second decoders of these formats, too, as it does for `.lif`, `.nd2` and `.ims` since 1.4.1.
- **`convert`, `catalog` and `check_sources` check also the files in which a long Olympus `.oir` goes on** (UPGRADING, entry 64; known issues 54
  and 161), and find an `.lsm` of 4 GiB or more whose pixels are longer than the file.
- `catalog`, Zeiss `.czi`: the check of the places of the blocks (since 1.4.1, known issue 110) knows how Bio-Formats 9.0.0 finds the corner of a scene behind
  a smaller copy. 9.0.0 draws such a scene black or moved only when the copy before it is at least one and a half times as wide.
- Zeiss `.czi`, Olympus `.oir`: with Bio-Formats 9.0.0 the exposure times and the times of the planes are the same as in 1.4.1, because ImProc takes them from the
  file. 9.0.0 has corrected one part of each fault itself (the unit of an exposure time of the settings; the interval that was set for an `.oir`): the
  record then lists no correction where there was one. It counts the phases of a `.czi` (axis H) from the lowest one in the file and not from 0, and
  so does ImProc now, so that two time points of a file with one phase are not taken for phases.
- `tests/lmproc/test_second_decoder_vendors.py`: 167 tests on small files with known pixels, which `vendor_files.py` writes in these
  formats; with Java they are converted with Bio-Formats too.
- **`python -m lmproc.tools.get_bioformats`** fetches Bio-Formats from the release page of its authors, checks its size and its
  SHA-256 against those in `lmproc/bf.py` (`BIOFORMATS`), and puts it into the environment that runs it, in the same way on
  Windows, Linux and macOS (UPGRADING, entry 59). `--check` says which file a run would use, `--from-file` installs from a copy, `--to`
  is for an environment that cannot be written to. A file that is not the tested one is not installed.
- `tools/compare_bioformats.py` (in the repository, not in the package) reads files with a release of Bio-Formats, without any code
  of ImProc, and lists every difference between two releases: planes, sizes, OME-XML and original metadata.
- `tools/compare_lock.py` (in the repository) lists what an environment has other than its lock file. The workflow "tests" shows it for
  the environments that it builds on Windows and Linux.
- LmProc records the SHA-256 of the Bio-Formats file (`bioformats_jar_sha256` in `versions`), and `lmproc`, `lmproc verify`,
  `python -m improc quickstart` and `lmproc.tools.crosscheck_lif` print a `WARNING` when it is not the tested one.
- **LmProc `convert`: planes of zeros of an `.ims` need a second reader that confirms them** (known issue 90; UPGRADING, entry
  60). Without one the series fails its verification. The record has `bioformats_imaris_cache` and `zero_planes_not_confirmed`. The
  same holds for an `.ims` that is compressed with LZ4, for which Bio-Formats can give zeros in a part of the image (known issue 91). The rule of 1.4.0 for another release of
  Bio-Formats than the tested one stays, and the tested one is now 9.0.0. With `second_decoder.enabled: false` these rules give a
  `WARNING`, except that a series of which every plane is zeros is refused all the same. The `WARNING` of `convert` on `.ims` files that no
  second decoder compared also counts those that 1.4.0 accepted with the decoder switched off and a Bio-Formats from 8.1.0 on.
- `lmproc verify` decodes an `.ims` source a second time with h5py, and refuses it when the two readers do not agree.
- LmProc `convert`: the smaller resolution levels of an `.ims` that Bio-Formats lists as series of their own are compared with h5py
  too (`ims_resolution_level`).
- The LmProc environment and the pip extra `bioformats` have `hdf5plugin` 7.1.0 (LZ4 in `.ims`), `czifile` 2026.12.12 and `oiffile`
  2026.10.15 (the second decoders of `.czi`, `.oib` and `.oif`), and `oirfile` 2026.12.16, which only a test uses: it compares
  ImProc's own reader of `.oir` with it.
- **LmProc `render` names each channel whose picture is black although its pixels are not 0**, for example a wholly saturated one (known issue 279; UPGRADING, entry 179). Tests: `tests/lmproc/test_negative_values.py`.
- **LmProc names the images whose source file was replaced by an incomplete one** (known issue 280; UPGRADING, entry 180). Tests: `tests/lmproc/test_source_state.py`.
- **LmProc `analyse` names the folders in which figures of an earlier run stay after a change of `analysis.output_root`** (known issue 283). Tests: `tests/lmproc/test_names_and_leftovers.py`.
- **Tests that hold the measurements still**: `tests/lmproc/test_fixed_numbers.py` and `tests/emproc/test_fixed_numbers.py` analyse made
  recordings with every step and compare 5,088 numbers of the result tables with stored ones. The numbers are those of 1.4.1, too, but for the per-pixel phasor,
  which is corrected in this version (known issue 369).
  How they are renewed when a measurement is changed on purpose: `tests/fixed_numbers.py`.
- 68 tests of sentences in the public documents that had no test of their own (`test_published_promises_*.py` in `tests/`).
- `tests/emproc/test_known_answers.py`: 13 tests of SEmProc and vEmProc whose answers can be found by hand (noise, sharpness, distances between
  slices, traced slices); `tests/lmproc/qc/test_flag_criteria.py`: the same for the three criteria of the intensity flags.
- `tools/run_tests.py` runs a suite of tests with several test files at a time and fails if one of the tests did not run. The `tests`
  workflow uses it.
- **LmProc `convert` names a pixel size that no light microscope has, and pixels that are not square** (known issue 354, UPGRADING entry 235). Both readings of the size take a damaged number from the file, so they agree.
- **LmProc `convert`, `verify`: a second decoder for cellSens `.vsi`** (known issue 362, UPGRADING entry 246).
- vEmProc `session-read` and `morpho`: volumes of the labels that the session stores are compared with the decoded voxels, which tests the voxel size and the labels (UPGRADING, entry 203).
- vEmProc reads the older Dragonfly containers `ORSZ` and `ORSD` (known issue 327; UPGRADING, entry 201).
- vEmProc and SEmProc: `step_status` in `improc_manifest.json` says how each step ended, and a step that did not finish leaves a mark in `_unfinished/` (known issue 309; UPGRADING, entry 192).
- SEmProc reads Hitachi pictures in JPEG and BMP, and colour pictures that hold only grey (new module `emproc/sem/pictures.py`; known issue 310; UPGRADING, entry 194).
- SEmProc: `catalog.on_calibration_mismatch_of` chooses the pixel size for single files (UPGRADING, entry 195).

### Changed
- `publish.yml`: the job that builds and tests a release gets Bio-Formats and Java from `environment-lmproc.yml`, so that the tests that
  need them run, and the same job runs in the pull request of a release, without an upload. ImProc itself is not changed.
- **Bio-Formats 9.0.0, where it was 8.0.0** (UPGRADING, entries 59 and 61). Known issues 25, 26 and 106 are
  fixed by it, and 27 in part. It also gives the unit of 104 and the times of 105 rightly, which ImProc corrects itself since 1.4.1; that correction
  stays, because the exposure time of a `.czi` can still be another number than the recorded one (93). The two releases, and 8.3.0, 8.4.0 and 8.5.0, read 126 public files, and each plane, size, pixel type, pixel size and
  metadata entry was compared. By themselves, 8.0.0 and 9.0.0 give other planes for
  three files: a `.nd2` that `convert` refused with 8.0.0 and that is right with 9.0.0; an `.ims` for which 9.0.0 gives zeros in all 33
  planes (known issue 90); and an `.ims` for which it gives 5 planes of zeros where 8.0.0 ends with an error. With the cache
  switched off, as ImProc does, the 33 planes are those of 8.0.0 and the 5 end with the same kind of error. No pixel size differs. 9.0.0 was taken because it alone reads all five `.ims` files that 8.0.0 could
  not read.
- **Python 3.12, where it was 3.11, for both environments and the package** (UPGRADING, entry 58).
- tifffile 2026.12.12 and imagecodecs 2026.11.11 in the LmProc environment (UPGRADING, entry 62).
- `bftools` and the channel bioconda are no longer in the LmProc environment.
- The `WARNING` of a second decoder is written into `run.log` for a series that fails too, and `second_decoder_reason` holds the reason and
  the warning, where the warning was left out.
- A package that is installed and cannot be loaded no longer ends `lmproc` before it starts: its version is recorded as `cannot be loaded`.
- The citation request in `README.md` "How to cite", `NOTICE` and `CITATION.cff` speaks of a coming preprint in place of a manuscript, and
  the invitation to consider co-authorship also covers work whose figures were made with ImProc only. Both stay requests, not
  licence conditions.
- **LmProc: channels named `AF488`, `AF594` and so on have the colour of the dye and are in the merges** (known issue 286; UPGRADING, entry 182). Tests: `tests/lmproc/test_channel_names.py`.
- **LmProc: the commit in the outputs has always 12 characters** (known issue 287). Tests: `tests/lmproc/test_collect_versions.py`.
- **LmProc: tables that are open in another program are named before the run starts** (known issue 288; exit code 2). Tests: `tests/lmproc/test_tables.py`.
- **LmProc QC `flim-flags` names acquisitions with several FLIM images**, which it does not read (known issue 291). Tests: `tests/lmproc/qc/test_failure_review_flim.py`.
- **LmProc `catalog`: a later file of a divided recording is refused also when its name ends with `.CZI`** (known issue 292; UPGRADING, entry 183). Tests: `tests/lmproc/test_czi_names.py`.
- **LmProc `report` gives the reason, in the column `source_check_note` of `conversion_log.csv`, when a source file was not checked for missing planes** (known issue 293). Tests: `tests/lmproc/test_source_state.py`.
- **LmProc names a run manifest that cannot be read in every step** (known issue 294), that of the work folder, too: changed tables cannot be found without it. Tests: `tests/lmproc/test_tables.py`.
- **LmProc: a damaged file of a divided `.czi` recording is found with any numbers in the names** (known issue 295; UPGRADING, entry 184). Tests: `tests/lmproc/test_czi_names.py`.
- **LmProc `convert`: a crash of the JPEG XR library costs one file, not the run, with one job, too** (known issue 257; UPGRADING, entry 185). Tests: `tests/lmproc/test_convert_jobs.py`.
- **LmProc: colour snapshots in a `.lif` whose rows are filled up with bytes are compared by the second decoder** (known issue 297). Tests: `tests/lmproc/test_second_decoder.py`.
- LmProc `render`: the text of a PNG holds the pixel size in Y, too (`PixelSize_y_um`; known issue 298). Tests: `tests/lmproc/test_readback_metadata.py`.
- **LmProc `catalog` names projections of which it is not certain which deconvolved image was projected** (known issue 299). Tests: `tests/lmproc/test_catalog_rules.py`.
- **LmProc QC `review-sheets` names an image that is not the one that was measured** (known issue 350; UPGRADING, entry 230). Tests: `tests/lmproc/qc/test_pipeline.py`.
- LmProc `catalog`, `report`: `folder_date_issues.csv` has a row for the images that are filed under the name of another session folder (known issue 473; UPGRADING, entry 319). Test in `tests/lmproc/test_catalog_rules.py`.

### Fixed
- `improc verify` names the step folders of vEmProc that it checked and the steps without one, and links to folders, which it does not follow
  (known issue 472; UPGRADING, entry 220).
- `lmproc.qc consolidate`: a visual score of an item that is not in table 04 is refused, not dropped (known issue 476, UPGRADING entry 460). Tests in `tests/lmproc/qc/test_tables_and_counts.py`.
- `lmproc.qc`: flags that were made before a change in table 03 or 04 are refused (known issue 477, UPGRADING entry 461).
- `lmproc.qc flim-flags`: a decay belongs to the detector that the file names (known issue 574), and another bin width or pulse rate than that of the configuration is refused (575; UPGRADING, entry 380).
- `lmproc.qc avg-build`: no Z profile of a stack below its background (known issue 576). The `avg-` steps stop when `consolidate` was left out (577), and two laser lines beside 1045 nm and dates with `/` are handled (578; UPGRADING, entry 381).
- LmProc `report`: the methods text says a thing only where it was done, and names the files that could not be read (known issue 579; UPGRADING, entry 382).
- LmProc `catalog`: `exclude_paths` holds for another spelling of the same folder (known issue 580), and a `WARNING` names images whose output name loses a sign such as a leading minus, µ or a Greek letter (581; UPGRADING, entry 383).
- LmProc on Windows: a `sessions.csv` that is open in another program is found before the run starts (known issue 582; UPGRADING, entry 384).
- LmProc `catalog`: a link in `exclude_paths` is left out without the folder that it points to, and `exclude_files` holds for another spelling of the same file (known issues 580 and 585; UPGRADING, entry 385). Tests in `tests/lmproc/test_sessions_table.py`.
- `lmproc.qc flim-flags`: decays of other detectors than HyD NDD 1 to 3 are given to none of these, and a laser at 0 % counts as off (known issues 574 and 578; UPGRADING, entry 386).
- `lmproc.qc avg-build`: images that are not assessable are no longer counted as images without evidence (known issue 583; UPGRADING, entry 387).
- `lmproc.qc consolidate`: a study without a second round of scores is joined (known issue 584; UPGRADING, entry 388), and the `avg-` steps compare the flags of studies that an earlier version consolidated (577; entry 389). Tests in `tests/lmproc/qc/test_tables_and_counts.py`.
- `lmproc.qc avg-build`: the lifetime baseline leaves out references that are not assessable (known issue 479, UPGRADING entry 462); documents of no present group are named, and two channels of one image in one 10 nm step of the emission profile stay apart (known issues 480 and 482, UPGRADING entry 463).
- `lmproc.qc review-select`: round 2 says how many references it has (known issue 481, UPGRADING entry 464).
- `lmproc.qc`: images that were not converted are in no count, FLIM references without a date, and sentences and counts of the summary (known issue 483, UPGRADING entry 465).
- LmProc `analyse`, FLIM: the phasor of every pixel works with phasorpy 0.8 and later too (known issue 113), so the pip extra `flim` no
  longer has the upper limit of 1.4.0. The results are the same as with 0.7, which the environment file keeps.
- **LmProc: Bio-Formats 8.1.0 to 9.0.0 returns zeros for an `.ims` image of more than one Z plane that is stored in blocks of
  one plane** (known issue 90). ImProc switches the cause off, a cache of its Imaris reader, before it reads a plane.
- LmProc: an archive of 1.4.0 or earlier in which an image of a `.lif` has the channel names of another image of the same name (known issue 166) is
  put right also with liffile 2026.10.3 and later, which an installation with pip gets. This liffile finds every image of a repeated name, and 1.4.1
  then took the wrong names for right ones. New column `lif_images_of_name` in `catalog_series.csv`, for these images only.
- LmProc `convert`: an image with planes whose data are damaged in the source file, as the second decoder of the format reads them, stays
  converted, but is not counted as one that was only not compared. The record, `run.log` and the end of the run say which planes to look at:
  Bio-Formats gives pixels for them without an error.
- **LmProc `convert`: a source file that changes while it is converted gives no image** (known issue 270; UPGRADING, entry 170; class `Unchanged` in `lmproc/source_change.py`). Tests: `tests/lmproc/test_source_changes_while_read.py`.
- **LmProc: no pictures of an image that is not verified any more** (known issue 271; UPGRADING, entry 171): `render` refuses an image whose OME-TIFF is gone or has another size, and `convert` moves the pictures of an image whose new conversion failed. Tests: `tests/lmproc/test_pictures_of_failed_images.py`.
- **LmProc `analyse` counts the grey values of large images in parts** (known issue 272; `count_values` in `lmproc/analysis.py`): the same numbers, without a copy of 8 bytes per value. Tests: `tests/lmproc/test_counts_in_parts.py`.
- **LmProc `verify` says in its first line when no second reader compared the source** (known issue 273; UPGRADING, entry 172), and its table counts the planes that the source does not hold. Tests: `tests/lmproc/test_verify.py`.
- **LmProc `convert`: a change of `convert.on_pixel_size_mismatch` reaches images that are converted already** (known issue 274; UPGRADING, entry 173): they are made again, or named when the setting is `refuse`. Tests: `tests/lmproc/test_confirmed_pixel_sizes.py`.
- **LmProc names planes that are copies of an earlier plane** (known issue 236; UPGRADING, entry 174). Tests: `tests/lmproc/test_repeated_planes.py`.
- **LmProc `catalog` refuses a `.vsi` or `.oif` whose folder of pixel files cannot be read** (known issue 252; UPGRADING, entry 175), also behind a link. Tests: `tests/lmproc/test_left_out.py`.
- **LmProc `analyse`: the unit check of the amplitude maps of a FLIM z-stack** compares the range over all planes, not their sum (known issue 254), and FLIM images whose names differ in capitals only keep apart files. Tests: `tests/lmproc/test_published_promises.py`, `test_drawn_bars.py`.
- **LmProc `convert` names images that hold exactly the same pixels** although their files are no copies of each other (known issue 275). Tests: `tests/lmproc/test_repeated_planes.py`.
- **LmProc FLIM: a lifetime at the end of its allowed range is `poor`, and no phasor is made without a pulse frequency** (known issue 276; UPGRADING, entry 176). Tests: `tests/lmproc/test_flim.py`, `test_published_promises.py`.
- **LmProc `render`, `analyse` and `report` leave no part of a file** when a run is stopped while it writes (known issue 277). Tests: `tests/lmproc/test_written_whole.py`.
- **LmProc: numbers of `render.scale_bar` that have no meaning are refused, and a key without a value has its default** (known issue 278; UPGRADING, entry 177). Tests: `tests/lmproc/test_config_values.py`.
- **LmProc `render.label_display_range`: a long name is not cut at the edge of the picture** (known issue 205; UPGRADING, entry 178). Tests: `tests/lmproc/test_display_groups.py`.
- **LmProc: a conversion record stays when the new one cannot be written** (known issue 281). Tests: `tests/lmproc/test_written_whole.py`.
- **LmProc `render` names colour pictures whose bits per value could not be read in `run.log`, too** (known issue 282). Tests: `tests/lmproc/test_colour_camera.py`.
- **LmProc QC: treatments, organisms and sessions that are numbers keep their leading zeros**; `01` and `1` were one group (known issue 284; UPGRADING, entry 181). Tests: `tests/lmproc/qc/test_tables_and_counts.py`.
- **LmProc `analyse`: Z and time profiles say how many pixels without a number were left out** (known issue 285). Tests: `tests/lmproc/test_negative_values.py`.
- **LmProc `convert` needs less memory for very large planes** (known issue 330): 0.5 GB in place of 3.1 GB to read and average a colour plane of 36,000 x 17,000 pixels, with the same pixels and projections. Tests: `tests/lmproc/test_large_planes.py`.
- **LmProc `analyse` needs less memory for very large colour pictures** (known issue 334): 0.2 GB in place of more than 5 GB for 24,000 x 24,000 pixels, with the same numbers. Tests: `tests/lmproc/test_large_planes.py`.
- **LmProc `convert`: `Exp.czi` was converted without the later files of its recording when their names have two spaces before the number**, as `Exp  (1).czi`. It is refused now, with the reason (known issue 351, UPGRADING entry 231).
- `lmproc.qc flim-flags`: the reason why an image has no baseline names groups of references that disagree (known issue 363; UPGRADING, entry 247).
- **`lmproc.qc flim-flags`: two groups of references that the permutation test could not tell apart, whatever their values, are not pooled any more** (known issue 338;
  UPGRADING, entry 270). With the default limit this concerns three references and three. `tools/pooling_rule_power.py` shows what the test finds for 3 to 8 references.
- **`lmproc.qc intensity-flags`: images without label that were flagged because of how they were recorded.** A shorter exposure than that of the references (known issue 393; between the two bounds the answer is "not assessable";
  UPGRADING, entry 273) and a saturated other channel (known issue 395; entry 275) no longer lift a flag.
- `lmproc.qc intensity-flags`: "above control" asks for three references or more, and for a mean above their 95 % prediction limit, so that 5 % of unlabelled images are flagged by chance, not up to 50 %
  (`intensity.min_references_above_control`; known issue 391; entry 271). The documents no longer call the leave-one-out of the references a specificity (known issue 392; entry 272).
- LmProc `analyse`: no background-subtracted bleaching ratio without a stated camera offset; for a weak signal it was wrong (known issue 394; entry 274).
- LmProc: a stated camera offset, `analysis.intensity.background.camera: {method: constant, value: 100}`, is accepted; up to 1.4.2 it was refused (known issue 599; entry 274).
- LmProc `analyse`: a fitted lifetime whose error is above 20 % of it, or not known, is `poor`, not `ok` (`fit.max_relative_se`; known issues 396 and 398; entry 276).
- **`lmproc.qc intensity-flags`: an image whose label is cut off at the largest grey value is "not assessable", no longer "not above control"**, when its ratio is not above that of the references
  (known issue 624; UPGRADING, entry 420). c1 is met only above the higher of two limits when the references have different exposures (637; entry 421), and `c1_probability_by_chance` counts every expected channel (630; entry 422).
- **`lmproc.qc`: no step goes on with results of an image, a table or a name of before** (known issues 621 to 623, 626, 631, 634; UPGRADING, entries 423 to 426). Each refusal says which step to run.
- `lmproc.qc dup-apply` compares the decisions of a study with the pixel hashes, and puts an original in the place of its copy in the lists of references (known issues 620, 632, 641; UPGRADING, entry 427).
- `lmproc.qc`: positive controls are known by the word of the configuration in every step (known issue 625; UPGRADING, entry 428), and laser lines are compared for the channels that were compared (628; entry 429).
- `lmproc.qc`: item ids that are one file on Windows and macOS are refused, and `validate` warns of one `sig_strict` for different exposures (known issues 636, 638; UPGRADING, entry 430).
- `lmproc.qc flim-flags`: the LAS X lifetime of a region is not given as that of the whole image, and `own_fit_poor` agrees with the quality (known issues 627, 639; UPGRADING, entry 431).
- `lmproc.qc`: the documents name the limit in use and say how often "candidate" is chance (known issues 629, 633, 635, 640; UPGRADING, entry 432). Tests for all of these: `tests/lmproc/qc/test_replaced_images_and_roles.py`.
- `lmproc.qc intensity-flags`: an image is not called "not above control" while one of its expected channels could not be judged (known issue 643; UPGRADING, entry 433). **Flags change.**
- `lmproc.qc intensity-metrics`: leaves out the planes that `analyse` leaves out, and takes the background rule from its table (known issue 642; UPGRADING, entry 434).
- `lmproc.qc`: every message takes the steps to run again from one list, new module `lmproc/qc/steps.py`. Results of another image, class, exposure, copy or pixel size are refused (known issues 644 to 648; UPGRADING, entry 435).
- `lmproc.qc consolidate`, `dup-apply`, `avg-summary`: scores after a corrected class, two draws in one table, a third identical image, a session that is added before the others, and a log that a spreadsheet program saved (known issues 649 to 657; UPGRADING, entries 433 and 436 to 438). Files of one name in two session folders, names that read as one number, and results of 1.4.2 with the zeros of missing planes are told apart (known issues 658, 659, 700 and 701). Tests for all of these, and for right studies that must pass unchanged: `tests/lmproc/qc/test_out_of_date_results.py`.
- vEmProc `session-read`: a control of the order of x and y cannot pass by luck, and padding on two sides fails no right session (known issues 661, 662 and 664).
- SEmProc: pictures whose end was never written, patterns that fit nothing and tables of 1.4.2 in a folder of this version are named (known issues 619, 660 and 663).
- LmProc: no Z step for an image of one plane; the methods text names the time zone of the catalogue, snapshots and phases (known issues 617, 665, 667 and 668).
- LmProc `analyse`: planes that are not in the file are left out of every number, deconvolved images have no camera offset, `.oir` channels have all their lasers, and a tail fit beside a better model is `poor` (known issues 613 to 616 and 618).
- LmProc: more damaged or unfinished source files are found, and images whose source was left out are named (known issues 608 to 612 and 669).
- LmProc: channel names (`pH3`, `Durchlicht`), accents in rules, letters in `.lif` names and folders that share an output folder are read rightly or named (known issues 602, 604 to 607, 666).
- LmProc: an empty source folder, and an image that gives way to one of another disk, are named (known issues 674 and 676; UPGRADING, entry 449).
- LmProc `analyse`: planes that are missing, as a whole or in part, are left out for images of 1.4.2 and colour pictures, too (known issues 672 and 673; UPGRADING, entry 450), and scanned images have no camera offset (known issue 671; entry 451).
- LmProc: transmitted light in other languages, colours of converted images, accents in `session_containers` and years of the Buddhist calendar (known issues 678 to 681; UPGRADING, entry 452). Tests for these: `tests/lmproc/test_missing_planes_and_disks.py`.
- SEmProc: an empty source folder moves nothing, and tables saved as "CSV UTF-8" are read; vEmProc `session-read`: padding is no texture, and outlines can decide (known issues 675, 677 and 682; UPGRADING, entry 372).
- LmProc: a cancelled scan in a `.vsi` is named as an image that is not in the file (known issue 703; UPGRADING, entry 453), and the lasers of an `.oir` are matched with its channels by name (known issue 702, in trials of 1.5 only).
- LmProc: names, emission wavelengths and exposure times of the channels of a `.vsi` are read by the number of the channel, so that a channel without a name, or another order in the file, no longer moves them to other channels (known issue 707; UPGRADING, entry 454). New module `lmproc/vsi_channels.py`; tests in `tests/lmproc/test_vsi_channels.py`.
- LmProc `catalog`: a small colour image of a `.vsi` that has pixels of its own is converted and not taken for the preview (known issue 708; UPGRADING, entry 455).
- LmProc: a cut `.oib` or `.oif` and an empty file of any format are incomplete, so that the good image of the whole file stays in use (known issue 709; UPGRADING, entry 456).
- LmProc `convert`: when Bio-Formats fails on a tile of a `.vsi` in the way of known issue 601, the record of the image says that the file can be sound.
- LmProc `analyse`: an `.ims` made from a 12-bit `.lif`, and the reference image of an `.oif` or `.oib`, have the saturation value that the file states, 4095 and no longer 65535 (known issue 592; UPGRADING, entry 415).
- LmProc `analyse`: the second of two FLIM images of one name in a `.lif` has its own lifetimes, no longer those of the first (known issue 591; UPGRADING, entry 414).
- LmProc: the settings of matplotlib on the computer (`matplotlibrc`) change no figure any more (known issue 588).
- `python -m lmproc --version` prints the version, as the other two programs do ([issue 120](https://github.com/reillyperovich/ImProc/issues/120)). Test in `tests/lmproc/test_what_the_file_states.py`.
- The times of an Imaris time series are written into the OME-TIFF (known issue 457; UPGRADING, entry 412).
- A picture of a colour camera in an `.nd2` is one colour picture (known issue 456; UPGRADING, entry 411).
- The display colour that an `.ims`, `.lsm`, `.czi`, `.oir` or `.nd2` states is used for a channel whose name says nothing (UPGRADING, entry 410).
- Channels named `TD` are transmitted light, and `Alx568` is read as Alexa Fluor 568 (UPGRADING, entry 409).
- The date of a Nikon `.nd2` is read from the file (known issue 203; UPGRADING, entry 408). Tests of this and the next four in `tests/lmproc/test_what_the_file_states.py`.
- A change of `convert.on_pixel_size_mismatch` back to `refuse` withdraws the sizes that were accepted before (known issue 586; UPGRADING, entry 406).
- Output names of LmProc keep Latin letters with marks: `Größe` is `Groesse` (known issue 587; UPGRADING, entry 407).
- The environment of LmProc has liffile 2026.12.12 (known issues 166 and 177; UPGRADING, entry 405).
- vEmProc `session-read`: a session in which nothing shows the order of x and y ends as `NOT DECIDED`, exit code 1, and not with `ok` (UPGRADING, entry 369).
- LmProc `convert`: an image with planes whose data are damaged in the source file fails, and is not `ok` with a `WARNING` (UPGRADING, entry 404).
- LmProc `catalog`: two files with equal pixels and different pixel sizes are both converted, with a `WARNING`; one of them was left out (known issues 269 and 353; UPGRADING, entry 403).
- LmProc `analyse`: a lifetime is `poor` when a refused model fits the decay clearly better (known issue 438; UPGRADING, entry 402).
- `improc.provenance.embed_tiff` leaves an OME-TIFF that is cut short as it is (known issue 390). It wrote the record where the missing pixels
  belong, so that the file could be read again, with wrong pixels.
- The template of LmProc explains every key by a comment, as its document says; five had none of their own.
- **LmProc `verify`: the table names the blocks of an `.ims` that the file does not hold** (known issue 352, UPGRADING entry 232). For every format, a series now passes the second decoder only when each of its planes was compared or is counted among those that the file does not hold; no case is known in which this was not so.
- **LmProc `catalog`: a `.vsi` or `.oif` with the same pixel files as another one and another pixel size was left out without a word.** A `WARNING` gives both sizes now (known issue 353, UPGRADING entry 233).
- **LmProc `render`: a colour picture with signed samples was drawn at half its brightness** when its highest value needs 15 bits, or 7 bits for `int8` (known issue 335, UPGRADING entry 234).
- **LmProc `convert`: a good colour snapshot in a `.lif` was refused when its width leaves 3 after a division by 4** (known issue 355, UPGRADING entry 236).
- **LmProc `qa_full_run` and `analyse` did not notice that a table beside a figure, the saved metadata, a combined PDF or a source file was gone, empty or cut short** (known issue 333, UPGRADING entry 237).
- **LmProc `catalog`: one file name that is not UTF-8 text ended the whole step** (known issue 356, UPGRADING entry 238). The file is named, and the others are converted.
- **LmProc `analyse`: a PTU export that came or was replaced after the analysis was not noticed** (known issue 357, UPGRADING entry 241).
- **`lmproc.qc flim-flags`: the spread of the phasor could be that of earlier maps in the `.lif`** (known issue 119, UPGRADING entry 239).
- **`lmproc.qc avg-build` and `avg-summary` refuse when a thumbnail or a measurement is of an earlier image** (known issue 121, UPGRADING entry 240). They wrote a document that mixed the two, with the status `ok`.
- **LmProc `convert`: a divided `.czi` recording without one of its middle files is refused from its first file too** (known issue 358, UPGRADING entry 242).
- **LmProc `convert`: stacks of a `.lif` with filled-up rows, which Bio-Formats reads wrongly, are found by the second decoder** (known issue 359, UPGRADING entry 243).
- **LmProc `render`: names the images whose merged pictures show other channels or colours than before** (known issue 361, UPGRADING entry 245).
- **LmProc `analyse` says that `analysis.flim.fit.z_mode: per_z` does nothing** (known issue 364, UPGRADING entry 248). `docs/lmproc/WORKFLOW.md` also says that the label with the display range shortens names of more than 48 characters.
- **LmProc `convert`, `verify`: a compressed tile of a `.czi` or `.vsi` with a lost part is named as damaged**, also in a picture that is a page of the `.vsi`, and two tiles of an `.ets` file with the same bytes (known issue 365, UPGRADING entry 249).
- **LmProc `catalog` does not list a file as a duplicate of itself, and does not call a link a copy** (known issue 366, UPGRADING entry 300). Tests: `tests/lmproc/test_left_out.py`.
- **LmProc refuses a second run with the same `work_dir` while the first one works** (known issue 367, UPGRADING entry 301). Tests: `tests/lmproc/test_two_runs.py`.
- **`check_sources` names a link that it does not follow; the files behind it were left out without a word** (known issue 368, UPGRADING entry 302). Test in `tests/lmproc/test_complete.py`.
- **FLIM: pixels without photons are left out of the median of the per-pixel phasor; beside them it was pulled to (0, 0)** (known issue 369, UPGRADING entry 303). LmProc calculates this median itself now (`lmproc.flim.median_of_lit`): with an even number of pixels in the window that of phasorpy 0.7 can be too high. Tests: `tests/lmproc/test_flim.py`, `tests/lmproc/qc/test_failure_review_flim.py`.
- FLIM: one pixel without a number in the phasor maps of LAS X does not remove all per-pixel phasors any more (known issue 430, UPGRADING entry 303). Test in `tests/lmproc/test_flim.py`.
- FLIM: the rows `FlimAmplitude` of `<base>__flim_lasx_mapstats.csv` are weighted by photons and leave out dark pixels, as the document says (known issue 431, UPGRADING entry 304). Test in `tests/lmproc/test_flim.py`.
- `lmproc.qc avg-build`: the share of pixels above 10, 100 and 1000 is counted at these values, not at the nearest point of the drawn curve (known issue 433, UPGRADING entry 305). Test in `tests/lmproc/qc/test_averages_build.py`.
- `lmproc.qc consolidate` names the references without recorded laser lines; they were left out, and the text could say `all references` (known issue 434, UPGRADING entry 306). `avg-summary` counts by the new words. Test in `tests/lmproc/qc/test_rules.py`.
- LmProc `analyse`: an emission profile is not called comparable any more when the file does not state the excitation, or neither gain nor exposure time (known issue 435, UPGRADING entry 307). Test in `tests/lmproc/test_analysis.py`.
- `lmproc.qc flim-flags`: the pulse-resolved fit does not fail any more when `fit_window_ns` is set and LAS X stored a fit (known issue 432, UPGRADING entry 308). Test in `tests/lmproc/qc/test_failure_review_flim.py`.
- FLIM: a fit of two or three lifetimes whose amplitudes have no standard error is not valid any more (known issue 437, UPGRADING entry 309). Test in `tests/lmproc/test_flim.py`.
- FLIM: a `WARNING` names a decay for which a model that the validity rules refuse fits clearly better than the selected one (known issue 438, UPGRADING entry 309). Tests: `tests/lmproc/test_flim.py`, `tests/lmproc/test_published_promises_analysis.py`.
- SEmProc `catalog`: a stored field of view that gives pixels outside 1 pm to 1 mm is refused with `on_calibration_mismatch: field_width`, too (known issue 300; UPGRADING, entry 190).
- SEmProc `catalog`: `calibration_rel_diff` is the real difference where the magnification confirms the pixel size, not 0 (known issue 301; UPGRADING, entry 190).
- SEmProc: a step that is run alone stops when the last `catalog` did not finish (known issue 302), `convert` finds a `metadata_long.csv` that was cut short (303), and `render` and `analyse` name the source files that were replaced since `convert` (304; UPGRADING, entry 191).
- vEmProc: `mrc` and `truez` do not read the inventory of an earlier run after one that did not finish (known issue 305), one locked TIFF does not stop the export of `session-read` (306), a box that is no whole number of voxels is named (307), and `mrc` without an MRC file is `NOT VERIFIED` (308; UPGRADING, entry 192).
- SEmProc `convert`, `render`, `analyse`: OME-TIFFs, PNGs and histograms of an earlier run that are not made again are moved to `_superseded/` (known issue 206), and OME-TIFFs and PNGs are written under a temporary name first (UPGRADING, entry 193).
- SEmProc `catalog`: one file name that is not UTF-8 text does not stop the step (known issue 311), and a Hitachi pixel size with a decimal comma is read where the magnification fits (312; UPGRADING, entry 194).
- SEmProc `catalog`: a pixel size that contradicts the scale in the Hitachi picture is refused (new module `emproc/sem/drawn_scale.py`; known issue 313; UPGRADING, entry 195).
- SEmProc `convert`: a Hitachi text file or a Zeiss header that was changed after `catalog` is found, and the text file is part of the `conversion_id` (known issue 314; UPGRADING, entry 196).
- SEmProc: the pixel size of a SmartSEM header that writes it with too few digits, or without names, is read from the fourth unnamed value (known issues 315 and 316); the scale bar of upright pictures is not thicker than long, and wide, low pictures get a larger label (known issue 317; UPGRADING, entry 197).
- SEmProc `catalog`: the information bar of a float picture with grey values between 0 and 1 is found (known issue 253).
- SEmProc: a warning for a TIFF whose name has no TIFF ending (known issue 318).
- vEmProc `mrc`: `.rec`, `.st`, `.ali` and `.preali` files of IMOD are read, and the second pixel size of FEI1 and FEI2 extended headers is compared (known issues 320 and 321); `session-read`: a layout control that only chance decides is no failure (known issue 322; UPGRADING, entry 198).
- vEmProc: Dragonfly images of 16 bits and of 32-bit floats are read (known issue 323), and label images with voxels from 2^31 on (known issue 324; UPGRADING, entry 199).
- SEmProc `report`: `summary.md` names a step that did not finish in an earlier run (known issue 325). The Dragonfly export macro gives a TIFF its name when it is whole (known issue 326; UPGRADING, entry 200).
- vEmProc `session-read`: exported TIFFs of an earlier run are moved to `_superseded/` (known issue 329; UPGRADING, entry 202).
- vEmProc: objects of one grid that have different voxel sizes are named in a `WARNING` (known issue 370; UPGRADING, entry 250).
- vEmProc `mrc`, `truez`: 8-bit volumes whose header gives a minimum below 0 are read as signed (known issue 371; UPGRADING, entry 251).
- vEmProc: label images with label numbers above 32767 are read, and `morpho` measures sessions without a label image (known issues 373 and 374; UPGRADING, entry 253).
- vEmProc: the tables of `export-compare`, `session-read`, `traced`, `truez` and `morpho` list what was not compared (known issue 375; UPGRADING, entry 254).
- vEmProc `session-read`: an image with an intensity scale (slope and offset) of its own is named; the exported values are the stored ones, as before (known issue 376; UPGRADING, entry 255).
- vEmProc `truez`: slices whose bright pixels are clipped are named (known issue 377; UPGRADING, entry 256).
- SEmProc `analyse`: pixels that are clipped at another value than 0 or 255 are found, counted and left out of the noise value (known issue 378; UPGRADING, entry 257).
- SEmProc `catalog`: the scale that SmartSEM draws into the information bar of a Zeiss picture is measured; when it contradicts the pixel size, the size is refused (known issue 380; UPGRADING, entry 259).
- vEmProc `mrc`: a grid sampling of 1 on every axis with several sections, and X and Y that differ, are named in `voxel_size_note` (known issue 381; UPGRADING, entry 260).
- vEmProc: an index of a session that is no text, a sign of a damaged copy, is named; the documents say that the format has no checksum (known issue 382; UPGRADING, entry 261).
- vEmProc `session-read`: the label of every run of a label image is compared with the lists that the session keeps for each label (known issue 383; UPGRADING, entry 262).
- vEmProc `traced`: thick pieces with gaps between them are no longer called slices that a person drew (known issue 384; UPGRADING, entry 263).
- SEmProc: all digits in the histogram of 64-bit float pictures (known issue 385), and a warning for a SmartSEM picture with an ending other than `.tif` (386; UPGRADING, entry 264).
- SEmProc and vEmProc: a `<placeholder>` left as a name in a mapping is refused at the start (known issue 387); `settings_sha256` of SEmProc holds the default values (388; UPGRADING, entry 265).
- vEmProc `session-read`: a label with a name and without voxels has a row with 0 voxels (known issue 389; UPGRADING, entry 266).
- SEmProc `catalog`: an empty or damaged picture beside a text file of the microscope is called so; before, the message said that the format `.tif` is not supported.
- vEmProc `inventory` and `versions`: a file that several paths lead to is one copy (known issue 400; UPGRADING, entry 267).
- SEmProc `catalog`: a file that two sources hold, or that a link leads to, is no duplicate (known issue 401; UPGRADING, entry 268).
- vEmProc `versions`: two versions with one name and one size have two rows (known issue 402; UPGRADING, entry 269).
- SEmProc and vEmProc: a second run into the same `work_dir` is refused while the first one works (known issue 403; UPGRADING, entry 280).
- vEmProc: tables that were made from an earlier save of the session are named, and a session that is saved while a run reads it makes the run fail (known issue 404; UPGRADING, entry 281).
- SEmProc: a run without `report` names OME-TIFFs and pictures of an earlier run that hold another pixel size than the catalogue (known issue 405; UPGRADING, entry 282).
- SEmProc: very large pictures of 8 and 16 bits need about a tenth of the memory (known issue 406; UPGRADING, entry 283).
- SEmProc `analyse`: the stripe index of a constant picture is 0 (known issue 407; UPGRADING, entry 284); the limits of the stripe index, the sharpness and the noise value are documented.
- vEmProc `morpho`: column `touches_border`, and warnings for objects at the border and for objects too small for their surface area (known issues 409 and 410; UPGRADING, entry 285).
- vEmProc `mesh` writes nine digits, and `truez` the ratio that the prediction expects (known issue 408; UPGRADING, entry 286).
  Three numbers of `tests/emproc/fixed_numbers.csv` were stored with the fewer digits and are renewed; the measurement did not change.
- SEmProc: the methods text of Zeiss pictures names the averaging that took effect and an upper limit of the time per pixel, no longer a dwell time that is none (known issue 411; UPGRADING, entry 287).
- SEmProc: a probe current of exactly 200 nA in a SmartSEM header is no measured value and is left blank (known issue 412; UPGRADING, entry 288).
- SEmProc: 0 kV of a picture saved with the beam off, and the angle of a scan rotation that is off, are left blank (known issue 413; UPGRADING, entry 289).
- SEmProc: the methods text names the stage tilt of Hitachi pictures (known issue 414; UPGRADING, entry 290).
- SEmProc: the landing energy is given for tandem deceleration, too (known issue 415; UPGRADING, entry 291).
- SEmProc: a picture with colours in its data bar alone is read (known issue 416; UPGRADING, entry 292).
- SEmProc `catalog`: a `WARNING` for a picture file with a hole of zeros (known issue 417; UPGRADING, entry 293).
- vEmProc `mrc`: a `WARNING` for a voxel size that is the number of voxels (known issue 418; UPGRADING, entry 294).
- SEmProc: a Zeiss probe current below 1 pA is not given (known issue 419; UPGRADING, entry 295).
- SEmProc: the drawn scale is looked for in the data bar alone (known issue 420; UPGRADING, entry 296).
- vEmProc `session-index`: `session_index_classes.csv` counts the objects of the file, and no longer references to them (known issue 421; UPGRADING, entry 297).
- vEmProc `session-index` and `session-read`: a `WARNING` names a file that holds no image, ROI or multi-ROI (known issue 422; UPGRADING, entry 298).
- SEmProc: pictures with a text file of the form of the Hitachi HF5000 are left out with the true reason (known issue 423; UPGRADING, entry 299).
- SEmProc: the model of a Zeiss microscope is taken from `DP_SEM` where the serial number is blank (known issue 424; UPGRADING, entry 204).
- SEmProc: dates with German and French month names are read (known issue 425; UPGRADING, entry 205).
- SEmProc: dates of a Hitachi microscope that writes the day first are left blank, and no longer read with day and month exchanged (known issue 426; UPGRADING, entry 206).
- SEmProc: a `WARNING` and the methods text name Hitachi pictures taken with beam deceleration (known issue 427; UPGRADING, entry 207).
- SEmProc: a `WARNING` names Hitachi pictures whose text file holds a tilt compensation (known issue 428; UPGRADING, entry 208).
- `python -m improc verify` names each step of vEmProc and SEmProc that did not end well, and its exit code is then 1 (known issue 429; UPGRADING, entry 209).
- SEmProc: `render`, `analyse` and `report` name the micrographs that `convert` has not seen, exit code 1 (known issue 463; UPGRADING, entry 320).
- SEmProc `catalog`: a `WARNING` when the text files of byte-identical copies differ, for example in the sample (known issue 465; UPGRADING, entry 321).
- SEmProc `report`: an error when the pictures, the measured values or the OME-TIFFs were made with another data bar or another text file than the catalogue has now (known issue 464; UPGRADING, entry 322).
- SEmProc: the methods text and `summary.md` name pictures that were stored as JPEG, also inside a TIFF (known issue 466; UPGRADING, entry 323).
- SEmProc `catalog`: a `WARNING` for a TIFF that is marked as turned or mirrored (known issue 468; UPGRADING, entry 324).
- SEmProc `catalog`: every kind of picture that is left out or looks damaged is named on the screen (known issue 467; UPGRADING, entry 325).
- vEmProc `export-compare` compares the names of the labels, too (known issue 469; UPGRADING, entry 326).
- vEmProc names an image or a region without data in sessions of the newer form, too (known issue 470; UPGRADING, entry 327).
- vEmProc `mrc`: a `WARNING` for a file that holds a stack of volumes (known issue 471; UPGRADING, entry 328).
- vEmProc: the Dragonfly macro writes a file again when the object has changed and keeps the counts of the run before; `export-compare` compares the voxel size inside the TIFF (known issue 484; UPGRADING, entry 329).
- vEmProc `traced`: label images on one slice, or on slices of which no two touch, are listed (known issue 485; UPGRADING, entry 330).
- vEmProc `truez`: Windows paths are taken apart on every system, and a slice spacing that is one step short is named (known issue 486; UPGRADING, entry 331).
- vEmProc `mrc`: size and date in the table are those of the file that was read, and an inventory that is older than the files is named (known issue 487; UPGRADING, entry 332).
- SEmProc: the steps after `catalog` refuse a catalogue that was made with other settings or by a version before 1.5; the settings stand in the new table `catalog/settings.csv` (known issue 490; UPGRADING, entry 333).
- SEmProc: the methods text names copies in a folder with other pictures and the number of different pictures; it counts tilted pictures without a pixel size and names beam deceleration without a landing energy (known issue 492; UPGRADING, entry 334).
- SEmProc: pictures and rows of an earlier run that a step passed over in silence are named (known issue 494; UPGRADING, entry 335).
- vEmProc, Dragonfly macro: the TIFF that holds an object under a former name is moved to `_superseded/`, and TIFFs of no object of the run are named in the log (known issue 497; UPGRADING, entry 336).
- vEmProc `session-read` and `versions`: build numbers of five digits are read whole (known issue 498; UPGRADING, entry 337).
- vEmProc `morpho`: the warnings on cut objects, small objects and flat voxels cover classes above `max_objects` and all regions (known issue 499; UPGRADING, entry 338).
- vEmProc: the count of unchanged outlines of `traced`, the line "unique by name+size" of `inventory` and the note of `mrc` for `.mrcs` stacks are corrected; `provenance --explain` names `step_status` (known issue 501; UPGRADING, entry 339).
- SEmProc: `catalog` and `report` name the micrographs that `convert/conversion.csv` lists under a former file name (known issue 504; UPGRADING, entry 360).
- SEmProc, vEmProc: a step that is refused at once leaves no mark in its folder, and settings that are only written in another way are the same (known issue 505; UPGRADING, entry 361).
- vEmProc, Dragonfly macro: `export_manifest.csv` keeps the rows of an export in parts, and is read with thousands of labels (known issue 506; UPGRADING, entry 362).
- vEmProc `session-read`: the layout control of regions measures what chance gives in the image, and names the image (known issue 507; UPGRADING, entry 363).
- SEmProc: pairs with copies, vacuum settings of tabletop microscopes, two sentences of the methods text, and the verdict of `calibration_agreement` are corrected (known issue 508; UPGRADING, entry 364).
- vEmProc: `versions` does not call files copies that it could not read, and `inventory` fails for them (known issue 540; UPGRADING, entry 365).
- vEmProc `session-read`: bright or dark edges, shading and scan lines neither fail a right session nor hide a wrong order of x and y (known issue 541; UPGRADING, entry 366).
- SEmProc: `report` refuses files of two versions, counts pictures that were left out, and `catalog` prefers the copy with the right text file (known issue 542; UPGRADING, entry 367).
- SEmProc: the methods text names pictures without a text file and the version of the catalogue; vEmProc: `session-read` warns when no region decided the order of x and y (known issue 544; UPGRADING, entry 368).
- vEmProc `traced`: a `WARNING` says when no object could test the slice-shape detector (known issue 379; UPGRADING, entry 258). `traced` and `morpho` paint a region into its own box, not into the whole grid, with identical tables: 88 regions of a public session of 4.1e8 voxels take 10 s in place of 148 s, and 83 take 11 s in place of 141 s.
- vEmProc `session-read`: less time and memory with identical tables (a public session with 8,626 labels: 40 s in place of 127 s, 8.5 GiB in place of 12.0).
- vEmProc `morpho`: label images with many labels are measured much faster, with identical numbers (671 labels of a public image of 9.8e8 voxels: 11 s in place of 497 s).
- SEmProc `catalog`, `report`: micrographs taken with the tilt correction of the microscope are named, because one pixel size does not hold for X and Y then (known issue 372; UPGRADING, entry 252).
- LmProc: a `.lif` image whose name holds a letter beyond Latin-1 (a typographic apostrophe, a Greek letter) has the channel names, colours, spectral windows and lifetimes that the file states; its channels were grey and without names (known issue 439, UPGRADING entry 310). Tests in `tests/lmproc/test_lif_channels.py`.
- LmProc `analyse`: texts in the figures no longer cover each other, and two channels of one colour can be told apart in the profiles (known issue 441, UPGRADING entry 312). Test in `tests/lmproc/test_analysis.py`.
- LmProc `analyse`: detection bands and laser lines that ImProc did not read are no longer called absent from the file (known issue 442, UPGRADING entry 313). Tests in `tests/lmproc/test_analysis.py` and `test_lif_channels.py`.
- LmProc `convert`: the exposure times of `.nd2` images are those that the file records for each channel (known issue 451, UPGRADING entry 314). Tests in `tests/lmproc/test_plane_times.py`.
- LmProc `report`: the methods text says how colours were chosen and how many images have no date (known issue 454), counts only PNGs that are there (known issue 460), and `metadata_corrections.csv` names the folder (known issue 461). UPGRADING entry 315. Tests in `tests/lmproc/test_methods_text.py`.
- LmProc `convert`: a `.lif` image whose block of pixels is shorter than its sizes need is refused. Before, its rest held pixels of the next image and the second reader agreed (known issue 450). UPGRADING entry 316. Tests in `tests/lmproc/test_second_decoder.py`.
- LmProc `catalog`: of two files with the same pixels and other channel names, dyes or colours, the one that is left out is named with the difference (known issue 452). UPGRADING entry 317. Tests in `tests/lmproc/test_catalog_formats.py`.
- LmProc `analyse`, FLIM: a PTU export that is there and cannot be read is named, is tried again when `ptufile` was installed since then, and is read when photons lie in one bin more than the laser period holds (known issue 458). A decay without a valid model is not called `selected` any more (known issue 459). UPGRADING entry 318. Tests in `tests/lmproc/test_flim.py`.
- LmProc `convert`: a `WARNING` when an image is replaced by that of another source file with the same output name, as two runs with one `output_root` can do (known issue 462). Test in `tests/lmproc/test_source_state.py`.
- LmProc `convert`: a `WARNING` names the Z stacks whose distance between planes is not confirmed by the second reading of the file, for example because the file states two (known issue 453). Test in `tests/lmproc/test_pixel_size_corrections.py`.
- LmProc `catalog`: `converted_copy` in `missing_pixel_data.csv` was any converted file of the same name, so that a lost recording looked safe; it is one with the same content now, and a `WARNING` names the files without pixels that have no copy (known issue 474). Test in `tests/lmproc/test_catalog_rules.py`.
- LmProc `analyse`: the excitation lines of a `.czi` were the best wavelengths of the dyes; they are those of the lasers or the lamp now (known issue 475; UPGRADING, entry 341). Test in `tests/lmproc/test_analysis.py`.
- LmProc `analyse`, FLIM: the standard errors were too small, or missing, when the fitted background was near 0 (known issue 443; UPGRADING, entry 342). Test in `tests/lmproc/test_flim.py`.
- LmProc `analyse`, FLIM: with `fit_window_ns` the phasor of the summed decay was taken from the window alone, which gives wrong apparent lifetimes; it is that of the whole decay now (known issue 444; UPGRADING, entry 343). Test in `tests/lmproc/test_flim.py`.
- LmProc `qa_full_run`: where every FLIM model was refused, `flim_fit_summary.csv` said that there is no decay histogram; it gives the real reason (known issue 445). Test in `tests/lmproc/test_qa_no_flim.py`.
- LmProc `analyse`: an image without a saturation value had 0 saturated voxels; the cells are empty (known issue 446; UPGRADING, entry 344). Test in `tests/lmproc/test_analysis.py`.
- LmProc `catalog`, `.lif`: a dye that the colour table does not know was recorded as `no-dye` (known issue 447; UPGRADING, entry 345). Test in `tests/lmproc/test_lmproc.py`.
- LmProc `convert`: a line of the log said that the pictures of an output that is moved to `_superseded/` stay in place; they are moved, too (known issue 448). Test in `tests/lmproc/test_source_state.py`.
- LmProc `get_bioformats`: `--to` refuses a folder inside the repository, as README.md says (known issue 449; UPGRADING, entry 346). Test in `tests/lmproc/test_get_bioformats.py`.
- LmProc: an image whose `.proj.npz` was deleted is converted again; before, `render` failed for it each time (known issue 530; UPGRADING, entry 347). Test in `tests/lmproc/test_pictures_of_failed_images.py`.
- LmProc: a lifetime about as long as the laser period, with few photons, is no longer fitted to a noise step far from the pulse (known issue 531; UPGRADING, entry 348). Test in `tests/lmproc/test_flim.py`.
- LmProc `analyse`: figures and tables of a setting that was changed from or to `null`, such as the fit window, are named in the `WARNING` (known issue 568). Test in `tests/lmproc/test_config_values.py`.
- LmProc: the excitation wavelength of an `.oir` channel is its laser; it was the first edge of the detection band (known issue 560). The lasers in the OME-XML of an `.lsm` have the wavelength of their names, and a channel of an `.oib` or `.oif` refers to no laser of another wavelength (known issue 561; UPGRADING, entry 390). Tests in `tests/lmproc/test_light_sources.py`.
- LmProc `convert`: each tile of a `.lif` tile scan has its own date and times, and no longer those of the first tile (known issue 566; UPGRADING, entry 395).
- LmProc `convert`: the time between two time points of a `.lif` time series (`TimeIncrement`) is the one that passed, not the one that was set (known issue 567; UPGRADING, entry 395).
- LmProc `analyse`: **the frames of a PTU export are added before the mask of the photons is applied.** Each frame was compared with it, so dim pixels were missing in the fit (known issue 563; UPGRADING, entry 392).
- LmProc `analyse`: no mean lifetime is derived from the start values of a LAS X fit that was never made (known issue 564; UPGRADING, entry 393).
- LmProc `analyse` names the places of a mosaic that no tile covers, which the statistics count as measured (known issue 562; UPGRADING, entry 391).
- LmProc `analyse`: a wavelength scan of a `.lif` no longer has the detection band of one of its steps (known issue 565; UPGRADING, entry 394).
- LmProc `analyse` makes the tables of `.czi` and `.oir` images again whose excitation line an earlier version took from the OME metadata (known issue 569; UPGRADING, entry 396).
- LmProc `convert`: the objective in the OME-TIFF of a `.vsi` is no longer the name of a mirror or filter (known issue 571; UPGRADING, entry 397).
- LmProc `catalog`: when a `.czi` cannot be read, the next copy with the same content is converted in its place (known issue 573; UPGRADING, entry 398).
- LmProc `render` says when an image of a display group is in another folder now, and that its pictures are not on the range of the group (known issue 570; UPGRADING, entry 100).
- LmProc `catalog` names recordings whose first file is missing, and source files whose path is too long for Windows; both were passed over (known issue 572; UPGRADING, entry 399).
- LmProc `convert` starts at most 31 worker processes on Windows; with 32 or more no file was converted (known issue 532).
- LmProc: an `.oif` or `.oib` channel has no excitation line of a laser that was off (known issue 593; UPGRADING, entry 400).
- LmProc `analyse` shows no single laser line for an excitation scan of a `.lif` (known issue 594).
- LmProc `analyse`: a PTU export with another number of channels than the acquisition has detectors is not used; lifetimes could stand under the wrong detector (known issue 595; UPGRADING, entry 401).
- `lmproc.tools.qa_full_run` names each FLIM channel without a valid model (known issue 596).

## 1.4.2 - 2026-12-31

No pixel size, scale bar, measured value or file name differs from 1.4.1. Images are made again only in an archive of 1.2.0 or earlier (known issue 267), and one can be added for a long `.oir` (known issue 265). A `.czi` or `.lsm` that lost bytes among its pixels is refused (known issue 336).

### Added
- Zenodo DOI of version 1.4.1, [10.5281/zenodo.25694278](https://doi.org/10.5281/zenodo.25694278), listed under `identifiers` in
  `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- `tools/compare_intensity_metrics.py`: compares the numbers of `lmproc.qc intensity-metrics` with those of an earlier version on random images.
- LmProc `catalog`: a `WARNING` for two files with the same pixels and different pixel sizes, of which one is converted (known issue 269; UPGRADING, entry 168).
- LmProc: a `WARNING` in `run.log` for a source file that is there and cannot be read, for a conversion record or a run manifest that cannot be read, and for PNGs of an earlier run that cannot be read (known issues 260 and 262; UPGRADING, entry 161).
- LmProc `catalog`: a `WARNING` for images that are filed under the name of another session folder, because it is the only one named for the day on which they were recorded (known issue 473; UPGRADING, entry 211).
- vEmProc `session-index`: a `WARNING` when the box of an object is no whole number of voxels (known issue 268; UPGRADING, entry 166).
- SEmProc: `summary.md` lists the steps that ended with `FAILED`; `METHODS_sem.md` names folders of copies and a tilted stage, and the methods text of LmProc the number of images whose source file was not checked for completeness (known issues 264 and 266; UPGRADING, entries 164 and 165).

### Changed
- `lmproc.qc intensity-metrics` reads one plane at a time and finds the exact median by counting: 0.23 to 0.30 GB for an image that took 3.1 to 6.4 GB, with the same numbers (known issue 259; UPGRADING, entry 160). It names an image that can need more
  than 1 GB before it reads it.
- LmProc: wrong or missing words in messages, and exit code 2 in place of a traceback for `python -m lmproc.tools.crosscheck_lif` without Java (known issue 263; UPGRADING, entry 163).
- The configuration template says that `deconvolved_suffixes` is required, and `[]` where there are none.
- `publish.yml`: the job that builds and tests a release gets Bio-Formats and Java from `environment-lmproc.yml`, so that the tests that
  need them run, and the same job runs in the pull request of a release, without an upload.

### Fixed
- LmProc `convert`: a `.czi` or `.lsm` that had lost some bytes in the middle of its pixels could be converted with shifted pixels and the status `ok`. It is refused as incomplete (known issue 336; UPGRADING, entry 210).
- LmProc `catalog`: a long `.oir` could be taken for the copy of an incomplete one, because the files in which it goes on (`<name>_00001`) were not compared (known issue 265; UPGRADING, entry 169).
- LmProc `convert`: the first run over an archive of 1.2.0 or earlier took images as done that the next run made again, because their times, projections, names or pixels can be wrong (known issue 267; UPGRADING, entry 167).
- LmProc `catalog`: copies are found although `content_hashes.csv` cannot be written (known issue 261; UPGRADING, entry 162). One that cannot be read at all still stops a run over a finished output folder.
- SEmProc: `errors.csv` is written before the other tables of a step and names every file that must not be used (known issue 264; UPGRADING, entry 164).
- KNOWN_ISSUES 256 says what 1.4.0 did with two or more jobs.

## 1.4.1 - 2026-12-27

### Added
- Zenodo DOI of version 1.4.0, [10.5281/zenodo.25667065](https://doi.org/10.5281/zenodo.25667065), listed under `identifiers` in
  `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- **LmProc: the pixel size of every Zeiss `.czi` image is compared with the one that the file states** (UPGRADING, entry 76; new module
  `lmproc/czi_pixel_size.py`), in `convert` and in `python -m lmproc verify`. In 119 images of 80 public files all are equal after the
  corrections below.
- **LmProc: the pixel size of every `.lsm`, `.oif`, `.oib` and `.oir` image is compared with the one that the file states** (known issue 5; UPGRADING,
  entry 89; new modules `lmproc/lsm_pixel_size.py`, `oif_pixel_size.py` and `oir_pixel_size.py`). In 584 images of 570 public files every size that the file
  states is equal, in X (584), Y (577) and Z (36), so their scale bars were right in the earlier releases too.
- **LmProc: the pixel size of every `.nd2` and `.vsi` image is compared, too** (known issues 146 and 147; UPGRADING, entries 87 and 88; new modules `lmproc/nd2_pixel_size.py` and
  `vsi_pixel_size.py`), and the Z step of a `.lif`.
- **LmProc says of every scale bar whether a second reading of the file confirmed it** (UPGRADING, entry 78): in `run.log`, in the PNG text `PixelSize_check` and in the new columns `pixel_size_x_check` and
  `pixel_size_x_note`. Images of exactly 1 µm per pixel are named, because programs also write this number when they know no size.
- LmProc: where the width and the height of the pixels differ by more than 1 %, the label of its scale bar reads "5 µm (X)", because the bar holds along X only, and `run.log` names these images.
- LmProc: `run.log` names the images of an earlier version that the catalogue no longer holds, because their source file is gone: nothing compared their pixel size (UPGRADING, entry 78).
- **Tests that measure every kind of scale bar of LmProc in the pixels of the finished pictures** (`tests/lmproc/test_drawn_bars.py`): PNGs, figures, combined PDF, contact sheets and averages.
- Tests that measure the drawn scale bar in finished SEmProc pictures and read its label (`tests/emproc/sem/test_drawn_bars.py`).
- `lmproc.qc avg-build`: the averaged documents and their tables give the lowest and the highest value of a group and of its references, as the method document says (known issue 179; UPGRADING, entry 114). They also give the instrument
  that table 04 names.
- `lmproc.qc consolidate` names every image that was scored by eye in another channel than the one that its flag rests on, in a `WARNING` and in the column `visual_basis` (known issue 178; UPGRADING, entry 114). A derived image that takes over such a score says so in the same column. The cover of the averaged documents and the summary name these images too.
- `lmproc.qc consolidate` says when the stored key of round 1 shows that the scorer could tell references and other images apart by the middle panel (known issue 178; UPGRADING, entry 114).
- Tests of the blinded sheets and of the averaged documents for a label that is not green, for transmitted light, for several expected channels and for few scores (`tests/lmproc/qc/test_review_and_averages.py`).
- `lmproc.qc validate` names more: images with an empty date, session, organism, family or treatment, a reference that is named twice or beside a copy of it, an image that is not counted and has no `parent_item`, and a word in `em_class` that is no fluorescence class, `transmitted` or `none` (known issues 180 and 181; UPGRADING, entry 115).
- `lmproc.qc flim-flags`: the column `ph_px_planes` says over how many planes the per-pixel phasor of an image was taken (known issue 182; UPGRADING, entry 116).
- Tests of the tables that a person fills in, of the counts and of the refused steps (`tests/lmproc/qc/test_tables_and_counts.py`), and further tests of the lifetime flags.
- LmProc: new module `lmproc/config_values.py`, which checks the values, the words and the list entries of a configuration before a run starts (known issue 183; UPGRADING, entry 117).
- **LmProc `convert` names the images of a `.lif`, `.nd2` or `.ims` that no second decoder compared**, in a `WARNING` for each reason, also those of earlier runs (known issue 184; UPGRADING, entry 117). The exit code does not change.
- LmProc `report`: `summary.json` has `display_ranges_of_pngs`, `zlib_levels_of_conversions`, `analysis_of_series_converted_ok` and `pngs_without_scale_bar_switched_off`.
- vEmProc `session-read`: every TIFF written with `export_titles` is read back with two readers, tifffile and Pillow, and compared voxel for voxel (known issue 187; UPGRADING, entry 119).
- SEmProc `convert`: every OME-TIFF is read back with a second reader, Pillow, too: column `pixel_sha256_readback_2` in the table of the conversion (known issue 188; UPGRADING, entry 120).
- The manifest of every step holds `settings_sha256`, the hash of all settings of the run (known issue 189; UPGRADING, entry 120).
- vEmProc: all tables of the steps that read a session say which session they describe (`tag`, `source_session`; known issue 187; UPGRADING, entry 119).
- vEmProc `mrc`: the column `zero_slices_at_end` and a `WARNING` name a volume that ends in slices of zeros, as a copy does that was stopped after its full size was reserved (known issue 187; UPGRADING, entry 119).
- Tests of what vEmProc must not leave out (`tests/emproc/vem/test_nothing_left_out.py`).
- LmProc `report`: the methods text and `summary.json` (`pixel_size_x_of_series_converted_ok`) say how many pixel sizes a second reading of the file confirmed, how many were replaced, and how many rest on Bio-Formats alone.
- A test that every known issue and every UPGRADING entry that the code or a document names is there (`tests/tools/test_numbers_in_texts.py`).
- vEmProc: `session_tags.csv` in the folder of each step that reads a session: which tag belongs to which session file (known issue 187; UPGRADING, entry 136).
- The unit tests run on macOS with Apple silicon at every change, too, and the timed installation and the quick start when their files change (README, "Systems and versions tested"). A `.czi` that is stored with JPEG XR is not converted there (known issue 235).

### Changed
- The citation request in `README.md` "How to cite", `NOTICE` and `CITATION.cff` speaks of a coming preprint in place of a manuscript, and
  the invitation to consider co-authorship also covers work whose figures were made with ImProc only. Both stay requests, not
  licence conditions.
- LmProc: `render`, `analyse` or `report` without a catalogue end with one line that says what to run first, and not with a Python error; an empty list in `render.scale_bar.allowed_mantissas`, which removed every scale bar, is refused.
- LmProc: a merge in `render.merges` can hold `TL` beside colours (`[green, TL]`); it was never made, and `png_skipped.csv` said that there is no such channel. `render.max_png_px`, the colours of the scale bar and `font_path` are checked before the run.
- SEmProc: `convert`, `render`, `analyse` and `report` refuse a catalogue of a version before 1.4.1 (UPGRADING, entry 135).
- vEmProc: a tag that belongs to another session file is refused, and the tags of the configuration are checked as `--tag` is (UPGRADING, entry 136).
- vEmProc: an empty `inventory.roots` or `versions.roots` is an error of the configuration (UPGRADING, entry 139).

### Fixed
- **LmProc: PALM images in Zeiss `.czi` files had a pixel size and a scale bar that were too large**, 10 times in one public file and 2.4 times in two
  others (known issue 128; UPGRADING, entry 76). Also in all earlier releases. `convert` names such images of an earlier version, and gives the
  command that makes them again.
- **LmProc: the photos of the label and of the whole slide in Zeiss `.czi` files had the pixel size and the scale bar of the scan.** They have none now
  (known issue 127; UPGRADING, entry 76). Also in all earlier releases.
- **LmProc: a line scan in an `.oif`, `.oib` or `.lsm` had a pixel size in Y, although its rows are times**, and an image of one plane had a distance between
  planes that the file does not state (1 µm in an `.oif` or `.oib`, 10⁻¹³ µm in an `.lsm`). They have none now (known issue 148; UPGRADING, entry 89).
  Also in all earlier releases. The scale bar goes by X, and was right.
- **LmProc: the scale bar of flat, narrow and very small images could lie outside the picture, or its label could be cut, so that "0.5 µm" read "5 µm"** (known issue 129; UPGRADING, entry 77). Also in all earlier
  releases. Bar and label are always wholly in the picture now, the bar is counted after it is drawn, and an image without room for it is listed with the reason.
- **LmProc `analyse`: the scale bar of FLIM maps that LAS X calculated with binning was too long**, 2 times in 29 of 77 FLIM images of five public files (known issue 149; UPGRADING, entry 90). Also in all
  earlier releases.
- LmProc: the label of a scale bar was rounded to whole micrometres with other `allowed_mantissas` (2.5 µm read "2 µm"; known issue 130; UPGRADING, entry 77).
- **`lmproc.qc`: scale bars of the contact sheets were one pixel too long, images that are not square were squeezed**, and a pixel size in table 01 was not compared with the OME-TIFF (known issue 131; UPGRADING,
  entry 77).
- **LmProc: images that an earlier version converted with a wrong pixel size are found and made again** (UPGRADING, entry 78). One whose source file is gone gets the status `WRONG_PIXEL_SIZE`, and the exit code is 1.
- **LmProc: a pixel size and a scale bar where the file states no length**: Leica snapshots and the rows of line scans (known issue 132), and the resolution of a screen, 72 or 96 dots per inch (known issue 133). They have none
  now, with the reason. Also in all earlier releases.
- **LmProc: images of a `.vsi` with a missing stack folder got the width, the height and the pixel size of another image.** Such a file is refused, and
  an image whose folder holds the pixels of another one gets no pixel size (known issue 146; UPGRADING, entry 87). Also in all earlier releases.
- **LmProc: an `.nd2` of which Bio-Formats gives other numbers of planes, time points, positions or colour values than the file holds is refused.** 1.2.0 to 1.4.0 wrote mixed or striped images with the status `ok` (known issue 176; UPGRADING, entry 113).
  Images of these versions are found and not accepted. In a recording that was stopped before its end, the loops inside the outermost one are compared too. Time points that Bio-Formats gives as images of their own are compared
  with the file now, and `second_decoder_reason` names the time point.
- **LmProc: the step in Z of an `.nd2` is read from the file where Bio-Formats leaves it out**, and `pixel_size_x_note` says how far the pixel size of an `.ims` is known, because Imaris writes six digits only (known issues 147 and 151). A `WARNING` names
  the images whose pixel size is not known to 1 %, and those of an `.ims` that names no unit for its lengths, where micrometres are assumed.
- **A size that rests on one reading of the file is never called confirmed.** `run.log` and the PNGs said "confirmed by a second reading" for `.vsi` images whose size Bio-Formats leaves out and ImProc reads itself. `qa_full_run`, `verify`
  and `render` alone name every image whose size nothing confirmed, and `qa_full_run` names a PNG that is gone (known issue 141; UPGRADING, entry 86).
- LmProc `convert`: the pictures of an image that is not accepted go to `_superseded/` before the new conversion, so that none with a wrong scale bar stays when that fails (known issue 150; UPGRADING, entry 91).
- **LmProc draws no scale bar by a catalogue of 1.4.0 or before** (UPGRADING, entry 122): `render`, `analyse` and `report` without `catalog` stop with exit code 1 until `catalog` and `convert` have run once over such an output. New
  column `catalog_version` in `catalog_series.csv`.
- LmProc: a warning on a wrong pixel size names the axis. Where only Y or Z was wrong, as in a line scan, the scale bar was right.
- **LmProc: an `.nd2` image that was never calibrated got 1 µm per pixel and a scale bar** (known issue 147; UPGRADING, entry 88). Also in all earlier releases.
- **LmProc: an `.nd2` that also holds a former calibration got that one in X.** In one of 836 public files the scale bar was 1.5 times too long. The valid size is put in (known issue 147; UPGRADING, entry 88; new
  module `lmproc/pixel_size_corrections.py`). Also in all earlier releases.
- **LmProc: three pixel sizes of Imaris `.ims`** (new module `lmproc/pixel_size_corrections.py`), also in all earlier releases: the distance between the planes of a stack of Andor Fusion, too small by one part in the number of
  planes (known issue 155; UPGRADING, entry 95); smaller resolution levels, up to 1.5 % too large in X and Y (known issue 156; entry 96); and 1 µm on every axis with a scale bar, where the file only states its number of pixels as its
  length. The last have no size now (known issue 158; entry 98).
- LmProc: the pixel size of an `.ims` may no longer differ by up to 5 % from the one that the file states (tolerance 10⁻⁶; UPGRADING, entry 96). An `.ims` that Imaris made from a Zeiss `.lsm` gets its size with all digits.
- **LmProc: values below 0 were drawn as 0 in the PNGs and in the image panels of `analyse`**, and the recorded display range was wrong, in signed and floating-point images; one pixel without a number (NaN) made the PNG black and stopped
  `analyse` (known issue 137; UPGRADING, entry 82). Also in all earlier releases. The OME-TIFFs and the measured numbers were right.
- **LmProc: the PNG of a colour-camera image of 12, 14 or 16 bits was cut at the grey value 255**, so nearly all of it was white, with the status `ok` (known issue 138; UPGRADING, entry 83). Also in all earlier releases. The OME-TIFFs were
  right.
- LmProc `render`: `label_display_range: true` no longer ends with an error at a colour-camera image.
- **LmProc `analyse`: the image panel of an intensity figure without a scale bar was in false colours under the title "linear greyscale"** (known issue 139; UPGRADING, entry 84). Also in all earlier releases.
- **`improc verify` said OK after a table was changed, when the name of the image or of its folder contained `_log_`**, or ended in `_log` (known issue 140; UPGRADING, entry 85). In 1.2.0 to 1.4.0.
- LmProc `analyse`: with several raw FLIM images in one series, the files of the last one replaced those of the others (known issue 153; UPGRADING, entry 93).
- LmProc: the pictures, figures and the combined PDF of an earlier conversion are moved to `_superseded/` together with its OME-TIFF (known issue 150; UPGRADING, entry 91).
- LmProc `render`: a snapshot in colour in a `.lif` gets its picture; the step ended with an error at it.
- **LmProc: the time between the time points of an `.oif`, `.oib` or `.lsm` was not the time that passed** (`TimeIncrement` in the OME-TIFF; known issue 152; UPGRADING, entry
  92; new module `lmproc/plane_times.py`): 1 % too long for 100 time points of an `.oib`, 4 to 5 % too short in five public `.lsm`, and 1 s in images with one time point. It is now the mean of the times
  between the planes. The time courses of `analyse` were right, and so was the time of each plane, except in images of the reference scan of an `.oif` or `.oib`, whose planes were numbered 0 s, 1 s, 2 s; they have no times now.
- **LmProc: the times of the planes of an `.oir` time series are those of the microscope** (known issue 105; UPGRADING, entry 110). When the microscope waited between the scans, `DeltaT` in the OME-TIFF and the time axis of the time courses of
  `analyse` were too short, by any factor. All planes of a time point have the time at which it began. Also in all earlier releases.
- **LmProc: the exposure times of a Zeiss `.czi` are those that the file records for each channel** (known issues 93 and 104; UPGRADING, entry 110). They were 1000 times too long, and could be those of another channel. Where the file does not
  record one time for the channel, or Bio-Formats gives none, there is none. Also in all earlier releases.
- **LmProc: a Zeiss `.czi` of which Bio-Formats gives black, empty, incomplete, cut, moved or exchanged images is refused** (known issues 110 and 174; UPGRADING, entry 111). The place that Bio-Formats gives to each block of the file is compared with the file's own list of
  blocks (new module `lmproc/czi_planes.py`). Three of 891 public files are concerned: a line scan over Z and time, a slide scan of which the file holds smaller copies only, and raw data of an ApoTome, of which one of three exposures was shown. Also in all earlier releases.
- **LmProc says when a channel of a `.czi` mosaic lies some pixels beside the others** (known issue 207; UPGRADING, entry 111), in `run.log`, `conversion_log.csv`, the record of the image and the methods text. Two of 891 public files are so, by 3 pixels. Also in all
  earlier releases, without a message.
- **SEmProc compares every pixel size with a second value of the file**, names those that nothing confirms, and gives no size and no scale bar where a file contradicts itself or was cropped or resized after it was saved (known issues
  134 and 135; UPGRADING, entry 80). Earlier releases drew a wrong bar for such edited files, with the status `ok`. On 816 public micrographs 789 sizes are confirmed, and all but two are those of 1.4.0.
- **LmProc took a source file that had been replaced under its name for the earlier one when `source_hashes.csv` could not be written**, for example because it was open in Excel: new pictures showed the earlier image, with its scale bar and without a message (known issue 256; UPGRADING, entry 158). Also in 1.3.1 and 1.4.0.
- **LmProc: a `.vsi` that holds several pictures in itself and has no `.ets` file gave one image of different pictures, or not all of them**, with the status `ok`. It is refused now, or left out as before when Bio-Formats gives small colour pictures only (known issue 258; UPGRADING, entry 159). Also in all earlier releases.
- **SEmProc drew the old scale bar in new pictures when a table of `catalog` could not be written**, for example because it was open in Excel: the later steps used the tables of the run before. They do not start now (known issue 255; UPGRADING, entry 157). Also in all earlier releases.
- SEmProc: the model and the serial number of older Zeiss instruments were split at the wrong place in the tables and in the methods paragraph (known issue 172; UPGRADING, entry 80).
- **LmProc: tile scans and wavelength scans in a Leica `.lif` are compared with the second decoder** (known issues 159 and 160; UPGRADING, entry 99). They were left out, and Bio-Formats 8.0.0 gives wrong pixels for tiles whose width is no
  multiple of 4 pixels and for colour tiles that are stored red first, and puts the planes of a wavelength scan at several Z positions in wrong places when it is stored wavelength by wavelength. Such images fail now. Also in 1.2.0 to 1.4.0, and
  in the earlier releases, which had no second decoder. No image of 623 public `.lif` files is concerned.
- LmProc: of several images with the same name in one `.lif`, none gets the channel names, colours or laser windows of another one any more, and none is left out as its duplicate (known issue 166; UPGRADING, entry 99). Their channels have no name. No
  image of 11,941 in public files is concerned.
- LmProc: line scans over time in a `.lif` are no longer refused.
- SEmProc: a micrograph stored as WhiteIsZero, or with a colour table that runs from light to dark, came out as its negative, without a message (known issue 165; UPGRADING, entry 104). It is a failed item now, with the reason. Files of SmartSEM with
  their usual grey table are not concerned.
- **vEmProc: a region (ROI) of Dragonfly on a grid of more than 2³² voxels lost voxels**, because a second record of the file was not read (known issue 173; UPGRADING, entry 81). In a public example 0.12 % of a region were missing; a region that lies
  wholly above the limit was empty. Also in all earlier releases.
- **vEmProc names voxel sizes that are none** (zero, below zero, not a number, or the 1 Å that programs write when they know no size), compares the two sizes that a Dragonfly object holds, and refuses what contradicts itself (known issue 136;
  UPGRADING, entry 81). Up to 1.4.0 `truez` passed with any distance between the slices.
- vEmProc `truez`: the median, p95 and maximum of the milled slice spacing were too large with a coarse virtual spacing, because distances across slices that the sidecar does not name were counted (known issue 136; UPGRADING, entry 81). In a test with
  the slice names of a public series 15.9 nm instead of 8.0. Voxel sizes were right.
- SEmProc: an image of the ion beam is never called confirmed, and `catalog` prints how many TIFF files it does not read because they come from other microscopes.
- **LmProc: a photo of a slide in a Zeiss `.czi` of which Bio-Formats gives a part only is refused** (known issue 157; UPGRADING, entry 97; new module `lmproc/czi_photos.py`). In five public files
  the photo of the whole slide had 422 of its 2,900 columns, with the status `ok`. `catalog` also says when a file holds such a photo and Bio-Formats gives no image of it. Also in all earlier releases.
- **LmProc: a `.czi` with a photo in 8-bit colour of at most 1,024 pixels no longer ends the run after `convert`** with a `TypeError` (1.4.0 only; UPGRADING, entry 97). The images were converted; `render`,
  `analyse` and `report` did not run.
- **LmProc: the date and time of every Zeiss `.lsm` were wrong** (known issue 164; UPGRADING, entry 100). Bio-Formats 8.0.0 converts the time of the file with an error of 5 hours, and LmProc took it as UTC, although it is the clock of the
  microscope's computer. An image was filed under the next day when it was taken after 19:00 minus the offset of your
  `timezone` from UTC: after 18:00 in Berlin (17:00 in summer), 13:30 in India, 10:00 in Tokyo, 9:00 in Sydney (8:00 in summer). West of New York, one taken in the first hours of a day was filed under
  the day before: before 3:00 in Vancouver (2:00 in summer). Also in all earlier releases. The names that were confirmed in `sessions.csv` go with the images to the right day when all
  images of a row had the same names. Where that is not certain, nothing is confirmed in the row any more and a `WARNING` asks you to write the names again, so that no image gets names that were confirmed for others (new module `lmproc/lsm_names.py`).
- LmProc names the images of an earlier run that have another folder or name now, whichever version made them: after a change of the time zone or of a name in `sessions.csv`, for example, the earlier files stay beside the new ones. The same holds
  when its source file or the folder of it was renamed or moved, and when other files were put into its folder or taken out of it. The new table `earlier_images.csv` in `work_dir` lists them with their new names, and says which earlier folders can be deleted as a whole (known issue 245; UPGRADING, entry 154).
- LmProc `catalog`: a full disk, or a run that was stopped at that moment, cut `sessions.csv` short, and with it names that a person had confirmed. The table keeps its earlier content now until the new one is complete (known issue 247). Also in all earlier releases.
- LmProc `report`: the PNGs in an earlier folder of an image were counted in the methods text and in `summary.json` too. Only those of the images of the present catalogue are counted now (known issue 246; UPGRADING, entry 155).
- **LmProc: an Olympus `.oir` that was cut short was converted with planes missing or black, with the status `ok`** (known issue 161; UPGRADING, entry 101). Such a file is refused as incomplete now, like a `.lif` or `.czi`. Also in all earlier releases.
- **LmProc: some `.czi` files with a calculated PALM image gave a picture with displaced rows**, with the status `ok`: those with more than two images, or without the mark of a localization microscope (known issue 175; UPGRADING, entry 112). Such a
  file is refused now. Also in all earlier releases. No public file of this kind is known.
- LmProc: one colour snapshot whose rows are filled up made a whole `.lif` `unreadable` (known issue 177). The other images of the file are converted now, and the snapshot too.
- LmProc with a Bio-Formats 9.0.0 of your own: the scenes of some `.czi` files got another pixel size than the file states (known issue 126).
- **LmProc: a source file that was changed or replaced between two steps gave pictures and records that mix two files, with the status `ok`.** `convert` refuses a file that changed after `catalog` read it ("run catalog"), and
  `render`, `analyse` and `report` give an image of an earlier file the status `RECORD_OF_ANOTHER_SOURCE` until `convert` has run (known issue 142; UPGRADING, entry 123). Also in all earlier releases.
- **The manifest could hold the path of a file, with the name of the user, when a picture was held open by another program.** It keeps the kind of error only (known issue 143). Also in all earlier releases.
- **LmProc `analyse`: the LAS X lifetime maps of a FLIM z-stack were added over the planes**, so that five planes of 2.4 ns gave 12 ns, with the status `ok`. They are the mean of the planes now, weighted by the photons (known
  issue 144; UPGRADING, entry 124). Also in all earlier releases.
- **LmProc: a deconvolved cellSens file could get the date, the folder and the raw image of another file with the same name** in another folder. It takes the raw image beside it, else the one that can be it, and a `WARNING` names
  both files (known issue 145; UPGRADING, entry 125). Also in all earlier releases.
- **LmProc converted a `.czi` recording that ZEN had divided into several files when one of the files was missing**, with black or missing channels and the status `ok`; and an `.nd2` that is a TIFF inside and was cut short. Both are
  refused now. So is a mosaic divided by its tiles, when a tile between those that are there is in none of the files. A `.czi` that holds fewer channels, Z positions, time points, scenes or tiles than its metadata state gets a `WARNING`, and so does one that was stopped within a stack or a mosaic: it says how many planes are black, or lack tiles, because they were never recorded (known issue 162; UPGRADING, entry 102). Also in all earlier releases.
- **LmProc converted a `.czi` recording that ZEN had divided into several files when one of the files was cut short**: the part of this file was black, with the status `ok`, because only the first file was checked. Every file is checked now (the known issue names one case that is left), and what is found in one holds for the whole recording (known issue 251; UPGRADING, entry 156). Also in all earlier releases.
- LmProc `analyse`: an image with a channel in which no pixel has a number fails with a message that says so. It was `ValueError('cannot convert float NaN to integer')`.
- **LmProc did not say that planes of an image were never recorded**, as in a Leica `.lif` whose recording was stopped: they are black, and the status is `ok`. One `WARNING` at the end of `convert` and the column `source_check_note` name such images of every
  format (known issue 231; UPGRADING, entry 145). Also in all earlier releases.
- **`python -m lmproc verify` said VERIFIED for an OME-TIFF that was compared with a source file that had been cut short.** It refuses such a source file (exit code 2), as `convert` does (known issue 163; UPGRADING, entry 103).
- **LmProc took a fluorescence channel for transmitted light when its name also holds `trans`, `tl`, `phase` or `PH`**, for example `GFP trans-Golgi`. Such a channel is `UNKNOWN` now: grey, in no merge (known issue 167; UPGRADING,
  entry 105). Also in all earlier releases.
- **LmProc `analyse`: the histogram of a colour-camera image of more than 8 bits rose with the width of its bins**, up to 16 times too high at the bright end. It gives pixels per grey value now. The tables were right (known issue
  168; UPGRADING, entry 106). Also in all earlier releases.
- **LmProc `render`: members of a display group could stay on an earlier range without a message** when only some of them were rendered again. They are named now, and the exit code is 1 (known issue 169; UPGRADING, entry 107).
- LmProc refuses display percentiles that are no range (they gave black PNGs), follows `render.time_mode`, and says when a changed `render.max_png_px` needs `convert --force`. `analyse` says in one `WARNING` when figures that are there
  were made with other settings (known issues 122 and 169; UPGRADING, entry 107).
- **SEmProc `analyse`: the smallest and largest value and the histogram of a micrograph with float values were cut to whole numbers.** Tables of 8- and 16-bit images do not change (known issue 170; UPGRADING, entry 108).
- **SEmProc `report`: the methods text said that the files had been converted losslessly and verified when `convert` had not run or had failed for all of them**, gave the dates that were read as the dates of all micrographs, and left out
  the chamber pressure of Zeiss micrographs in variable pressure (known issue 170; UPGRADING, entry 108).
- **SEmProc left things out without a message**: all images of a Hitachi TIFF but the first (now a failed item), a micrograph whose Hitachi sidecar has an encoding that the configuration does not allow (now an error, and more sidecars are
  read), linked folders below a source (now a warning), and some lines of vendor text (now in the OME-TIFF) (known issue 170; UPGRADING, entry 108).
- **LmProc: `<base>__rgb.png` of a colour image with several colour channels showed the highest value of all of them**; it shows the first, and each further one has a PNG and a table of its own. The OME-TIFF was right (known issue 171; UPGRADING, entry 109). In all earlier releases.
- LmProc `render`: line scans of one or two rows get their PNGs; a series that ends with an error has a row in `png_skipped.csv` and leaves no PNG that no table describes (known issue 171;
  UPGRADING, entry 109).
- **`python -m improc verify` said OK after the folder `_superseded/` with the manifests of earlier runs had been deleted**, although it could no longer check the files of these runs. It names the missing manifest now, with exit code 1 (known
  issue 193; UPGRADING, entry 126). Also in all earlier releases.
- **LmProc `catalog` left out small colour images** (8-bit colour, at most 1,024 pixels on a side, for example a camera snapshot in a `.lif`) with exit code 0. They are converted like any other (known issue 194; UPGRADING, entry 127). Also in
  all earlier releases.
- **LmProc gave black planes, lost time points and exchanged channel names for a `.czi` whose planes are not numbered from 0**, with the status `ok`. Such a file is refused now, and `convert` names the images that an earlier version made of one
  (known issue 195; UPGRADING, entry 128). Also in all earlier releases.
- **LmProc: negative numbers in an Imaris `.ims` or a Nikon `.nd2` could come out as large ones, with the status `ok`**, when Bio-Formats gave another data type than the file holds. The values are compared now, and such an image fails (known
  issue 196; UPGRADING, entry 129). Also in all earlier releases.
- **`lmproc.qc review-select`: the blinded sheets showed the green channel of images whose label is in another channel**, with the control scale of the expected channel (known issue 178; UPGRADING, entry 114). Also in all earlier releases.
  The sheets show the channel that the flag rests on now. Visual scores made from such sheets have to be made again.
- **`lmproc.qc review-select`: the sheets of round 1 showed which images are references**, because only their middle panel was a grey field (known issue 178; UPGRADING, entry 114). Also in all earlier releases. A reference has the channel and the
  control scale of the images that it was compared with now.
- `lmproc.qc review-sheets` draws images that have a transmitted-light channel. Before, each of them was an error (known issue 178). Also in all earlier releases.
- `lmproc.qc`: only the files with `UNBLINDED` in the name say which image belongs to a code. `render_list.csv` and `render_log.csv`, which lie beside the sheets, said it too (known issue 178; UPGRADING, entry 114). Also in all earlier releases.
- `lmproc.qc review-select --round 2` works when round 1 has fewer images scored S or A than are to be repeated. It ended with a Python error before (known issue 178). Also in all earlier releases.
- **`lmproc.qc avg-build` and `avg-summary`: the merge of the fluorescence channels held the transmitted light, in white** (known issue 179; UPGRADING, entry 114). Also in all earlier releases.
- **`lmproc.qc avg-build` and `avg-summary` no longer print what is not in the tables**: names of microscopes that did not take the images, plants in a study without plants, and the sentence that most lifetime fits are poor, which was a result of another
  study (known issue 179; UPGRADING, entry 114). Also in all earlier releases. The number of poor fits is counted now, and nothing is said about fits when there are none.
- `lmproc.qc avg-summary` counts how many flagged images have references excited at the same laser lines, and how many treated images were reviewed by eye. Before, it said this of all images without a check (known issue 179; UPGRADING, entry 114).
  Also in all earlier releases.
- `lmproc.qc avg-build` builds its documents when an image has several expected channels and the flag does not come from the first one. Before, one such image stopped the whole step (known issue 179; UPGRADING, entry 114). Also in all earlier releases. Two expected
  channels of the same colour are kept apart by their names. Before, the average of such a group could hold values of a channel that is not the one of the flag.
- `lmproc.qc avg-summary` writes the summary when no treated image may be compared in absolute terms (all in tier D). It ended with a Python error before (known issue 179). Also in all earlier releases.
- **`lmproc.qc`: a word typed in another case or with a space changed flags and counts without a message** ("Red" for `red`, "s" for `S`, "Duplicate" for `duplicate`, "Deconvolved" for `deconvolved`; known issue 180; UPGRADING, entry 115). Also in all earlier releases.
  Such a word is refused now, with the name of the table, the column, the image, the row and the word to write. The same holds for an item id with a space or in another case (in table 03, table 04, `duplicate_sets.csv` and the tables of visual scores), and for a `ch_family` or `treatment` that differs in this way from its name in the configuration.
- `lmproc.qc` refuses a configuration in which a `<placeholder>` of the template is left, and a rule in `flim.reference_rules` with an unknown key or mode, or with a number in place of a text (known issue 180; UPGRADING, entry 115). Also in all earlier releases.
- **`lmproc.qc flim-flags` and `intensity-flags`: a copy of a reference image counted as one more independent reference**, and so did a reference that was named twice (known issue 181; UPGRADING, entry 116). Also in all earlier releases. The number of references, the limits and flags could change.
- **`lmproc.qc consolidate` and `avg-summary` left images without a date, session, organism, family or treatment out of the counts** (known issue 181; UPGRADING, entry 116). Also in all earlier releases. They are counted in the group `(not recorded)` now.
- `lmproc.qc consolidate`: the vendor projection of a duplicate takes the visual score of the original image, and an image without a recorded laser line is no longer said to share the laser lines of its references (known issue 181; UPGRADING, entry 116). Also in all earlier releases.
- `lmproc.qc intensity-flags` works for a study in which every image has one fluorescence channel, and says so when no image has a usable reference or when `control_items` names an item that is not in table 04. All three ended in a Python error before (known issue 181). Also in all earlier releases.
- **`lmproc.qc flim-flags` called a lifetime "not distinguishable from autofluorescence" where nothing could be tested**, because the references were nearly identical (known issue 182; UPGRADING, entry 116). Also in all earlier releases. The flag is "not assessable" now.
- **`lmproc.qc flim-flags all` kept the flag of the earlier rule or published lifetime** after one of them was corrected (known issue 182; UPGRADING, entry 116). Also in all earlier releases. The flag is "pending" now until `flim-flags reference` has run.
- `lmproc.qc flim-flags`: the per-pixel phasor of a z-stack that was taken with one detector is that of all planes, not of the first plane only. That of a z-stack taken with several detectors is computed too; before, a text said that the channel is not in the maps (known issue 182; UPGRADING, entry 116). Also in all earlier releases. No lifetime, flag or figure uses it.
- **`lmproc.qc`: after a failed check of the measurements, later steps said "hard checks passed"** and ended with exit code 0 (known issue 182; UPGRADING, entry 115). Also in all earlier releases. They refuse the tables now, `review-sheets` and `avg-summary` too.
- `lmproc.qc intensity-report` finds missing and repeated rows in the table of channel ratios, and repeated rows in the leave-one-out table (known issue 182). Also in all earlier releases.
- The help of `lmproc.qc intensity-metrics` and `flim-flags` is printed when scipy is not installed. Without scipy these steps name the package to install and end with exit code 2 (known issue 182). Also in all earlier releases.
- **LmProc: a wrong value or a misspelt word in a configuration was taken without a message** (known issue 183; UPGRADING, entry 117). A text in place of `true` or `false`, a pair of percentiles that is not between 0 and 100, a word that ImProc does not know and a misspelt key inside a list, as in
  `constructs.windows` and `duplicates.rank_patterns`, are refused now, with exit code 2, before anything runs. So are a colour in `render.merges` that LmProc does not know, and two windows of the same name when one of them has a `no_match_label`. Also in all earlier releases that have these settings.
- **LmProc: the file named in `analysis_config` was not checked.** With a wrong path or a misspelt key in it, `analyse` used the default settings and said nothing. Such a file is refused now, with exit code 2 (known issue 183; UPGRADING, entry 117). Also in 1.3.1 and earlier.
- **LmProc `analyse`: some FLIM settings had no effect** (known issue 183; UPGRADING, entry 117). A `flim` block with only `display`, `max_ram_gb` or `ptu` was not read, and is used now. `phasor.harmonic` was never used, so a value other than 1 is refused. Also in 1.3.1 and earlier.
- LmProc: a configuration with nothing below `constructs.windows` ended `catalog` with a Python error. It runs now (UPGRADING, entry 117). Also in 1.3.1 and earlier.
- LmProc: a configuration that is not saved as UTF-8 ended with a Python error. It is refused with a sentence that says how to save it (known issue 183; UPGRADING, entry 117). Also in 1.3.1 and earlier.
- LmProc `qa_full_run` and `crosscheck_lif` ended with a Python error when the configuration or the catalogue was not there or could not be read. They say so in one line now, with exit code 2 (`qa_full_run` without the catalogue: 1; known issue 183; UPGRADING, entry 117). Also in 1.3.1 and earlier.
- **LmProc: what was confirmed in `sessions.csv` was not used after a spreadsheet program had saved the table**, because the program writes the dates in another form (known issue 184; UPGRADING, entry 117). Dates that can be read in one way only are
  read now, as are semicolons and tabs between the cells. A date such as 1/5/2030, which can be two days, stops the run with exit code 1. A session folder that is itself named as a date is found again, or a `WARNING` names its row. Also in 1.3.1 and earlier.
- **LmProc: when `sessions.csv` had two rows for one session and date, the last one counted, also when only the first was confirmed.** The confirmed row counts now, and two confirmed rows that contradict one another stop the run with exit code 1 (known issue 184; UPGRADING, entry 117). Also in 1.3.1 and earlier.
- **LmProc `catalog`: folders were left out without a message** (known issue 184; UPGRADING, entry 117): links inside a source folder, also those that lead to nothing, and a source folder that lies inside `output_root`. They are named now, with exit code 1. Also in 1.3.1 and earlier.
- LmProc: images without an acquisition date, which are not converted, are named in `run.log` in every run (known issue 184; UPGRADING, entry 117). Also in 1.3.1 and earlier.
- **LmProc `catalog`: one `.nd2` whose end was never filled could keep the run busy for ever**, and no line named the file. Such a file is refused before Bio-Formats opens it, and any file that takes longer than a minute is named (known issue 184; UPGRADING, entry 117).
- **`python -m lmproc verify` said VERIFIED when the colours of the channels, the emission wavelengths, the magnification or the date in the file differed from the source.** It compares them now (known issue 184; UPGRADING, entry 117).
- **LmProc `analyse`: a wavelength scan in a Leica `.lif` was analysed as a time series**, with a time profile and a bleaching ratio along the wavelengths (known issue 185; UPGRADING, entry 118). Also in
  all earlier releases. Such an image has no time profile now, and `analysis_skipped.csv` gives the reason.
- **LmProc `analyse`: all bins of a histogram of whole numbers have one width**, as ANALYSIS_METHODS.md says. The bins of images that span more than 1024 grey values grew in width with the grey value; the
  figure said so and its counts were right (known issue 185; UPGRADING, entry 118).
- **LmProc `analyse`: the image panel of a member of a display group has the range of the group, like its PNG**, and names the group. It had the image's own percentiles and did not say so, so that a dark control
  looked bright. The panel of a member that `render` refuses says that it has its own range. After a change of `render.fl_percentiles`, `render.tl_percentiles` or `render.display_groups` the panels are made again without `--force` (known issue 185; UPGRADING, entry 118).
- LmProc `analyse`: in the figure of the spectral windows only a FLIM channel takes the colour of the channel with the same detector (known issue 185; UPGRADING, entry 118).
- LmProc `analyse`: an image of 32-bit whole numbers with large values can be analysed. It needed up to 30 GB of memory and ended with an error (known issue 185). Also in all earlier releases.
- LmProc `analyse`: fixed phrases say what was done: the phasor table and figure name the EMG response when that was fitted, an image of one value is no longer said to have bright outliers, and the time axis
  names `TimeIncrement` when the file has no `DeltaT` (known issue 185). The numbers were right. Also in all earlier releases.
- **LmProc `report`: the methods text and `summary.json` say what was done in this archive** (known issue 186; UPGRADING, entry 118): the gigabytes are those of the verified files alone; display ranges, scale bars
  and compression level are those of the tables and records and not those of the present settings; display groups and colour cameras are named; images held without a date and images without a complete analysis are
  named; there is no sentence about conversion, PNGs, `.lif`, `.vsi` or cellSens projections when there are none; and
  when the tables of `render` are not there, the text has a `TODO` in place of the display ranges and scale bars. Also in all earlier releases.
- **vEmProc `morpho` measures every label and every region.** Labels without a stored name, and regions that share a title, were in no table (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- **vEmProc `morpho` no longer ends with `ok` when it compared nothing**, because of a mistyped title, label or prefix, or because `compare_roi_to_label` was not given (known issues 21 and 187; UPGRADING, entry 119). Also in all earlier releases.
- **vEmProc `mesh` judges its comparison.** It ended with `ok` for a surface with gaps, for a shifted surface and for the surface of another label (known issue 187; UPGRADING, entry 119). Also in all earlier releases. A name that two labels have is refused.
- **vEmProc: a second session with the same configuration no longer replaces the tables of the first** in `morpho`, `session-index`, `export-compare`, `traced` and `mesh` (known issue 187; UPGRADING, entry 119). Also in all earlier releases. The tag comes from `--tag`, or from the file name. Two session files of the same name need a `--tag` each; without it the second one is refused (UPGRADING, entry 136).
- vEmProc `session-read` says which layout controls it could not make, and why; a region that fills its slices no longer fails a right session; a title in `export_titles` that no object has fails the step (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- vEmProc `export-compare` compares the files that a second run of the export macro left as they were. Before, they were passed over (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- **vEmProc `traced` no longer calls an interpolated slice traced by hand because its neighbour was erased.** Such a slice is `uncertain` now (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- vEmProc `session-index` counts the regions, and lists objects with long titles and with the same title (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- vEmProc `mrc`, `inventory`, `versions`, `truez` and `traced`: a folder called `NA` is read, a link to a folder outside the source folders and a file name that is not UTF-8 are listed, the reason of every refused volume is on the console, a margin that leaves nothing to measure is an error, and grids of one or two slices are read (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- vEmProc `mrc` and `truez`: 8-bit voxels are read as signed when the header has the stamp of the program IMOD and its flag for signed bytes. Before, -60 was read as 196 (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- vEmProc `mrc`: the cross-check says that it does not test the sign of 8-bit voxels, and the table of an earlier cross-check is moved to `_superseded/` when the check is off (known issue 187; UPGRADING, entry 119). Also in all earlier releases with the cross-check.
- vEmProc refuses a configuration in which the folder of a step is a source folder (known issue 187; UPGRADING, entry 119). Also in all earlier releases.
- SEmProc ends with exit code 1 when it finds no micrograph (known issue 188; UPGRADING, entry 120). Also in all earlier releases.
- **`python -m improc verify` gives a damaged, edited or emptied `<image>.conversion.json` as `CHANGED`, with exit code 1** (known issue 189; UPGRADING, entry 120). Before, the check records of an image were "expected to differ". Also in all earlier releases.
- The citation inside images and manifests has the DOI, as in `CITATION.cff`, and `python -m improc provenance --explain` names every field (known issue 189). Also in all earlier releases.
- **`python -m lmproc verify` said VERIFIED for an OME-TIFF with the mixed stacks that Bio-Formats makes of some `.nd2` files** (known issue 176; UPGRADING, entry 113), because it decoded the source with
  Bio-Formats only. It compares the planes of a `.lif`, `.nd2` or `.ims` with the second decoder of `convert` first, and refuses a source on which the two differ (exit code 2). In 1.2.0 to 1.4.0.
- LmProc `convert` names an image of an earlier version whose source file is in its place but cannot be read any more, for example an LZ4-compressed `.ims` that another release of Bio-Formats had turned into zeros. The `WARNING` says that
  its pixels, too, can be wrong, and that `--force` does not help.
- LmProc `convert`: an `.ims` image that is refused because Bio-Formats gives it another number of pixels than the file holds says so in the reason.
- **LmProc: the XML of an image file could make Java open a network connection**, against what README.md says, when it named an address in a network as its document type. Java asks for no http, https or ftp address any more (known issue 197, also for shared folders on Windows; UPGRADING, entry 130). Also in all earlier releases.
- SEmProc `render`: when writing the PNGs of an image fails, for example on a full disk, those that this run had begun to write do not stay (known issue 198). One that is write-protected stays as it was; `errors.csv` names both. Also in all earlier releases.
- `python -m lmproc.tools.check_sources --out` refuses a folder that is checked, or one inside it (known issue 199; UPGRADING, entry 131). In 1.3.1 and 1.4.0.
- **LmProc `catalog` names the files of microscope formats that it does not read** (for example `.lof`, `.dv`, `.zvi`, `.svs`), and the confirmed rows of `sessions.csv` that fit no session any more (known issue 200; UPGRADING, entry 132). Also in all earlier releases.
- `--identical-bytes` holds for `python -m lmproc.qc references` and for `python -m improc quickstart`, too (known issue 19; UPGRADING, entry 133).
- **docs/PROVENANCE.md, "Sharing outputs", names all outputs that hold paths**, among them every OME-TIFF and every PNG of LmProc `render`, and says that the metadata of the microscope can hold a person's name (known issue 201). docs/INSTALL.md says how to install the Windows lock files exactly.
- The documents name the nine formats that LmProc converts; "any other format that Bio-Formats reads" was not true (known issue 200).
- Public sentences that promised more than the program does say what holds now: the exit code of files that end in zeros, the tracing of a picture that another program changed, the pixels drawn at full brightness, copies inside `.lif` files, the corrected metadata fields, "above control" with one fluorescence channel, and the lock files for Windows.
- **LmProc: an Olympus `.oif` with a cut-short `.tif` in its folder was converted with black rows, with the status `ok`** (known issue 208; UPGRADING, entry 134). Every `.tif` file of the folder is checked now, and such an `.oif` is refused as
  incomplete. Also in all earlier releases.
- LmProc: a message on a cut or unfilled `.oif` or `.vsi` names the `.tif` or `.ets` file that it is about, and says how many others are so (known issue 208; UPGRADING, entry 134). The other formats are one file, and their messages are as before.
- **LmProc: an `.nd2` that was cut just behind its images could give images of another width, height and number of channels**, with the status `ok` and the mark `not closed` (known issue 54; UPGRADING, entry 134). It is refused now. Also in
  all earlier releases.
- LmProc `analyse`: three tables did not hold every value that their figure shows: the fit that LAS X stored with a decay, the phasor plot, and the saturation line of the histogram of a colour camera. They have new columns and rows (known issue
  220; UPGRADING, entry 140). The figures were right. Also in all earlier releases.
- LmProc `render`: a snapshot in colour in a `.lif` that an earlier version converted gets its picture without a new conversion. It ended with an error at every run.
- LmProc `catalog`: `olympus_oif.enabled: false` leaves `.oif` files out (known issue 221; UPGRADING, entry 141). It changed nothing.
- **SEmProc: a Hitachi pixel size that contradicts the magnification gives no size and no scale bar** (known issue 134; UPGRADING, entry 135). Also in all earlier releases.
- SEmProc `report`: the methods text and `summary.md` name refused pixel sizes, and say how many micrographs have a landing energy or a mixed second signal (known issue 210; UPGRADING, entry 135). Also in all earlier releases.
- SEmProc: a float micrograph with infinite or missing values is named in one sentence (known issue 211). Also in all earlier releases.
- SEmProc: an OME-TIFF that fails its check does not stay under its final name (UPGRADING, entry 135).
- **vEmProc `export-compare` no longer compares the reader with itself** (known issue 212; UPGRADING, entry 137). Also in all earlier releases.
- vEmProc `session-read`: a right session no longer fails because of a bright region in the middle of the image (known issue 187; UPGRADING, entry 137). Also in all earlier releases.
- **vEmProc `mesh` works for labels that do not reach the sides of the grid, and on turned grids** (known issue 213; UPGRADING, entry 138). Also in all earlier releases.
- vEmProc `traced` counts objects, not titles (known issue 214). Also in all earlier releases.
- vEmProc `truez` reads signed bytes of IMOD, and names empty slices (known issue 215; UPGRADING, entry 139). Also in all earlier releases.
- vEmProc `morpho` and `versions` fail when they compared or found nothing (known issue 216; UPGRADING, entry 139). Also in all earlier releases.
- vEmProc `mrc`: no note on the space group for a header without the MAP stamp.
- **LmProc `report` alone and `qa_full_run` said that all was in order for a copy of an archive, although they had looked at the files of the original** (known issue 222; UPGRADING, entry 142). They stop now. An OME-TIFF with another number of bytes than its record, an analysis that was refused, an empty PNG or figure and a failed `render` are failures. Also in all earlier releases.
- `python -m improc verify` says `OK for the files checked; n file(s) NOT CHECKED` in its last line when the folder holds files that no manifest lists (known issue 222; UPGRADING, entry 142).
- `python -m lmproc verify` names times of planes that differ, for each format, takes a 12-bit `.czi` that another program converted with the right number of bits as right, and refuses to compare a file with itself (UPGRADING, entry 142).
- LmProc: an image that 1.3.1 or earlier made of an `.ims` whose unit is no length keeps no scale bar in micrometres: it is made again without one (known issue 158; UPGRADING, entry 98).
- **LmProc: a `.vsi` that was itself cut short lost images without a word** (known issue 232; UPGRADING, entry 87). It is refused as incomplete. Also in all earlier releases.
- **LmProc `catalog`: a whole `.vsi` was left out when a copy that was cut short lay beside it** (known issue 209; UPGRADING, entry 87), with exit code 0, or 1 for the cut copy only. The complete copy is converted now, and a cut `.vsi` alone is named, with exit code 1. Also in all earlier releases.
- LmProc: over the output of an earlier version, `convert` names the `.oif` and `.oib` images whose OME-TIFF still has the wrong time between two time points (known issue 152; UPGRADING, entry 92), also those whose
  source files are gone, so that the new catalogue does not hold them.
- LmProc: an image of an earlier version whose pixel size a run of 1.4.1 has compared keeps that in its conversion record (`pixel_size_compared_later`), so it is not named as "not compared" when its source file is moved away later. A tile scan or
  wavelength scan of a `.lif` that an earlier version did not compare is named with the command that does it (UPGRADING, entry 99).
- **`lmproc.qc avg-build`: two treatments with similar names no longer share one document**, and images of different sampling dates or organisms are no longer averaged together (known issue 223; UPGRADING, entry 143). Also in all earlier releases.
- **`lmproc.qc avg-build`: reference values, counts per second and channel ratios are those of the flags**, also for groups of single planes and stacks, for images without an exposure time, for different exposure times and for empty frames (known issue 224; UPGRADING, entry 143). The flags were right. Also in all earlier releases.
- `lmproc.qc avg-build` calls an absolute comparison permitted only where the flags made it for every image, and describes a reference class in the channel in which it was compared (known issue 225; UPGRADING, entry 143). Also in all earlier releases.
- `lmproc.qc avg-build` builds the documents of images without a recorded laser line and of references without a `session_folder`, and its lifetime page uses the repetition rate of the configuration (known issue 226; UPGRADING, entry 143). Also in all earlier releases.
- **`lmproc.qc intensity-flags`: an image that table 04 marks as `not assessable: <reason>` kept its flag, and as a reference it still set the threshold** (known issue 227; UPGRADING, entry 144). Also in all earlier releases.
- **`lmproc.qc avg-summary` counted copies as FLIM acquisitions, and said that no identical images were found when nobody had looked or decided** (known issue 228; UPGRADING, entry 144). Also in all earlier releases.
- `lmproc.qc`: a study without a FLIM image, without per-pixel lifetimes, without stored decays or without a file of decisions on duplicates goes through all steps. An expected channel without fluorescence is refused by `validate`, and one sentence takes the place of the Python errors (known issue 229; UPGRADING, entry 144).
- `lmproc.qc flim-flags`: the texts, the axis and the names of the sensitivity tables follow `flim.rep_rate_mhz` (known issue 230; UPGRADING, entry 144). The numbers were right.
- **`lmproc.qc`: scale bars of flat, narrow and uncalibrated images** (UPGRADING, entry 146): no bar without a pixel size in the OME-TIFF; bar and label wholly inside the picture or below it; an image without a bar is named, with the reason.
- **LmProc converted a divided `.czi` recording without a word when a file between the others was missing**, and a scene with a black corner or black time points had the status `ok`. The files are refused now, by the numbers of their parts and by the tiles of each scene, and the reason names the missing file
  (known issue 240; UPGRADING, entry 149). Also in all earlier releases. When the file is copied back, `convert` makes the images that were made without it again.
  A later file of a recording that Bio-Formats reads alone because of its name, `Exp (63x)(1).czi` beside `Exp (63x).czi` for example, is refused, too, and a `WARNING` names the images that an earlier run made of a later file without the first one.
  Exact copies, several acquisitions in one file, tiles that are numbered on from scene to scene (in a recording with one phase and one view) and channels that a processing such as Airyscan left out are not taken for missing parts, and the reason for a
  `.czi` that is not numbered from 0 says when a file can be missing.
- `lmproc.qc review-sheets` names the sheets of an earlier, longer draw that are still in the folder (known issue 238). Their codes mean other images.
- **LmProc `analyse`: the label of the scale bar can be read in the figures of images that are wider than high** (UPGRADING, entry 148). "50 µm" could look like "30 µm" there. Such figures of an earlier version are made again. An image over 1,024 pixels long and only a few pixels high has an image panel, and
  such a FLIM image its figures.
- **LmProc: times of the planes of a Zeiss `.czi` that are no times are left out** (known issue 241; UPGRADING, entry 150). A placeholder in the file gave every plane of a time series the same time, for example -63,891,976,353.559 s, in the OME-TIFF and in the
  time course of `analyse`, or `NaN` in the OME-TIFF. Such images of an earlier version are converted again. A date in the year 1 is no date: such an image is held as undated, and does not end `catalog` with an `OverflowError`. Also in all earlier releases.
- **LmProc `analyse`: the phases of a Zeiss `.czi` were analysed as a time series**, with a time profile and a bleaching ratio along the phases (known issue 242; UPGRADING, entry 151). Such an image has no time profile now, and `analysis_skipped.csv` gives the reason. Also in all earlier
  releases.
- `python -m lmproc verify` names a time between time points that the checked file has and the source does not state, and a time of a plane that Bio-Formats gives and ImProc leaves out (known issues 152 and 241; UPGRADING, entries 92 and 150). Two times that are both `NaN` are the same, and a pixel size that neither the source nor the file states is no longer
  listed as one that cannot be checked.
- **SEmProc: the scale bar does not cover the scale of the microscope** (UPGRADING, entry 147): it is at the top right where the microscope drew its own scale into the image. New column `place` in `scale_bars.csv`.
- LmProc `analyse`: a lifetime fit no longer ends with "array must not contain infs or NaNs" when one step of the search is no number (seen on one test machine). It goes on from its other starts. The error was named in `run.log`, and no lifetime was wrong.

## 1.4.0 - 2026-12-26

Nearly all changes are in LmProc. What a user of 1.3.1 sees and has to do is in
[docs/UPGRADING.md](docs/UPGRADING.md), entries 35 to 57 and 70 to 75. Each fix has tests that fail without it.

### Added
- Zenodo DOI of version 1.3.1, [10.5281/zenodo.25583049](https://doi.org/10.5281/zenodo.25583049), listed under `identifiers` in
  `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- **A second decoder for Imaris `.ims` in `convert`: h5py** (UPGRADING, entry 41). Every plane of resolution level 0 is read
  again from the HDF5 datasets and must have the SHA-256 that Bio-Formats gave, as for `.lif` (liffile) and `.nd2` (nd2).
  h5py uses the HDF5 library written in C; Bio-Formats 8.0.0 uses the HDF5 reader of netCDF-Java. Chunks of the image that
  the file does not hold are counted (`chunks_not_stored`), because both readers give zeros for them; a `WARNING` and the
  column `second_decoder_reason` name them. On 23 public `.ims` files: all 3,599 recorded planes of the 17 that Bio-Formats
  8.0.0 can read were equal; it cannot read the 6 others, 3 of them because of LZ4 (known issue 27). New
  dependency h5py 3.16.0 (BSD-3-Clause) in `environment-lmproc.yml`, both lock files and the pip extra `bioformats`. The file
  is opened without a lock, and only for reading. An image of another size than the file states fails its verification,
  and planes that a stopped acquisition never recorded are counted and named; a chunk layer that is larger than 256 MiB is
  read in bands.
- **With another release of Bio-Formats than 8.0.0, `convert` refuses an `.ims` series that the second decoder did not compare**, and so
  does `python -m lmproc verify` (known issue 27; UPGRADING, entry 73). From 8.1.0 to 9.0.0 Bio-Formats can give planes of zeros for an
  `.ims`, without an error. Nothing changes with 8.0.0, which the environment files install.
- **`convert` checks that an `.ims` is complete** (known issue 54; UPGRADING, entry 41): the head of an HDF5 file gives the end
  of its data, and a shorter file is refused (`REFUSED_INCOMPLETE_SOURCE`). 7 public files are complete by this check, and
  every shortened copy of 4 of them was found. Bio-Formats 8.0.0 refused every one of these copies too, so this gives a clear
  message rather than a new protection.
- **New setting `convert.on_suspect_source`** (`convert`, the default, or `refuse`; known issue 54). With `refuse`, a file that
  ends in zeros or was never closed is not converted: status `REFUSED_SUSPECT_SOURCE`, exit code 1. An output that an earlier
  run made and that is unchanged stays, so a file that was found whole is converted once with `convert`.
- **A `.vsi` whose stack folders hold no `.ets` file is named** (known issue 57): by `check_sources`, with the reason, when no
  stack folder holds one; by a `WARNING` of `convert` and in `source_check_note` when some do and others do not. The outcome
  and the exit code are as before.
- `conversion_log.csv` has the column `status_reason`, and `summary.json` the key `versions_of_conversions`.
  `improc_manifest.json` lists the files that the run moved to `_superseded/` (`moved_aside`).
- `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv`, `png_skipped.csv` and `flim_fit_summary.csv` have the
  column `out_folder` at the end, and `path_too_long.csv` is a new table of `catalog`.

### Changed
- The version is 1.4.0. It enters the `conversion_id` and the OME `UUID`, so a file written by 1.4.0 never has the
  same SHA-256 as the one written by 1.3.1; the planes are the same (UPGRADING, entry 57).
- The LmProc environment has one more package, h5py 3.16.0 (UPGRADING, entry 41).

### Fixed
- **LmProc: a Zeiss `.czi` is no longer converted from another file because of its name** (known issue 107; UPGRADING, entry 71). For
  `Exp (control).czi` Bio-Formats opens `Exp.czi` when both are in one folder, and it reads `Exp.czi`, `Exp (1).czi` ... as one image.
  The output had the status `ok` and the pixels of the other file, or of both, or the file was called a `duplicate`. The new module
  `lmproc/czi_names.py` compares the file that was asked for with those that Bio-Formats opened. A file that was exchanged, or
  mixed with another recording, is `unreadable` with the whole reason, and the exit code is 1. Parts of one recording are read as before,
  and so is a single file with an exact copy that does not change its image. A `WARNING` of `convert` names the images that an earlier version
  made in this way.
- **LmProc: a Zeiss `.czi` of which Bio-Formats gives one tile only is refused** (known issue 110; UPGRADING, entry 74). With as many scenes
  as tiles in a scene and without an image pyramid, the output had the status `ok`: one tile, that of another scene, as the image of the first
  scene, and black images for the others. The new module `lmproc/czi_tiles.py` compares the size that Bio-Formats gives with the places of the
  tiles in the file. The file is `unreadable` with the reason, and the exit code is 1. A `WARNING` of `convert` names the images of an earlier
  version.
- **The pip extra `bioformats` takes a zarr below 3.5** (known issue 111). zarr 3.5.0, released on 23 December 2026, reads parts of a file in a
  way that tifffile does not serve, so with pip on Python 3.12 or later every image with a plane of more than 64 million pixels failed,
  with exit code 1 and without a wrong output. The conda environments (zarr 3.1.6) are not concerned.
- **The pip extra `flim` takes a phasorpy below 0.8** (known issue 113). phasorpy 0.8 moved a function that `lmproc.flim` imports, so with pip on
  Python 3.12 or later the FLIM analysis of an image with a phasor of every pixel ended with an `ImportError` and exit code 1, without lifetimes and
  without a wrong output. The conda environments (phasorpy 0.7) are not concerned.
- **LmProc `analyse`: the images of a `.lif` that LAS X saved again are analysed again** (known issue 115; UPGRADING, entry 75). A new FLIM fit
  or phasor analysis changes the lifetimes, the maps and the laser lines in the file, but not the pixels. `analyse` compared the pixels, said
  `already analysed` and kept the figures and tables of the earlier state with the status `ok`.
- **`lmproc.qc flim-flags` and `intensity-metrics`: a correction in table 03 is not answered from the cache** (known issues 116 and 117; UPGRADING,
  entry 75). After a laser line, a setting under `flim`, an emission class or an exposure time had been corrected, the earlier fits, classes
  and counts per second stayed, without a message. A flag that the step `flim-flags reference` gave from another lifetime is pending until
  that step runs again.
- **`lmproc.qc flim-flags reference`: the baseline is that of the same objective** (known issue 125; UPGRADING, entry 75). With untreated images of two
  objectives, the unmixing fraction and the flag of a treated image could be computed from the baseline of the other one, without a message.
  `sensitivity` after `reference` no longer marks every shifted lifetime as different between the settings.
- **LmProc `--combine`: a combined PDF is made again when its cover page would say something else** (known issue 118; UPGRADING, entry 75). The cover
  kept the construct, the organism or the output folder of the time when the PDF was made.
- **LmProc: `convert`, `render` and `analyse` without `catalog` are refused in a copied or moved archive** (known issue 124;
  UPGRADING, entry 47). The catalogue holds the full paths of the images, so such a run changed the files of the original, or did nothing and
  ended with exit code 0.
- **Known issues 119 to 122** name four cases that stay: the phasor spread of `flim-flags` after new maps in a `.lif`, a file that is changed while a run
  goes on, `avg-build` after a step was left out, and a changed setting under `analysis:`.
- **Known issue 123**: on Windows, a run in a conda environment that is not activated ends at the first figure of `analyse`, without a message. INSTALL says how
  to start it.
- **Known issue 112 says why Imaris shows an `.ims` mirrored top to bottom**, compared with ImProc and Fiji. The pixels and the measurements
  are the same.
- **LmProc: files under an output name are used only for the source file and series that they were made from** (known issue 58;
  UPGRADING, entry 35). When a new catalogue gave the name to another series, `render`, `analyse`, the combined PDF, `report`,
  `qa_full_run` and the channel names of a cellSens projection took the earlier output for it until `convert` ran: PNGs of
  another image, and `ok` in the tables. The status is now `RECORD_OF_ANOTHER_SOURCE`. A record that cannot be read is
  `UNREADABLE`, where `report` ended in a traceback.
- **LmProc and SEmProc: no figure, no table and no PNG is made of a file that was changed after `convert` verified it** (known
  issues 86, 87 and 89; UPGRADING, entry 56). `convert` compared an OME-TIFF with its record on every run, but `analyse`, run by
  itself, read what was there: figures and tables of a changed image had the status `ok`, and they stayed when `convert`
  had made the right file again. Now `analyse` compares the size and the SHA-256 first, also before it keeps figures of 1.3.1
  or earlier, and the image is an error of the run. Figures that 1.3.1 or earlier made of an image which `convert` has made
  more than once are made again once; until then they have the status `ANALYSIS_OF_A_CHANGED_FILE` in
  `qa_full_run` and for the combined PDF. The projection file from which `render` draws has its SHA-256 in the conversion
  record, and `render`, `analyse` and `convert` compare it. In SEmProc, `render` and `analyse` compare the OME-TIFF with
  `out_sha256` of `conversion.csv`.
- **LmProc: saturated voxels of 12-bit and 14-bit `.lif`, `.czi` and `.vsi` images are counted** (known issue 100; UPGRADING, entry
  70). Bio-Formats gives 16 bits, not the number that the file states, so the saturation value was 65535 and the saturated
  fraction 0. `analyse` reads the bits from the original metadata that `convert` saves; when the image holds a higher value,
  they are not used. When these metadata are gone or damaged, a `WARNING` and the table say that the bits are not known.
  `lmproc.qc intensity-metrics` uses the saturation value of the table.
- **LmProc: dye names and excitation wavelengths in the OME-TIFF of a confocal `.lif` are those of the channel** (known issue 101;
  UPGRADING, entry 70). Bio-Formats gives them to other channels in many sequential scans. The new module
  `lmproc/lif_channels.py` reads the setting of each channel from the file. It was compared with the headers of 95 public files:
  where the file states the sequence of a channel twice, both readings agreed for all 347 channels. Values that cannot be
  confirmed are left out, each change is in the conversion record, and a `WARNING` counts the `.lif` files of an archive that an
  earlier version converted.
- **LmProc: the laser lines in `spectral_windows` are those of the sequence of the channel, also when a `.lif` names no sequence
  beside a channel** (known issue 102; UPGRADING, entry 70), as most files of LAS X 3 and older. Every channel had those of the
  first sequence. Tables of 1.3.1 or earlier with a wrong saturation value or wrong lines are made again once; until then they
  have the status `ANALYSIS_OF_AN_EARLIER_READING`.
- **LmProc: of two solutions for a FLIM decay, always the same one is reported** (known issue 108; UPGRADING, entry 72). The model with
  an exponential IRF tail has two with the same curve, the time of the tail and a neighbouring lifetime exchanged, and the search
  could end in either. Now it is the one with the shorter IRF tail, and the new column `other_solution` names the other.
- **LmProc: the FLIM decay of the whole image is fitted when regions were drawn in LAS X** (known issue 109; UPGRADING, entry
  72). It was that of the last region, under the name of the whole image. FLIM images of 1.3.1 or earlier are fitted again once.
- **Found and not changed:** the saved vendor metadata lack entries of lists, such as detector gains and laser lines (known issue
  103). Bio-Formats 8.0.0 gives wrong times for some files, without a message: exposure times of a camera `.czi` are 1000 times too long
  (known issue 104) and can be those of another track (93), and the times of an `.oir` time series are too short when an
  interval was set (105). A `.vsi` gets no times (106). Each entry says where the right ones are.
- **`lmproc.qc avg-thumbnails` makes a thumbnail again when its image, its channels or its pixel size are others than before** (known
  issue 88; UPGRADING, entry 56). An existing one was kept whatever had changed, so an average could show the picture or
  the scale bar of the earlier image beside the new numbers. An OME-TIFF that is not the file that was verified is an error.
- **LmProc `convert --force`: an output that is not the image of the series, or not the file that was verified, does not stay
  `ok` when the new conversion fails** (known issue 59; UPGRADING, entry 38).
- **LmProc `render` and `analyse`: what a run does not make again is moved to `_superseded/`** (known issues 31 and 60;
  UPGRADING, entry 37). PNGs of a channel or variant that is gone, of an image that is not verified, and of a
  display-group member without a range stayed beside the current ones; figures of an earlier image went into the combined
  PDF of the new one; after an error in `analyse` the earlier status `ok` stayed. Each run lists these moves in its
  manifest, and `python -m improc verify` does not look for these files in their earlier place. What a run moved that was
  stopped before its end is listed by the next complete run of the step, if the very file lies in `_superseded/` (known
  issue 68).
- **Finished files of a run that was stopped have a manifest, and `python -m improc verify` checks them** (known issue 75;
  UPGRADING, entry 54). They were in no manifest for good, because the next run takes them as done; and what a stopped run with
  `--force` had made again stayed CHANGED. Now a run of `lmproc` or `lmproc.qc` notes the SHA-256 of what it has finished, a
  series, a table, a cache or the PNGs of `render` (folder `_unfinished/`), and the next run writes the manifest of the stopped
  one from that (`"stopped": true`). What a stopped run of 1.3.1 or earlier had finished is listed as it is, when no manifest lists it
  (`from_earlier_runs`). `improc verify` gives the number of files that no manifest lists in a line `NOT CHECKED`; its exit
  code is as before. `lmproc.tools.qa_full_run` writes a manifest for its tables.
- **`python -m improc verify` finds a file that was changed or damaged while a run went on, and a table or a cache that was
  damaged is not taken over into the next one** (known issue 79, which names what is still open; UPGRADING, entry 54). The
  manifest of `lmproc` and `lmproc.qc` lists each file that the run noted as the run had made it, and leaves out the files
  of earlier runs that something else changed in that time, also those that another step made in its own output folder
  inside this one (`analysis_AVG/`). A file that was deleted after the run had made it is MISSING. The tables that keep the
  rows of images which a run does not make again, and the caches of `lmproc.qc intensity-metrics` and `flim-flags`, are used
  only when they are as the last run manifest lists them. A table that was cut short no longer ends every later run with a
  `ParserError`.
- **LmProc: Ctrl+C ends a run within 5 seconds, whatever Java does** (known issue 74). Java leaves Ctrl+C to Python now (its
  option `-Xrs`). Its own way to end the process could crash while Java started, with exit code 134.
- **`lmproc.qc`: a step that is stopped leaves no file that is cut short and that the next run takes as complete** (known issue
  77; UPGRADING, entry 54). The caches, table 04 and its copy (`dup-apply`), the tables of `flim-flags` and the documents of
  `references` get their name only when they are complete. A cut copy of table 04 lost rows without a message; `dup-apply`
  stops now when the copy lacks rows, was changed, or ends inside its last row, and when table 04 itself does at the first run.
- **`lmproc.qc dup-apply` does not overwrite a table 04 that was changed or made again after its first run** (known issue 84).
  It makes table 04 from the copy of that first run. The change was lost without a message; now the step names it, stops and
  says what to do. A decision on an item that is not in table 04 no longer adds a row without an `item_id`: a line `WARNING`
  names the item.
- **`lmproc.qc` refuses a shortened option** (`--q` for `--qc`; known issue 85) with exit code 2. When it named a folder, the step
  ran without a run manifest and did not say so.
- **LmProc: an image whose file name has no Latin letter and no digit, or is `NA`, `None` or a similar word, no longer ends every
  run** (known issue 82). `convert` stopped there with a `TypeError`, and the images after it were not converted. The outputs
  of such an image are named `image_` and 8 characters, or `image_NA`, and `run.log` says so. All other names are as before. An
  image of this name inside a `.lif` has its spectral and FLIM analysis now (UPGRADING, entry 47), and what is filled into
  `sessions.csv` for a session folder of this name is used.
- LmProc: a combined PDF that is stopped at the moment when it gets its name has its embedded provenance record.
- LmProc: a table, a record or a manifest that Windows refuses to replace for a moment, because another program reads it, is
  written after up to three more attempts within a second.
- **Every command, on Windows with the output in a file or another program: a path with a letter that the code page does not have
  no longer ends the run** (known issue 76; UPGRADING, entry 55). Such a letter is written as its number.
- LmProc: a part of a row in `content_hashes.csv` or `source_hashes.csv`, which a full disk or a power cut can leave, no longer
  ends every later `catalog` or `convert`, and such a table that was changed after the run that wrote it is not used any
  more; when rows were only added, the others stay in use (known issue 78). `flim-flags evidence` has its scratch files in
  the temporary folder of the system, not in its output folder, where they stayed when the step was killed.
- `lmproc.qc avg-build` closes the caches that it reads. Windows does not move a folder with an open file.
- **LmProc `analyse --combine` and `qa_full_run`: figures of an earlier conversion are not taken for those of the present
  one** (known issues 62 and 66; UPGRADING, entry 51). The new status is `ANALYSIS_OF_ANOTHER_CONVERSION`. The pixel size
  and the channel names are compared as well as the planes, and `run.log` says why `analyse` makes the figures of a series
  again. A combined PDF holds only the figures that the last analysis lists; others are named in `qa_combined_pdfs.csv`.
  None is made of the figures of an analysis that was stopped, or of a series without a record of its conversion.
- **LmProc `convert`: a wrong pixel size of an `.ims` is found** (known issues 64 and 65; UPGRADING, entry 41).
  Bio-Formats 8.0.0 can give a smaller resolution level the pixel size of the full image, or an image that of another
  image in the file, and it takes a length in nanometres for micrometres; the scale bar was then wrong with status `ok`.
  X, Y and Z of every series are compared with the length of the image that the file states, in its unit. An image whose
  unit is no length (`Pixel`) gets no pixel size and no scale bar, where it had one in micrometres. Without h5py the
  image itself is not checked. A `WARNING` says for how many files a check is missing, also of those that an earlier
  version converted.
- **LmProc `analyse`: no scale bar from a pixel size whose unit is no length** (known issue 69; UPGRADING, entry 47). The
  number was taken for micrometres.
- **LmProc `analyse`: the cover of a combined PDF describes the present image** (known issue 70; UPGRADING, entry 47). The
  source format, the construct and the date were those of the last `report`, which runs after `analyse`.
- **LmProc `analyse` on Linux: the FLIM fit no longer waits for ever** (known issue 71). Its worker processes are new
  interpreters, no longer copies of a process in which Java runs. The fits have the same values. The workers end with the
  run, also after Ctrl+C.
- **LmProc `convert`: a series whose conversion ends with an error is `FAILED_NOT_CONVERTED`, not `NOT_RUN`** (known issue 73;
  UPGRADING, entry 53). The record and the tables hold the step and the error. An OME-TIFF that had its name before the error
  does not stay without a record, and `render` makes no PNG of an image without one. What a run that is stopped with Ctrl+C
  (exit code 130) had not finished is not recorded as failed.
- **Windows without long paths: PNGs and PDFs with a path of 222 or more characters get their embedded record** (known issue
  72). The temporary file of the write no longer has the name of the output, and names of 240 or more characters are opened
  in the form that Windows accepts at any length, also by `improc verify`. The length that LmProc `catalog` checks counts
  `analysis.output_root`, and the message names the folder to shorten (UPGRADING, entry 44).
- LmProc, smaller points (known issue 74; UPGRADING, entry 47): the combined PDF of an earlier run is moved to `_superseded/` when
  the analysis fails; `render` counts only PNGs that were written; `qa_full_run` finds the scale bars of an archive that was
  moved; the last line of `run.log` says that the run ended, or `exit code 1`, also for a run manifest that is not written.
- LmProc `analyse` gives a `WARNING` with the number of series whose converted image is not where the catalogue says, for
  example after it was deleted (UPGRADING, entry 47). `run.log` said only `ok 0`, and the exit code was 0.
- **LmProc `verify`: the pixel size of an `.ims` is the one that the file states** (known issue 65; UPGRADING, entry 45). An
  OME-TIFF with the wrong size of Bio-Formats was verified, and one with the right size was not.
- LmProc `report` and the cover of the combined PDF give the pixel size that is in the OME-TIFF, also when
  `convert.on_pixel_size_mismatch: vendor` replaced that of Bio-Formats (known issue 65; UPGRADING, entry 47).
  `conversion_log.csv` has the check of Z in three columns, and `status_reason`, the record and `run.log` say why a
  verification failed.
- **LmProc `analyse`: a run that was stopped leaves no gap in the tables** (known issue 66; UPGRADING, entry 52). The rows
  of the series that were analysed before the stop never got into `analysis_index.csv`, `analysis_skipped.csv` and
  `spectral_missing.csv`. They are in `<base>__analysis.json` now, and the next run takes them from there. A series of
  which a listed figure is gone, as PNG or as PDF, is analysed again. For an archive that 1.3.1 or earlier analysed, the
  rows are taken from the table, and a series whose rows are not there, or have another scale bar than the figure, is
  analysed again.
- LmProc `qa_full_run` and `analyse --combine`: figures that are gone (`ANALYSIS_FILES_MISSING`), figures without a row in
  `analysis_index.csv` (`ANALYSIS_NOT_IN_INDEX`, only `qa_full_run`) and a record that cannot be read (`UNREADABLE`) are not
  `ok`, and the files are named (UPGRADING, entry 52).
- **LmProc `render`: two channels with one name and role in a display group each have their own range** (known issue 30;
  UPGRADING, entry 39).
- **LmProc `convert`: the conversion identifier counts every companion file**, also two of one name in different folders
  (known issue 29; UPGRADING, entry 40).
- **LmProc `report`: the methods paragraph names the versions that made the files** (known issue 48; UPGRADING, entry 42).
- **LmProc `report` and `qa_full_run`: a series whose OME-TIFF is gone is `OUTPUT_MISSING`**, not `ok` (UPGRADING, entry 36).
  This also closes the case of known issue 57 in which a record could not be moved. `analyse` keeps the rows of such a
  series in its index (known issue 63).
- **LmProc `analyse`: `fit.source: ptu` requires a PTU export** (known issue 23; UPGRADING, entry 43). `analyse_lif_flim` now
  has tests that run the whole function, on a stand-in for the `.lif`.
- **LmProc `catalog`: one series with too long output paths does not stop the run** (known issue 61; UPGRADING, entry 44). It
  is held (`hold:PATH_TOO_LONG`, `path_too_long.csv`, a line `NOT CONVERTED`, exit code 1) and the others are converted. The
  length is that of the names that the series will have, not of an assumed longest channel name.
- **LmProc `verify`: damaged pixel data give a record** (known issue 33; UPGRADING, entry 45): outcome `not verified`, exit code 1,
  with the reader and its message, where a traceback ended the run without a record. A source that Bio-Formats cannot
  decode is refused with exit code 2 and a record. When the Java heap or the memory runs out, the command refuses too and
  says so, because that tells nothing about the file, unless a wrong number in the file asked for the memory.
- **LmProc `verify`: a single file that was renamed is compared** (known issue 35; UPGRADING, entry 45), because the UUID beside
  the earlier name is its own.
- **LmProc `qa_full_run`, `analyse` and `render`: a series is its output folder and its name** (known issue 50; UPGRADING,
  entry 46). With two folders that hold a series of one name, `analyse` and `render` of one of them alone dropped the
  other's rows from their tables, and `qa_full_run --match` counted the figures, fits and skipped items of both.
- LmProc `qa_full_run`: no traceback when no FLIM acquisition has a decay to fit (known issue 50).
- LmProc `convert`: a run manifest of the same second as the conversion is no evidence for a record of 1.2.0, and with
  `second_decoder.enabled: false` the names of the other series of a `.lif` are not read (known issue 51; UPGRADING, entry 47).
- **LmProc `catalog`: a file that Bio-Formats cannot open because it was cut short is called incomplete** (known issue 54;
  UPGRADING, entry 47): in the reason in `catalog_files.csv` and in a line `INCOMPLETE` of `run.log`, by the check that `convert`
  makes. The same for a `.lif` that liffile cannot read because whole blocks of its pixel data are missing. The file class
  stays `unreadable`, and the exit code 1.
- **LmProc `catalog`: session folders whose names are only numbers do not share one output folder** (known issue 28;
  UPGRADING, entry 48).
- **LmProc `catalog`: an `.oif` without its folder `.oif.files` is `header_only`** and listed in `missing_pixel_data.csv`, like a
  `.vsi` without its pixels (known issue 57; UPGRADING, entry 49).
- **LmProc `convert`: series that 1.0.0 to 1.1.0 converted are taken as done on the evidence of their run manifest** (known
  issue 49; UPGRADING, entry 50).
- LmProc `catalog`: the images of a `.lif` whose check for duplicates could not be made are in `<work_dir>/duplicates.csv` and in the new
  column `duplicate_check` of `catalog_series.csv` (known issue 22).
- LmProc `convert`: with `--jobs`, a worker process that was ended while it waited gets no file, and a note says when there
  are fewer source files than jobs (known issue 42); files that a stopped conversion left in `tif/_staging/` are named (known
  issue 45); an output made from an incomplete file that could not be moved, because another program held it open, is
  moved by the next run (known issue 57).
- LmProc `check_sources`: a file that is named and is not of a vendor format is listed, and exit code 1 when there is no
  other (known issue 57).
- LmProc `report` and `qa_full_run`: the PNGs of a series are counted by the longest output name that fits, so those of
  `X__DECON` are not counted for `X` as well.
- LmProc: a record written on Windows is recognized when the archive is read on Linux (the separators `\` and `/` are the same),
  its source files are compared, also those of a network drive, and the tables give the paths where the files are now.
- LmProc `report`: no traceback when no series is to be converted, and names that are only digits are copied as they are; and
  the parent of a cellSens projection is found in an archive that was moved (known issue 63; UPGRADING, entry 47).
- `tools/check_install.py --repo`: a clone with CRLF line ends, the default of Git for Windows, passes when the
  installation is right (known issue 67). The seven templates were reported as different, because the wheel has the LF of
  the release.

## 1.3.1 - 2026-12-23

### Added
- Zenodo DOI of version 1.3.0, [10.5281/zenodo.25541389](https://doi.org/10.5281/zenodo.25541389), listed under `identifiers` in
  `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- `KNOWN_ISSUES.md`, entries 54 and 55, both found after the release of 1.3.0: a source file that was cut short can be
  converted with status `ok` and wrong planes, and a re-run does not notice that a source file was replaced. Neither
  was new in 1.3.0. Both are fixed in this version, entry 54 in part (see below).
- **LmProc `convert` checks that a source file is complete before it is converted** (known issue 54; UPGRADING, entry 27).
  New module `lmproc/complete.py`: it reads the positions and lengths that a `.lif`, `.lsm`, `.czi`, `.nd2` or the `.ets`
  files of a `.vsi` hold about themselves, a few small parts of the file, without Java. A file that is shorter than they
  say is refused: no series of it is converted, each is recorded with the status `REFUSED_INCOMPLETE_SOURCE` and counted
  as failed, and the exit code is 1. An output that an earlier run made from the same incomplete file is moved to
  `_superseded/`. A file that was cut short so that Bio-Formats cannot open it never gets to `convert`: `catalog` lists it
  as `unreadable` with exit code 1, as in 1.3.0, and only `check_sources` (below) says that it is incomplete. This is what
  to expect of a `.vsi` with an `.ets` file that was cut short. A structure that the module does not know is never
  refused. New setting `convert.on_incomplete_source` (`refuse`, the default, or `convert`). Every record holds
  `source_check`. Tried on 103 damaged copies of nine public files. Of the 27 that 1.3.0 converted with status `ok` and
  wrong planes, 19 are refused: all 17 that were cut short, and 2 of full size with an unfilled end. The other 8 (6
  `.lif`, 2 `.lsm`, of full size with an unfilled end) are still converted with status `ok`, because a complete file can
  end in black pixels too. They are marked `ends in zeros` in `conversion_log.csv`, in `source_checks.csv` (new, one row
  per source file), in `summary.json`, in the methods text and in the last lines of `convert`. 7 copies that 1.3.0
  converted with the right planes are refused too, because other data are missing in them. Bytes behind the last data that
  a file names are no reason to refuse it. On 1,314 complete public files (`.lif` 499, `.czi` 398, `.nd2` 318, `.lsm` 99)
  the check refused none. 12 of these `.lif` have zeros up to a multiple of 4096 bytes behind their last block. 48 of the
  `.lif` and 3 of the `.lsm` are marked `ends in zeros`. In 17 of these `.lif` the zeros begin where a row of the last
  plane or the last time point begins, as after a recording that was stopped; in the others nothing points to that. Five
  more public files are not whole. The check calls four of them incomplete: two `.lif` that are cut short (5 of 47 and 18
  of 71 images are whole), and two `.czi` of 11.5 GB each, in which 2,151 of 16,400 and 173 of 14,555 blocks of pixel data
  stand behind the end of the file. A run converts none of the four: `convert` refuses the two `.czi`, and the two `.lif`
  are already `unreadable` in `catalog`. The fifth, an `.nd2` that the recording program never finished, is converted and
  marked `not closed`, and all its 141 planes are right.
- **`python -m lmproc.tools.check_sources <folder>`**: the same check for whole folders, without converting and without
  Java. It names the files that are incomplete and gives the numbers per format (`--counts`: the numbers only). `--out`
  writes a table; its name must end in `.csv`, so that it can never be that of a source file.
- `KNOWN_ISSUES.md`, entry 56: eight smaller points found by the last review of this version. All are fixed in it
  (see "Fixed"); the entry is under "Closed in this release" and names the one case that stays.
- `conversion_log.csv` has three more columns, `second_decoder_reason`, `source_check` and `source_check_note`, and `run.log`
  has a `WARNING` line where the second decoder began to read an image and could not.
- `KNOWN_ISSUES.md`, entry 54, names two more limits of the check of source files: a `.lsm` with compressed pixel
  data that is cut inside its last block, and an `.nd2` without index that is cut between two chunks or has less than
  4096 zero bytes after its last chunk. `docs/lmproc/WORKFLOW.md` and `docs/UPGRADING.md`, entry 30, say what
  `python -m improc verify` reports for a series with the status `FAILED_NOT_CONVERTED`: its OME-TIFF as MISSING and
  exit code 1, until a run converts the series. This is tested now.

### Changed
- The version is 1.3.1. It enters the `conversion_id` and the OME `UUID`, so a file written by 1.3.1 never has the
  same SHA-256 as the one written by 1.3.0; the planes are the same (UPGRADING, entry 33).
- **The OME-TIFF of a series that fails a check is written to `tif/_failed/<base>.ome.tif`**, no longer to
  `tif/<base>.FAILED.ome.tif` (UPGRADING, entry 29). `python -m improc verify` knows both places: a failed file that a
  re-run moved to `_superseded/` is not reported as MISSING, also when the series failed again under the new name.
- `python -m improc verify`: the line of a MISSING file says where it is when a later run moved it to `_superseded/` and
  its SHA-256 is still the listed one. Such a file still gives exit code 1: the folder no longer holds that output.
- **The check of source files reads more of a `.lsm` with compressed pixel data** (LZW or Deflate; known issue 54;
  UPGRADING, entry 32). Of each block of pixel data only the first byte was looked for. Now a block that begins with
  16 zero bytes is an unfilled place and the file is refused (`REFUSED_INCOMPLETE_SOURCE`, exit code 1), and zeros
  inside the last block count for `ends in zeros`. A file that is cut inside its last block is still not found. A
  `.lsm` without compression is checked as before. None of 1,075 public `.lsm` is compressed, so this was tried on a real
  `.lsm` whose pixel data were compressed for the test, with LZW and with Deflate: not refused, all 60 planes right.

### Fixed
- LmProc: files that are moved to `_superseded/` never take the place of one another. Two files of the same name that were
  moved within one second got the same name there, and the second replaced the first. The second is now called
  `<UTC time>_2__<name>`.
- LmProc `convert --force` reads every source file again. Up to 1.3.0 the SHA-256 of an earlier run was used for a
  file of the same path, size and time of change, so after a replacement by such a file the record held the SHA-256
  of the earlier one.
- **LmProc `convert`: a re-run converts a series again when its source file was replaced** (known issue 55; UPGRADING, entry
  28). The source files are compared with the SHA-256 in the record; a file is read for it only when
  `source_hashes.csv` holds no SHA-256 for its path, size and time of change. Up to 1.3.0 such a series was "already done".
- **LmProc `convert`: a source file called `<name>.FAILED` beside `<name>` keeps its OME-TIFF** when `<name>` fails a
  check (known issue 53), because the failed file no longer has the name of its output.
- **LmProc `convert`: a series whose output a re-run does not accept is no longer given as `ok` when its new conversion
  fails** (known issue 52; UPGRADING, entry 30). Before the series is converted again, the present OME-TIFF and its record
  are moved to `_superseded/` and a record with the new status `FAILED_NOT_CONVERTED` is written, with the reason and
  with `output_moved_to`. A conversion that passes replaces it. One that fails, or a run that is stopped, leaves it,
  with the error under `error`: `conversion_log.csv`, `summary.json`, `render`, `analyse` and `report` then give the
  series as failed. Up to 1.3.0 the file and its record with status `ok` stayed, and only `run.log` named the series.
  The line `NOT ACCEPTED AS DONE` now gives the path that the file was moved to; up to 1.3.0 it said that the file
  is moved also when it was not. An output whose record holds no SHA-256 (1.2.0 or earlier) is moved only when its
  source file can be opened, so a folder whose source files are on another disk keeps its files. An output that cannot
  be moved, because another program holds it open (Windows), stays under its name; the tables do not give it as `ok`.
- **LmProc `catalog`: sources without one readable file end with a message** (known issue 46; UPGRADING, entry 31):
  `catalog FAILED: no image series was found ...` in `run.log`, `catalog_no_series` under `failed` in the last
  lines, and exit code 1, in place of a traceback that ended with `AttributeError`. The other steps, `report` included,
  are not run.
- **`python -m lmproc.tools.qa_full_run` without the tables it reads ends with a message** (UPGRADING, entry 31):
  `qa_full_run: NOT VERIFIED: ...` names the table that is missing (`catalog_series.csv`, `scale_bars.csv` or
  `reports/analysis_index.csv`) and the step that writes it, and the exit code is 1. It writes no table then. Up to
  1.3.0 a run without the step `analyse` ended in a traceback with `FileNotFoundError`. A catalogue without series
  is reported in the same way.
- **Eight smaller faults found by the last review of this version** (known issue 56; UPGRADING, entry 34). None was
  seen in use, and none wrote wrong pixels into a file. Tested on files built by the tests only.
  - LmProc `convert`: when the catalogue gives an output name to another source file or series than the one of the
    record, and that record has status `ok`, the output and its record are moved to `_superseded/` and a record with
    status `FAILED_NOT_CONVERTED` is written before the new conversion, as for a changed output. Before, a new
    conversion that failed left the record of the earlier series, and the tables gave the new series as `ok`. The
    reason in `run.log` now reads `the record belongs to a different source or series: it is the conversion of
    series N of <file>`.
  - LmProc `convert`: the comparison of the source files with the record goes on after a recorded file that is not
    there. A `.vsi` of which one `.ets` file is gone and another was replaced is converted again; before, it was
    taken as done.
  - LmProc, check of source files: the pixel files of a `.vsi` are taken from every folder below `_<stem>_`, with the
    extension in small or capital letters. Before, a file called `frame_t.ETS` (where the file system tells capitals
    apart) or one in a deeper folder was not looked at, and a `.vsi` with such a file cut short was given as complete.
    Folders that are links are looked into, and names that begin with a dot are left out. A `.vsi` of which one `.ets`
    file cannot be read is still `incomplete` when another one was cut short; one with a folder that cannot be listed is
    `not checked`, no longer `complete`. `convert` refuses such a `.vsi` only when `catalog` could open it.
  - LmProc `convert`: when the catalogue gives an output name to a source file that is incomplete, the output of the
    earlier source file is moved to `_superseded/` and the record has the status `REFUSED_INCOMPLETE_SOURCE`. Before,
    the earlier record stayed, and the tables gave the incomplete file as `ok`.
  - LmProc `convert`: the failed file that 1.3.0 or earlier left of a series `x`, `tif/x.FAILED.ome.tif`, is moved to
    `_superseded/` only when the catalogue gives that name to no series. With `--jobs` above 1, the new output of a
    source called `x.FAILED` could be moved away between its writing and the writing of its record.
  - `python -m improc verify`: the failed file of a source called `x.FAILED` (`tif/_failed/x.FAILED.ome.tif`) is no
    longer reported as MISSING after a later run converted it, when there is also a source called `x.FAILED.FAILED`.
  - `python -m lmproc.tools.qa_full_run`: a `scale_bars.csv` or `scale_bar_missing.csv` without content (every series
    refused) is read as a table without rows, and a `catalog_series.csv` with only its header is reported as a
    catalogue without series (`qa_full_run: NOT VERIFIED: ...`, exit code 1); both ended in a traceback. The message
    about a missing table names every step from the first one whose table is missing to `analyse`, so `convert` is no
    longer left out.
- `KNOWN_ISSUES.md`, entry 57: small points of the check of source files, of `catalog` and of the records that stay open.
- `docs/lmproc/WORKFLOW.md` said that `missing_pixel_data.csv` lists unreadable files. It lists the files of the class
  `header_only`; unreadable files are in `catalog_files.csv`.
- `README.md` gave 600 unit tests for LmProc; version 1.3.0 has 601, this version 675.

## 1.3.0 - 2026-12-22

LmProc `convert` can work on several source files at a time (`--jobs`), a re-run checks the content of every output
that it takes as done, and Java and Bio-Formats come only from the environment that runs ImProc. The pinned
environments and lock files are those of 1.2.0. No setting of 1.2.0 was removed or renamed, and the one new setting,
`convert.jobs`, has the default 1, so a configuration file of 1.2.0 is accepted as it is.

Upgrading from 1.2.0: [docs/UPGRADING.md](docs/UPGRADING.md) lists every change below that alters the result, the
exit code or an output name of a run that worked with 1.2.0, with what you see and what to do. Open and closed known
issues: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

### Added
- **LmProc `convert` can run source files in separate worker processes** (`--jobs N`, or `convert.jobs: N` in the
  configuration; default 1). With the default nothing changes: no process is started and the outputs, the records and
  `run.log` are as before. With N above 1, up to N source files are converted at a time, each in a worker process
  that has its own Java virtual machine and runs every check of the conversion (new module `lmproc/jobs.py`; the
  run with one job goes through the same function, `convert_file`). Only the process that was started writes
  `run.log`, `source_hashes.csv` and the manifests; it applies what the workers send in the order of the catalogue,
  so the counts, the rows and the order of the log lines do not depend on which worker finishes first. Every line of
  a file carries `[file i/n]` in `run.log`; the lines of a later file appear when the files before it are finished.
  A source file that reads the outputs of another one (a projection made by the acquisition software) waits for it.
  A worker process that ends without reporting fails the unreported series of its own file only: `run.log` names
  the process, its exit code and the file, the other files go on, the exit code is 1, and the next run converts what
  is missing (resume by `output_sha256` as before). A `--jobs` or `convert.jobs` below 1 is refused with exit
  code 2. The SHA-256 that a worker computed of an output it wrote is handed to the process that writes the
  manifest (`improc.provenance.hand_over_digests`, `take_digests`) and used there only for the same run and only
  while the file still has the size, the times and the file identity it had when it was hashed; otherwise the
  manifest reads the file, as before. Each job costs about the memory of one run with one job; measured times and
  memory, and the limits (known issue 42), are in section 3.2 of `docs/lmproc/WORKFLOW.md`. Tests:
  `tests/lmproc/test_convert_jobs.py` (15 tests) and `tests/improc/test_provenance.py` (6 tests).
- **`python -m lmproc.tools.qa_full_run` takes `--match`, `--match-base` and `--limit`** (known issue 37), which select
  series exactly as on `python -m lmproc` (the same function, `lmproc.cli.select_todo`, then the first N, on the same catalogue).
  Up to 1.2.0 it always checked every series that the catalogue had to convert, so after a run limited with these
  options it ended with exit code 1 and called the series the run had not selected "NOT ok". Given the run's
  options it now checks only the series the run selected, and limits the scale-bar and FLIM tables to them; without
  them it checks every series, as before, and its message now says how many of the series not ok were not run (no
  conversion record) and that the run's options can be given. `qa_summary.json` gains `scope` (the three options),
  `series_in_catalogue_to_convert` and `conversion_not_run`; `series_to_convert` counts the series in the scope.
  An invalid expression or a negative `--limit` is refused with exit code 2, as on `python -m lmproc`, and a scope
  that holds no series ends with exit code 1 and "NOT VERIFIED: ... nothing was checked" (a catalogue without series
  to convert stopped it with a traceback before). It reads the catalogue as the run does, with text columns as text. Tests:
  `tests/lmproc/test_failed_conversions.py` (`TestQaScope`, 5 tests; 4 fail with the code of 1.2.0, the fifth
  passed there only because the options did not exist).
- `improc.version`, `lmproc.version` and `emproc.version`, the same text as `__version__`:
  `python -c "import improc; print(improc.version)"` now prints the version instead of stopping with
  `AttributeError`. The line of `docs/INSTALL.md` ("Check the installation"), which prints `__version__` of the
  three packages, is unchanged. Test: `tests/improc/test_version.py`.
- Zenodo DOI of version 1.2.0, [10.5281/zenodo.25260313](https://doi.org/10.5281/zenodo.25260313), listed under `identifiers` in
  `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`. `NOTICE` now gives version 1.2.0 in its citation
  (it still named 1.1.0).

### Changed
- `KNOWN_ISSUES.md`: entries 32, 36 to 41, 43 and 44 are closed in this release, entry 45 in part. Entries 49 to 53
  are new: a re-run converts the series of 1.0.0 to 1.1.0 again, two faults of `qa_full_run`, two small points of
  `convert`, tables that keep the status `ok` for a changed output whose new conversion fails, and a source named
  `<name>.FAILED` that can lose its OME-TIFF (also in 1.2.0). Entries 46 and 48 are new, and both are also in 1.2.0: a source without one readable file ends `catalog` in a traceback (exit
  code 1), and the methods paragraph names the versions of the report run, not of the conversion. Entry 47 is new and
  closed in this release: `report` named fixed microscopes. `docs/UPGRADING.md` has a section "From 1.2.0 to 1.3.0"; the entries for 1.1.0 keep their numbers.
- **LmProc `convert` and `report` count the series that no second decoder compared** (known issue 40). A second
  decoder independent of Bio-Formats exists for `.lif` and `.nd2` only, and `second_decoder.enabled: false`
  switches it off; a series of any other kind is recorded with `second_decoder.status` "not compared" and passes
  when every other check passes. That is unchanged, and so are the series that pass and the exit code. Up to
  1.2.0 the counts did not tell the two apart: `convert: ok N` and `series_converted_ok` held both. Now
  `run.log` has a second line after `convert: ok ..., failed ..., already done ...`:
  `convert: second decode of the N series ok or already done: compared and equal A, not compared B` (and
  `not recorded C` for records that hold no second-decode entry; a series already done is counted from its
  `conversion.json`); `reports/summary.json` and the `summary:` line of `run.log` gain
  `second_decode_of_series_converted_ok` (`identical`, `not_compared`, `not_recorded`); and
  `reports/conversion_log.csv` gains the column `second_decoder` (`identical`, `MISMATCH`, `not compared`,
  `not recorded`; empty for a series not run). Tests: `tests/lmproc/test_core_failure_reporting.py`
  (`TestSecondDecodeCounted`, 4 tests, and `TestReport`).
- LmProc documents: `lmproc/README.md` ("Run", step 2) states the values that `organism_confirmed` in
  `sessions.csv` takes (a two-letter organism code, the first letter a capital: a code of `naming.organisms`, `Xx`
  for none or an unknown organism, `Mx` for more than one; any text other than an empty cell confirms the row and
  is used in the folder name as written, so letters only), and a new step 5 says which folder to give
  `python -m improc verify` after a run: `output_root`, which also covers `work_dir` when it lies inside
  `output_root` as in the template, and each of `work_dir` and `analysis.output_root` that lies elsewhere. The
  template `config/lmproc/pipeline.example.yaml` no longer says that "output_root is always excluded as well",
  which read as if the output could be placed inside a source folder; it now says that `output_root` must lie
  outside every source folder, that the command line refuses it there with exit code 2 ("outputs must not be
  written into a source folder"), and that the scan never enters it. The same points are in `RUNNING.md` and
  `docs/lmproc/WORKFLOW.md` (sections 3.1, 3.6 and "Output folder names"). `emproc/README.md` no longer gives the
  version as 1.1.0.
- `README.md` shows one DOI badge, that of the all-versions DOI
  [10.5281/zenodo.24947971](https://doi.org/10.5281/zenodo.24947971), which always opens the latest version; the
  second badge, of version 1.0.0, is removed.
- `README.md` "Installing" gives each way to install, side by side: from PyPI with pip (`improc-microscopy`, with
  the line that installs exactly one version, and the conda line that adds Java and Bio-Formats for LmProc), from a
  clone with the pinned conda environments, and from conda-forge, which is marked as submitted and not yet
  available; and how to check an installation. "Systems and versions tested" names the second decode of Nikon
  `.nd2` files by `nd2`; "Running on your own files" says how the commands run after a pip installation; "Layout"
  lists `pyproject.toml`, `docs/INSTALL.md`, the workflows and the Linux lock files.
- LmProc `convert` writes `meta/<base>.proj.npz` while the OME-TIFF is checked, in a thread of its own
  (`lmproc.convert.BackgroundSave`), and no longer after the checks; compressing the projections took a large part
  of the time of a large series. No check is removed or changed. The file is the one that was written before: the
  same call with the same arrays, which nothing changes once the last plane is read. It is written to
  `tif/_staging/` and moved to `meta/` after the checks, at the place where it was written before. A `proj.npz`
  that cannot be written stops the series with the same error as before; the difference is that the error now
  comes before the OME-TIFF is moved out of `_staging`, so no OME-TIFF without a record is left under its final
  name and an earlier conversion of the series stays as it was. The time saved is at most the time of the checks
  of the same series; the next series does not start before the file is written. Tests:
  `tests/lmproc/test_core_failure_reporting.py` (`TestProjectionWrittenDuringTheChecks`, 4 tests).
- LmProc `convert` serialises the OME-XML of the reader once per source file (`lmproc.convert.source_ome_xml`)
  and no longer once per series. The reader fills its metadata store when the file is opened and nothing writes to
  it afterwards; on 12 public sample files the text was the same for the series of a file (the first six series
  of each file were compared, after planes and metadata had been read in between). Each series still parses a
  copy of its own, so the OME-XML written into each OME-TIFF is unchanged. **The two schema validations
  per series are both kept**, because they are of two different documents: the first is of the OME-XML with its
  TiffData entries, the second of the same document after the provenance annotation is added, which is the text
  that the file holds. Tests: `tests/lmproc/test_core_failure_reporting.py` (`TestSourceOmeXmlSerialisedOnce`,
  2 tests).
- The run manifest no longer reads a second time an OME-TIFF that LmProc `convert` hashed in the same run.
  `conversion.json` holds the SHA-256 of the output, taken directly after the checks; the manifest written at the
  end of the run hashed the same file again. The digest is now computed by
  `improc.provenance.file_sha256_remembered`, which keeps it in the process together with the size, the
  modification time, the change time (on Windows the creation time) and the file number of the file, and
  `write_manifest` uses it only while the file still has all of these; in every other case, and for every other
  file, the manifest hashes the file as before. A digest is kept only when it was computed from the file in the
  same run (`start_run` drops all of them); one that was read from a record, as in the check of a re-run, is
  never used. A file that changes while it is hashed is not kept. What this rests on: a change of the file after
  the hash that leaves size, both times and file number as they were is not seen by the manifest, which then
  lists the digest of the file as it was verified, so `python -m improc verify` reports that file as changed.
  The manifest's content is unchanged. Document: `docs/PROVENANCE.md`. Tests: `tests/improc/test_provenance.py`
  (`TestManifestDigestOfThisRun`, 6 tests), `tests/lmproc/test_core_failure_reporting.py` (3 tests in
  `TestResumeChecksTheOutput`).

### Fixed
- **`python -m improc verify <folder>` checks every output that the manifests of the folder describe** (known
  issue 43). A run lists in `improc_manifest.json` only the files it created or changed and moves the previous
  manifest to `_superseded/`; `verify` checked the current manifests only. After a run that rewrote only some
  outputs (an LmProc `convert` re-run with series "already done", or one that only wrote the SHA-256 into records
  of 1.2.0), the outputs of the earlier run were not checked and the command printed "OK" with exit code 0, also
  when one of them had changed. Given a folder, without `--include-superseded`, each file that any manifest below
  the folder lists is now checked once, against the newest manifest that lists it (`improc.cli.earlier_entries`):
  a current manifest is newer than every superseded one; the superseded manifests are ordered by the start of their
  runs, or, if one of them does not hold it, by the UTC time in the file or folder name. Paths are
  resolved against the output folder of their manifest (`improc.provenance.manifest_base`), so nested output
  folders do not mix. A file whose newest entry is in a superseded manifest is checked as it lies in the folder,
  never against an archived copy in `_superseded/<UTC time>/`, with the class of that entry. A file that a later
  run replaced, and lists, is checked against the later manifest only. So is a series that failed a check in one run
  and was converted by a later one: `<base>.FAILED.ome.tif`, which the later run moved aside, is not reported as
  missing when a newer manifest lists `<base>.ome.tif`. What the command prints, changed:
  - each superseded manifest that supplied a file has a line `manifest <path>: N of M files checked (listed in no
    newer manifest) (x data, y run-record)`, followed by its differences;
  - the summary counts these manifests and files and, when there are any, gains the clause `; K file(s) checked
    against an earlier run's manifest`;
  - `N superseded manifest(s) not checked (--include-superseded)` counts only the superseded manifests that
    supplied no file;
  - a superseded manifest that cannot be read, or lists no file, ends the command with exit code 2, as a current
    one does (up to 1.2.0 it was not opened without `--include-superseded`);
  - a folder that holds superseded manifests only is checked (up to 1.2.0: exit code 2, "no improc_manifest.json
    below ... (N superseded manifest(s) left out; add --include-superseded)").

  Unchanged: the exit codes, `--include-superseded` (every manifest in full, in its own right), a manifest file
  given directly, and everything a run writes (the manifest format and the files it lists), so folders written by
  1.2.0 are covered. `improc.provenance.check_manifest` is now made of `manifest_entries` and `check_entry`, with
  the same result. Tests: `tests/improc/test_run_record.py` (`TestVerifyCommand`, 15 new tests) and `tests/lmproc/test_core_failure_reporting.py`
  (`test_after_the_rerun_improc_verify_still_checks_the_output`).
- **LmProc `convert`: a re-run takes a series as done only when the OME-TIFF has the SHA-256 that its record holds**
  (known issue 38). Up to 1.2.0 a re-run compared only the size of the output with `output_bytes` in
  `conversion.json`: an OME-TIFF in which one byte had changed without a change of size was counted under
  "already done" and the run ended with exit code 0. `conversion.json` now holds `output_sha256`, the SHA-256 of
  the output as the conversion left it (also for a `.FAILED.ome.tif`), and a re-run reads the file and compares
  size and SHA-256 (`lmproc.convert.resume_state`). An output that differs from its record is named in the log
  ("NOT ACCEPTED AS DONE <folder>/<base>: the output is not the file that was verified: ..."), converted and
  verified again, and the changed file and its sidecars are moved to `_superseded/`. **A record written by 1.2.0
  or earlier holds no SHA-256, so its size alone never makes its output done.** Such a series is taken as done
  only on the evidence of the run manifest of the run that converted it (`lmproc.convert.manifest_evidence`):
  `improc_manifest.json` of `output_root`, or one kept in its `_superseded/` folder, counts when it lists the
  `conversion.json` with the SHA-256 that the record file has now, its run started no later than the conversion
  (`created_utc` of the run against `converted_utc` of the record), and it lists the OME-TIFF with a size and a
  SHA-256. The output is read and compared with these. On a match the SHA-256 is written into the record
  (`output_sha256`, and `output_sha256_from` naming the manifest and its run; the record as it was is moved to
  `_superseded/`), the log says "ACCEPTED AS DONE <folder>/<base>: ...", and later re-runs use the record alone.
  On a difference the series is converted again as a changed output. The manifest of a later run is refused,
  because 1.2.0 took a series as done by size and such a manifest can list a file that had already changed. With
  no such manifest (it was deleted, the outputs were moved without it, the record was edited, or it was written by
  1.0.0 to 1.1.0: known issue 49) the log says so
  and the series is converted again, the present file moved to `_superseded/`: there is then no digest from the
  time of the verification to compare with, so accepting the file would repeat the fault. What the manifest
  cannot show: a change between the checks of a series and the end of that same run, when the manifest was
  written (a record of this version takes the digest directly after the checks), and it relies on the clock of
  the computer not having been set back during that run. The cost: every re-run reads each output once; each
  conversion reads its output once more to record the digest. The converted files are unchanged. `--force`
  converts without the check, as before. Documents: `lmproc/README.md`, `docs/lmproc/WORKFLOW.md` ("Re-run"),
  `KNOWN_ISSUES.md`, the help text of `python -m lmproc`. Tests:
  `tests/lmproc/test_core_failure_reporting.py` (`TestResumeChecksTheOutput`, 9 tests; 7 fail with the code of
  1.2.0, the other two are the unchanged skip and the failed record; `TestRecordWithoutDigestAndRunManifest`,
  9 tests).
- **LmProc `convert` writes `conversion.json` whole, and an earlier record never describes a newer OME-TIFF**
  (known issue 39). Up to 1.2.0 the record was written straight to its name, so a run that stopped during the
  write (a full disk, a stop of the process) left a part of a record there; and when a series was converted again
  (`--force`, or an output that a re-run did not accept), the new OME-TIFF took its name while the record of the
  earlier conversion was still in place, so a run that stopped between the two steps left a new file beside a
  record of status `ok` that described the old one. Now `conversion.json` and `original_metadata.json` are
  written to a temporary file in the same folder (`.<name>.<random>.tmp`, which run manifests do not list),
  flushed to disk and renamed in one step (`lmproc.convert.write_json_atomic`), and the earlier record is moved
  to `meta/_superseded/` before the new OME-TIFF takes its name. A run that stops in between leaves an OME-TIFF
  without a record, which a re-run converts again ("no conversion record"), as it did for a first conversion that
  stopped there. The bytes of the two files are unchanged. Tests: `tests/lmproc/test_core_failure_reporting.py`
  (`TestRecordWrittenWhole`, 3 tests; 2 fail with the code before, the third states that the bytes are those
  of a plain `json.dump`).
- **`--match` or `--match-base` with a group in the expression** (such as `"(a|b)"`) no longer prints the pandas
  warning "This pattern is interpreted as a regular expression, and has match groups". The selection now uses
  Python's `re.search` on each path or base name instead of `Series.str.contains`, which gave that warning for every
  expression with a group; the rows selected are the same (case-insensitive, as before). Test:
  `tests/lmproc/test_analysis.py` (`TestSelectTodo.test_group_in_regex_gives_no_warning`, fails with the code of
  1.2.0).
- **LmProc takes the Bio-Formats jar and the JVM only from the environment that runs Python** (known issue 36;
  [issue 30](https://github.com/reillyperovich/ImProc/issues/30)). Up to 1.2.0, `lmproc/bf.py` also searched
  `CONDA_PREFIX`, `sys.base_prefix`, the interpreter's folder and the folder above it, and for the jar tried the
  recursive pattern `**/bioformats_package.jar` in each. In a conda environment on Windows, `python.exe` sits at the
  root of the environment, so the folder above it holds the other environments or is the root of a drive: an
  environment without `bftools` (a pip installation, for example) then ran with the jar of another environment,
  whose Bio-Formats version can differ from the pinned 8.0.0, and a large drive could take long to search. Now,
  unless `LMPROC_BF_JAR` and `LMPROC_JVM` name the files, only fixed places inside `sys.prefix` are tried, in this
  order: for the jar `bin/` (where every bioconda build of `bftools` puts it), `Library/bin/` and
  `share/bftools*/`; for the JVM the places of conda-forge's `openjdk` (`Library/lib/jvm/bin/server/jvm.dll`,
  `lib/jvm/lib/server/libjvm.so`, `lib/jvm/lib/server/libjvm.dylib`), then those of `openjdk` builds made before
  July 2022, which put the JDK into the environment itself (`Library/bin/server/jvm.dll`, `lib/server/libjvm.so`,
  `lib/server/libjvm.dylib`). Then, for the JVM only, JPype's default (`JAVA_HOME`, then the system's Java), unless
  it lies inside another conda environment: activating a conda environment that has `openjdk` sets `JAVA_HOME` to
  that environment's Java, which is now refused, with a message that names it, when ImProc runs from a different
  environment (also when `JAVA_HOME` is a symbolic link into that environment). No pattern is recursive, the prefix is matched literally even when its name holds `[`, `*` or `?`,
  and the matches of `share/bftools*/` are taken in sorted order. What changes for a run:
  - In an environment created from `environment-lmproc.yml` and run with its own Python: nothing; its own jar and
    JVM are used, as before.
  - In an environment without `bftools`: `python -m lmproc` and `python -m lmproc verify` stop with exit code 2
    ("could not start", nothing run), and `python -m improc quickstart --arm lm` reports LmProc as not run in this
    environment, where they ran with the jar of another environment. If the activated conda environment has a jar,
    the message names it and says that it is not used.
  - In an environment without `openjdk`, while another conda environment that has it is activated: the same, where
    they ran with the Java of the activated environment.
  - In an environment without `openjdk` and with a Java outside every conda environment (a system Java, or a
    `JAVA_HOME` outside every environment): that Java is still used, so that an installation with pip and the
    system's Java keeps running, but no longer silently. When the JVM starts, one line on standard error
    ("lmproc: note: no JVM in the environment that runs Python ...") names the JVM library and `JAVA_HOME`, and the
    run records `jvm_found_by: jpype default`. With `LMPROC_JVM` set to that library the line is not printed.
  - An `LMPROC_BF_JAR` or `LMPROC_JVM` that names no file (or a folder) stops with exit code 2; before, it was
    passed over and the search went on.
  - A virtual environment made from a conda environment no longer takes that environment's jar or Java: set
    `LMPROC_BF_JAR` and `LMPROC_JVM`.

  What a run used is recorded under `versions` in `run_config.used.yaml` and in `<name>.verify.json` of
  `lmproc verify`: `bioformats_jar` and `bioformats` as before, and now also `jvm` (the JVM library given to JPype),
  `jvm_found_by` (the step of the lookup that found it: `LMPROC_JVM`, `sys.prefix` or `jpype default`) and
  `java_home` (the home folder of the Java that ran), beside `java` (its version; until now only in
  `run_config.used.yaml`). A path found inside `sys.prefix` is written normalised; one named by `LMPROC_BF_JAR` or
  `LMPROC_JVM`, or given by JPype, is written as it comes.
  Documented in `docs/INSTALL.md` ("Java and Bio-Formats for a pip installation", lookup order; note on
  `CONDA_PREFIX` for Linux and Slurm clusters), `lmproc/README.md`, `docs/lmproc/WORKFLOW.md` and
  `THIRD_PARTY_NOTICES.md`. Tests: `tests/lmproc/test_bf_locate.py` (33 tests: Windows conda and POSIX layouts,
  another environment's jar under the folder above the interpreter, under a drive-like root, in `CONDA_PREFIX` and
  in `sys.base_prefix`; the `JAVA_HOME` of an activated other environment or of the base of a virtual environment,
  refused, and used when `LMPROC_JVM` names it; a `JAVA_HOME` inside the running environment and a system Java,
  used; the order of the jar places and of all six JVM places; no recursive pattern and no recursive glob; a prefix
  with glob characters; the environment variables, a folder among them; exit code 2 of `python -m lmproc` and of
  `python -m lmproc verify` when a variable names no file; the line on standard error for a Java outside the
  environment, and its absence with `LMPROC_JVM`, with a Java of the running environment and with a refused one;
  three tests with the real `jpype.getDefaultJVMPath()` and a stand-in JDK under `JAVA_HOME`: in another
  environment, linked into another environment, and outside every environment). On Windows, in the environment of
  `environment-lmproc.lock.txt`, 26 of the 33 do not pass with the `lmproc/bf.py` of 1.2.0 (15 failures and 11
  errors), and with the current code 32 pass and one is skipped (the symbolic-link test, where the account may not
  create links).

- **LmProc `convert` and `lmproc.tools.crosscheck_lif`: the second decode of a `.lif` no longer pairs a tile with
  a later image of the same name (known issue 32).** Without a LAS X UniqueID, the liffile image of a series is
  found by the series name and its occurrence among the series of that name. Bio-Formats gives each tile of a
  tile scan as a series with the scan's name, and liffile gives the scan as one image; up to 1.2.0 every image
  took one occurrence, so in a file with a tile scan and, after it, another image of the same name, the second
  tile was paired with that image. With equal sizes and data type the pixels of two different images were
  compared: the tile was reported `FAILED_VERIFICATION` (second decoder `MISMATCH`) and written as
  `<base>.FAILED.ome.tif`, although nothing was wrong with it. Now a tile scan takes one occurrence per tile
  (`lmproc.naming.resolve_image`, the resolver of the catalogue, with the same rule: the tiles are counted only
  when the counts add up to the number of series of that name; names are compared without leading and trailing
  spaces of each path component). A tile is paired with its tile scan and recorded as `not compared`
  (dimension M), as the first tile already was; the image after the scan is compared with itself. No wrong
  conversion passed because of this, before or now. `lmproc/verify.py`: `lif_image_for_series`,
  `second_decode_lif` and `second_decoder_check` take `n_series`; new `lif_series_occurrence(src, series)`,
  which both callers use and which reads the series names once per source. Tests:
  `tests/lmproc/test_second_decoder.py` (4 new, with stand-ins of liffile; none passes with the code of 1.2.0:
  with its arguments, the second tile gives `MISMATCH` against the later image). Not run on a Leica file with
  a tile scan and a later image of the same name.

- **`paper/demo/fetch_open_data.py` no longer stops at the first source with git exit code 255.** The script
  makes a blob-less clone at the fixed commit and checks out the listed paths, so git fetched the blobs during
  the checkout. With git 2.56.1 on Windows that checkout ended with "unable to read sha1 file" and exit code
  255 although the blobs had arrived (the same checkout, repeated, succeeded); the script showed a Python
  traceback without git's message. Whether other versions of git do the same was not tested. Now the script
  reads the ids of the listed blobs (`git ls-tree`), fetches them, and checks out afterwards, so the checkout
  fetches nothing. A path that the commit does not hold, and any failure of git, stop the script with a
  one-line reason and git's own message. The checkout is made with `core.autocrlf=false`, so that a text file
  cannot arrive with other line ends than the commit has (the files of the table are binary and were not
  affected; each is checked against its SHA-256 as before). Run on Windows after the change: 24 files checked
  against `open_data_sources.json`. Tests: `tests/tools/test_paper_evidence.py` (5 new, with a local git
  repository as the source; skipped when git is not installed).
- LmProc: the reason recorded with the pixel-size tolerance of `.vsi` no longer says that no public `.vsi` was
  available. Public `.vsi` files exist (OME sample archive, folder `CellSens/evident`); three were converted after
  1.2.0, and on the 6 of their 11 series for which the file holds a vendor value, X and Y agreed with a relative
  difference of 0 (Z is not compared; the other 5 series were not checked, for want of a vendor value). The
  licence of these files was not established, so they are in no fetch script and no test, and the tolerance still
  rests on the measurement of 2026-12-12 on files that are not public. The tolerance (1e-9) and the check are
  unchanged; the text `tolerance_reason` in each new `conversion.json` is the new one. Same correction in
  `KNOWN_ISSUES.md` (entry on the pixel size) and `docs/lmproc/WORKFLOW.md`. Test:
  `tests/lmproc/test_readback_metadata.py`.
- LmProc `catalog`, decoded-hash pass (`duplicates.decoded_series`): with `decode_threads: 8` and `jvm_heap: 1g`,
  series with planes of 215 to 696 MB (three `.vsi` files, 14 series) ran out of Java heap
  (`java.lang.OutOfMemoryError: Java heap space`) when several were read at the same moment; 7 of 14 series
  failed in one measurement. Such a series was logged as "cannot read" and kept, so the run went on, but a
  duplicate among these series was not found. Now (a) the planes that are in the JVM at one moment are kept
  within a quarter of the heap the JVM may use (`Runtime.maxMemory()`); a plane larger than that is read alone;
  and (b) a series that still runs out of heap is read again alone after the other series have ended, with a
  line in `run.log`. The limit (a) lowers the number of failures but did not remove them in every run (in two
  of four passes of 8 threads, 2 and 1 of 14 series still failed; the cause was not established), which is why
  (b) exists. The digests are those of a pass with one thread (14 of 14 equal in two passes through the whole
  function, in one of which a series was read again alone). A plane that does not fit the heap when it is read alone still cannot be read; raise `jvm_heap`.
  Measured on the 14 series: one thread 386 to 448 s, 8 threads 292 to 387 s. No setting was added and no
  default changed. Tests: `tests/lmproc/test_catalog_formats.py` (`TestDecodedHashWithinTheJavaHeap`).
- **LmProc keeps the git commit when the check for local changes fails or is slow, and takes no index lock**
  (known issue 44). Up to 1.2.0 the commit was read and `git status --porcelain -- lmproc config/lmproc` was run
  inside one `try`, each with a limit of 20 s. When `git status` took longer (seen on a slow file system, on the
  first run after the checkout was made), the commit already read was thrown away: every output recorded
  `"git_commit": null` and `run.log` said `git None`, so two runs with `--identical-bytes` could differ only by how
  fast git answered; and the stopped `git status` could leave `.git/index.lock` in the checkout. Now
  (`lmproc.cli.git_commit_state`) a commit that was read is always recorded. The check for local changes compares
  the tree ids that git holds for the commit (`git rev-parse HEAD:lmproc HEAD:config/lmproc`, object lookups
  without a lock or a scan of the working tree) with `git_tree_sha()` of the two folders; equal ids mean no local
  change. Only when they differ or cannot be compared is git asked, with
  `git --no-optional-locks status --porcelain`, which does not write `.git/index`; a plain `git status` is no
  longer run. What counts as a local change is as before: a file that git ignores does not, because `git status`
  decides when the ids differ. A difference of line endings alone (CRLF for LF) is no longer a local change,
  whatever `core.autocrlf` is: `git_tree_sha()` reads text as LF, so the ids are equal and git is not asked. Each
  git call keeps its own limit of 20 s. When the check fails or gives no answer in time, the commit is recorded as read, without `-dirty`, and one line in `run.log` says so and
  names `git_tree_lmproc`. `run_config.used.yaml` gains the top-level key `git_check` (`clean`, `local changes`
  or `not checked: <reason>`); `versions` and the record have no new key, and `git_tree_lmproc` is unchanged.
  Without git or outside a checkout `git_commit` stays `None`, as before. Tests:
  `tests/lmproc/test_collect_versions.py` (22 tests).
- **LmProc `convert`: a warning when the metadata of a file will not fit `jvm_heap`, a heap failure that says
  what to change, and one retry** (known issue 45). `convert` builds the metadata of every series from the
  OME-XML of the whole source file. Measured on two `.lif` files of about 1000 series each (18.4 and 21.1
  million characters of OME-XML, Bio-Formats 8.0.0), this step alone needs a peak of about 50 to 110 bytes of
  Java heap per character, 0.8 to 1.9 GiB for these files, so with `jvm_heap: 1g` series failed with
  `java.lang.OutOfMemoryError`, different ones in each run; the heap kept between series did not grow and the
  plane reads needed at most 0.3 GiB. With `jvm_heap: 8g` every series was converted, at the same speed. Three
  changes, all in `convert_file()` (`lmproc/jobs.py`):
  - *Warning.* Before the series of a file are converted, the length of its OME-XML
    (`convert.source_ome_xml_length()`; the text is kept for the series, as before) is compared with the largest
    heap of the JVM (`Runtime.maxMemory()`). When length x 100 bytes is more, `run.log` has one line per file,
    `WARNING <source file>: the OME-XML of this file has ... characters; ...`, with the expected peak, `jvm_heap`
    and a suggested value of at least 2 x length x 100 bytes, rounded up to whole GiB (`4g` for the two files; a
    rule of thumb: `4g` was tested on the file with 21.1 million characters and `8g` on both, and every series was
    converted). The run goes on. With `--jobs N`, N times `jvm_heap` must fit the
    memory of the computer.
  - *Message.* A series that fails for Java heap has an `ERROR` line that adds: that the Java heap ran out, the
    step (building the metadata, reading planes, writing the OME-TIFF, a read-back of the written file),
    `jvm_heap`, the largest heap of the JVM, the length of the OME-XML of the file, and the value to raise
    `jvm_heap` to, as in the warning. The same text is the `reason` in `<name>.conversion.json`, which is written
    for such a series with `status: FAILED_JAVA_HEAP` and without `output` (also `error`, `step`, `jvm_heap`,
    `jvm_max_heap_bytes`, `ome_xml_characters`), so no later step takes the series as converted and the next run
    converts it and moves this record to `_superseded/`; when the output of an earlier conversion and its record
    are in place (`--force`), both are left as they are and the `ERROR` line says so.
  - *One retry.* Before a series is failed for Java heap, the source file is closed, a garbage collection is run
    (`bf.collect_garbage()`: Python, then `System.gc()`), the file is opened again (a new reader, without the
    cached OME-XML) and the series is converted once more, in the same run and, with `--jobs N`, in the same
    worker. `run.log` has a line `RETRY <folder>/<name>: the Java heap ran out during <step> (...); ...`. A
    series that passes is counted as ok, its `OK` line ends with `(after a retry for Java heap)`, and the
    summary line names the number, for example `convert: ok 18 (2 after a retry for Java heap), failed 0, ...`;
    without such a series the summary line is as before. A series is converted at most twice per run. What the
    first conversion left in the staging folder is moved to `_superseded/`, as for any conversion that starts
    again, and the outputs after a retry have the same bytes as without one. If the file cannot be opened
    again, the series not yet converted are failed. The retry helps only when the heap is close to enough; it
    does not replace a larger `jvm_heap`: with `1g` it converted 2 of the 2 series that had failed in one of the two
    files and 0 of 12 in the other.

  Not changed: how the metadata is built, the default of `jvm_heap` (`1g`: every job has its own heap, and most
  files need far less), and that a series which fails with another error has no `<name>.conversion.json` (the
  message is in `run.log`); an out-of-heap error inside a check that records "not compared" is still recorded
  so and does not start a retry. The test for this error is now one function for the catalogue and the
  conversion (`bf.out_of_java_heap()`). Tests: `tests/lmproc/test_convert_heap_retry.py`.
- **LmProc `report` no longer names a microscope that it does not know** (known issue 47). The first sentence of
  `METHODS_batch_conversion.md` always named "the SpinSR spinning-disk and BX53 microscopes" and "the Stellaris 8",
  and the column `instrument` of `worked_up_images.csv` and `worked_up_images_not_ok.csv` gave one of the three for
  every image, also for files of other vendors, since 1.0.0. The sentence now gives the number of source files
  converted in each format, for example "(3 Zeiss .czi, 12 Leica .lif)", and the paragraph ends with a `TODO` line that
  asks for the microscope and says where to find what the files record. The column keeps its name and holds "not
  determined (Zeiss .czi)"; the first page of a combined PDF shows the same text when the table is there from an
  earlier run. `summary.json` gains `source_formats_of_series_converted_ok`. The OME-TIFFs, their metadata, the PNGs and
  the measurements never held the name and are unchanged. Test: `tests/lmproc/test_core_failure_reporting.py`
  (`test_no_microscope_is_named`).
- The test that a projection waits for its parent file (`tests/lmproc/test_convert_jobs.py`) could fail on Windows
  although the conversion was right: two worker processes appended to one trace file at the same moment and one of
  the lines was lost. The lines are now written one at a time. No package code changed.

## 1.2.0 - 2026-12-15

Upgrading from 1.1.0: [docs/UPGRADING.md](docs/UPGRADING.md) lists every change below that alters the result,
the exit code or an output name of a run that worked with 1.1.0, with what you see and what to do. Open and
closed known issues: [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

### Added
- `tests/tools/test_release_metadata.py` (3 tests): `README.md` has no relative link or image; every link of
  `README.md` and `pyproject.toml` into the repository at a fixed ref names the tag of the version in
  `pyproject.toml`; that version equals the version of `lmproc`, `lmproc.qc`, `emproc`, `improc` and
  `CITATION.cff`. Reason: `README.md` is the project description on a package index, where a link relative to the
  repository does not work. The commit that sets the version of a release therefore changes the tag in every such
  link with it, or this test fails.
- README: what a reviewer of the software asks, each under its own heading: "Systems and versions tested"
  (the runner images of continuous integration, Python 3.11, the readers and where the instrument models are
  listed), "Dependencies" (every pinned package of both environments with its version, and the lock files),
  "Installing" (now with the measured installation time), "A demonstration: the quick start" (the command, its
  expected last lines and the measured time) and "Running on your own files" (the earlier "Running"). The licence
  section names the archive identifier. `tests/tools/test_readme_reviewer_sections.py` (6 tests) keeps the
  headings, keeps the dependency table equal to `environment-lmproc.yml` and `environment-emproc.yml`, and checks
  that every lock file records each pinned version.
- `.github/workflows/install-time.yml`: on a pull request that changes an environment file, the quick start or the
  workflow itself (and by hand), each arm's environment is created on Linux and Windows without any cache, and the
  quick start is run; both durations are reported as notices. The README states them as measured there.
- Line and branch coverage of the unit tests in continuous integration: `.coveragerc` (new) and four changes to
  the job `unit-tests` of `.github/workflows/tests.yml`. The job installs coverage.py 7.18.0 (Apache-2.0, test
  only) into the arm's environment before the environment is recorded, runs the three test steps under
  `coverage run` (the checks of test count and exit status are unchanged), and a further step joins the data
  (subprocesses included) and reports per package in the job log, the job summary and a notice. No threshold, no
  upload; the data stay under the runner's temporary folder. No environment or lock file changes. Reason: the
  tests start the command lines of the arms as subprocesses, and a report per arm shows which code the tests
  reach. The report leaves out the temporary copies of the packages that four tests build and run from a
  temporary folder (`*/improc_site_*/*`, `*/improc_quickstart_*/*`, `*/check_install_quickstart_*/*`,
  `*/improc_check_install_*/*`): the copies are gone at report time, and the report step otherwise stopped with
  "No source for code" on Windows after every test had passed.
- `docs/UPGRADING.md`: the changes after 1.1.0 that alter the result, the exit code or an output name of a run,
  each with what the user sees and what to do. `KNOWN_ISSUES.md` is in two parts, "Open in this release" and
  "Closed in this release" (each closed entry in one or two lines with a link to this file); the numbers stay.
- Explicit lock files for 64-bit Linux, `environment-lmproc.linux-64.lock.txt` and
  `environment-emproc.linux-64.lock.txt`: every conda package with its build, address and MD5, exported from the
  environments built from the `.yml` files in which the test suites passed (2026-12-12); the packages that pip
  installed are listed by name and version. The Windows lock files are unchanged.
- `python -m improc quickstart <new folder> [--arm auto|sem|lm]`: a first run on synthetic data, offline, from a
  clone or from an installed package. In the named folder (new or empty, outside the code folder) it builds the
  synthetic inputs of the unit tests, converts them and checks the outputs with `verify`: SEmProc (`--steps all`
  on the synthetic SEM tree of `emproc.sem.synthetic.build_tree`) wherever `emproc.sem` can be imported, and LmProc
  (conversion with both read-backs, and rendering, of a synthetic OME-TIFF) where the Bio-Formats jar and a Java
  runtime are found, as in the lmproc environment. Exit code 0 converted and verified, 1 a conversion or the
  verification failed, 2 a folder that is not new or empty or lies inside the code folder, or no arm that can run.
  The builders of the synthetic inputs are part of the package: the SEM generator moved from
  `tests/emproc/sem/synth.py` and `_helpers.py` to the new module `emproc/sem/synthetic.py`, which the tests import
  (both test files keep their names and hand out the package's code), and `tests/lmproc/test_identical_bytes.py`
  takes its source from `improc.quickstart.synthetic_lm_source`. `tools/check_install.py` runs the quick start for
  every arm the installation can run (check 8; an arm it cannot run is printed as `SKIP`). Described in
  `README.md`, `RUNNING.md` ("Quick start") and `docs/INSTALL.md`; tests in `tests/improc/test_quickstart.py`,
  `tests/lmproc/test_quickstart.py` and `tests/tools/test_check_install.py`.
- `python -m improc check-update [--timeout S]`: asks the public release list of the project whether a newer
  release exists, only when this command is run. One HTTPS GET request to
  `https://api.github.com/repos/reillyperovich/ImProc/releases/latest` with a fixed User-Agent; nothing else is
  sent (no installed version, install id or provenance record). It prints the installed version, the latest
  version and the address of the changelog at that release. Exit code 0 up to date (or newer), 1 a newer release
  exists, 2 the check could not be made, with the reason printed (default timeout 10 s). Standard library only, in
  its own module `improc/check_update.py`, which no run, step or other command imports; ImProc still has no
  automatic update check. Described in `README.md`, `RUNNING.md` and `docs/PROVENANCE.md`; offline tests with a
  stand-in for the request, and a test that no command line of the toolkit loads the module, in
  `tests/improc/test_check_update.py`.
- `KNOWN_ISSUES.md` issue 15 and `docs/INSTALL.md` now say that the lock files `environment-<arm>.lock.txt` are
  for 64-bit Windows.
- `python -m improc verify <folder or manifest>`: re-hashes every file listed in the run manifest(s) and prints one
  line per file that differs, with its class, and a summary. Exit code 0 when every data file matches, 1 when a
  data file differs or any listed file is missing, 2 for a wrong command line, a path without a manifest, an
  unreadable manifest or a manifest whose `files` is not a non-empty list (then nothing would be checked;
  `improc.provenance.check_manifest` and `verify_manifest` raise `ValueError` for it, where 1.1.0 read such a
  manifest as listing no file). Manifests moved to `_superseded/` are checked with `--include-superseded`.
- `python -m lmproc.qc <step>` writes a run manifest into each folder it writes into (known issue 14), and
  `avg-build` one into each `<root>/<session>/analysis_AVG/`; a step that stops with an exception still lists what
  it wrote.
- Tests: two runs of each arm on synthetic input with `--identical-bytes`, the second with another thread or worker
  count, compared file by file (`tests/lmproc/test_identical_bytes.py`, `tests/lmproc/qc/test_run_manifest.py`,
  `tests/emproc/test_run_record.py`, `tests/emproc/sem/test_sem_steps.py`); two runs of each arm without the
  switch: a PNG, an OME-TIFF and a PDF carry `run_id` and `created_utc` of their run, the pixels and table values
  are equal, the records differ only in the run keys, and a worker process carries the `run_id` of its run; an
  unknown value of the switch is exit code 2 on every command line; the `verify` command, the output classes,
  name-based identifiers and platform-independent `.npz` files (`tests/improc/test_run_record.py`); an unwritable
  manifest in each arm. `tests/improc/test_provenance.py` checks the record in both modes.
- Linux: the unit-test workflow also runs both arms on Linux (x86-64), with the same environment files.
  [docs/INSTALL.md](docs/INSTALL.md) gains "Linux and Slurm clusters": building the environments where there is
  internet access, a batch-job example with placeholders, and notes on submit folders, memory and environments that
  keep pip packages outside `site-packages`. Checked by hand on a Rocky Linux 9 cluster (login and compute nodes):
  `tests/emproc` 232, `tests/improc` 49, `tests/tools` 31 and `tests/lmproc` 267 tests (Java 17, Bio-Formats 8.0.0)
  with the pins of the environment files. Nothing in the packages changes.
- "Linux and Slurm clusters" also covers clusters whose compute nodes mount home read-only: outputs and the
  bytecode cache (`PYTHONPYCACHEPREFIX`) elsewhere, and the environment's own programs instead of `micromamba run`.
  With that, all four suites passed in batch jobs on such a cluster with version 1.1.0 (lmproc 267, emproc 232,
  improc 49, tools 31).
- Test workflow: each test step now ends with a status test instead of the `exit` builtin. On Linux runners a
  login shell (`bash -el`) that runs `exit` reads `~/.bash_logout`, whose `clear_console` fails without a console
  and, under `set -e`, failed steps whose tests had passed.
- Zenodo DOI of version 1.1.0, [10.5281/zenodo.24957132](https://doi.org/10.5281/zenodo.24957132), listed under
  `identifiers` in `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- Publishing workflow `.github/workflows/publish.yml`: builds the source archive and the wheel of a release tag,
  checks them (`twine check --strict`, the installation check of `tools/check_install.py`, every test suite with
  the dependencies that pip resolves) and uploads them to PyPI, or of any ref to TestPyPI, with Trusted
  Publishing (no stored token; signed attestations; an upload to PyPI waits for a maintainer's approval).
  [docs/PUBLISHING.md](docs/PUBLISHING.md) describes the one-time set-up and the release steps for PyPI and
  conda-forge. Nothing in the packages changes.
- **vEmProc `mrc`: optional cross-check with a second reader**, setting `mrc.crosscheck` (default `false`). With
  `true`, every complete volume of a mode that is read is opened again with the independent library `mrcfile`, and
  nx, ny, nz, mode, extended-header length, byte order, voxel size and a SHA-256 of the voxel values are compared
  (`mrc/mrc_crosscheck.csv`); a difference, or a file `mrcfile` cannot open, ends the step with exit code 1.
  `mrcfile` is not a dependency of the environment files: where it is not installed the cross-check is recorded as
  `not run` and does not change the exit code. Tested offline with a stand-in reader; the test with the library
  itself is skipped where it is absent. TODO: run that test with `mrcfile` installed.
- **SEmProc: setting `catalog.calibration_tolerance`** (a fraction, 0 < value < 1; default 0.005 = 0.5 %, the
  fixed value of 1.1.0): the relative difference between pixel size × columns and the stored field width above
  which the calibration check reads `mismatch`. The value used is written to the new column
  `calibration_tolerance` of `micrographs.csv` and to `report/run_info.json` (with `on_calibration_mismatch`);
  the report names it. A value outside 0 to 1 is refused with exit code 2. TODO: the reason for 0.5 % is not
  recorded.
- **SEmProc: measurement tool of the calibration cross-check**, `python -m emproc.sem.tools.calibration_agreement
  --catalog <work_dir>/catalog/micrographs.csv --out <folder>` (new package `emproc.sem.tools`; standard library
  only; no image is read). Per micrograph, `calibration_agreement.csv`: the header pixel size, the key it came
  from, whether it was scaled (and the value as stored), the columns, the pixel size from the field width (and
  height), their relative difference (with and without the scaling) and the outcome at `--tolerance` (default
  0.5 %). A summary by instrument family (`vendor`), key, scaling and column count holds counts and the largest
  relative difference only, with no file name and no value, so that a run on private data can be reported by its
  printed lines. Exit code 0 all compared within the tolerance, 1 a mismatch or nothing measured, 2 wrong input.
  The scaling of `ap_pixel_size` rests on one public micrograph today (`paper/README.md`); the tolerance stays
  0.5 % and its reason TODO until the tool has been run on instrument data. Method:
  [docs/emproc/sem/WORKFLOW.md](docs/emproc/sem/WORKFLOW.md), section 1; tests in
  `tests/emproc/sem/test_sem_calibration_agreement.py` (14).
- **LmProc: new step `verify`**, `python -m lmproc verify --source <vendor file> --series <n> --ome-tiff <file>
  --out <folder>` (module `lmproc/verify_cli.py`). It runs the comparison that `convert` runs on its own output
  on an OME-TIFF that already exists, written by any converter, against one series of its vendor source: every
  plane by SHA-256 (each plane found by its Z, C and T index), plane count, data type and sizes, channel names,
  pixel sizes, dimension order, significant bits, time increment and units, read back with tifffile and with
  Bio-Formats, and the OME-XML against the OME schema. The checked file is opened read-only; its SHA-256 before
  and after the run is recorded. New records in the output folder: `<name>.verify.json` and `<name>.verify.csv`
  (one row per check: reader, fact, source value, file value, outcome), and `improc_manifest.json`. Differences
  that do not change the image are reported by class and pass (`lmproc.verify.HARMLESS_CLASSES`: compression,
  tiling, strip layout, plane order on disk, creator, RGB sample layout, BigTIFF, an unstated `SignificantBits`
  when the source uses every bit, sub-resolutions); a value that the source does not state is listed as not
  compared; any other difference fails. Layouts that `convert` never writes are handled (SubIFD pyramids, of
  which only the full resolution is compared; BigTIFF; interleaved and planar RGB) or refused with exit code 2
  and the layout named (several OME-TIFF files, several series in one file, reduced copies in the main chain,
  RGB stored as single-sample planes). Exit code 0 verified, 1 not verified, 2 wrong input, refused layout or
  refused output folder (inside the repository or the source's folder). In `lmproc/verify.py`, new
  `ome_plane_layout` and new optional keywords of `verify_with_tifffile`, `verify_with_bioformats` and
  `compare_pixel_facts` (`plane_zct`, `source_gaps_not_compared`, `harmless`); `convert` does not pass them, so
  what it compares and records is unchanged. Method: [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md),
  section 3.8.
- **LmProc `convert`: a second decode of Leica `.lif` sources.** For every `.lif` series, liffile (no code in common
  with Bio-Formats; what the readers share: docs/lmproc/WORKFLOW.md, section 3.2) decodes each plane again, one
  plane at a time, and each must give the
  SHA-256 that Bio-Formats gave, with the same data type and sizes. A difference fails the conversion
  (`<base>.FAILED.ome.tif`, exit code 1); `conversion.json` gains `verification.second_decoder` with the status
  (`identical`, `MISMATCH` or `not compared`), the pairing (`uuid` or `name+occurrence`), the planes and, for each
  differing plane, its index, Z, C, T and both digests. Every other format, an image that liffile does not give as
  the same planes (a FLIM histogram; a dimension such as M, the tiles of a tile scan), an image found only by its
  path whose sizes differ, and a file liffile cannot decode are recorded as `not compared` with the reason; that
  neither passes nor fails. New configuration key `second_decoder.enabled` (default `true`; `false` switches the
  second decode off and each record says so). Leica LAS X XZ, XZT and XZY scans: liffile gives each frame as Z by X
  (for XZY the slower step is Y), while Bio-Formats gives the same frames as Y by X and calls liffile's Y its Z;
  the axis names are mapped to those of Bio-Formats before sizes and planes are compared, and `conversion.json`
  records the mapping (`second_decoder.axes_renamed`); checked on the public LAS X XZ example file, 88 of 88 planes
  identical (the release candidates before 1.2.0 failed these series). New functions
  `lmproc.verify.second_decode_lif`, `second_decoder_check`, `lif_image_for_series` and `lif_axes_as_bioformats`.
  No new dependency (liffile was already pinned). A `.lif`
  conversion that passed before passes unless the two decoders disagree; other formats convert as before. Later
  work for other formats: `docs/lmproc/HANDOVER.md`, Roadmap.
- **LmProc `convert`: a second decode of Nikon `.nd2` sources** (known issue 25). For every `.nd2` series, the nd2
  package (Python, no code in common with Bio-Formats; it reads each frame where the file's chunk map places it
  and steps along the rows by the row length that the file records) decodes each plane again, and each must give
  the SHA-256 that Bio-Formats gave, as for `.lif`: a difference fails the conversion (`<base>.FAILED.ome.tif`,
  exit code 1) and `verification.second_decoder` lists each differing plane with both digests (`nd2_sha256`).
  Bio-Formats series k is nd2 position k; the record names the pairing (`match` `position`; `channel_pairing`
  `planes`, or `samples_as_channels` for one RGB channel that Bio-Formats gives as three channels) and the sizes
  nd2 gives (`nd2_sizes`). A series that the two readers do not cut alike (other sizes, loops other than T,
  position and Z, several RGB channels in one file, another data type) and a file that nd2 cannot open or decode
  are recorded as `not compared` with the reason. New functions `lmproc.verify.second_decode_nd2`, `nd2_layout`
  and `nd2_plane`. **New dependency** nd2 0.12.1 (pip, BSD-3-Clause), which brings dask, ome-types and pydantic
  (THIRD_PARTY_NOTICES.md); `environment-lmproc.yml`, the extra `bioformats` of `pyproject.toml` and the lock
  files list it, and the run report records its version. A `.nd2` conversion that verified before can now fail:
  docs/UPGRADING.md, entry 7.
- `KNOWN_ISSUES.md` entries 25 to 27: three faults of Bio-Formats 8.0.0 found in public `.nd2`, `.czi` and `.ims`
  files (rows of some multichannel `.nd2` planes read with the wrong padding; OME-XML of some `.czi` files that the
  OME schema rejects; `.ims` files that it cannot read), what `convert` and `catalog` do with each, and the
  Bio-Formats version that fixes it where one does. They are outside ImProc's control.
- **LmProc `convert`: a check of the pixel size against the vendor metadata** (known issue 5). For every series,
  the X and Y pixel
  size that Bio-Formats gives is compared with the value that the catalogue reads from the vendor metadata without
  Bio-Formats' pixel-size code: for a Leica `.lif`, the image's own LAS X dimension description, read with liffile
  (length / (N − 1), the convention of Bio-Formats and of liffile: LAS X stores the length from the first to the
  last element; the image Y is the first of the Y, Z and T dimensions in the listed order, as Bio-Formats assigns
  it, so an XZ scan is compared on its Z); for a cellSens `.vsi`, the `Calibration` entry (units `10^-6m`), now kept
  whenever it is present. Relative tolerance per format (`lmproc.verify.pixel_size_tolerance`; the value and its
  reason are recorded with every check): `.lif` 1e-9, from a measurement on the 9 series to convert of the 5 public
  `.lif` files of `paper/demo/open_data_sources.json`, where the two values differ by at most 2.0e-16 (rounding),
  and on 126 series to convert of the maintainer's own `.lif` files (all within 1e-12); `.vsi` 1e-9, from a
  measurement on the maintainer's own cellSens files (48 series compared, all within 1e-12), because no public
  `.vsi` was available (TODO: repeat on a public `.vsi`). Only pass or fail per tolerance and the data type were
  reported from the runs on private files. New configuration key
  `convert.on_pixel_size_mismatch`: `refuse` (default; the series is converted and its pixels verified, but the
  result is not verified: `<base>.FAILED.ome.tif`, exit code 1), `ome` (the Bio-Formats value stays in the OME-XML
  and the scale bar) or `vendor` (the vendor value is written into the OME-XML over the Bio-Formats value and is
  used for the scale bar; source `vendor_on_mismatch` in `physical_size_written`, `scale_bars.csv` and the PNG
  text; the change is listed with the enriched fields). Any other value is refused before the run starts.
  `conversion.json` gains `verification.pixel_size_check` (outcome `ok`, `mismatch` or `not_checked`, the policy,
  whether the result was refused, the tolerance and its reason, the vendor source and convention, and per axis
  both values, their relative difference, the outcome and the reason); `conversion_log.csv` gains the columns
  `pixel_size_check`, `pixel_size_policy` and, for X and Y, `pixel_size_<axis>_bioformats_um`, `_vendor_um` and
  `_relative_difference` (`not recorded` for a record written before). Not checked, with the reason: Z (Bio-Formats
  8.0.0 takes the Z step of a `.lif` from the separate entry `dblStepSize`; the `.vsi` entry holds X and Y only),
  an axis for which either reader gives no value, the Y of an XT scan (time), and every other format (FluoView `.oif` and
  `.oib`: TODO, the keys were not confirmed). New functions `lmproc.verify.check_pixel_size` and
  `lmproc.catalog.lif_vendor_pixel_size`, `lmproc.verify.pixel_size_tolerance`, and the measurement tool
  `python -m lmproc.tools.pixel_size_agreement --catalog <work_dir>/catalog_series.csv --out <folder>` (no Java, no
  conversion: per series both values and their relative difference; a summary per format without file names or
  values, so that a run on private data can be reported by its printed lines). On the public FLIM file, three
  FLIM-analysis images of class `lasx_derived` (phasor plot, pattern-matching scatter plot, phasor mask; not
  converted by default) differ by a factor of 10 to 1,000: their LAS X descriptions give 1 m per pixel and
  Bio-Formats gives 1 mm to 10 cm (where Bio-Formats takes that value was not traced: TODO); the same holds for
  most FLIM-analysis images of the private `.lif` files (exactly 10, 100 or 1,000 times, by image width); with
  `lasx_derived.convert: true` and the default `refuse` they are not verified. A catalogue written before this change carries no vendor value, so its
  series are `not_checked` until `catalog` runs again. A run that passed before passes unless the two values
  differ by more than the tolerance. What the check shows: for a `.lif` both readers apply the same rule to the
  same stored length, so the check finds a fault in the decoding or parsing of the length and the option
  `leicalif.old_physical_size` (length / N), not a calibration error of the instrument; for a `.vsi` the vendor
  value is the raw entry as Bio-Formats lists it in the original metadata, not the value of Bio-Formats'
  pixel-size code.
- **LmProc `render`: display groups**, new setting `render.display_groups` (default none). A group renders a set of
  series, for example a labelled sample and its unlabelled control, on one display range per channel, so that a
  control without signal is no longer stretched to full brightness. Members are named `<out_folder>/<out_base>`
  (columns of `catalog_series.csv`); per channel the range is the own percentiles of a `reference` member, applied
  unchanged to every member, or `fixed` grey values `[lo, hi]` by channel name. Channels are matched by name and
  role. A member that lacks a channel of the group, has a channel without a stated range, has another pixel type,
  is a colour-camera image, has a maximum-over-time projection that the reference lacks, or is not a series to
  convert in the catalogue is not rendered: one row in `png_skipped.csv` (variant `all (display group)`) gives the
  reason, and the step ends with exit code 1. A malformed group is refused with exit code 2. A series in no group is
  rendered as before (its PNG files are the same bytes). `display_ranges.csv` gains the columns `range_source`
  (`own percentiles`, `reference`, `fixed`), `range_reference`, `display_group`, `own_lo`, `own_hi` and
  `own_percentiles` (the image's own range, so that a reader sees what a member would look like on its own); the
  PNG of a group member gains the text chunk `DisplayRange` and a `Note` that says it is not auto-scaled. New
  setting `render.label_display_range` (default `false`): burns a short label (`own display range`, `display range
  of <reference>`, `fixed display range (<group>)`) into the top left of every display copy and records it in the
  text chunk `DisplayRange_label`. Method: [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md), section
  3.3; tests in `tests/lmproc/test_display_groups.py`.

### Changed
- `README.md`: every link into the repository, and the overview figure, is an absolute address pinned to the tag of
  the version in `pyproject.toml`, because `README.md` is the project description on a package index. They name
  the tag `v1.2.0`, which resolves once that tag is pushed.
- `README.md` "Installing" and `docs/INSTALL.md` "Route 2": the line that installs from PyPI,
  `python -m pip install "improc-microscopy[all]"`; 1.2.0 is the first release published on PyPI, and the tag
  forms remain. The README no longer says that ImProc is not on a package index.
- `pyproject.toml`: the project link "Changelog" named the tag `v1.0.1`; it names the tag of the version, like
  "Installation".
- **SEmProc `render`: `png/<id>__valid.png` keeps the stored grey levels.** An 8- or 16-bit micrograph is no
  longer stretched between the 0.1 and 99.9 percentiles of its valid rows: the PNG holds the stored values at the
  stored bit depth (a 16-bit frame gives a 16-bit PNG), block means rounded half up where the frame is reduced to
  `render.max_px`, and the scale bar and label are drawn at the dtype maximum on a box at 0. Reason: the stretch
  changed brightness and contrast from what the instrument stored and, on frames with a narrow grey range, made
  the noise of the micrograph look like added grain; the scale bar did not depend on it. Only a frame of another
  dtype (float, for example), which has no stored grey scale a PNG can hold, is still mapped linearly between
  those percentiles. `render/display_ranges.csv` gains the column `mapping` (`stored grey levels` or
  `linear between display_low and display_high`); for stored grey levels `display_low` and `display_high` are 0
  and the dtype maximum and `p_low` and `p_high` are empty. `png/<id>__frame.png`, the OME-TIFF, `analyse` and
  every pixel measure are unchanged. Upgrading: [docs/UPGRADING.md](docs/UPGRADING.md), entry 16. Tests:
  `tests/emproc/sem/test_sem_measures.py` (two new tests) and `test_sem_steps.py` (`test_render` now asserts the
  stored values instead of the percentile range).
- **Documentation: what the three readers of LmProc `convert` share**. Bio-Formats,
  tifffile and liffile were described as "independent" or "unrelated".
  [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md), section 3.2, "What the three readers share", and the docstring
  of `lmproc/verify.py` now state what a check of the installed packages found: liffile shares no code or codec with
  Bio-Formats, but it has the author of tifffile and carries adapted copies of tifffile helpers, two of which run on
  every frame; a misreading of the format that liffile and Bio-Formats both make is not found; the tifffile
  read-back uses the library and Deflate codec that wrote the file; for a `.vsi`, the vendor value of the pixel-size
  check is the `Calibration` entry that Bio-Formats itself reads. The "independent check of the pixel size" is now
  called the check of the pixel size against the vendor metadata. Wording only: no behaviour, output or record
  changes.
- **Two runs give the same bytes on request.** By default the record embedded in PNG, OME-TIFF and PDF outputs
  (schema `improc-provenance/2`) names its run, as in 1.1.0: it ends with `run_id`, `install_id`, `created_utc` and
  `config_sha256`. With the switch, a run leaves these four keys out of the embedded record, so two runs of one
  version on the same source with the same settings write the same bytes into every data file, whatever the thread
  count ([docs/PROVENANCE.md](docs/PROVENANCE.md), "Two runs, the same bytes"). The switch has two forms with one
  meaning: the option `--identical-bytes`, which every command line of the toolkit takes, and the environment
  variable `IMPROC_IDENTICAL_BYTES=1`, which worker processes inherit; a value other than `1`, `0` or empty is
  refused with exit code 2. The four run keys are always in the new `run` block of `improc_manifest.json` (schema
  `improc-manifest/2`), which also says whether the switch was on (`identical_bytes`), and in the run log. The
  record otherwise keeps the tool, version, arm, step, author, ORCID, citation, repository and licence, and for a
  conversion gains `conversion_id` (SHA-256 of the source files' SHA-256, the series and the version). Readers of
  the record read files written before. In both modes: the OME `UUID` of an LmProc OME-TIFF is name-based (UUID
  version 5 of the `conversion_id`) instead of random; the `lmproc/provenance` annotation of the OME-TIFF no
  longer holds `converted_utc`, which stays in `<name>.conversion.json` (which also gains `conversion_id`); PDFs
  carry no creation date unless `SOURCE_DATE_EPOCH` is set; `.npz` files (LmProc `proj.npz`, the `lmproc.qc` caches
  and thumbnails) have the same ZIP headers on every platform; the analysis and FLIM figure side files lose
  `created_utc`; the `combine` cover page loses the time of combining; `lmproc.qc`: `per_image_mask.csv` loses its
  column `seconds` (run times per item now in `intensity_metrics_log.csv`), `verification_summary.json` loses
  `created_utc` and `seconds`, `flag_counts.json` loses `created_utc`, `INTENSITY_METHODS.md` loses the time and the
  run time, and the CSV tables of `flim-flags` (`lmproc.qc.lifetime`) lose the time in their header.
  `python -m lmproc.qc references` still writes the time into five of its outputs (known issue 19).
- **A run manifest that cannot be written ends the run with exit code 1** in every arm (LmProc, its step
  `verify` included, `lmproc.qc`, vEmProc, SEmProc), also when every step succeeded (known issue 13; before, the exit code was that of the steps
  and the reason was only printed). `improc.provenance.write_run_manifests` returns the failures in `.failed`.
- Every file entry of `improc_manifest.json` gains `class`: `data` (must match the manifest; the same bytes in two
  runs only when both were made with `--identical-bytes`) or `run-record` (a log, a file with a clock time or the
  command line; expected to differ), and the manifest explains both under
  `classes` (the record `<name>.verify.json` of the LmProc step `verify`, which holds the start time of the step,
  is a run record). `improc.provenance.verify_manifest` no longer reports a changed `run-record` file (such as `run.log`,
  which every later run in the same folder appends to) as a problem; a missing file of any class still is. This
  changes the counts of `paper/demo/recheck_manifests.py` for folders with changed run records.
- SEmProc embeds the provenance record in its OME-TIFF (second `MapAnnotation`, namespace `improc-provenance/2`)
  and PNG outputs (known issue 17); its two-folder determinism test passes with `--identical-bytes`. The entry count checked on
  read-back is that of the vendor `MapAnnotation`.
- LmProc `lmproc.tools.crosscheck_lif` now calls the comparison that `convert` runs (`second_decode_lif`). It
  reads one plane at a time instead of the whole image. Without a UniqueID, an image is now paired by its LAS X
  path and occurrence among all series of the file, as the catalogue pairs them (before: by image name among the
  series to convert). New status `not compared` (with the reason in `error`) for a FLIM image or an image with a
  dimension such as M, which before could end as `MISMATCH` or `no liffile match`; the exit code is 1 for it, as for every
  status other than `identical`.
- LmProc: the functions that compare a written OME-TIFF with its source (`expected_physical_um`,
  `ome_xml_facts`, `verify_with_tifffile`, `verify_with_bioformats` and their helpers) moved unchanged from
  `lmproc/convert.py` to the new module `lmproc/verify.py`, so that later changes to the comparison are made in one
  place and the comparison can be run on files that `convert` did not write. `lmproc.convert` still provides every
  moved name, so existing imports keep working. What `convert` compares, writes and records is unchanged.
- **LmProc: the scale bar and the OME-XML take their pixel size from one function** (known issue 5).
  `lmproc.verify.pixel_sizes_written` returns, per axis, the value written into the OME-XML (the Bio-Formats value
  of the source; only where Bio-Formats gives none, the vendor value that fills the empty field) and its source
  (`bioformats`, `vendor` or `none`). `convert` uses it for the comparison of both read-backs and for the value
  saved in `meta/<base>.proj.npz` for the scale bar; the second expression, which saved the vendor value first,
  is gone. Where the vendor value was written is taken from what `enrich_metadata` actually filled.
  New records: `conversion.json` key `physical_size_written` (per axis `um` and `source`); `proj.npz` keys
  `physical_size_x_source` and `physical_size_y_source`; column `physical_size_x_source` in `scale_bars.csv` and
  `scale_bar_missing.csv`; PNG text `PixelSize_source`, and the source named in `ScaleBar_calibration`. A
  projection written by 1.1.0 or earlier carries no source; its PNGs say `not recorded`.
  What changes for a run: (1) when Bio-Formats gives a Y and no X pixel size and the vendor metadata give both,
  the bar's Y value (used only for the anisotropy note) is now the Bio-Formats Y that the OME-XML holds, not the
  vendor Y; (2) when Bio-Formats gives a pixel size in a unit without a length (for example `pixel`) and the vendor
  metadata give one, the vendor value is not written (as before), so it is no longer expected by the read-backs
  (the conversion failed before, on a value that was never written) and no scale bar is drawn from it (one was
  drawn before). Every other run gives the same values; only the new keys, column and text are added.
- **LmProc `convert`: the read-back covers the whole OME-XML.** (1) New check of the write,
  `verification.ome_xml_write_check` in `conversion.json`: after writing, the OME-XML block (ImageDescription of
  the first image file directory) is read back from disk as raw bytes and compared byte for byte with the text the
  writer was given; the SHA-256 of both is recorded. The one normalisation is the removal of the trailing NUL
  byte that ends a TIFF ASCII field (`normalisation`, `normalisation_applied`). It checks the write, not the
  agreement with the source. A difference fails the conversion (`<base>.FAILED.ome.tif`, exit code 1).
  (2) Both read-backs compare with the source, as `checks.pixel_facts`: the dimension order, the significant
  bits, the time increment (in seconds) and the unit of each physical size and of the time increment. The Z step
  (`PhysicalSizeZ`) has been compared since 1.1.0. A fact a reader does not expose is recorded as not compared,
  never as passed. New method `lmproc.bf.Source.pixel_facts`. (3) The Bio-Formats read-back counts the image file
  directories with the Bio-Formats TIFF parser (`checks.ifd_count`) and fails when the count differs from the
  number of planes; before, a file without its last directory passed this read-back when the missing plane was
  blank (the tifffile read-back already counted them). (4) The tifffile read-back fails when the number of channel
  names differs from the expected number (`checks.channel_count`); before, it passed when every expected name was
  among the names found. A run that passed before passes now unless the written file differs from its source in
  one of these facts; the synthetic conversions of the test suite are unaffected.
- **LmProc `catalog`: a file directly in a source folder is named as its own session** (known issue 3). Its
  session name for the output folder is the file's stem (`name_session_rule` reads `own-file`), not `root`.
  Unrelated files that lay directly in a source folder no longer share one output folder. **Output folder names
  of existing runs change** for such files, and `sessions.csv` gains one row per file in place of the row with an
  empty session. Files in session folders are unaffected.
- **LmProc and vEmProc refuse an output folder inside a source folder** (known issues 6 and 11), as SEmProc
  already did. LmProc refuses `work_dir`, `output_root`, `config_dir` or `analysis.output_root` inside (or equal
  to) a folder of `sources`; vEmProc refuses a `work_dir` inside (or equal to) a folder of `inventory.roots` or
  `versions.roots`. Both end with exit code 2 before anything is written. A layout that worked before because
  `catalog` skipped the output folder now has to move the output folder out of the source folder.
- **LmProc: `analysis.combined_dir` must be a plain folder name** (known issue 6): no path separator, no drive,
  not absolute, not `.` or `..`. Any other value is refused with exit code 2 before anything runs.
- **LmProc `analyse`: an image name or occurrence that does not exist in the `.lif` is reported, never replaced by
  another image** (known issue 2). The spectral detection windows and the lifetime track used to fall back to the
  last image of the same name when the k-th one did not exist. Now the series gets a row in
  `analysis_skipped.csv` (kinds `spectral_windows`, `emission_profile` and `flim`) whose reason names the image,
  the occurrence and how many images of that name the file holds. This row does not change the exit code: the
  series is analysed without that track, as before when no FLIM data were found.
- **LmProc `intensity-report` checks the four tables it read without checking** (known issue 9):
  `thresholds_ratio.csv`, `per_image_channel_ratios.csv`, `sensitivity.csv` and `reference_leave_one_out.csv`
  must be readable, hold their required columns, have row keys that match the tables they come from
  (`thresholds.csv`, `per_image_channel_metrics.csv`, `intensity_flags.csv`, the catalogue) and not be empty
  where those tables say they hold rows. A problem is a failed hard check (`input_table_problems` in
  `qa_checks.json`; exit code 1; the later steps refuse the tables), with one line per table on the error stream.
- **vEmProc `session-read`: a failed layout control now ends the step with exit code 1** (known issue 10). New
  setting `session_read.controls`: `enforce` (the default) makes a failed check of kind `control` end the step with
  exit code 1 after the tables are written; `report` keeps the behaviour of 1.1.0 (the control is written and
  counted, the exit code is not changed). Any other value is refused with exit code 2 before the step runs.
  **Runs whose layout controls failed, and which ended with exit code 0 in 1.1.0, now end with exit code 1.**
- **vEmProc `mrc`: the byte order of an MRC file is read from its machine stamp** (bytes 212 to 215: `0x44` little-,
  `0x11` big-endian) and big-endian files are read as big-endian; 1.1.0 read every header as little-endian. Where
  the stamp is blank or not recognised, the header is tried in both orders (see `emproc/vem/mrc.py`), and a header
  that is plausible in neither order is an unreadable header (exit code 1) whose message names the stamp. New
  columns of `mrc_headers.csv`: `byte_order`, `byte_order_source`, `machine_stamp`, `mode_supported`, `voxel_mode`.
- **vEmProc `mrc`: voxel modes.** Volumes of modes 0 (8-bit, read as unsigned), 1 (signed 16-bit), 2 (32-bit float)
  and 6 (unsigned 16-bit) are read, in either byte order (`emproc.vem.mrc.open_mrc`). A volume of any other mode
  makes `mrc` end with exit code 1 and a line naming the file and its mode (in 1.1.0 such a file was reported as
  incomplete). The size test also covers modes 3, 4, 12 and 101 of MRC2014. `truez` still reads 8-bit volumes only.
- **LmProc FLIM: the documents and the report text say what the lifetimes are.** `docs/lmproc/FLIM_METHODS.md`
  (new section "What the results are"), `lmproc/README.md` and `README.md` state that the instrument response is
  modelled (Gaussian or EMG fitted to the sample decay), not measured, that no reference dye is used, and that the
  fitted lifetimes are screening estimates that carry a quality flag. The same statement (`lmproc.flim.INTERPRETATION`)
  is written into every fit caption (JSON sidecar and analysis index), into the notes of the fits table and into
  `<base>__flim_summary.json` (new key `interpretation`). No number changes. Later FLIM work
  is listed as roadmap in `docs/lmproc/HANDOVER.md`.

- **Failure paths: what 1.1.0 skipped, defaulted or ended with exit code 0 is now reported** (review of the
  modules not yet read line by line: [docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md); unfixed findings are known
  issues 21 to 23). Changes of exit code: vEmProc `traced` ends with exit code 1, after writing its tables, when an
  entry of `traced.object_roi_prefixes` matches no named ROI (the validation table lists it); `lmproc.qc
  avg-summary` ends with exit code 1, after writing its report, when `avg_build_log.csv` holds a group with status
  `ERROR`, and page 1 and the index page now name every group not built (also the skipped ones); vEmProc reading
  of `.caifz` label names raises, and the step ends with exit code 1, for a label-name frame whose decoded length
  differs from the declared one, a frame shorter than its label number, or a label number that occurs twice.
  Changes of output: SEmProc `catalog` lists a `.txt` file it cannot read as kind `text_unreadable` with a warning
  in `errors.csv` (1.1.0 took it for "not a sidecar", so the image it described became `tiff_other` without a
  reason); bytes of a CZ_SEM tag that are not text are counted in an anomaly of `reader_notes.csv`; vEmProc
  `traced` prints and tabulates the single-slice multi-ROIs it could not place on the full grid, with the reason;
  LmProc `catalog` writes into column `reason` of `catalog_files.csv` that the duplicate check of a container was
  not done when one of its pixel files could not be hashed, and prints their number; the spectral windows of a
  sequential LAS X acquisition whose `SequentialSettingIndex` has no sequence definition give a missing-metadata
  row (field `sequence_setting`) and `band_confidence` `master_setting_only` (1.1.0: the master setting, as
  `exact`); `lmproc.qc flim-flags evidence` gives the reason in new column `ph_px_note` and in `value_caveat` where
  no per-pixel spread is computed, and `shift` and `reference` write a row for an expected channel that no FLIM
  detector recorded.
- **SEmProc `catalog`: a source file that cannot be read is skipped with a warning** (the maintainer's decision on
  known issue 20, which is no longer listed). A SmartSEM TIFF whose CZ_SEM tag cannot be read (tifffile drops
  the tag and only logs it, for example when its value lies beyond the end of a truncated file) is now listed as
  kind `zeiss_tag_unreadable`, vendor `zeiss`, with the message of tifffile in `note`, and gets a warning in
  `errors.csv`; 1.1.0 listed it as `tiff_other` without a word. As for `tiff_unreadable` and `text_unreadable`,
  the micrograph is not processed and the warning does not change the exit code.
- `.github/workflows/tests.yml` also runs on every push to the branch `staging`, on which the next release is
  assembled before it goes to `main`; pull requests into `staging` were already tested.

### Fixed
- **LmProc `catalog`: output paths over 250 characters end the run with a message instead of a traceback.** The
  guard against output paths longer than Windows allows (250 characters; `MAX_PATH` is 260) raised an uncaught
  `ValueError`, so the run ended with a Python traceback that listed the series but not what to change. It now
  raises `lmproc.naming.OutputPathTooLong` (a `ValueError`), and the command line ends with exit code 1, as
  before, and one message in `run.log`: the length of the longest path, the length of `output_root`, by how many
  characters to shorten it, and the output base names of the series. `catalog_files.csv` and
  `catalog_series.csv` are not written; `sessions.csv` is, so its descriptions can be shortened instead.
  `docs/lmproc/WORKFLOW.md` says so. Tests: `tests/lmproc/test_core_failure_reporting.py` (P1, 2 tests).
- **SEmProc: `ap_pixel_size` is scaled to the stored raster** (known issue 12). SmartSEM defines "Pixel Size"
  (`ap_pixel_size`) for a 1024-pixel raster; when "Image Pixel Size" (`ap_image_pixel_size`) is absent, the
  pixel size of a micrograph is now that value × 1024 / columns, and the new column `pixel_size_scaling` of
  `micrographs.csv` says so (`ap_pixel_size x 1024 / <columns>`). 1.1.0 used the value as stored, so such a
  micrograph on a frame not 1024 pixels wide failed the calibration check and, by default, lost its pixel size and
  scale bar. The public case recorded in `paper/README.md` (512 columns, 5.825 nm in the header, field width
  5.965 µm) now gives 11.65 nm and passes the check. `ap_image_pixel_size` and the Hitachi `PixelSize` are
  unchanged.
- **LmProc `catalog`: Leica LAS X tile scans** (known issue 1). Bio-Formats lists a tile scan as one series per
  tile, all with the image's name, while the `.lif` holds one image with a tile dimension. The k-th series of a
  name is now matched to the image it belongs to, counting the tiles of each image; tiles 2 to N inherit the
  channel descriptions of tile 1 of the same scan when the channel counts are equal, and their channel rule says
  so (`lif-tile(t of N; channel descriptions of tile 1)`). Where the counts differ, tiles 2 to N keep the 1.1.0
  rule (`lif-xml-mismatch(0 descriptions vs C channels)`). New columns of `catalog_series.csv`: `lif_entry` (the
  k-th image of that name) and `lif_tile` (0 for tile 1); `analyse` uses `lif_entry` when the catalogue has it.
  The LIF identifiers and the LIF duplicate detection stay with tile 1. Checked on synthetic tile scans only;
  TODO: a real LAS X tile scan.
- **LmProc: one resolver for LAS X image names** (known issue 2). `catalog`, the spectral detection windows and
  the lifetime track used three separate exact comparisons; they now use `lmproc.naming.resolve_image`, which
  ignores leading and trailing spaces of each component of the image path (LAS X keeps a trailing space in a
  name such as `R1 `; Bio-Formats reports `R1`). The LIF duplicate detection hashes the image found by the same
  rule.
- **`lmproc.qc flim-flags` no longer stops with `KeyError` or `IndexError` on runs with few or no comparisons.**
  `baseline`, `shift` and `reference` stopped when no row held a value of a lifetime column (no `__flim_fits.csv`
  in the run), when no value had a matching baseline (a run without reference acquisitions), when no reference
  subgroup was large enough for the leave-one-out check (`KeyError 'layer'`), or when an expected channel had no
  FLIM detector (`IndexError`). The columns are now written as NA, every row of `flim_shift_vs_baseline.csv` says
  why in `status`, the leave-one-out table is written with its columns and no rows, and the log says why.
- **LmProc `catalog` with `undated.action: convert` no longer stops with `TypeError`.** With that setting an
  undated series keeps the action `convert`, so a session folder can hold dated and undated series together.
  `lmproc.report.folder_date_issues` sorted the acquisition dates of such a folder after `Series.astype(str)`,
  which under pandas 3 keeps a missing date as a floating-point NaN; sorting it with the date strings raised
  `TypeError: '<' not supported between instances of 'float' and 'str'`, and `catalog` ended with a traceback.
  The default `hold` was not affected. Only the dated images of a folder now take part in the
  `FOLDER_DATE_MISMATCH` check (an undated series can neither match nor contradict the date in a folder name; it
  is listed with status `NODATE`), and a folder whose converted series are all undated gets no
  `FOLDER_DATE_MISMATCH` row. Test: `tests/lmproc/test_catalog_rules.py` (1 test, with `convert` and with `hold`).
- **LmProc: session folders and image names made only of digits no longer stop a run.** The steps after
  `catalog` read `catalog_series.csv` (and the report also `catalog_files.csv`) back with pandas, which reads a
  column whose every value is made of digits as numbers. When every session folder of a run had such a name (a
  date folder such as `20240315`, or a record number), the report step stopped with `TypeError` in
  `lmproc.report.folder_date_issues`, after convert, render and analyse had finished; when every image had such a
  name (`001`, `002`, ...), `convert` stopped with `TypeError` before converting anything. 1.1.0 had both. The
  catalogue's text columns (names, paths, folders, output names) are now read as text by the new
  `lmproc.report.read_catalog_csv`, so leading zeros are kept, and `folder_date_issues` also accepts folder names
  held as numbers. Runs whose names were not all digits are unchanged. Test: `tests/lmproc/test_catalog_rules.py`
  (1 test).

## 1.1.0 - 2026-12-07

Four checks that earlier versions recorded now decide the result. They were found by running 1.0.0 on public
vendor files and on output files damaged on purpose (1.0.1 processes files exactly as 1.0.0 does). A run that
passed before gives the same outputs, except where noted under "Changed".

### Changed
- **SEmProc: a pixel size that contradicts the stored field width is no longer passed on** (known issue 12).
  New key `catalog.on_calibration_mismatch` with the values `refuse` (default), `field_width` and `pixel_size`.
  With `refuse`, a micrograph whose header pixel size and stored field width differ by more than 0.5 % is treated
  as uncalibrated: it is converted and its pixels verified, the OME-TIFF carries no physical pixel size, no scale
  bar is drawn (reason in `scale_bars.csv`), the reason is listed in `catalog/errors.csv`, and **the run ends
  with exit code 1** (before: flagged, scale bar from the header value, exit code 0). `field_width` and
  `pixel_size` name the value to use and end with exit code 0; `pixel_size` reproduces the earlier behaviour.
  `micrographs.csv` gains the columns `pixel_size_header_nm`, `pixel_size_field_width_nm` and
  `calibration_decision`; the column `calibration` of `conversion.csv` can also read `field_width`,
  `pixel_size_accepted` or `refused_mismatch`; the report counts each decision and names it in the methods
  paragraph. Micrographs whose two values agree are unaffected. Existing configuration files need no change.
- **LmProc `convert`: both read-backs now compare the pixel sizes, and the tifffile read-back compares the channel
  names** (known issue 4 of 1.0.0, now closed). A pixel size (X, Y, Z) that the source has must read back with the same
  value (relative tolerance 1e-9, in micrometres) through tifffile's copy of the OME-XML and through Bio-Formats;
  a missing or different value fails the conversion. The tifffile read-back parses the OME-XML (it searched the
  text before) and fails when a channel name differs or the XML cannot be parsed. `conversion.json` gains
  `checks.physical_size_um` (expected value, value read back and verdict per axis) in both read-backs,
  `checks.ome_xml_parsed`, and `checks.physical_size_units_not_compared` for sizes in a unit without a fixed
  length. A conversion that was accepted before with a wrong or missing pixel size in the file now fails; no
  other result changes.
- vEmProc `mrc`: files named `.map` or `.mrcs` are read when their header carries the `MAP ` stamp of MRC2014
  (before, only `.mrc` was read, so deposited maps were left out without a message). A `.map` or `.mrcs` file
  without the stamp is another format: it is listed in the new table `mrc/mrc_skipped_not_mrc.csv` and is not a
  failure. A truncated `.map` with the stamp makes the step fail, as a truncated `.mrc` does.

### Fixed
- Release date of 1.0.1 corrected to 2026-12-07, the day it was published, in `CITATION.cff` (`date-released`) and in
  this file. The files in the tag `v1.0.1`, and the Zenodo archive made from it, still say 2026-12-08.
- `improc.provenance.verify_manifest` on a manifest that a later run moved to `_superseded/` reported every
  listed file as missing, because paths were resolved against the folder the manifest had been moved to. The
  paths are now resolved against the folder the manifest was written for (new function `manifest_base`; both
  `_superseded/<UTC>_<random>__improc_manifest.json` and `_superseded/<UTC>/improc_manifest.json`), and tables
  that lmproc archived beside such a manifest are checked as archived. New optional argument `base`.
- SEmProc `render`: the reason given for a missing scale bar on a micrograph with a refused calibration names
  the disagreement instead of "no pixel size in the vendor metadata".

### Added
- Zenodo DOI of version 1.0.1, [10.5281/zenodo.24954176](https://doi.org/10.5281/zenodo.24954176), listed under
  `identifiers` in `CITATION.cff`, in `README.md` "How to cite" and in `NOTICE`.
- Tests: `tests/emproc/sem/test_sem_calibration_policy.py` (10), `tests/emproc/vem/test_mrc_extensions.py` (4),
  `tests/lmproc/test_readback_metadata.py` (13), and 5 tests of superseded manifests in
  `tests/improc/test_provenance.py`. Totals: `tests/lmproc` 267, `tests/emproc` 232 (vEmProc 143, SEmProc 79),
  `tests/improc` 49, `tests/tools` 31 (13 before, and the 18 tests of the evaluation scripts).
- `paper/`: the scripts behind the evaluation of ImProc on public vendor files and on output files damaged on
  purpose (demonstration, fault injection, run time, manifest re-check, figures), the table of public sources with
  the commit and SHA-256 of each file, and the results of both rounds (1.0.0 and 1.1.0) in `paper/README.md`.
  Nothing in `paper/` is imported by the packages, and no data file is kept in the repository.

## 1.0.1 - 2026-12-07

Citation and installation. Nothing in how a file is read, converted, rendered or measured changes, so results of
1.0.0 and 1.0.1 are the same; every pipeline can now be started from a pip installation.

### Added
- Zenodo DOIs: [10.5281/zenodo.24947971](https://doi.org/10.5281/zenodo.24947971) for all versions (the citation in `README.md` "How to cite", the
  first DOI badge, `NOTICE` and the `doi` of `CITATION.cff`) and [10.5281/zenodo.24947972](https://doi.org/10.5281/zenodo.24947972) for version 1.0.0 (named in
  the same places, listed under `identifiers` in `CITATION.cff`, and shown as a second DOI badge at the top of `README.md`).
- The configuration templates, the LmProc analysis and FLIM parameter blocks (`config/`) and the Dragonfly export macro
  with its README (`macros/emproc/`) are installed with the package, as `improc/_config/` and `improc/_macros/`
  (`pyproject.toml`, `package-dir`). The repository keeps them where they were; they are not duplicated in git.
  A pip installation can therefore start every pipeline without a clone (`KNOWN_ISSUES.md` 16 of 1.0.0 is closed);
  LmProc still needs a Java runtime and the Bio-Formats jar, as `docs/INSTALL.md` describes.
- `improc.resources`: finds a template or the macro, in the repository first (a clone or an editable installation
  always uses its own, possibly edited, files) and in the installed package otherwise.
- `python -m improc templates --list` lists the templates and where each is read from; `python -m improc templates
  <name> --out <file>` copies one to start a configuration. A copy never replaces an existing file and is refused
  inside the code folder (exit code 2, nothing written).
- `tools/check_install.py`: checks an installation from outside any clone (the commands of `docs/INSTALL.md`
  "Check the installation", every template found in the installed package and copied unchanged, an unfilled LmProc
  template refused for its placeholders, the analysis parameters read from the installed block). The test workflow
  has a new job that builds the wheel, installs it in a new virtual environment on Windows and runs this check.

### Changed
- `lmproc` reads its template (the keys a configuration may hold) from `config/lmproc/` of the repository when it
  exists, else from the installed package. The message for a template missing from both now says that the
  installation is incomplete; before, a plain pip installation always stopped there (exit code 2).
- LmProc analysis settings: when the repository has no `config/lmproc/blocks/analysis.yaml`, the default block file is
  the installed copy (recorded as `_block_file`, as before). The values are those of the repository file, which are
  equal to the built-in defaults, so results do not change. A block file named in `analysis_config` is never
  replaced by the installed one.
- vEmProc `session-read`: the default Dragonfly export macro is the repository file, else the installed copy;
  `session_read.macro_file` still takes precedence. The `export-compare` hint names the command that copies the macro
  out of an installation.
- `docs/INSTALL.md`: route 2 (pip) no longer needs a clone for a pipeline; new instructions to copy a template;
  "Known limits of a plain pip install" reduced to what still applies; `tools/check_install.py` described.

## 1.0.0 - 2026-12-07

First public release, under the Apache License, Version 2.0.

### Added
- **LmProc** (`python -m lmproc`), light microscopy: steps `catalog`, `convert` (lossless OME-TIFF; every plane
  verified by SHA-256 with tifffile and Bio-Formats), `render` (PNGs with calibrated scale bars), `analyse`
  (intensity, spectral, FLIM; combined PDF per micrograph) and `report` (tables and a generated methods paragraph);
  tools `qa_full_run` and `crosscheck_lif`; `lmproc.qc` with 14 quality-control steps (`python -m lmproc.qc`) and
  reference tables of published lifetimes and spectra, each value with its DOI.
- **vEmProc** (`python -m emproc.vem`), volume EM: readers for MRC volumes, the depth-resampling sidecar, Dragonfly
  `.ORSSession` sessions and binary STL; steps `inventory`, `mrc`, `truez`, `session-index`, `session-read`,
  `export-compare`, `morpho`, `traced`, `versions`, `mesh`; an export macro to run inside Dragonfly.
- **SEmProc** (`python -m emproc.sem`), 2D SEM micrographs: readers for Zeiss SmartSEM (TIFF tag 34118) and Hitachi
  SU `[SemImageFile]` sidecars; steps `catalog`, `convert`, `render`, `analyse`, `report`.
- Offline unit tests on synthetic data for every arm; pinned conda environment and exact lock file per arm.
- `docs/INSTRUMENTS.md`: instruments, vendor software and file formats the readers expect.
- `agents/README.md`: house rules for automated coding agents working in the repository.
- Licence and notices: Apache License 2.0 (`LICENSE`), `NOTICE` with the copyright and the requested citation,
  `THIRD_PARTY_NOTICES.md`, and an SPDX licence identifier in every Python file. `NOTICE`, `README.md` ("How to
  cite") and `CITATION.cff` also say that a manuscript describing ImProc is in preparation and should be cited once
  published, and invite users for whom ImProc is the only quantitative analysis of their microscopy research to
  consider inviting the author as a co-author on their paper or other output, in addition to citing ImProc. These
  are requests, not licence conditions.
- Packaging: `pyproject.toml` builds the distribution `improc-microscopy` with the commands `lmproc`, `vemproc` and
  `semproc`. It is not published on a package index. The configuration templates are not package data yet, so a
  pipeline is run from a clone of the repository.
- **Run manifest and provenance record** (`improc/`, `python -m improc provenance`): every run of lmproc,
  vEmProc and SEmProc writes `improc_manifest.json`, listing each file it produced with the file's SHA-256, the tool version, the arm and
  steps run, the time, a hash of the settings used, and the citation. The same record is written into the
  metadata of the PNG, OME-TIFF and PDF outputs of lmproc and lmproc.qc (vEmProc and SEmProc outputs are covered
  by the manifest only; lmproc.qc writes no manifest yet). Pixel data and table values are never modified, so the lossless
  guarantee and the per-plane SHA-256 checks are unaffected. A random identifier distinguishes one installation
  from another; it is derived from nothing about the machine or the person, can be shown or replaced with
  `python -m improc provenance --show` / `--reset`, and nothing is ever sent anywhere. Embedding can be switched
  off with `IMPROC_EMBED=0`; the manifest is written regardless. Documented in full in `docs/PROVENANCE.md`.

### Changed
- `config/lmproc/pipeline.example.yaml`: `timezone` is now a required placeholder (`<iana-time-zone>`) instead of a
  site default. Existing configuration copies that set `timezone` are unaffected; a new copy must fill it in.

### Fixed
- `lmproc` catalog: folder names in `exclude_dir_names` now match case-insensitively on every platform, as
  `config/lmproc/pipeline.example.yaml` documents. Before, `os.path.normcase` folded case on Windows only, so on Linux
  and macOS `_temp` did not exclude a folder named `_TEMP`, and a folder path written with `\` was not split. Behaviour
  on Windows is unchanged for ASCII folder names. New test `test_dir_name_case_insensitive_everywhere`; the
  `exclude_files` test now asserts each platform's documented rule (whole paths stay case-insensitive on Windows only).
- vEmProc `export-compare`: an exported object that Dragonfly creates at load time (marked not representable, not
  stored in the session file; seen with Dragonfly 2027.1 as `volume_roi_channel <title>`) is listed as
  `runtime-only (not compared)` and no longer fails a correct comparison. Every object that is not identical is now
  printed. A run with no export to compare is `NOT VERIFIED` (exit code 1) instead of `ok`; new column `result`.
- vEmProc `truez`: the spacing table also lists the configured `truez.interpolation_xml`, so it is no longer empty
  when `inventory` did not see the sidecar's folder.
- vEmProc `session-index`, `session-read`: a session in the older `ORSZ` container gives one line naming the format
  instead of a traceback. `versions` reports that container as `ORSZ` (its fifth byte was printed as a character).
- `python -m improc provenance --show` prints the install-id location relative to its folder variable
  (`%LOCALAPPDATA%`, `~`, ...), so the account name is no longer printed.
- Documentation corrected after pre-release testing on real vendor files: version text, test commands,
  the private-reference check described as a maintainer check, the SEmProc manifest, and a note on which run files
  hold local paths (`docs/PROVENANCE.md`, "Sharing outputs").

#### Failure reporting, corrected before release

A review of every command and step for failures that could end with exit code 0, and an independent test run on
Leica LAS X confocal tile scans, found the cases below. All are corrected; each has a unit test that fails on the
earlier code. The rule is now the same in every arm: `0` everything requested succeeded and was verified, `1`
at least one item failed or could not be verified, `2` command line or configuration refused, nothing started.
What is known not to follow the rule yet is listed in `KNOWN_ISSUES.md`.

LmProc
- `convert`: a channel without a name (empty or absent in the vendor metadata) no longer fails verification of a
  correct conversion. The name written and the name read back are compared after the same normalisation.
- `catalog`: two series that would be written to the same output file (same folder and base name, compared
  without regard to case) get distinct names (`__s<series>`, then a short hash of the source path). If names
  still clash, `catalog` stops before any conversion and names the rows. Before, the second series overwrote
  the first, or was taken as already converted.
- `convert`: a series counts as already converted only if the conversion record names the same source file
  (path relative to its source folder) and the same series. A source folder that moved as a whole is not
  converted again.
- `convert --force`: when a re-conversion fails verification, the earlier file under the good name is moved to
  `tif/_superseded/`; it is never deleted and no longer stands in for the failed result.
- `render`: no PNG is made from a conversion that failed verification or has no verified record; the series is
  listed in `png_skipped.csv` (variant `all (conversion not verified)`). A converted series whose projection file is missing
  is a render failure (exit code 1), not a silent skip.
- `analyse`: a series whose spectral or FLIM part raised an error has status `partial` in `__analysis.json`,
  is logged as failed (exit code 1) and is analysed again on the next run. Before, it was recorded as `ok`.
  `analysis_skipped.csv` gives the actual reason a series was skipped.
- `combine`: failures count towards the exit code; a series that is not verified gets no new combined PDF; the
  page count of a new combined PDF is checked before it replaces the earlier one.
- `catalog`: a vendor file that Bio-Formats cannot open, or a source folder that cannot be read, gives exit
  code 1 (empty LAS X stubs and `.vsi` headers without a pixel folder are excepted, as documented).
- `report`: `worked_up_images.csv` lists verified conversions only; every other series to convert is in the new
  `worked_up_images_not_ok.csv`, and the generated methods paragraph states the counts. `--steps report` exits 1
  while the catalogue holds a failed series.
- Command line: an invalid `--match` / `--match-base` expression, a negative `--limit`, a configuration that is
  not valid YAML, and a run that cannot start (log not writable, Java cannot start) are refused with exit code 2
  and one line. A selection that matches no series is `NOT VERIFIED` (exit code 1), not success. The
  configuration folder is created if it does not exist (before: `catalog` ended with a traceback).
- Bio-Formats lengths in pixel or reference-frame units are treated as uncalibrated (no pixel size, no scale
  bar, a row in `scale_bar_missing.csv`). Before, the raw number was taken as micrometres.
- Tools: `crosscheck_lif` exits 1 on a mismatch, a series without a match, an error, or nothing to check, and
  one unreadable file no longer ends the run; `qa_full_run` exits 1 when a series failed and finds the analysis
  record when `analysis.output_root` is set. Both refuse an output folder inside the repository (exit code 2).

lmproc.qc
- `intensity-metrics` exits 1 on any mismatch with the lmproc statistics, any row or item that could not be
  compared, and any item error. `intensity-report` adds the hard checks "no row left uncompared" and "every
  processed item compared". `consolidate`, `review-select`, `avg-thumbnails` and `avg-build` refuse to run on
  intensity tables whose check record lists a failed hard check.
- Item identifiers are read as text in every QC table, so an identifier such as `001` keeps its leading zeros.
  FLIM caches written earlier for such identifiers do not match; re-run `flim-flags` with `--refit
  --recompute-pixel-spread`.
- The per-item cache of `intensity-metrics` is reused only if the OME-TIFF and the lmproc statistics file are
  unchanged (path, size, modification time). The first run after an update recomputes every item once.
- `flim-flags`: an acquisition whose excitation line is not recorded is `not assessable` and is left out of the
  baselines. Before, its value was attributed to the fixed 1045-nm line. Flags can differ for such acquisitions
  and for treated acquisitions whose baseline contained one. Per-pixel phasor maps that cannot be read are
  recorded (`ph_px_error`) and give exit code 1.
- `dup-hash`, `avg-thumbnails`, `avg-build` and `review-sheets` exit 1 when they record a failure for an item
  or group (an OME-TIFF that cannot be hashed, an error row, a scale bar that cannot be drawn).
- Every QC step refuses an output folder inside the repository (exit code 2).
- `references --online`: BibTeX from Crossref is read as UTF-8; time stamps in the reference tables are UTC.

vEmProc
- `mrc` exits 1 for a truncated volume or an unreadable header; `inventory` and `versions` exit 1 for a root
  that is not a readable folder (`versions` records walk errors in the new `versions_errors.csv`).
- `truez` exits 1 when more than 1 % of the pixels inside the crop of any slice are zero, because the noise
  values are then biased by padding.
- `morpho` exits 1 when its voxel-set cross-check disagrees, a configured class ROI is missing or found more
  than once, or a configured comparison session does not exist.
- `export-compare`: objects that failed to export in Dragonfly are listed as `export failed (not compared)`
  and the result is `NOT VERIFIED` (exit code 1).
- `--steps a,b` naming a step for which the configuration has no section is refused (exit code 2). `--steps
  all` with no step section is `NOT VERIFIED` (exit code 1).

Repository
- `tools/check_private_refs.py`: a wrong `--root` or `--denylist`, or a scan of no files, is exit code 2 and no
  longer a pass.
- Documentation: the statement on network use now names the one command that contacts a network
  (`python -m lmproc.qc references --online`: to Crossref, and with `--refresh-open-sources` to Europe PMC; on
  request only); every guarantee
  stated in `README.md` and the workflow documents was checked against the code and reworded where it said more
  than the code enforces; new `KNOWN_ISSUES.md`.

### Before 1.0.0
- 2026-11-28 to 2026-11-30: developed privately as the light-microscopy package `lmproc` 0.1.0 and the
  electron-microscopy package `emproc` 0.1.0; the volume-EM code moved to `emproc.vem` and the 2D SEM arm
  `emproc.sem` was added. `python -m emproc` remains a deprecated alias of `python -m emproc.vem`.
