# Known issues

This file lists what is known not to work as documented, or not to be checked yet, in ImProc 1.2.0
(its changes are under "1.2.0" in [CHANGELOG.md](CHANGELOG.md)). It has two parts.
**Open in this release**: each entry states what happens, what the user sees, and what to do until it is fixed.
**Closed in this release**: one or two lines for each entry that this release fixes or decides, with a link to the
changelog. The numbers never change and are never reused, so that a number quoted elsewhere keeps pointing at the
same issue.

Upgrading from 1.1.0: [docs/UPGRADING.md](docs/UPGRADING.md) lists every change that alters the result, the exit code or an output name of a run
that worked in 1.1.0, with what the user sees and what to do.

Report a problem that is not listed here at <https://github.com/reillyperovich/ImProc/issues>.

## Open in this release

### LmProc (light microscopy)

#### 1. Leica LAS X tile scans: tiles 2 to N have no channel metadata where their channel count differs

- Changed in this release: `catalog` matches the k-th series of a name to the LAS X image it belongs to, counting
  the tiles of each image. Tiles 2 to N inherit the channel descriptions of tile 1 of the same scan when the
  channel counts are equal, and their channel rule says so (`lif-tile(t of N; channel descriptions of tile 1)`).
  See [CHANGELOG.md](CHANGELOG.md).
- Still open: where tile 1 and the scan's descriptions have different channel counts, tiles 2 to N keep the
  1.1.0 behaviour: channel role `UNKNOWN` with rule `lif-xml-mismatch(0 descriptions vs C channels)` in
  `channel_table.csv`, no detector, dye or display colour, grey PNGs labelled `unnamed`. Tiles 2 to N carry no
  LIF identifier and take no part in the LIF duplicate detection. The change was checked on synthetic tile scans
  only; TODO: a real LAS X tile scan.
- Pixel data: not affected. Each tile is converted and verified plane by plane (SHA-256) like any other series.
- Until fixed: read channel identity for tiles 2 to N from the first tile of the same scan. Treat each tile as a
  separate image; ImProc does not stitch tiles.

#### 5. The independent check of the pixel size covers X and Y of `.lif` and `.vsi` files only

- Changed in this release: the scale bar and the OME-XML take their pixel size from one function
  (`lmproc.verify.pixel_sizes_written`), and its source (`bioformats`, `vendor` or `none`) is recorded in
  `conversion.json` (`physical_size_written`), in `scale_bars.csv` and `scale_bar_missing.csv` (column
  `physical_size_x_source`) and in the PNG text (`PixelSize_source`, `ScaleBar_calibration`). `convert` compares
  the Bio-Formats X and Y pixel size with the vendor value read without Bio-Formats' pixel-size code (`.lif`: the
  LAS X dimension description; `.vsi`: the cellSens `Calibration` entry) and records both
  (`verification.pixel_size_check`, `conversion_log.csv`). On a mismatch, `convert.on_pixel_size_mismatch`
  decides: `refuse` (default; not verified), `ome` or `vendor`. See [CHANGELOG.md](CHANGELOG.md) and [docs/UPGRADING.md](docs/UPGRADING.md).
- Still open: the tolerance (1e-9) of `.lif` was measured on public and on the maintainer's own files, that of
  `.vsi` on the maintainer's own files only (TODO). Public `.vsi` files exist (OME sample archive, folder
  `CellSens/evident`): three were converted after 1.2.0, and on the 6 of their 11 series with a vendor value X
  and Y agreed exactly; their licence was not established, so they are in no fetch script. Most FLIM-analysis images of a
  LAS X FLIM acquisition (class `lasx_derived`, not converted by default) show a mismatch by a factor of 10 to
  1,000; convert them with `ome` if needed. No tile scan or XT scan was among the measured files. Z is not
  compared (a `.lif` takes it from `dblStepSize`); FluoView `.oif`/`.oib` and every other format are not checked
  (TODO); for a `.lif` both readers apply the same rule to the same stored length, so the check finds a decoding or
  parsing fault, not a calibration error of the instrument. A catalogue written before the check carries no
  vendor value (`not_checked` until `catalog` runs again). Projections converted with 1.1.0 or earlier record
  no source (`not recorded`); convert again with `--force` to record it, or compare `scale_bars.csv` with
  `checks.physical_size_um` in `conversion.json` as before.

#### 7. Display details of Leica LAS X channels

- Detection band limits are printed as LAS X stores them (for example `600.000001`-`649.999999` nm), not rounded.
- The dye shown for a channel is the LAS X dye preset of the detector setting, which is not necessarily the
  stain in the sample. Check the stain against the laboratory record before using the label in a figure.
- Every series of a `.lif` carries the file-level LAS X metadata in its OME-XML. For a tile scan of many small
  tiles this is most of each OME-TIFF's size and of the conversion time.

#### 8. Author field of figures

- The PNG and PDF figures written by `analyse` (intensity, spectral, FLIM and the combined PDF) carry the name
  and ORCID of the tool's author in the metadata field `Author`, as `docs/lmproc/ANALYSIS_METHODS.md` describes.
  The field credits the software; it does not name the person who acquired or analysed the data. Set the author
  of a publication figure in the software used for the final layout.

#### 19. `lmproc.qc references` writes the time of the run into five kinds of output

