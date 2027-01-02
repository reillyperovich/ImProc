# lmproc handover

Read this first. Last updated 2026-12-26.

## State

1. `lmproc` 1.5.0rc1: five pipeline steps, run as `python -m lmproc --config <pipeline.yaml> --steps <names>`:
   `catalog`, `convert`, `render`, `analyse` (with the combined per-micrograph PDF of `combine.py`) and `report`
   (see `WORKFLOW.md`). Two run-level tools: `python -m lmproc.tools.qa_full_run` and
   `python -m lmproc.tools.crosscheck_lif`. Since 1.3.1: `python -m lmproc.tools.check_sources`; `python -m lmproc.tools.pixel_size_agreement`. After 1.4.2:
   `python -m lmproc.tools.get_bioformats`, which fetches Bio-Formats.
2. Modules: `cli`, `catalog`, `dedupe`, `naming`, `constructs`, `channels`, `bf` (Bio-Formats through JPype),
   `convert`, `jobs` (the worker processes of `convert`), `complete` (is a source file complete?), `source_change` (did a source file change between two steps?), `config_values` (words, types and nested keys of a configuration), `csmip`, `render`, `scalebar`, `analysis`, `spectral`, `flim`, `combine`, `report`,
   `verify` and `verify_cli` (the checks, and `python -m lmproc verify`), `second_decode` (the second decoders for `.czi`, `.lsm`, `.oib`, `.oif` and `.oir`), `tables` (reading and writing the tables), `vsi_channels` (names, wavelengths and exposure times of a `.vsi` by the number of the channel), `lif_channels` (dyes and laser lines of a `.lif`), `lsm_names` (what was confirmed in `sessions.csv` for `.lsm` images that have another day since 1.4.1), `lsm_pixel_size`, `nd2_pixel_size`, `oif_pixel_size` and `oir_pixel_size` (the pixel size that such a file states), `pixel_size_corrections` (a wrong size of Bio-Formats in an `.ims` or `.nd2` put right), `light_sources` (the light of an `.oir`, `.lsm`, `.oib` or `.oif` and the objective of a `.vsi`, where Bio-Formats gives another one than the file), `plane_times` (the time between the time points of an `.lsm`, `.oif`, `.oib` or `.lif`, the times of the planes of an `.oir` and of the tiles of a `.lif`, the exposure times of a `.czi`, and times of its planes that are no times), `czi_names`, `czi_photos`, `czi_pixel_size` and `czi_tiles`
   (does Bio-Formats read the right `.czi`, all of its tiles, each block at its place, and the whole photo of the slide?), and `tools/`.
3. `lmproc.qc` 1.5.0rc1: second-level quality control in 14 steps, run as `python -m lmproc.qc <step>`: `validate`,
   `intensity-metrics`, `dup-hash`, `dup-apply`, `intensity-flags`, `intensity-report`, `flim-flags`, `review-select`,
   `review-sheets`, `consolidate`, `avg-thumbnails`, `avg-build`, `avg-summary`, `references`. Input tables:
   `qc/INPUT_SCHEMA.md`; methods: `qc/METHODS.md`; configuration template: `config/lmproc/qc/qc.example.yaml`.
   Reference tables of published lifetimes and spectra ship in `lmproc/qc/references/`.
4. Configuration: `config/lmproc/pipeline.example.yaml` (placeholders only) and the parameter blocks
   `config/lmproc/blocks/analysis.yaml` and `flim.yaml`, identical to the module `DEFAULTS` (checked by tests).
