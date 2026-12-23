# Known issues

This file lists what is known not to work as documented, or not to be checked yet, in ImProc 1.3.1
(its changes are under "1.3.1" in [CHANGELOG.md](CHANGELOG.md)). It has two parts.
**Open in this release**: each entry states what happens, what the user sees, and what to do until it is fixed.
**Closed in this release**: one or two lines for each entry that this release fixes or decides, with a link to the
changelog. The numbers never change and are never reused, so that a number quoted elsewhere keeps pointing at the
same issue.

Upgrading from 1.3.0, 1.2.0 or 1.1.0: [docs/UPGRADING.md](docs/UPGRADING.md) lists every change that alters the result, the
exit code or an output name of a run that worked in the earlier version, with what the user sees and what to do.

Report a problem that is not listed here at <https://github.com/reillyperovich/ImProc/issues>.

## Open in this release

### LmProc (light microscopy)

#### 1. Leica LAS X tile scans: tiles 2 to N have no channel metadata where their channel count differs

- Changed in 1.2.0: `catalog` matches the k-th series of a name to the LAS X image it belongs to, counting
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

- Changed in 1.2.0: the scale bar and the OME-XML take their pixel size from one function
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
  compares every plane (CHANGELOG.md, "Added"). Such a series is written as `tif/_failed/<base>.ome.tif` with status
  `FAILED_VERIFICATION`; `verification.second_decoder` has status `MISMATCH` and lists the planes with both
  digests; the run ends with exit code 1. 1.1.0 converted the same series with status `ok`.
- Found so far: in the public `.nd2` test files converted for 1.2.0, one series, of an 8-bit RGB file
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
- What the user sees: `tif/_failed/<base>.ome.tif` with status `FAILED_VERIFICATION`,
  `verification.ome_xml_schema_valid: false` and exit code 1. The pixels are written and both read-backs find every
  plane unchanged; only the metadata is refused. Found in two public `.czi` files so far.
- Until fixed: the planes of such a file in `tif/_failed/` are verified, but its OME-XML is not valid OME, and software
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

#### 42. LmProc `convert`: limits of worker processes (`--jobs`)

- What happens: `--jobs N` (or `convert.jobs: N`) above 1 converts N source files at a time in worker processes
  (section 3.2 of [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md)). The default, 1, is not affected. The
  limits with N above 1:
  - Memory: each job costs about the memory of one run with one job (its own Java virtual machine with the heap
    of `jvm_heap`, plus planes and projection). Nothing limits N against the memory of the machine; too many
    jobs end with workers that run out of memory, which are reported as failed (see below).
  - The work is divided by source file, not by series: one `.lif` with many series is still converted by one
    process, and a run on a single source file gains nothing. A run starts no more workers than it has source
    files, and `run.log` does not say so when that is fewer than `--jobs` asks for.
  - `run.log` shows the lines of a later file only when every file before it is finished. During a long first
    file the log is silent about the others although they are being converted.
  - A source file whose worker process ended without reporting is not tried again in the same run; its
    unreported series are counted as failed and the next run converts them.
  - `tiff.threads` is not lowered when jobs x `tiff.threads` is more than the logical processors; `run.log`
    notes it.
  - A worker process that is ended from outside while it waits for its next file is still given that file: `run.log`
    says that the worker stopped, the series of the file are counted as failed without having been started, and the
    exit code is 1. The next run converts them.
  - Every pair of source files is compared once before the first conversion (to find files that depend on one
    another): about 2 s for 10 000 files and some minutes for 100 000.
  - What Java or a library prints directly to the console of a worker is not in `run.log` (as with one job).
- What the user sees: the points above; no wrong output is known, apart from the file names of known issue 53, where
  the order of the files decides. Outputs have the same bytes as with one job.
- Until changed: choose N so that N times the memory of a run with one job fits the machine; run again after
  a run that reported a stopped worker.

#### 45. LmProc `convert`: a file with much metadata needs a larger Java heap than the default of `1g`