- With `--identical-bytes` (or `IMPROC_IDENTICAL_BYTES=1`), two runs of every other step give the same bytes in
  every data file (see [docs/PROVENANCE.md](docs/PROVENANCE.md), "Two runs, the same bytes"). `references` still
  writes the time of the run into `references.bib` (online runs), each `*.csv.meta.json`,
  `register_additions.json`, `lifetime_summary.json` and `REFERENCES_NOTES.md`, with or without the switch, so
  these files differ between two runs of the step.
- Until fixed: compare the reference tables (`*.csv`) themselves, which hold no time.

#### 22. A LIF image whose memory block cannot be hashed is kept without a recorded reason

- Found by the review of failure paths after 1.1.0 ([docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md), D2).
- What happens: `catalog` compares LIF images that share name, sizes and date by a hash of their memory block
  (`lif_series_duplicates`). An image whose block cannot be read is kept and converted, which is safe, but its
  duplicate check was not done.
- What the user sees: one line in the log (`lif series dedupe: cannot hash ...`); no table names the image and
  the run ends with exit code 0.
- Until fixed: search the catalogue log for `cannot hash`. The containers whose pixel files could not be hashed
  are named in `catalog_files.csv` since 1.2.0; the LIF images are not.

#### 23. `analysis.flim.fit.source: ptu` does not require a PTU export

- Found by the review of failure paths after 1.1.0 ([docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md), F1).
- What happens: the configuration describes `ptu` as "require a PTU export". When no PTU export is found, or the
  one found cannot be used, `analyse` fits the whole-image decay that LAS X stored in the XML, as with `auto`.
- What the user sees: column `decay_source` of `<base>__flim_fits.csv` names the decay that was fitted and
  `decay_source_note` of `<base>__flim_summary.json` gives the reason; no row in `analysis_skipped.csv`; exit
  code 0. Not fixed here because no offline test runs `analyse_lif_flim` end to end.
- Until fixed: with `source: ptu`, check `decay_source` of every fits table before using the lifetimes.

#### 25. Nikon `.nd2`: Bio-Formats 8.0.0 decodes some 8-bit and 32-bit multichannel files wrongly, and `convert` refuses them

- A fault of Bio-Formats 8.0.0, the decoder that this release pins, and outside ImProc's control: ImProc cannot
  decode such a file correctly in its place. Fixed in Bio-Formats 8.3.0 (pull request 4309 of `ome/bioformats`).
  Found after the third release candidate, by comparing LmProc's OME-TIFFs with readers that share no code with
  Bio-Formats 8.0.0.
- What happens: the ND2 reader of Bio-Formats 8.0.0 takes the padding at the end of each row of uncompressed,
  interleaved multichannel planes to be one sample when the width and the channel count are both odd, and none
  otherwise; the file pads each row to a multiple of 4 bytes, which is how Bio-Formats reads it from 8.3.0. The two
  readings agree for 16-bit data and can differ for 8-bit and 32-bit data. Where they differ, the samples move
  between channels from row to row.
- What the user sees (since 1.2.0): `convert` decodes every `.nd2` series a second time with the `nd2` package and
  compares every plane (CHANGELOG.md, "Added"). Such a series is written as `<base>.FAILED.ome.tif` with status
  `FAILED_VERIFICATION`; `verification.second_decoder` has status `MISMATCH` and lists the planes with both
  digests; the run ends with exit code 1. 1.1.0 converted the same series with status `ok`.
- Found so far: in the public `.nd2` test files converted for this release, one series, of an 8-bit RGB file
  2,223 pixels wide with 44 Z planes, differed in every plane. Every other series that the second decoder compared
  gave every plane unchanged; the series of one file were not compared, because `nd2` and Bio-Formats cut that file
  differently (each record gives the reason). Compared outside `convert`, whole file against whole file, that file
  holds the same planes in both readers, placed in other series and dimensions.
- Until fixed: no ImProc setting avoids it (`second_decoder.enabled: false` only hides it). Convert such a file with
  Bio-Formats 8.3.0 or later outside ImProc (for example `bfconvert`), or read it with the `nd2` package
  (`nd2.imread`). A newer Bio-Formats in the lmproc environment is planned for a later release. A `.nd2` series
  recorded as `not compared` rests on Bio-Formats 8.0.0 alone: take particular care with 8-bit and 32-bit
  multichannel ones, RGB included.

#### 26. Zeiss `.czi`: for some files Bio-Formats 8.0.0 builds OME-XML that the OME schema rejects, and `convert` refuses them

- A fault of Bio-Formats 8.0.0, outside ImProc's control. Fixed in Bio-Formats 8.3.0 (pull request 4331 of
  `ome/bioformats`).
- What happens: Bio-Formats 8.0.0 gives some dichroics of a `.czi` file an ID without the `Dichroic:` prefix that the
  OME schema requires. `convert` builds the OME-XML of the output with Bio-Formats, checks it against the OME schema
  with Bio-Formats' validator before writing, and does not verify a conversion whose OME-XML is not valid.
- What the user sees: `<base>.FAILED.ome.tif` with status `FAILED_VERIFICATION`,
  `verification.ome_xml_schema_valid: false` and exit code 1. The pixels are written and both read-backs find every
  plane unchanged; only the metadata is refused. Found in two public `.czi` files so far.
- Until fixed: the planes of such a `.FAILED.ome.tif` are verified, but its OME-XML is not valid OME, and software
  that validates it may refuse the file. For a valid file, convert with Bio-Formats 8.3.0 or later outside ImProc.