5. Tests: 2,441 unit tests on synthetic inputs only (`python -m unittest discover -s tests/lmproc`), all passing
   (on Windows 5 are skipped, and 6 more where symbolic links cannot be made): 2,053 for the core package and 387 for `lmproc.qc`.

   | Module | Tests | Covers |
   |---|---|---|
   | `test_catalog_rules` | 42 | sample-annotation windows, content duplicates and canonical copy, exclusion walk, LAS X derived series, own LIF channels, scale bars, undated series, image names that leave no output name, a session folder called NA |
   | `test_catalog_formats` | 43 | duplicate rules per format (`.vsi`, `.lif`/`.lifext`, `.oif`), excluded files, hash cache, missing-pixel table, FluoView sidecars, channels and dates, exact LIF nesting, sessions |
   | `test_flim` | 50 | decay model, fits, the two solutions with one curve, tail fits, phasor calibration, satellite, sub-bin rule, streaming, defaults = `flim.yaml`; the whole of `analyse_lif_flim` with and without a PTU export, and with regions drawn in LAS X |
   | `test_analysis` | 42 | resume and `--force`, `--match`/`--match-base`, z-stacks, time series, RGB, uncalibrated images, figure metadata, exact percentiles, saturation, Otsu, LIF and cellSens bands, emission profile, FLIM hook records |
   | `test_csmip` | 14 | channel-name inheritance of cellSens projections |
   | `test_cli_config` | 10 | placeholder, missing-key and repository-path refusals, relative `config_dir`, block-file location, template = code defaults, organism names |
   | `test_lmproc` | 14 | channel roles (LIF dye first, cellSens names), dates and naming, merge and display range, and the Bio-Formats round trip with a forced verification failure (both skipped without Java) |
   | `test_flim_lasers` | 11 | excitation lines read from LAS X settings (one per wavelength), satellite note for two, one or no recorded lines |
   | `test_cli_strict` | 10 | unknown configuration keys and step names refused (exit code 2), exit code 1 when a series failed |
   | `test_combine` | 7 | combined PDF, and what its cover says (skipped without pypdf) |
   | `test_qa_no_flim` | 17 | `qa_full_run` on a run without FLIM, or whose FLIM acquisitions have no decay to fit; two output folders that hold a series of one name; figures that are gone or not in the table, a record that cannot be read |
   | `test_core_failure_reporting` | 83 | failures that must not pass silently: output-name collisions, a series that failed in `analyse`, `crosscheck_lif` and `qa_full_run` exit codes, damaged or partial tables, resume after an interrupted run |
   | `test_installed_layout` | 5 | a run started from an installed package without a clone: the installed template, the placeholder refusal, the installed analysis block, the clone's own files first |
   | `test_failed_conversions` | 19 | a failed or unverified conversion is never rendered or reported as verified; unnamed channels; a moved archive is not reconverted; the tools refuse to write into the repository |
   | `test_readback_metadata` | 57 | metadata in the two read-backs (1.1.0): a pixel size that reads back with another value or not at all, a renamed channel, OME-XML that cannot be parsed; names and sizes are compared as parsed XML; a conversion still passes and a doubled pixel size is rejected by both readers |
   | `test_everyday_fixes` | 18 | added after 1.1.0: LAS X tile scans and the one name resolver (trailing spaces, an occurrence that does not exist in the catalogue, spectral windows and lifetime track), files directly in a source folder, output folders inside a source folder and `combined_dir` refused, the four tables checked by `intensity-report` |
   | `test_bf_locate` | 34 | where the Bio-Formats jar and the JVM are taken from: only inside the environment that runs the pipeline unless `LMPROC_BF_JAR` / `LMPROC_JVM` name another |
   | `test_get_bioformats` | 19 | the command that fetches Bio-Formats: only the tested file is installed; lost connections, a full disk, a copy from another computer, `--check`; the `WARNING` of a run with another file; the documents name the same release |
   | `test_second_decoder` | 53 | the second, independent decode of `.lif` and `.nd2` sources and its use by `convert` and `crosscheck_lif` |
   | `test_tiff_named_nd2` | 7 | for 1.5.0: a TIFF file with the ending `.nd2` is decoded a second time with tifffile (known issue 440) |
   | `test_second_decoder_ims` | 66 | the second decode of `.ims` sources with h5py, on small HDF5 files built by the test, and its use by `convert`, also with another release of Bio-Formats; planes of zeros and the cache of the Imaris reader of Bio-Formats; the pixel size of every series against the length that the file states, in its unit; the commands of README.md and RUNNING.md, word for word, on one folder with a filled-in copy of the template |
   | `test_names_and_leftovers` | 67 | files under an output name that belong to another source file or series, or to an earlier image: none is used, also not in a combined PDF, and what is not made again is moved to `_superseded/`; an `analyse` that was stopped leaves no `ok` and no gap in the tables |
   | `test_verify` | 44 | the step `verify`: an existing OME-TIFF, written by any converter, checked against its source |
   | `test_display_groups` | 32 | renders of a set of images on one stated display range |
   | `test_identical_bytes` | 15 | two runs on one synthetic source: identical data outputs with `--identical-bytes`, run keys in every record without it |
   | `test_second_decoder_vendors` | 169 | the second decode of `.czi`, `.lsm`, `.oib`, `.oif` and `.oir`, on small files that `vendor_files.py` writes, with the packages czifile and oiffile where they are installed and with stand-ins (`vendor_stand_ins.py`), and the reader of `.oir` against oirfile where that is installed; with Java, the same files converted by `convert` |
   | `test_failure_review` | 4 | findings of the failure-path review (`docs/FAILURE_REVIEW.md`, rows D1 and S1) |
   | `test_lifetimes_without_signal` | 3 | for 1.5.0: a lifetime from a decay with little or no signal is not `ok` (known issues 396 and 398) |
   | `test_flim_interpretation` | 3 | the FLIM documents and report text say what the fitted lifetimes are |
   | `test_convert_jobs` | 21 | `convert` with worker processes (`--jobs`): the same outputs, tables and log order as one job, one writer, a worker that fails, ends or is killed fails only its file and the next run converts the rest, a projection waits for its parent file |
   | `test_convert_heap_retry` | 18 | the Java heap of `convert`: the warning before the series of a file, one more attempt after the file is opened again, the message and the record of a series that fails again |
   | `test_complete` | 48 | the check for incomplete source files, on small files built by the test, cut at every length or with more bytes behind them, and the command `check_sources` |
   | `test_source_state` | 56 | `convert` with an incomplete, a replaced or a missing source file; the place of a file that failed a check |
   | `test_missing_planes_and_disks` | 13 | planes that are not in the file or only in part, an empty source folder, a disk that is away, scanned images without a camera, years in other forms, pictures with earlier colours (known issues 671 to 681) |
   | `test_planes_of_zeros` | 6 | images of which some planes hold nothing but zeros: named at the end of `convert` and in `source_check_note`, from the records of earlier versions too |
   | `test_repeated_planes` | 7 | images of which some planes hold exactly the picture of an earlier plane: named at the end of `convert` and in `source_check_note` |
   | `test_written_whole` | 5 | a run that is stopped while it writes a picture, a figure or a table of `report` leaves no part of it |
   | `test_czi_names` | 36 | `.czi` files that Bio-Formats exchanges or joins because of their names: refused, unless they are parts of one recording or a file with an exact copy that changes nothing; a part whose number a copy has taken; the images of an earlier version that `convert` names |
   | `test_czi_tiles` | 11 | `.czi` files whose planes are not numbered from 0, and `.czi` mosaics of which Bio-Formats gives one tile only: refused; a single tile that moves, tiles that are images of their own, and files with a pyramid are read; the images of an earlier version that `convert` names |
   | `test_plane_times` | 32 | the time between the time points of an `.lsm`, `.oif` or `.oib`, the date of an `.lsm`, the times of the planes of an `.oir`, the exposure times of a `.czi` and of an `.nd2`, and times of the planes of a `.czi` that are no times; whole runs over what an earlier version converted, with `verify` |
   | `test_czi_planes` | 30 | `.czi` files of which Bio-Formats gives black, empty, cut, moved or exchanged images: each file is read by Bio-Formats alone, whose pixels show the fault, and refused; files beside them that it reads right are accepted, also with an exact copy beside the file or without a whole list of blocks; a file whose blocks and list differ is called damaged; the images that an earlier version made of a refused file are named; a channel that lies some pixels beside the others is named in the log, the tables, the record and the methods text |
   | `test_czi_photos` | 5 | photos of the label and of the whole slide in a `.czi`: one of which Bio-Formats gives a part, or its first channel only, is refused, and the scans are converted; whole runs over what an earlier version wrote, after another file took the name, and with a small photo in colour |
   | `test_rerun_and_empty_runs` | 19 | an output that a re-run does not accept, also one with the record of another series, and whose new conversion fails is not shown as converted; `catalog` without a readable file and `qa_full_run` without its tables end with a message and exit code 1 |
   | `test_path_limit_and_errors` | 36 | every step for a series whose longest output path has the 250 characters that are let through, with the path limit of Windows in force; a conversion that ends with an error is failed in the tables and leaves no OME-TIFF without a record; an earlier combined PDF after an analysis that failed |
   | `test_stopped_runs` | 13 | images, figures, tables of the catalogue and combined PDFs that a stopped run had finished have a manifest as soon as the next run begins, and `python -m improc verify` checks them; a file that was damaged after the stop or after a complete run stays CHANGED; a stop at the moment when a record or a combined PDF gets its name; a changed table of hashes is not used; names that the output cannot show |
   | `test_tables` | 23 | the tables that a run takes over from the run before: one that was changed, was cut short or cannot be moved is not used, and the next complete run makes its rows again; `report` with a damaged table, with a table without a row, and after images got another folder; owner, group and rights of `sessions.csv`; a file that is damaged while a run goes on, also one of another step or when `render` ends with an error; the rows of an archive of 1.3.1; rows behind those that a manifest lists; the command line with `tee` and Ctrl+C |
   | `test_changed_files` | 15 | an OME-TIFF or a projection that was changed after `convert`: `analyse` and `render` refuse it, `convert` makes it again, and figures that 1.3.1 made of it are made again; a record without a SHA-256 is said |
   | `test_lif_channels` | 43 | what LmProc reads of the channels of a `.lif` itself: dyes and laser lines of the right channel, saturation of 12-bit and 14-bit images (also of `.czi` and `.vsi`), nothing said where the file does not show it; whole runs with Bio-Formats on small `.lif` files built by the test, and tables of 1.3.1 made again once |
   | `test_advice_of_the_documents` | 4 | for 1.5.0: commands and settings that the documents advise, and the words in the figure of a time series |
   | `test_facts_in_the_catalogue` | 2 | for 1.5.0: what a file states of its channels and its date reaches the catalogue |
   | `test_names_in_any_spelling` | 8 | for 1.5.0: accents that are stored in two ways, letters beyond Latin-1 in the names of a `.lif`, and folders that share an output folder |
   | `test_ctrl_c` | 7 | Ctrl+C while Java or the HDF5 library is busy: the process ends after 5 seconds at the latest with exit code 130, with a real Java, also when it is pressed twice or nobody reads the output; Ctrl+C is taken by Python, not by Java |
   | `test_collect_versions` | 22 | the commit and the check for local changes that a run records: slow or failing git, no index lock, line endings |
   | `test_quickstart` | 1 | the LmProc arm of `python -m improc quickstart` |
   | `qc/test_earlier_sizes` | 6 | since 1.4.1: no scale bar on QC sheets from a size that an earlier version compared with nothing |
   | `qc/test_flag_criteria` | 2 | for 1.5.0: each of the three criteria of `intensity-flags` met alone, on numbers that can be counted by hand |
   | `qc/test_flags_against_chance` | 17 | for 1.5.0: `intensity-flags` on made-up images without any label: what must not lift a flag |
   | `qc/test_averages_small_faults` | 1 | for 1.5.0: one line of the averaged documents in which a small fault changed no result of the other tests |
   | `qc/test_published_promises_qc` | 5 | since 1.4.1: sentences of the QC documents that had no test of their own |
   | `qc/test_review_and_averages` | 21 | since 1.4.1: blinded sheets and averaged documents of studies with other labels and several expected channels |
   | `qc/test_tables_and_counts` | 33 | since 1.4.1: words, item ids, copies and empty cells in the input tables, and the counts made from them |
   | `test_channel_names` | 10 | since 1.4.1: channel names that hold a fluorophore and also a word for transmitted light |
   | `test_colour_camera` | 7 | since 1.4.1: PNGs of colour-camera images of 8 to 16 bits |
   | `test_config_values` | 27 | since 1.4.1: words, types and nested keys of a configuration, the file named in `analysis_config`, and settings that had no effect |
   | `test_confirmed_pixel_sizes` | 52 | since 1.4.1: what is said of the pixel size behind each scale bar: confirmed, not compared or put right; images of earlier versions with another size are made again or named |
   | `test_czi_pixel_size` | 7 | since 1.4.1: the pixel size that a `.czi` states for each of its images, PALM images and photos of the label included |
   | `test_display_settings` | 5 | since 1.4.1: `render.max_png_px` and `render.time_mode` do what they say, or say why not |
   | `test_drawn_bars` | 22 | since 1.4.1: every kind of scale bar measured in the pixels of the finished pictures, and its label |
   | `test_figures_as_documented` | 16 | since 1.4.1: the figures of `analyse` against ANALYSIS_METHODS.md: bins, thresholds, axes, the range of the image panel |
   | `test_light_sources` | 11 | since 1.5.0: the lasers of `.oir`, `.lsm` and `.oib` channels, and the objective of a `.vsi` |
   | `test_left_out` | 18 | since 1.4.1: what `catalog` leaves out is named: folders, links, excluded paths, undated images, unfinished files, pixel files without their first file, paths that are too long |
   | `test_lif_sizes` | 10 | since 1.4.1: no pixel size where a `.lif` states no length; the size of a `.lif` against its length |
   | `test_lsm_pixel_size` | 17 | since 1.4.1: the pixel size that an `.lsm` states |
   | `test_methods_text` | 14 | since 1.4.1: the methods text and `summary.json` say what was done in this archive, and no more |
   | `test_nd2_pixel_size` | 5 | since 1.4.1: the pixel size of an `.nd2` against the package nd2, and images that were never calibrated |
   | `test_negative_values` | 12 | since 1.4.1: negative grey values and pixels without a number in projections, display ranges and PNGs |
   | `test_oif_pixel_size` | 27 | since 1.4.1: the pixel size that an `.oif` or `.oib` states |
   | `test_oir_pixel_size` | 17 | since 1.4.1: the pixel size that an `.oir` states |
   | `test_pixel_size_corrections` | 21 | since 1.4.1: smaller levels of an `.ims`, the planes of Andor Fusion, `.ims` without a known size, and `.nd2` with a former calibration |
   | `test_published_promises` | 18 | since 1.4.1: sentences of the public documents that had no test of their own |
   | `test_sessions_table` | 75 | since 1.4.1: `sessions.csv` after a spreadsheet program has saved it, and the confirmed names of `.lsm` images whose day is another one now |
   | `test_vsi_channels` | 12 | since 1.5.0: names, wavelengths and exposure times of a `.vsi` by the number of the channel; small colour images |
   | `test_vsi_pixel_size` | 14 | since 1.4.1: the images, pixel sizes and stack folders that a `.vsi` lists; missing folders |
   | `qc/test_averages_build` | 24 | since 1.4.1: averaged documents: one for each group, with the reference values, ratios and lifetimes of the flags |
   | `qc/test_marks_copies_and_no_flim` | 31 | since 1.4.1: marked images, copies, and studies without lifetimes, decays or a file of decisions |
   | `qc/test_qc_small_faults` | 9 | for 1.5.0: lines of `lmproc.qc` in which a small fault went unnoticed by the other tests |
   | `qc/test_published_promises_references` | 3 | since 1.4.1: sentences of the QC documents about references and flags that had no test of their own |
   | `test_published_promises_analysis` | 15 | since 1.4.1: sentences of the documents about `render`, `analyse` and FLIM that had no test of their own |
   | `test_published_promises_sources` | 3 | since 1.4.1: sentences of the documents about source files, `convert` and `verify` that had no test of their own |
   | `test_published_promises_metadata` | 10 | for 1.5.0: sentences of the documents about metadata, dates, channel names, the display range, folders that cannot be read and the network that had no test of their own |
   | `test_published_promises_runs` | 14 | for 1.5.0: every setting of the FLIM analysis shows in an output, two source folders, names, a source that changes while it is read, percentiles, burned-in labels, repeated runs, `METHODS.md` of the report |
   | `qc/test_published_promises_studies` | 9 | for 1.5.0: sentences of the QC documents about two treatments, measurements that failed, item names, repeated runs, the prediction region, the choice of the baseline and copies that had no test of their own |
   | `qc/test_small_reference_groups` | 5 | for 1.5.0: groups of references that are too small for the pooling test are not pooled (known issue 338) |
   | `qc/test_limits_as_documented` | 9 | for 1.5.0: what the documents say about few references and the prediction limit |
   | `qc/test_replaced_images_and_roles` | 27 | for 1.5.0: replaced images, renamed items, roles in other words, saturated labels and lost references (known issues 620 to 641) |
   | `qc/test_out_of_date_results` | 31 | for 1.5.0: results, caches and flags that are older than what they were made of, and right studies that must pass unchanged (known issues 642 to 657) |
   | `test_fixed_numbers` | 5 | for 1.5.0: the 3,719 numbers that all steps, the lifetime fits, the maps that LAS X stored and the intensity steps of `lmproc.qc` give for made recordings, compared with stored ones (`tests/fixed_numbers.py`) |
   | `test_errors_that_were_swallowed` | 10 | since 1.4.2: source files, records, tables of hashes, manifests and earlier PNGs that cannot be read or written are named |
   | `test_counts_in_parts` | 3 | for 1.5.0: grey values counted in parts give the numbers of the whole plane, with less memory |
   | `test_large_planes` | 6 | for 1.5.0: a plane is read and projected in parts of a limited size, with the same numbers |
   | `test_pictures_of_failed_images` | 4 | for 1.5.0: no pictures of an image whose conversion is not verified any more |
   | `test_planes_not_compared` | 2 | for 1.5.0: a plane that no second reader compared is never counted as confirmed |
   | `test_second_decoder_vsi` | 16 | for 1.5.0: the second decoder for cellSens `.vsi`, on made-up files: places of tiles, axes, colours, compression, damage |
   | `test_second_decoder_small_faults` | 7 | for 1.5.0: lines of the second decoders of `.oir` and `.vsi` in which a small fault changed no result of the other tests |
   | `test_second_readers_small_faults` | 42 | for 1.5.0: the same for the second readers of `.czi`, `.lsm`, `.oif` and `.ims` and for the digests of the planes |
   | `test_small_faults_single_lines` | 3 | for 1.5.0: the same for single lines elsewhere |
   | `test_what_the_file_states` | 15 | for 1.5.0: date and colour camera of an `.nd2`, display colours of the file, times of an `.ims`, the option `--version` |
   | `test_source_changes_while_read` | 6 | for 1.5.0: a source file that is changed, cut or taken away while `convert` reads it |
   | `test_two_runs` | 7 | for 1.5.0: a second run with the same `work_dir` is refused; a run that was killed blocks nobody |
   | `qc/test_intensity_metrics_planes` | 6 | since 1.4.2: `intensity-metrics` plane by plane gives the numbers of the whole stack |
   | `test_cut_copies` | 7 | since 1.4.1: a whole file beside a copy of it that was cut short: the whole one is converted, and a cut `.vsi` alone is named |
   | `qc/test_rules` | 14 | evidence and intensity rules, excitation lines, duplicate application, pixel hash, bootstrap and seeds, page layout, scale bar |
   | `qc/test_schema_cli` | 11 | input-table validator, configuration, command line |
   | `qc/test_lifetime_references` | 10 | lifetime rules (single-pulse fit, phasor, prediction region, permutation test) and reference tables (columns, DOIs, offline use) |
   | `qc/test_pipeline` | 9 | the QC steps in order on a synthetic QC folder |
   | `qc/test_qc_failure_reporting` | 28 | QC failures that must not pass silently: a thumbnail of another image, rows that were not compared, missing or unreadable inputs, duplicate-scan gaps, lifetime flags without a recorded excitation line, exit codes of every step |
   | `qc/test_failure_review_flim` | 41 | failure paths of `flim-flags` (`docs/FAILURE_REVIEW.md`, rows L1 to L5); its caches are not used for another decay, another IRF or a decay that is gone, nor a flag of the step `reference` for another lifetime, baseline, treatment or objective |
   | `qc/test_run_manifest` | 35 | run manifests and identical bytes of the QC steps; the caches and documents of a step that was killed; a damaged cache is computed again; a table 04 that lacks the empty cells at its end, and a copy of it or a table 04 that was changed, also while `dup-apply` runs; a step with and without `--out`; `avg-build` for one group |
   | `test_unnoticed_values` | 12 | for 1.5.0: values of the analysis, the fit, the pictures, the scale bar and the exposure time at which a small change of the code was noticed by no test |
   | `test_small_faults` | 10 | for 1.5.0: the last step of a lifetime fit, stacks of two planes, sizes of zero, cut `.oir` files, JPEG colours of a `.czi`, light paths and shortened lists: places, chosen by chance, at which a small fault in the code was noticed by no test |

   `tests/tools` holds 85: 21 of the private-reference check and the installation check, 23 of the evaluation scripts in
   `paper/`, 15 of the comparison of two Bio-Formats releases and of two lock files, 9 of sentences about the installation, 6 of the
   README, 4 of `tools/run_tests.py`, 5 of the release metadata and 2 of the numbers of known issues and UPGRADING entries that the texts name.