- What happens: `convert` builds the metadata of each series from the OME-XML of the whole source file, inside
  the Java virtual machine, whose heap is limited by `jvm_heap` (`1g` in the template). The peak of this step
  is about 50 to 110 bytes of heap per character of that OME-XML. Seen with two `.lif` files with FLIM data,
  of about 8 GB and 21 GB, each with about 1000 series and 21.1 and 18.4 million characters of OME-XML: the
  step alone needs 0.8 to 1.9 GiB, so with `jvm_heap: 1g` the heap runs out during some or all of their series
  (`java.lang.OutOfMemoryError: Java heap space`). Whether a series near the limit fails depends on what else
  the heap holds at that moment, so two runs of the same file can fail different series.
- What the user sees (changed in 1.3.0; [docs/UPGRADING.md](docs/UPGRADING.md), entry 21): before the series of such
  a file are converted, a `WARNING` line in `run.log` names the file, the length of its OME-XML, the expected
  peak, `jvm_heap` and the value to set. A series that runs out of heap is converted once more in the same run. If
  that fails too, its `ERROR` line in `run.log` and the `reason` in `<name>.conversion.json`
  (`status: FAILED_JAVA_HEAP`) name the Java heap, the step and the value to set; the series is counted as failed
  and the exit code is 1. The other series are correct, and no file under an output name is wrong or unverified.
- Still open:
  - The default stays `1g`, because every job has a heap of its own and most files need far less. A file whose
    metadata does not fit fails until `jvm_heap` is raised.
  - The second attempt helps only when the heap is close to enough. With `1g`, it converted both series that had
    failed in the larger of the two files above, and the run ended with exit code 0. In the other file it converted
    none of the 12 that had failed: there each series is converted twice, takes about twice the time and still fails.
  - Copies that were written but not verified before the heap ran out stay in `tif/_staging/` of the output folder
    (and in its `_superseded/`). They use disk space only: no manifest lists them and no step reads them. The run
    does not mention them.
  - When the heap runs out while the length of the OME-XML is read, there is no `WARNING` line for the file, the
    message says "length not known", and `ome_xml_characters` in the record is `null`.
- Until fixed: when the `WARNING` line appears, stop the run, set `jvm_heap` to at least the value it names
  (2 x characters of the OME-XML x 100 bytes, rounded up to whole GiB; a rule of thumb) and run again; the run
  converts the series that are missing. For the two files above the line names `4g`. That value was tested on the
  file with 21.1 million characters and converted all 12 series, with 2.2 GiB more peak memory per process than
  `1g`. `8g` was tested on both files and converted every series at the same speed, with 3.7 to 4.0 GiB more. With
  `--jobs N`, keep N times that memory within the memory of the computer. After every series is converted,
  `tif/_staging/` can be deleted.

#### 48. LmProc `report`: the methods paragraph names the versions of the report run, not of the conversion

- What happens: the version of ImProc, the git commit and the versions of Bio-Formats, JPype, liffile, tifffile,
  imagecodecs and Pillow in `METHODS_batch_conversion.md` and `summary.json` are those of the run that writes the
  report. When that run is newer than the conversion (`--steps report` after an upgrade, or a re-run that takes the
  series as done), the paragraph names the newer versions for images that earlier versions converted.
- What the user sees: no message, exit code 0. Present in 1.0.0 to 1.2.0 as well. The record of each image is right:
  `versions` in `<base>.conversion.json` holds the versions of its conversion, and the OME-TIFF names its own.
- Until fixed: after an upgrade, take the versions from `<base>.conversion.json` before you quote the paragraph.

#### 49. LmProc `convert`: a re-run converts the series of 1.0.0 to 1.1.0 again

- What happens: a series that an earlier version converted is taken as done on the evidence of its run manifest
  ([docs/UPGRADING.md](docs/UPGRADING.md), entry 19). The re-run looks for the start of the run in the `run` block of
  the manifest, which exists since 1.2.0. The manifests of 1.0.0, 1.0.1 and 1.1.0 hold it in `record`, so they are not
  accepted.