#### 27. Imaris `.ims`: Bio-Formats 8.0.0 cannot read some files

- Faults of Bio-Formats 8.0.0, outside ImProc's control. Two kinds were found in public files:
  - Datasets compressed with LZ4 (HDF5 filter 32004): `catalog` lists the file as `unreadable`, with
    `RuntimeException('Unknown filter type=32004')`, and the run ends with exit code 1. Bio-Formats reads LZ4 from
    8.1.0 (pull request 4249 of `ome/bioformats`).
  - A file that holds several datasets of different sizes: the Imaris reader of Bio-Formats takes the X, Y and Z
    sizes of the first series from any attribute named `X`, `Y` or `Z` in the file, the last one read winning, so
    the first series can be given a size larger than its stored data. Reading its first plane then fails
    (`InvalidRangeException`); `convert` lists the series with status `ERROR`, writes no OME-TIFF for it, and the
    run ends with exit code 1. The same code is in Bio-Formats 8.5.0 (read in the source, not run); no report of it
    was found upstream.
- Until fixed: no ImProc setting avoids either. Read such a file with an HDF5 reader such as `h5py`, or export it
  from Imaris in another format.

#### 28. LmProc: session folders named only by a number can share one output folder

- What happens: `catalog` proposes the description of each output folder from the name of its session folder,
  without the dates in that name. It removes every run of eight digits that begins with `20` as a date (YYYYMMDD),
  even when the rest is not a valid month and day (`20453349`), and every run of six digits standing alone. A
  session folder named only by such a number gets the description `images`. With `undated.action: convert`, the
  undated series of several such folders therefore go to one output folder, `NODATE_<Org>_images`; dated series of
  such folders share one output folder per acquisition date.
- What the user sees: fewer output folders than session folders, and `images` as `description_proposed` of these
  folders in `<config_dir>/sessions.csv`. Every series is still converted and verified, and output names stay
  unique inside a folder, so no file is overwritten. A number that is also a valid date, such as `20270909`, is
  listed in `folder_date_issues.csv` as a date in the folder name; it never dates a series, which takes its date
  from the metadata.
- Present in 1.1.0.
- Until fixed: before `convert`, write a description for each such folder in column `description_confirmed` of
  `<config_dir>/sessions.csv` (for example the folder's own name) and run `catalog` again; each folder then gets
  its own output folder.

#### 29. LmProc `convert`: the conversion identifier can leave out a companion file whose name repeats in another folder

- What happens: `convert` computes the conversion identifier (`conversion_id`, and the OME UUID made from it) and
  the `source_sha256` of the record embedded in the OME-TIFF from the SHA-256 of every file that Bio-Formats reads
  for the source, keyed by file name. When two of these files have the same name in different folders, such as the
  `frame_t_0.ets` files in the `stack*` folders of an Olympus cellSens `.vsi` with several stacks, only one of their
  digests enters. A change in the other file then leaves the identifier and the OME UUID unchanged.
- What the user sees: nothing in the run. The pixels are verified as for any other source.
  `meta/<base>.conversion.json` lists every file with its full path and digest under `source_used_files_sha256`;
  the embedded `source_sha256` has one entry per file name.
- The embedded `source_sha256` was keyed the same way in 1.1.0; the conversion identifier is new in 1.2.0.
- Until fixed: to check that such a source has not changed, compare the digests under `source_used_files_sha256`
  in `meta/<base>.conversion.json`, not the conversion identifier alone.

#### 30. LmProc `render`: in a display group, two channels with the same name and role get one range

- What happens: for a display group with a `reference`, `render` keeps the range of each channel of the reference
  by its name and role (fluorescence or transmitted light). When two channels of the reference have the same name
  and role, the range of the later one is used for both, in the reference and in every member.
- What the user sees: `display_ranges.csv` gives the same two grey values for both channels.
- New in 1.2.0 (display groups are new).
- Until fixed: leave such a series out of display groups (each image is then rendered on its own range), or give
  that channel name fixed grey values in the group (`fixed`), which then apply to both channels as stated.

#### 31. LmProc `render`: a display-group member that cannot use the group's range keeps its earlier PNGs

- What happens: when a series in a display group cannot be rendered on the group's range (for example, it lacks a
  channel of the reference), `render` writes no PNG for it and lists it in `png_skipped.csv` with the variant
  `all (display group)`. PNGs of that series from an earlier run, rendered on its own range before the group was
  set, are left in its PNG folder. Its rows in `display_ranges.csv` are removed.
- What the user sees: the run ends with exit code 1 and counts these members as failed in the render step, and
  the log says how many members of display groups were not rendered. The PNG folder still holds the earlier PNGs of that series, which look like current
  outputs.
- New in 1.2.0 (display groups are new).
- Until fixed: for each series listed in `png_skipped.csv` with the variant `all (display group)`, move its earlier
  PNGs (`<base>__*.png`) out of the PNG folder, or correct the group and run `render` again.

#### 32. LmProc `convert`: the second decode of a `.lif` can pair a tile with a later image of the same name

- What happens: the second decode of a Leica `.lif` series (liffile) finds the image by its LAS X UniqueID, or
  else by its name and its occurrence among the Bio-Formats series of that name. Bio-Formats gives each tile of a
  tile scan as a series with the scan's name, and liffile gives the scan as one image. When the file holds a tile
  scan and, after it, another image with the same name, a tile from the second on can be paired with that later
  image. If the sizes and data type are the same, pixels of different images are compared.