6. Whole repository at 1.5.0rc1, each arm in its own pinned environment: `tests/lmproc` 2,441, `tests/emproc` 735
   (2 skipped: optional Bio-Formats and `mrcfile` tests), `tests/improc` 230 (1 skipped), `tests/tools` 85; and the wheel
   installed from outside the clone (`tools/check_install.py`).

## Validation on real data

Validation on real data is done outside this repository; only the generic conclusion is recorded here.

- `render` and `analyse` were run with this package and with the earlier implementation from which it was ported, on the
  same already-converted series of a real archive (a stratified sample covering cellSens raw, deconvolved and projection
  files and Leica LAS X files, single planes, Z stacks and time series). Every output was identical: PNG pixel arrays,
  CSV tables and JSON sidecars (volatile provenance fields excluded) and PDF sizes; every step succeeded in both.
- The QC steps `dup-apply`, `intensity-flags`, `intensity-report`, `flim-flags` (`all`, `sensitivity`), `consolidate` and
  `review-select --check` were run with both implementations on a copy of real QC tables. All tables were identical
  except the intended wording changes (a reason string that is now taken from the input table, and the generic text of
  `INTENSITY_METHODS.md`).
- Two runs of the earlier implementation gave identical digests, so the comparison detects differences.
- Later, with read access to the raw vendor files, `analyse` was compared again on the same sample plus four LAS X FLIM
  acquisitions chosen by rule (satellite term with two recorded excitation lines, with one recorded line, and without a
  satellite term). Spectral windows read from `.lif`, FLIM fits, phasors, tables, PNG pixels and step results were
  identical; the only differences were the intended ones: the satellite note, now built from the recorded laser
  lines, and the new `recorded_laser_lines` field of the FLIM summary.