- What the user sees: `NOT ACCEPTED AS DONE` for every such series, with the reason that the record holds no SHA-256 of
  the output. The series is converted and verified again and the earlier files are moved to `_superseded/`. No output is
  wrong; the run takes the time of a new conversion and the disk space of both.
- New in 1.3.0: 1.2.0 accepted such series by their size alone (known issue 38).
- Until fixed: nothing has to be done. To keep the earlier files as they are, use a new `output_root`.

#### 50. LmProc `qa_full_run`: FLIM series without a decay, and series of the same name in two folders

- What happens and what the user sees:
  - When every FLIM acquisition that is checked is one for which the source holds no whole-image decay, the tool
    stops with a traceback that ends in `AttributeError: 'bool' object has no attribute 'sum'` and exit code 1, and
    `qa_summary.json` is not written. Present in 1.2.0 as well.
  - With `--match`, `--match-base` or `--limit` (new in 1.3.0), the figures, FLIM fits and skipped items are chosen by
    the output base name only. When two output folders hold a series of the same name and only one is selected, those
    of the other are counted too. The conversion and analysis status of each series, and the exit code, are right.
- No output of the pipeline is affected: the tool only reads them and writes tables to `<work_dir>/reports/`.
- Until fixed: for the second point, check the whole run, or count per folder with the column `file` of
  `qa_scale_bars.csv`.

#### 51. LmProc `convert`: two small points in its checks

- A record of 1.2.0 is accepted on the evidence of a manifest whose run started no later than the conversion
  (UPGRADING, entry 19). Both times are in whole seconds, so the manifest of a second run that started in the same second
  as the conversion would be accepted too. For a wrong result, the first run would have to end, its OME-TIFF change
  without a change of size, and the second run start, all within that second. Not seen; found by reading the code.
- With `second_decoder.enabled: false`, the names of all series of a `.lif` are still read for a series without a LAS X
  identifier, although nothing is compared. If the name of another series cannot be read, the series is
  reported as failed. `catalog` reads the same names before, so such a file is normally found there. Not seen; in part
  also in 1.2.0.
- What the user sees: nothing in the first case; an `ERROR` line and exit code 1 in the second.

#### 57. LmProc: small points of the check of source files, of `catalog` and of the records

Found by reading the code and in tests on a workstation. None writes a wrong image, and none loses a file. The last one
can leave the image of another source file under the name of a series.

- **An output that was made from an incomplete file and that another program holds open** cannot be moved to
  `_superseded/` (Windows). Its record then says `REFUSED_INCOMPLETE_SOURCE` and the run names the file in a `WARNING`, but
  later runs do not try again: the OME-TIFF stays in `tif/`. Until fixed: close the other program and move the file by hand.
- **`python -m lmproc.tools.check_sources <file>`** with one file that is not a vendor file (a text file, for example) prints
  `not checked` for it and ends with exit code 0. For a folder that holds only such files it ends with exit code 1, as it
  should. Until fixed: read the line, not only the exit code, or give the folder.
- **A `.vsi` whose stack folders hold no `.ets` file** is only counted as `not checked` by `check_sources`: no line names
  it, and the exit code is 0. Its pixels can be missing, or lie in the `.vsi` itself. `catalog` tells the two apart: a
  `.vsi` without pixels has the class `header_only` and is listed in `missing_pixel_data.csv`. Until fixed: look there, or
  for `not checked` in the table that `check_sources --out` writes.
- **An `.oif` without its folder `<name>.oif.files`** is `unreadable` in `catalog_files.csv`, with a Java message
  (`FileNotFoundException`), and the exit code is 1. It should be `header_only` with the reason `no .oif.files companion folder`,
  and be listed in `missing_pixel_data.csv`, where it is not. Also in 1.3.0.