- What the user sees: that tile is reported `FAILED_VERIFICATION`, with the second decoder `MISMATCH`, and is
  written as `<base>.FAILED.ome.tif`, although the read-backs with tifffile and Bio-Formats pass. In
  `meta/<base>.conversion.json`, `second_decoder` names the liffile image (`liffile_path`) and the pairing
  (`match`: `name+occurrence`). If the sizes differ, the tile is recorded as `not compared`. This pairing never
  lets a wrong conversion pass.
- New in 1.2.0 (the second decode is new).
- Until fixed: when `liffile_path` names an image other than the tile scan, convert that file with
  `second_decoder: enabled: false`; the second decode is then recorded as `not compared`, and every other check
  runs as before.
- Fixed for the next release: a tile scan takes one occurrence per tile, as in the catalogue, so every tile is
  paired with its tile scan and an image of the same name after the scan with the first occurrence after the
  tiles. A tile is then recorded as `not compared` (liffile gives the scan as one image with the tile dimension
  M), and the later image is compared with itself (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)). Shown
  with synthetic stand-ins of liffile; not yet run on a Leica file of this kind.

#### 33. `lmproc verify`: a TIFF whose pixel data cannot be decoded stops the run without a record

- What happens: `python -m lmproc verify` refuses a file that tifffile cannot open (exit code 2, with a record). A
  file whose header tifffile reads but whose compressed pixel data are damaged raises an error during the
  read-back, outside that refusal.
- What the user sees: a Python traceback and exit code 1, with no verification record and no run manifest in the
  `--out` folder. The file is never reported as verified.
- New in 1.2.0 (the command is new).
- Until fixed: read exit code 1 with no record in the `--out` folder as "not verified: the pixel data cannot be
  decoded".

#### 35. `lmproc verify`: a single-file OME-TIFF that has been renamed is refused as a multi-file data set

- What happens: the OME-XML that `convert` writes names its own file (the `FileName` of the `UUID` in each
  `TiffData`). `lmproc verify` takes a `FileName` other than the name of the file it checks as a sign that the
  planes are in another file, and refuses the layout, even when the UUID is the file's own.
- What the user sees: exit code 2 and "layout refused: a data set spread over several OME-TIFF files: TiffData
  refers to <original name>"; nothing is verified.
- New in 1.2.0 (the command is new).
- Until fixed: check a copy that has the file's original name (the `FileName` in its OME-XML, which is the name
  `convert` gave it).

#### 36. LmProc: on Windows, the search for the Bio-Formats jar can take the jar of another conda environment

- What happens: unless `LMPROC_BF_JAR` is set, `lmproc/bf.py` searches `CONDA_PREFIX`, `sys.prefix`,
  `sys.base_prefix`, the interpreter's folder and the folder above it, and in each tries the recursive pattern
  `**/bioformats_package.jar` after a few fixed places. In a conda environment on Windows, `python.exe` sits at the
  root of the environment, so the folder above it holds the other environments or is the root of a drive, and the
  jar of another environment can be taken. `CONDA_PREFIX` (the activated environment, which is not the one running
  when Python is started by its path) and `sys.base_prefix` (for a virtual environment, the installation it was made
  from) can also point outside the environment that runs ImProc. The JVM is searched in the same folders at fixed
  places, then taken from JPype's default, which reads `JAVA_HOME` first: activating a conda environment that has
  `openjdk` sets `JAVA_HOME` to that environment's Java, so an environment without `openjdk` started by its path
  runs with the Java of the activated one.
- What the user sees: in an environment without `bftools` (a pip installation, for example), `python -m lmproc` and
  the LmProc part of `python -m improc quickstart` run, instead of reporting that Java and Bio-Formats are missing,
  with a jar whose Bio-Formats version can differ from the pinned 8.0.0, or with another environment's Java. Nothing
  warns. The jar used and its version are recorded under `versions` in `run_config.used.yaml` of each run
  (`bioformats_jar`, `bioformats`), and the Java version (`java`), but not which Java ran. On a large drive the
  search itself can take a long time.