- Release candidate of 1.0.0, on a Windows workstation, Bio-Formats 8.0.0 and the environment's Java found with no
  environment variable set: `catalog`, `convert`, `render`, `analyse` and `report` on real Evident cellSens `.vsi`
  sessions (widefield; RGB and multichannel; Z stacks) and Leica LAS X `.lif` FLIM acquisitions (Stellaris 8).
  `convert` verified every plane with both tifffile and Bio-Formats and wrote schema-valid OME-XML for every series;
  every PNG carried a scale bar matching the vendor pixel size; FLIM lifetimes were identical to an earlier run on the
  same files apart from the intended satellite-note wording; the run manifests held no absolute path, user name or
  host name. The environment used had the pinned versions but was not created afresh for the test.
- Not validated on real data: `intensity-metrics` beyond a small subset, `dup-hash`, `review-sheets` and the averaged
  analyses. These are covered by the synthetic tests only.

## Known gaps

- `report.build_reports`: the `carries_fusion` column of `channel_table.csv` has no unit test.
- The tool that writes a raw-data integrity manifest (path, size, mtime_ns, SHA-256; the format that
  `duplicates.hash_seed_manifest` reads) has not been ported.
- The lifetime step of `lmproc.qc` (`flim-flags`) and its instrument constants are written for the Leica Stellaris 8
  DIVE only.