- **A `<name>.conversion.json` that cannot be moved to `_superseded/`**, because another program holds it open or `meta/`
  cannot be written to: when an output is not accepted (entry 52) and its new conversion fails too, the earlier record
  stays, and the tables give the series as `ok` until the next run, although its OME-TIFF was moved to `_superseded/`. The
  run names the series in `NOT ACCEPTED AS DONE` and `ERROR` lines and ends with exit code 1, and the next run converts
  it. In 1.3.0 the changed OME-TIFF stayed in `tif/` as well.
- **A cellSens projection with a record from before 1.0.0**, under a name that the catalogue now gives to another source: when
  the new source cannot be opened, the earlier record stays with status `ok`. Every release writes the field that such a record
  lacks (`channel_name_inheritance`). Also in 1.3.0.
- **With `--force`, an output that belongs to another source file is not moved away before the new conversion.** Without
  `--force` it is (entry 56). This needs three things at once: the catalogue now gives an output name to another source
  file, the run has `--force`, and the new conversion fails. The run then names the series in an `ERROR` line and ends
  with exit code 1, but the earlier OME-TIFF and its record with status `ok` stay under the name, the tables give the
  series as `ok`, and `render` and `analyse` use the image of the other source file. Until fixed: run again without
  `--force`. The OME-TIFF is then moved to `_superseded/`, and the series is given as failed until a conversion passes. Also in
  1.3.0.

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

- Changed in 1.2.0: when the SmartSEM key `ap_image_pixel_size` is absent, `ap_pixel_size`, which SmartSEM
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

#### 54. LmProc `convert`: a source file that was cut short can give wrong images with status `ok`

Found after the release of 1.3.0. Also in 1.2.0, tried with one `.lif`, `.lsm` and `.czi`; earlier versions were not tried.

- **Fixed in part in 1.3.1** ([docs/UPGRADING.md](docs/UPGRADING.md), entry 27): a
  `.lif`, `.lsm`, `.czi`, `.nd2` or `.vsi` that is shorter than its own tables say is refused. What stays open:
  - **a file that was cut short so that Bio-Formats cannot open it is called `unreadable`, not incomplete.** `catalog` opens
    every file first. It lists such a file as `unreadable` in `catalog_files.csv` with the message of Bio-Formats, and the
    exit code is 1. No wrong image is written, but `convert` never sees the file, so there is no status
    `REFUSED_INCOMPLETE_SOURCE` and no word that the file was cut short. This is the usual case for a `.vsi` with a cut
    `.ets` file: in the `.ets` files that were looked at, the table of the tiles is at the end, so a copy that stopped
    early has lost it (two real `.vsi` tried, both `unreadable`: `EOFException`, `newPosition > limit`). Until fixed: run
    `python -m lmproc.tools.check_sources` on every file that the catalogue calls `unreadable`; it gave both as `INCOMPLETE`;
  - a `.lif` or `.lsm` of full size with an unfilled end is still converted with status `ok` and exit code 0, because a
    complete file with black pixels at its end looks the same. When 4096 or more bytes at the end are zero, the last
    lines of `convert`, the column `source_check` of `conversion_log.csv` (`ends in zeros`), `summary.json` and the
    methods text say so: look at the last planes of these series, or compare the file with the original;
  - a `.lsm` with compressed pixel data (LZW or Deflate) that is cut inside the last block of pixel data in the file is
    still converted with status `ok` and exit code 0, with no warning: the tables of the file give the place where
    each block begins, and the length of a compressed block only for the first plane. The file is refused when it is
    cut before the place where its last block begins, and when a block begins with 16 zero bytes (that place was never
    filled; compressed data do not begin so). Zeros further inside a block are seen only as `ends in zeros`, when 4096
    or more of them reach the end of the file. A `.lsm` without compression has no such limit. In 1,075 public
    `.lsm` the first image is not compressed in any. The check was tried on one real `.lsm` whose pixel data were compressed for the
    test, with LZW and with Deflate: it was not refused, all 60 planes were right, and copies that were cut or
    filled with zeros from 50 % or 95 % on were refused;
  - an `.nd2` that the recording program did not finish has no index, so the file does not say how many images it
    should have. It is refused when it ends inside a chunk, or when zeros begin where a chunk should begin and reach
    the next multiple of 4096 bytes. It is converted with status `ok` and exit code 0, and marked `not closed` with a
    `WARNING` and the line `convert: LOOK AT ...`, when it is cut exactly between two chunks, or when the zeros after
    its last whole chunk end before the next multiple of 4096 bytes: images at the end can then be missing, and
    nothing else says so. An `.nd2` with its index is not concerned;
  - damage in the middle of a file is not looked for, and `.oib`, `.oir`, `.oif`, `.ims` and the other formats have no such
    check.
  - Of the 27 wrong results in the table below, 19 are now refused (all 17 files that were cut short and 2 with an
    unfilled end) and 8 are converted and marked `ends in zeros` (6 `.lif`, 2 `.lsm`). 7 copies whose planes were right
    are refused too, because other data are missing in them.
  - Bytes behind the last data that a file names are no reason to refuse it.
  - On 1,314 complete public files (`.lif` 499, `.czi` 398, `.nd2` 318, `.lsm` 99) the check refused none. 12 of these
    `.lif` have zeros up to a multiple of 4096 bytes behind their last block. 48 of the `.lif` and 3 of the `.lsm` are
    marked `ends in zeros`. In 17 of these `.lif` the zeros begin where a row of the last plane or the last time point
    begins, as after a recording that was stopped; in the others nothing points to that. Five more public files are not
    whole. Four are refused: two `.lif` that are cut short (5 of 47 and 18 of 71 images are whole), and two `.czi` of
    11.5 GB each, in which 2,151 of 16,400 and 173 of 14,555 blocks of pixel data stand behind the end of the file. An
    `.nd2` that the recording program never finished is converted and marked `not closed`, and all its 141 planes are
    right.
  - The check of `.vsi` was tried on complete public `.ets` files, on small files built by the tests, and on a Windows
    workstation: it called none of 1,582 real files incomplete, 1,238 of them `.vsi` (240 of these have no `.ets` file and are
    `not checked`, entry 57), and it found the two `.vsi` of which an `.ets` file was cut for the test. The check of a compressed
    `.lsm` was not tried on a file that a microscope compressed.