- Present since 1.0.0; found in 1.2.0 ([issue 30](https://github.com/reillyperovich/ImProc/issues/30)).
- Until fixed: set `LMPROC_BF_JAR` (and `LMPROC_JVM`, the JVM library `jvm.dll`, `libjvm.so` or `libjvm.dylib`) to
  the files you mean, or run ImProc in a conda environment created from `environment-lmproc.yml` and activated, so
  that its own jar is found first. To check a run, read `bioformats_jar` in its `run_config.used.yaml`.
- Fixed for the next release: only fixed places inside the environment that runs Python are searched, a JVM that
  JPype finds inside another conda environment is refused (also when `JAVA_HOME` is a symbolic link into it), a
  Java outside every conda environment (a system Java) is used only with a line on standard error that names it, a
  variable that names no file is an error, and the run records the JVM library, the step of the lookup that found
  it (`jvm_found_by`) and the Java home folder (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)).

#### 37. `qa_full_run` checks every series to convert, also those a limited run did not select

- What happens: `python -m lmproc.tools.qa_full_run` has no `--match`, `--match-base` or `--limit` and does not read
  those of the run, so after a run limited with them it checks every series that the catalogue has to convert.
- What the user sees: exit code 1 and "N of M series NOT ok (conversion or analysis)", where the series counted
  include those the run did not select; in `qa_series_status.csv` their conversion status is `NOT_CONVERTED`.
  The run itself ended with exit code 0, and its summary counts these series under `series_not_run`, not as failed.
- Present since 1.0.0; found after 1.2.0.
- Until fixed: read `qa_series_status.csv` and take only the rows of the series the run selected, or run
  `qa_full_run` after a run of every series.
- Fixed for the next release: `qa_full_run` takes the three options of the run and checks only the series they
  select; without them, its message says how many of the series not ok were not run (under "Unreleased" in
  [CHANGELOG.md](CHANGELOG.md)).

#### 38. LmProc `convert`: a re-run accepts an OME-TIFF that was changed after verification, if its size is the same

- What happens: a re-run takes a series as done when its `conversion.json` has status `ok` and the OME-TIFF has the
  size recorded in it (`output_bytes`). The content of the file is not compared, and the record holds no digest of
  the output.
- What the user sees: nothing. An OME-TIFF in which bytes changed after the conversion without a change of size
  (a storage fault, an incomplete copy, an edit in place) is counted under "already done", and the run ends with
  exit code 0. The record of the series still says that the file was verified.
- Present since 1.0.0; found after 1.2.0.
- Until fixed: do not take "already done" as a statement about the content of the files. Check the outputs against
  the run manifest with `python -m improc verify <output_root>`, which compares the SHA-256 of every listed file,
  or convert again with `--force`.
- Fixed for the next release: the record holds the SHA-256 of the output (`output_sha256`) and a re-run takes a
  series as done only when the file has that size and that SHA-256. A record without it (written by 1.2.0 or
  earlier) is taken as done only when the run manifest of the run that converted the series lists the record as it
  is now and the file has the size and SHA-256 listed there; the SHA-256 is then written into the record. Without
  that manifest the series is converted again (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)).

#### 39. LmProc `convert`: a run that stops while a series is finished can leave a wrong or partial `conversion.json`

- What happens: `conversion.json` is written straight to its name, and when a series is converted again
  (`--force`) the new OME-TIFF takes its name before the record of the earlier conversion is moved aside.
- What the user sees: after a run that stopped at that moment (a full disk, a stop of the process, a power
  failure), either a `conversion.json` that is not complete JSON, which a re-run treats as no record and converts
  again, or, for a series converted again, the new OME-TIFF beside the earlier record of status `ok`. If the new
  file has the size of the earlier one, a re-run of 1.2.0 counts the series under "already done" although the
  checks of the new file were never recorded.
- Present since 1.0.0; found after 1.2.0.
- Until fixed: after a run that did not end by itself, convert the series it was working on again with `--force`
  and `--match-base` (it is the series after the last one that `run.log` in `work_dir` reports as `OK` or `FAIL`).
- Fixed for the next release: the record is written to a temporary file and renamed in one step, and the earlier
  record is moved to `_superseded/` before the new file takes its name, so a run that stops leaves the series
  without a record and a re-run converts it again (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)).

#### 40. LmProc `convert`: the counts do not say how many series no second decoder compared

- What happens: a second decoder independent of Bio-Formats exists for `.lif` and `.nd2` only. A series of any
  other format, a series whose second decode is switched off (`second_decoder.enabled: false`) and a series that
  the second decoder cannot pair is recorded with `second_decoder.status` "not compared", and passes when every
  other check passes. This is as designed and documented (`docs/lmproc/WORKFLOW.md`, section 3.2 (e)).
- What the user sees: `convert: ok N` in `run.log` and `series_converted_ok` in `reports/summary.json` count
  these series together with those that a second decoder compared and found equal. Which kind a series is can be
  read only in its `conversion.json`.
- Present since the second decode was added (after 1.1.0); found after 1.2.0.
- Until fixed: read `verification.second_decoder.status` in each `<name>.conversion.json`.
- Fixed for the next release: `run.log`, `reports/summary.json` and `reports/conversion_log.csv` give the two
  counts apart; which series pass and the exit code are unchanged (under "Unreleased" in
  [CHANGELOG.md](CHANGELOG.md)).

#### 41. LmProc `catalog`: the decoded-hash pass can run out of Java heap on large planes

- What happens: with `duplicates.decoded_series: true` the catalogue reads every plane of the candidate series
  and hashes it, `duplicates.decode_threads` series at a time (8 in the template). Each thread holds a whole
  plane in the Java heap. With `jvm_heap: 1g` and planes of 215 to 696 MB the heap is exhausted
  (`java.lang.OutOfMemoryError: Java heap space`).
- What the user sees: `decoded series dedupe: cannot read <file>#<series>` in `run.log`; the series is kept
  and the run goes on with exit code 0, but a duplicate among the series that failed is not found.
- Present since the decoded-hash pass was added; found after 1.2.0.
- Until fixed: set `duplicates.decode_threads: 1`, or raise `jvm_heap`.
- Fixed for the next release: the planes read at one moment are kept within a quarter of the heap, and a
  series that still runs out of heap is read again alone (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)).
  What remains: a plane that does not fit the heap when read alone cannot be read; raise `jvm_heap`.

#### 42. LmProc `convert`: limits of worker processes (`--jobs`)