- FLIM fits of `analyse` are screening estimates: the IRF is modelled, not measured, and the unit tests simulate decays
  with the same IRF families the fit assumes (`FLIM_METHODS.md`, "What the results are"). Since 1.2.0 the
  fit captions, the fits table notes and `<base>__flim_summary.json` (key `interpretation`) say so. TODO: that text has
  not been checked on an output written from a real `.lif` (the tests run `analyse_lif_flim` on a stand-in for the `.lif` only).
- The reference tables in `lmproc/qc/references/` ship verified, but the cache of source pages they were built from is
  not redistributed; `references --online --refresh-open-sources` re-downloads the open-access part of it (publisher
  PDFs cannot be re-downloaded by the step; see `../../lmproc/qc/references/REFERENCES_NOTES.md`).
- `pip install .` builds the package (`pyproject.toml`, distribution `improc-microscopy`) with the configuration
  templates and parameter blocks inside it (`improc/_config/`, since 1.0.1); a pip installation still needs a Java
  runtime and the Bio-Formats jar for `lmproc` (`../INSTALL.md`).

## How to resume

1. Create the environment and run the tests (`../../lmproc/README.md`, "Install").
2. Read `WORKFLOW.md` (what each step does and writes), then the header of the module you will change.
3. A new pipeline step is a function called from `run_steps` in `lmproc/cli.py`, its keys in
   `config/lmproc/pipeline.example.yaml` (or a block in `config/lmproc/blocks/` with matching module `DEFAULTS`), a
   synthetic generator in its test module, and tests. A new QC step is a module in `lmproc/qc/`, an entry in
   `lmproc/qc/cli.py`, its columns in `lmproc/qc/schema.py` and `qc/INPUT_SCHEMA.md`, its keys in `lmproc/qc/config.py`
   and the QC template, and tests in `tests/lmproc/qc/`.