- The points below describe 1.3.0.
- What happens: where a source file is incomplete, Bio-Formats 8.0.0 can return zeros (black) for the missing bytes
  instead of an error. `convert` compares the OME-TIFF with that reading, so every check passes. This concerns a copy
  or download that stopped early, and a file of full size whose end was never filled (some programs reserve the
  whole size before they copy).
- What the user sees: nothing. The status is `ok`, the exit code is 0, and `python -m improc verify` finds no difference,
  because the OME-TIFF is the file that was written. Some planes are black in part or in whole, as a rule the last ones. A
  `.czi` cut to half its size also lost the last 6 of its 21 Z slices, and a `.nd2` gave scrambled planes of another
  width and height.
- Tested with 9 public files (three `.lif`, one each of `.lsm`, `.czi`, `.nd2`, `.oib`, `.oir` and `.ims`). Of each,
  copies were made that end early or have zeros from that place on, with 50 % to 99.9 % of the file kept or all but the
  last 4096 bytes. Of these 103 copies, 47 were refused (exit code 1), 29 gave the right planes because the damage lay
  outside them, and **27 gave wrong planes with status `ok`**:

  | Format | Damaged copies | Wrong planes, status `ok` | Right planes | Refused |
  |---|---|---|---|---|
  | `.lif` | 21 | 14 | 5 | 2 |
  | `.lsm` | 7 | 4 | 3 | 0 |
  | `.czi` | 7 | 5 | 2 | 0 |
  | `.nd2` | 17 | 4 | 2 | 11 |
  | `.oib` | 17 | 0 | 0 | 17 |
  | `.oir` | 17 | 0 | 13 | 4 |
  | `.ims` | 17 | 0 | 4 | 13 |

  One file of a format does not show that the format is safe. `.vsi`, `.oif` and the other formats were not tried. Of a
  FLIM `.lif` only the intensity planes were compared, not the photon data that `analyse` reads.