- What happens: `--jobs N` (or `convert.jobs: N`) above 1 converts N source files at a time in worker processes
  (section 3.2 of [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md)). The default, 1, is not affected. The
  limits with N above 1:
  - Memory: each job costs about the memory of one run with one job (its own Java virtual machine with the heap
    of `jvm_heap`, plus planes and projection). Nothing limits N against the memory of the machine; too many
    jobs end with workers that run out of memory, which are reported as failed (see below).
  - The work is divided by source file, not by series: one `.lif` with many series is still converted by one
    process, and a run on a single source file gains nothing.
  - `run.log` shows the lines of a later file only when every file before it is finished. During a long first
    file the log is silent about the others although they are being converted.
  - A source file whose worker process ended without reporting is not tried again in the same run; its
    unreported series are counted as failed and the next run converts them.
  - `tiff.threads` is not lowered when jobs x `tiff.threads` is more than the logical processors; `run.log`
    notes it.
  - What Java or a library prints directly to the console of a worker is not in `run.log` (as with one job).
- What the user sees: the points above; no wrong output is known. Outputs have the same bytes as with one job.
- Until changed: choose N so that N times the memory of a run with one job fits the machine; run again after
  a run that reported a stopped worker.

#### 44. LmProc: the git commit is lost when the check for local changes is slow, and `.git/index.lock` can be left

- What happens: at its start a run reads the commit of the checkout (`git rev-parse --short HEAD`) and then checks
  `lmproc/` and `config/lmproc/` for local changes with `git status --porcelain`, each with a limit of 20 s. On a
  slow file system (seen on a parallel cluster file system, on the first run after the checkout was made)
  `git status` can take longer. The commit that was already read is then thrown away, and the `git status`
  process is stopped while it holds the lock it takes to refresh the index.
- What the user sees: `git None` in the first line of the run in `run.log`, and `"git_commit": null` in the record
  of every OME-TIFF, `conversion.json`, PNG and in the report summary. Two runs of one version on the same
  sources with `--identical-bytes` can so write different bytes, depending only on how fast git answered.
  `git_tree_lmproc` in `run_config.used.yaml` still identifies the code. A file `.git/index.lock` can be left in
  the checkout; later git commands that write the index (checkout, pull, commit, stash) then stop with
  "Unable to create '.../.git/index.lock': File exists".
- Present since 1.0.0; found after 1.2.0.
- Until fixed: on a slow file system, run `git -C <checkout> status` once before the run. After a run that
  recorded `git None`, delete a stale `.git/index.lock` once no git process is running.
- Fixed for the next release: a commit that was read is always recorded, and the check for local changes takes no
  lock and does not write the index; when it fails or gives no answer in time, `run.log` and `git_check` in
  `run_config.used.yaml` say that it was not made (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)).

#### 45. LmProc `convert`: series of a file with much metadata run out of Java heap, with no warning and no advice

- What happens: `convert` builds the metadata of each series from the OME-XML of the whole source file, inside
  the Java virtual machine, whose heap is limited by `jvm_heap` (`1g` in the template). The peak of this step
  is about 50 to 110 bytes of heap per character of that OME-XML. Seen with two `.lif` files with FLIM data,
  of about 8 GB and 21 GB, each with about 1000 series and 21.1 and 18.4 million characters of OME-XML: the
  step alone needs 0.8 to 1.9 GiB, so with `jvm_heap: 1g` the heap ran out during some series
  (`java.lang.OutOfMemoryError: Java heap space`; 12 of 18 and 2 of 19 series in two runs). Whether a series
  fails depends on what else the heap holds at that moment, so two runs of the same file fail different
  series, with one job and with `--jobs N` alike. The heap kept between series does not grow, and reading the
  planes needs little (at most 0.3 GiB here). The series was not tried again.
- What the user sees: `ERROR <name>: ... java.lang.OutOfMemoryError: Java heap space` in `run.log`, the series
  counted as failed and exit code 1, which is right. Nothing warns before the run, and the line names neither
  `jvm_heap` nor the step that ran, so it does not say what to change. The other series are correct. No wrong
  output is written.
- Present in 1.2.0 and earlier (check); found after 1.2.0.
- Until fixed: set `jvm_heap` to at least 2 x (characters of the OME-XML of the file) x 100 bytes, and run
  again; the run converts the series that failed. This is a rule of thumb. For a `.lif` of about 1000 series
  with 18 to 21 million characters, `8g` was tested: it converted every series at the same speed, with about
  3.7 GiB more peak memory per process. With `--jobs N`, keep N times that memory within the memory of the
  computer.
- Fixed for the next release: before the series of a file are converted, a `WARNING` line in `run.log` names
  the file, the length of its OME-XML, the expected peak, `jvm_heap` and a suggested value, when length x 100
  bytes is more than the largest heap of the Java virtual machine. A series that runs out of heap is converted
  once more in the same run after the source file was closed and opened again. A series that fails again has a
  line in `run.log` and a `reason` in `<name>.conversion.json` (`status: FAILED_JAVA_HEAP`) that name the Java
  heap, `jvm_heap`, the largest heap, the length of the OME-XML, the step and the value to raise `jvm_heap` to
  (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md)). What remains: the default stays `1g`, and a file whose
  metadata does not fit the heap fails as before until `jvm_heap` is raised; the retry helps only when the
  heap is close to enough.

### vEmProc (volume EM)

#### 21. `morpho`: an entry of `object_roi_prefixes` that matches no ROI is not reported