4. Changes arrive by pull request. Before opening one: the tests and a `CHANGELOG.md` entry (a maintainer runs the
   private-reference check before merging; it needs a term list that is not public).

## Rules for anyone continuing

See `../../agents/README.md`. In short: generic code only, synthetic tests only, configuration outside the repository, pull
requests only, and the tests before every pull request. Validation on real data is
done outside this repository; only its generic conclusion is recorded here.

## Roadmap

| Next step | Needs |
|---|---|
| Port the raw-data integrity manifest tool (`lmproc.tools`) | its tests on a synthetic folder |
| Unit test of `carries_fusion` in `report.build_reports` | none |
| FLIM: tests with decays simulated under an IRF from another family than the fitted one, with the distance of the recovered lifetimes stated | none (offline) |
| FLIM: tests of `select_model`, `quality_flag` and the PicoQuant histogram reader on synthetic files | none (offline) |
| FLIM: the per-plane decays that are computed and never fitted: fit them or stop computing them, outputs and documents in agreement | the maintainer's choice |
| FLIM: an option for a measured instrument response | the maintainer's yes |
| FLIM: comparison with an independent open implementation (candidates FLIMLib, fit2x, FLIMKit) on public reference-dye data | the maintainer's yes; a test-only dependency and a download; licences not established |
| FLIM: use of the PicoQuant export among the fetched public files | the maintainer's yes |
| A second decoder in `convert` for formats other than `.lif`, `.nd2`, `.ims`, `.czi`, `.lsm`, `.oib`, `.oif`, `.oir` and `.vsi` (the last six after 1.4.2; every other format is recorded as "not compared") | per format a library that shares no code with Bio-Formats (what liffile and nd2 share: WORKFLOW.md, section 3.2). Each is a new dependency and needs the maintainer's yes; tests on synthetic data |

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