- The second decoder does not stop it. For a `.lif` or `.nd2` that was cut short it cannot read the damaged image, which
  is recorded as `not compared`, with the reason only in `meta/<base>.conversion.json` (`verification.second_decoder`). For a
  `.lif` of full size whose end holds zeros it reads the same zeros and reports `identical`. The other formats have none.
- Until fixed: compare each source file with the original, on the microscope computer or wherever it was first saved,
  before you delete the original. The size in bytes finds a file that was cut short; only a checksum also finds a file
  of full size with an unfilled end. For a series that is already converted, `source_used_files_sha256` in
  `meta/<base>.conversion.json` holds the SHA-256 of each source file as ImProc read it. Compute that of the original with
  `Get-FileHash <file>` (Windows PowerShell), `sha256sum <file>` (Linux) or `shasum -a 256 <file>` (macOS). If they differ,
  copy the file again and convert it with `--force` (entry 55). Where no original exists, look at the last planes of
  each stack. If the file was already incomplete when the microscope saved it, the missing planes cannot be recovered.

## Closed in this release

Each line names what changed; the details are under "1.3.1" in [CHANGELOG.md](CHANGELOG.md), and what a user of 1.3.0
sees and has to do is in [docs/UPGRADING.md](docs/UPGRADING.md), at the entry given.

- **46.** LmProc `catalog`: sources without one file that can be read end with the line `catalog FAILED: no image
  series was found` and exit code 1 (entry 31). Up to 1.3.0 the run ended in a traceback with `AttributeError`.
- **52.** LmProc `convert`: closed, with one case left as it was (entry 30) and one rare case under 57.
  - Fixed: an output that a re-run does not accept is moved to `_superseded/` before the new conversion, and its
    record has the status `FAILED_NOT_CONVERTED` until a conversion passes. When the new conversion fails,
    `conversion_log.csv` and `summary.json` give the series as failed, the line `NOT ACCEPTED AS DONE` in `run.log` gives
    the path that the file was moved to, and the exit code is 1. Up to 1.3.0 the tables gave the series as `ok`, and
    the line said that the file is moved when it was not.
  - Fixed: an output that cannot be moved, because another program holds it open, stays under its name; the tables
    give the series as failed, not as `ok`.
  - Not changed: an output of 1.2.0 or earlier whose record holds no SHA-256 and whose source file cannot be opened
    stays under its name with status `ok` in the tables. The run names it in `run.log` and ends with exit code 1, but
    no table shows whether the file was changed since it was written.
- **53.** LmProc `convert`: a file that fails a check goes to `tif/_failed/<base>.ome.tif` (entry 29). Up to 1.3.0 it
  was `tif/<base>.FAILED.ome.tif`, which is also the output name of a source called `<base>.FAILED`, so it could
  take the place of a good file. Tested with two real `.czi` files on Linux; on Windows by the unit tests only.
- **55.** LmProc `convert`: a re-run compares each source file with the SHA-256 in the record and converts a
  replaced file again (entry 28). `--force` stays necessary for a file replaced by one with the same size and the
  same time of change; it reads every source file again, so the record holds the SHA-256 of the present file.