- Found by the review of failure paths after 1.1.0 ([docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md), T3).
- What happens: `morpho` measures the ROIs whose titles begin with an entry of `morpho.object_roi_prefixes`. An
  entry that begins no title (for example a typing error) selects nothing.
- What the user sees: no rows for it, no message, exit code 0. The step `traced` reports the same case with exit
  code 1 since 1.2.0.
- Until fixed: compare the object ROIs listed by `morpho` with the titles in the session.

### SEmProc (2D SEM)

#### 12. A pixel size is cross-checked only where a field width is stored

- Changed in this release: when the SmartSEM key `ap_image_pixel_size` is absent, `ap_pixel_size`, which SmartSEM
  defines for a 1024-pixel raster, is scaled to the stored raster (× 1024 / columns; column `pixel_size_scaling`
  of `micrographs.csv`). The tolerance of the cross-check is the setting `catalog.calibration_tolerance` (default
  0.5 %), recorded in `micrographs.csv` and `run_info.json`. See [CHANGELOG.md](CHANGELOG.md) and [docs/UPGRADING.md](docs/UPGRADING.md).
- Still open: the pixel size of a micrograph is compared with its stored field width only. A micrograph that
  stores no field width is not compared: its row reads `calibration_check = not_checked` and its pixel size is
  used as stored. A cross-check against the data bar needs its label read, which needs text recognition (not a
  dependency). A disagreement above the tolerance is not passed on: by default the micrograph is treated as
  uncalibrated, gets no scale bar, and the run ends with exit code 1 (`catalog.on_calibration_mismatch`, see
  [docs/emproc/sem/WORKFLOW.md](docs/emproc/sem/WORKFLOW.md)).
- Not yet checked: the scaled value rests on one public micrograph today (512 columns, 5.825 nm in the header, a
  stored field width of 5.965 µm, 11.65 nm after scaling; `paper/README.md`). TODO: micrographs of other
  instruments and frame widths. The reason for the default tolerance of 0.5 % is not recorded (TODO). The
  measurement for both is `python -m emproc.sem.tools.calibration_agreement` on a catalogue (per micrograph the
  relative difference with and without the scaling; a summary without file names or values); it has not been run
  on instrument data yet.
- Until fixed: for micrographs that read `not_checked`, check the pixel size against the data bar before
  measuring. The settings `field_width` and `pixel_size` apply to every mismatching micrograph of a run; check
  one micrograph per session against its data bar before choosing either.

### All arms

#### 15. Lock files and environment files

- `environment-lmproc.lock.txt` and `environment-emproc.lock.txt` record 64-bit Windows (`win-64`) environments in
  which the suites were run during development. `environment-lmproc.linux-64.lock.txt` and
  `environment-emproc.linux-64.lock.txt` record 64-bit Linux (`linux-64`) environments built from the `.yml` files
  on 2026-12-12 in which the suites passed: every conda package with its build, address and MD5 (explicit format,
  usable with `conda create --file`), and the packages that pip installed by name and version only. All four are
  records of tested environments; the `.yml` files stay the input for a new build. The evidence runs recorded in
  `paper/README.md` for 1.1.0 were made on Linux before the Linux lock files existed, so their exact packages are
  not archived. `environment-lmproc.yml` pins `requests` as a conda package, while the lock file records it as
  installed by pip (same version); the release was tested in environments newly created from the `.yml` files.

#### 18. Bio-Formats command-line tools on Windows

- The conda package `bftools` installs only the POSIX script `showinf` on Windows. The optional SEmProc
  cross-read needs the wrapper described in `docs/emproc/sem/WORKFLOW.md` ("EMPROC_SEM_SHOWINF").

#### 43. `python -m improc verify <folder>` does not check the files that only an earlier run's manifest lists

- What happens: a run writes one `improc_manifest.json` per output folder, listing only the files that this run
  created or changed, and moves the manifest that was there to `_superseded/`. `python -m improc verify <folder>`
  checks the current manifests only. After a run that rewrote only some outputs of a folder, the outputs that an
  earlier run wrote are therefore not checked. With LmProc `convert` this is the usual case after a re-run: the
  series counted as "already done" are listed only in the superseded manifest, and a re-run that only writes the
  SHA-256 into records of 1.2.0 (entry 38) leaves a current manifest without any OME-TIFF.
- What the user sees: `verify` prints "OK" and ends with exit code 0 although an OME-TIFF, `proj.npz` or table of
  the folder that no current manifest lists has changed or is missing. The lines show it only indirectly: the
  number of files after "manifest ..." is smaller than the number of outputs, and the summary ends with
  "N superseded manifest(s) not checked (--include-superseded)".
- Present since 1.2.0; found after 1.2.0.
- Until fixed: run `python -m improc verify <folder> --include-superseded` and read the lines of the superseded
  manifests. A file that a later run replaced is reported there as CHANGED too; compare such a line with the
  current manifest, which lists the new file.
- Fixed for the next release: given a folder, `verify` checks every file that any manifest below it lists, once,
  against the newest manifest that lists it, and says how many files were checked against an earlier run's
  manifest (under "Unreleased" in [CHANGELOG.md](CHANGELOG.md); [docs/PROVENANCE.md](docs/PROVENANCE.md),
  "Checking a folder").

## Closed in this release

Each line names what changed; the details are under "1.2.0" in [CHANGELOG.md](CHANGELOG.md), and what a user of 1.1.0 has to do is in
[docs/UPGRADING.md](docs/UPGRADING.md).