- **56.** Eight smaller points that the last review of 1.3.1 found by reading the code (entry 34). None was seen in
  use, and none wrote wrong pixels into a file. Each is fixed and has a unit test on files built by the test.
  - An output name that the catalogue now gives to another source file or series: the output with the earlier record
    is moved to `_superseded/` before the new conversion, so the tables no longer give the new series as `ok` when
    that conversion fails or the new source file is refused as incomplete. With `--force` this is not yet so (entry 57).
  - A `.vsi` of which one `.ets` file is gone and another was replaced is converted again. A series of which every
    recorded source file is gone stays done, as before.
  - Pixel files of a `.vsi` with the extension `.ETS`, or in a deeper folder of `_<stem>_`, are looked at by the check of
    source files. So are those in a folder that is a link, and those beside one that cannot be read.
  - With `--jobs`, the new output of a source called `x.FAILED` is no longer taken for the failed file that 1.3.0 left of
    `x`. What stays: while the catalogue holds a series with the output name `x.FAILED`, a failed file that 1.3.0 left
    of `x` under that name is not moved by the conversion of `x`. The conversion of `x.FAILED` moves it to
    `_superseded/`; if that series is not converted (a duplicate, or held), move the file by hand.
  - `python -m improc verify` no longer reports the failed file of a source called `x.FAILED` as MISSING when there is
    also a source called `x.FAILED.FAILED`.
  - `python -m lmproc.tools.qa_full_run` ends with its message and exit code 1, not in a traceback, when
    `scale_bars.csv` is empty or the catalogue holds only its header, and its message names every step that has to run,
    `convert` included.
- In part: **54** (a source file that is shorter than its own tables say is refused; entries 27 and 32). What stays
  open is under its number above.

## Closed in earlier releases

In 1.3.0 (details under "1.3.0" in [CHANGELOG.md](CHANGELOG.md); the entries given are those of
[docs/UPGRADING.md](docs/UPGRADING.md)):

- **32.** LmProc `convert`: the second decode of a `.lif` pairs every tile of a tile scan with that tile scan, never
  with a later image of the same name; such tiles are recorded as `not compared` (entry 20). Checked with synthetic
  stand-ins of liffile only. TODO: a Leica file of this kind.
- **36.** The Bio-Formats jar and the JVM are taken only from the environment that runs Python, or from the files that
  `LMPROC_BF_JAR` and `LMPROC_JVM` name (entry 18; [issue 30](https://github.com/reillyperovich/ImProc/issues/30)).
- **37.** `python -m lmproc.tools.qa_full_run` takes `--match`, `--match-base` and `--limit` and then checks only the
  series that the run selected.
- **38.** A re-run of `convert` takes a series as done only when its OME-TIFF has the size and the SHA-256 that were
  recorded for it (entry 19).
- **39.** `conversion.json` is written whole, and the record of an earlier conversion is moved aside before the new
  OME-TIFF takes its name.
- **40.** `run.log`, `summary.json` and `conversion_log.csv` count the series that a second decoder compared apart
  from those that none compared (entry 23).
- **41.** The decoded-hash pass of `catalog` keeps the planes it reads at one moment within a quarter of the Java heap,
  and reads a series that still runs out of heap again alone (entry 22). What remains: a plane that does not fit the
  heap when it is read alone cannot be read; `run.log` names the series, and a larger `jvm_heap` is the remedy.
- **43.** `python -m improc verify <folder>` checks every file that any run manifest below the folder lists, against
  the newest manifest that lists it (entry 25). A failed conversion that a later run replaced is not reported as missing.
- **44.** A git commit that was read is always recorded, and the check for local changes takes no lock (entry 24).
- **47.** The tables of LmProc `report` and its methods paragraph name the format of the source files and no longer a
  microscope: up to 1.2.0 they named the Evident SpinSR, the Olympus BX53 and the Leica Stellaris 8 whatever the
  input was (entry 26). **Check every text you took from them.**
- In part: **45** (a warning, one more attempt and a message that names the Java heap). What stays open is under its
  number above.

In 1.2.0 (details under "1.2.0" in [CHANGELOG.md](CHANGELOG.md)):

- **2.** Leica LAS X image names with leading or trailing spaces: `catalog` and `analyse` use one name resolver that
  ignores them; an image or occurrence that does not exist is a row of `analysis_skipped.csv`.
- **3.** Files directly in a source folder: each is its own session, named after its stem (`own-file`), so output
  folder names of existing runs change for these files.
- **6.** `analysis.combined_dir` must be a plain folder name, and LmProc output folders inside a source folder are
  refused, with exit code 2 before anything is written.
- **9.** `lmproc.qc intensity-report` checks the four tables it read without checking; a problem is a failed hard
  check (`input_table_problems`, exit code 1).
- **10.** vEmProc `session-read`: a failed layout control ends the step with exit code 1 by default
  (`session_read.controls: enforce`; `report` keeps the behaviour of 1.1.0).
- **11.** vEmProc refuses a `work_dir` inside (or equal to) a source folder, with exit code 2.
- **13.** A run manifest that cannot be written ends the run with exit code 1 in every arm.
- **14.** Every `lmproc.qc` step writes a run manifest.
- **17.** SEmProc embeds the provenance record in its OME-TIFF and PNG outputs; vEmProc writes no PNG, PDF or
  OME-TIFF, and its TIFF exports keep the export macro's description, which the manifest shows.
- **20** (added after 1.1.0; decided by the maintainer): a SEmProc source file that cannot be read is skipped with a
  warning in `errors.csv` and does not fail the run (kinds `tiff_unreadable`, `text_unreadable`,
  `zeiss_tag_unreadable`).
- **34** (found while preparing 1.2.0, closed before it): `python -m improc verify` refuses, with exit code 2,
  a manifest whose `files` is not a non-empty list; before, `[]`, `{}` and `""` were read as listing no file and
  reported `OK` with 0 files checked.
- In part: **1** (tile scans whose channel counts are equal), **5** (one pixel size for the OME-XML and the scale
  bar), **12** (`ap_pixel_size` scaled to the stored raster). What stays open is under each number above.

In 1.1.0: entry 4. In 1.0.1: entry 16.

## Limits of the checks

- What the two read-backs of `convert` compare: every plane (SHA-256), the plane count, shape, pixel type,
  channel names and pixel sizes. Other content of the OME-TIFF (the rest of the OME-XML text, bytes of the
  TIFF structure that no reader interprets) is not compared by the read-backs. A change there after the run is
  found by re-hashing the file against the run manifest (`python -m improc verify <folder>`), which covers
  every byte. Since 1.2.0, during the run, the whole OME-XML block on disk is compared byte for byte with the text the writer was given (`ome_xml_write_check`, a check of the write, not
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
- Whether a source file is complete is asked only of `.lif`, `.lsm`, `.czi`, `.nd2` and `.vsi`, and the answer rests on
  what the file says about itself (entry 54 gives the limits). `convert` asks it, of the files that `catalog` could open.
  Of a damaged file that this check does not find, and of every other format, what Bio-Formats returns is taken as the
  image.
- A pixel size given in a unit without a fixed length (`pixel`, `reference frame`) is recorded and not compared.
- The unit tests use synthetic inputs. Validation on vendor files was done outside this repository, on the
  instruments and software versions listed in [docs/INSTRUMENTS.md](docs/INSTRUMENTS.md); other instrument
  models, software versions and acquisition modes are untested.
- The review of failure reporting before 1.1.0 read every command-line entry point and step for cases where a
  failure could end with exit code 0. For 1.2.0, these modules were read line by line for the same question:
  `lmproc/spectral.py`, `lmproc/csmip.py`, `lmproc/dedupe.py`, `lmproc/constructs.py`, `lmproc/qc/references.py`, `lmproc/qc/averages_summary.py`, `lmproc/qc/lifetime.py`,
  `emproc/vem/caifz.py`, the vEmProc `traced` step and the SEmProc readers (`emproc/sem/zeiss.py`,
  `emproc/sem/hitachi.py`); in `lmproc/flim.py` only the failure paths were read (every exception handler,
  fallback value, skipped channel and early return, and `analyse_lif_flim`), not the fitting. The findings, their
  fixes and tests are in [docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md); those not fixed are entries 21 to 23
  (entry 20 is decided; see "Closed in earlier releases"). The modules changed for 1.3.0 and 1.3.1 were not read again as a whole for this question; each change has its own tests.