- **2.** Leica LAS X image names with leading or trailing spaces: `catalog` and `analyse` use one name resolver that
  ignores them; an image or occurrence that does not exist is a row of `analysis_skipped.csv`. ([CHANGELOG.md](CHANGELOG.md))
- **3.** Files directly in a source folder: each is its own session, named after its stem (`own-file`), so output
  folder names of existing runs change for these files. ([CHANGELOG.md](CHANGELOG.md))
- **6.** `analysis.combined_dir` must be a plain folder name, and LmProc output folders inside a source folder are
  refused, with exit code 2 before anything is written. ([CHANGELOG.md](CHANGELOG.md))
- **9.** `lmproc.qc intensity-report` checks the four tables it read without checking; a problem is a failed hard
  check (`input_table_problems`, exit code 1). ([CHANGELOG.md](CHANGELOG.md))
- **10.** vEmProc `session-read`: a failed layout control ends the step with exit code 1 by default
  (`session_read.controls: enforce`; `report` keeps the behaviour of 1.1.0). ([CHANGELOG.md](CHANGELOG.md))
- **11.** vEmProc refuses a `work_dir` inside (or equal to) a source folder, with exit code 2. ([CHANGELOG.md](CHANGELOG.md))
- **13.** A run manifest that cannot be written ends the run with exit code 1 in every arm. ([CHANGELOG.md](CHANGELOG.md))
- **14.** Every `lmproc.qc` step writes a run manifest. ([CHANGELOG.md](CHANGELOG.md))
- **17.** SEmProc embeds the provenance record in its OME-TIFF and PNG outputs; vEmProc writes no PNG, PDF or
  OME-TIFF, and its TIFF exports keep the export macro's description, which the manifest shows. ([CHANGELOG.md](CHANGELOG.md))
- **20** (added after 1.1.0; decided by the maintainer): a SEmProc source file that cannot be read is skipped with a
  warning in `errors.csv` and does not fail the run (kinds `tiff_unreadable`, `text_unreadable`,
  `zeiss_tag_unreadable`). ([CHANGELOG.md](CHANGELOG.md))
- **34** (found while preparing this release, closed before it): `python -m improc verify` refuses, with exit code 2,
  a manifest whose `files` is not a non-empty list; before, `[]`, `{}` and `""` were read as listing no file and
  reported `OK` with 0 files checked. ([CHANGELOG.md](CHANGELOG.md))
- In part: **1** (tile scans whose channel counts are equal), **5** (one pixel size for the OME-XML and the scale
  bar), **12** (`ap_pixel_size` scaled to the stored raster). What stays open is under each number above.

Closed in earlier releases: entry 4 (1.1.0) and entry 16 (1.0.1).

## Limits of the checks done for this release

- What the two read-backs of `convert` compare: every plane (SHA-256), the plane count, shape, pixel type,
  channel names and pixel sizes. Other content of the OME-TIFF (the rest of the OME-XML text, bytes of the
  TIFF structure that no reader interprets) is not compared by the read-backs. A change there after the run is
  found by re-hashing the file against the run manifest (`python -m improc verify <folder>`), which covers
  every byte. Changed in 1.2.0: during the run the whole OME-XML block on disk
  is compared byte for byte with the text the writer was given (`ome_xml_write_check`, a check of the write, not
  a comparison with the source); both read-backs also compare the dimension order, significant bits, time
  increment and the unit of every physical size with the source; the Bio-Formats read-back counts the image file
  directories; the tifffile read-back fails on a different number of channel names. A change of the OME-XML
  after the run that alters none of the compared facts is still found only by the manifest.
- Both read-backs compare the output with the source as Bio-Formats 8.0.0 decodes it, so a fault of that decoding
  is written and verified without notice unless another check finds it. Leica `.lif` and Nikon `.nd2` sources are
  decoded a second time, by `liffile` and `nd2`; for every other format the pixels rest on Bio-Formats alone.
- Entries 25 to 27 are faults of Bio-Formats 8.0.0, the decoder that this release pins, and are outside ImProc's
  control: ImProc can find such a fault (by the second decoder, the schema check or a read error) and refuse the
  series, but it cannot decode the file correctly in its place.
- A pixel size given in a unit without a fixed length (`pixel`, `reference frame`) is recorded and not compared.
- The unit tests use synthetic inputs. Validation on vendor files was done outside this repository, on the
  instruments and software versions listed in [docs/INSTRUMENTS.md](docs/INSTRUMENTS.md); other instrument
  models, software versions and acquisition modes are untested.
- The review of failure reporting before 1.1.0 read every command-line entry point and step for cases where a
  failure could end with exit code 0. For 1.2.0, these modules were read line
  by line for the same question: `lmproc/spectral.py`, `lmproc/csmip.py`, `lmproc/dedupe.py`,
  `lmproc/constructs.py`, `lmproc/qc/references.py`, `lmproc/qc/averages_summary.py`, `lmproc/qc/lifetime.py`,
  `emproc/vem/caifz.py`, the vEmProc `traced` step and the SEmProc readers (`emproc/sem/zeiss.py`,
  `emproc/sem/hitachi.py`); in `lmproc/flim.py` only the failure paths were read (every exception handler,
  fallback value, skipped channel and early return, and `analyse_lif_flim`), not the fitting. The findings, their
  fixes and tests are in [docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md); those not fixed are entries 21 to 23 (entry 20 is decided; see "Closed in this release").
