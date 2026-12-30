# Provenance record

ImProc writes a short, documented **provenance record** with its outputs, so that a file found later can
be traced to the tool, version, run and configuration that produced it, and to how ImProc should be cited.
This page lists every field, where it is written for each format, what is never recorded, and how to
inspect, reset or switch off the parts that can be switched off.

Code: `improc/provenance.py`. Command lines: `python -m improc provenance`, `python -m improc verify`.
Tests: `tests/improc/`, and the two-run tests of each arm (`tests/lmproc/test_identical_bytes.py`,
`tests/lmproc/qc/test_run_manifest.py`, `tests/emproc/test_run_record.py`, `tests/emproc/sem/test_sem_steps.py`).

Since 1.2.0 the values of a run are kept apart from the rest: the **record** proper (tool, version, step, citation
and so on) is the same in every run of one version, and the **run block** (run identifier, install id, start time,
configuration hash) names the run. By default, as in 1.1.0, both are embedded in output files: the embedded record
ends with the four keys of the run block, so a file found on its own names the run that wrote it. With the switch
`--identical-bytes` (or `IMPROC_IDENTICAL_BYTES=1`) a run embeds the record alone, and two runs of one version on
the same source with the same settings give the same bytes in every data output; see "Two runs, the same bytes".
The run block is always written into the manifest.

## Guarantees

* **Pixel data and table values are never modified.** Not one byte of an image array, not one number of a
  table. The record is written only into metadata containers (PNG text chunk, OME-XML annotation, PDF
  document information and XMP) and into a separate manifest file. ImProc's claim of lossless conversion,
  verified plane by plane with SHA-256, is therefore unaffected; `tests/improc/` checks that the pixel
  arrays read back with the record and without it are identical.
* **Nothing leaves the machine unless you ask for it.** ImProc has no telemetry, no usage reporting and no
  automatic update check. The record is written to local files only: the provenance code
  (`improc/provenance.py`) has no network code, and the tests check that it imports no network library and works
  with network sockets disabled. Three commands of the toolkit use the network, and only when you run them:
  `python -m lmproc.tools.get_bioformats` fetches the Bio-Formats file from the release page of its authors on
  `github.com` (one HTTPS GET request, which GitHub forwards to its file server, with a fixed User-Agent; with
  `--from-file` or `--check` it makes none), `python -m lmproc.qc references --online` sends DOIs to Crossref (and, with `--refresh-open-sources`, article
  identifiers to Europe PMC), and `python -m improc check-update` asks the public release list of the project
  (one HTTPS GET request to `https://api.github.com/repos/reillyperovich/ImProc/releases/latest`, with a fixed
  User-Agent `improc-check-update`) for the latest version and prints it beside the installed version, with the
  address of the changelog (exit code `0` up to date, `1` a newer release exists, `2` the check could not be
  made, with the reason). None of them sends a provenance record, an install id or anything about your data; the
  update check does not send the installed version either. As with any web request, the server that answers
  sees the network address the request comes from. No run, step or import of the toolkit calls the
  update check: its module, `improc/check_update.py`, is the only module of `improc/` that opens a connection,
  and only that command loads it (`tests/improc/test_check_update.py`).
* **The record and the manifest identify neither the machine nor the person running ImProc.** Host name,
  user name, MAC address, machine id, hardware identifiers, IP address and absolute file paths are never
  recorded in them. The install id is a random number (see below), not derived from anything on the computer.
  Some other files a run writes do hold paths; see "Sharing outputs" below.
* **Nothing is hidden.** Every field is listed here and printed by `python -m improc provenance --explain`.

## The record (schema `improc-provenance/2`)

One JSON object, written into the manifest and embedded in output files. The key names are a published format
and stay stable within schema version 2. The keys below are the same in two runs of one version; the last column
says why. They come in this order; then, by default, the four keys of the run block (`run_id`, `install_id`,
`created_utc`, `config_sha256`; see "The run block"), which a run with `--identical-bytes` leaves out.

| key | value | why it is the same in two runs |
| --- | --- | --- |
| `tool` | `"ImProc"` | constant |
| `version` | ImProc version, e.g. `"1.2.0"` | the same code |
| `arm` | `"lmproc"`, `"vem"` or `"sem"` | the same command |
| `step` | the step that wrote the file, e.g. `"render"`, `"analyse.flim"`, `"qc.avg-build"`; in a manifest, the steps requested in the run, comma-separated | the same command line |
| `author` | `"Reilly J. Perovich"` | constant |
| `orcid` | `"0009-0002-2767-9060"` | constant |
| `citation` | how to cite ImProc (text) | depends on the version only |
| `repository` | `"https://github.com/reillyperovich/ImProc"` | constant |
| `license` | `"Apache-2.0"` (licence of the code) | constant |
| `schema` | `"improc-provenance/2"` | constant |
| `conversion_id` | conversions only (LmProc `convert`, SEmProc `convert`): SHA-256 of the canonical JSON of the SHA-256 of each source file (by file name; for a Hitachi micrograph the image and, since 1.5, its text file), the series and the version | derived from the bytes of the source, the series and the version only |

Deliberately absent: anything that identifies the machine or the person (see Guarantees), file contents,
data values, the configuration itself, file paths, and (since 1.2.0) anything that differs between two runs other
than the four keys of the run block.
Files written by ImProc 1.0.0 to 1.1.0 carry schema `improc-provenance/1`, which also held the four values of the
run block; the readers below read both schemas.

The OME identifier of a converted OME-TIFF (`UUID="urn:uuid:..."` in the OME-XML) is, since 1.2.0, a name-based
UUID (version 5) of the `conversion_id` in a fixed namespace, so it too is the same in two conversions of one
source. Before 1.2.0 it was random.

## The run block

| key | value |
| --- | --- |
| `run_id` | random UUID version 4, new for every command-line run; worker processes of the same run share it |
| `install_id` | random UUID version 4, created on first use and kept in the per-user configuration folder (see below); `null` if that folder cannot be written |
| `created_utc` | start time of the run, ISO 8601 in UTC, e.g. `"2026-12-07T09:30:00+00:00"` |
| `config_sha256` | SHA-256 of the bytes of the configuration file given with `--config`; `null` if there is none. The same only for the same configuration file |
| `settings_sha256` | manifest only, since 1.4.1: SHA-256 of all settings of the run, as JSON with sorted keys: the configuration as it is used (with the default values and, for LmProc, the analysis settings of the file named in `analysis_config`) and the options of the command line (without `--jobs`). It changes when `config_sha256` stays and one of these is changed. The folders are part of it. For SEmProc the default values are in it since 1.5; vEmProc hashes the configuration as it is written, so there a default value that is written out gives another hash. Tables that a person fills in (`sessions.csv`, the study tables of `lmproc.qc`) are not. Not there when a command has no settings, or they could not be read |

These values differ between runs by design. They are written into `improc_manifest.json` (key `run`, which also holds
`identical_bytes`: whether the run asked for identical bytes), and, unless the run asked for
identical bytes, at the end of the record embedded in each PNG, OME-TIFF and PDF. In a run with identical bytes a file is
linked to its run through its SHA-256, which the manifest lists.

## Where it is written

### 1. `improc_manifest.json` (primary, every format)

Written once per command-line run, at the end of the run, in each output folder of the run. It lists every
file the run **created or changed** in that folder (found by comparing the folder before and after the
run), and finished files of an earlier run that no manifest lists (`from_earlier_runs`, below), with:

```json
{
 "manifest_schema": "improc-manifest/2",
 "record": { "...": "the record above" },
 "run": {"run_id": "...", "install_id": "...", "created_utc": "...", "config_sha256": "...", "settings_sha256": "...", "identical_bytes": false},
 "hash_algorithm": "sha256",
 "n_files": 3,
 "classes": {"data": "must match this manifest; the same bytes in two runs ... only ... with --identical-bytes",
             "run-record": "describes the run ..."},
 "files": [
  {"path": "reports/series_status.csv", "size": 1834, "sha256": "...", "class": "data", "embedded": null},
  {"path": "png/a__merge_all.png", "size": 90311, "sha256": "...", "class": "data", "embedded": "png: embedded (iTXt)"},
  {"path": "run.log", "size": 5120, "sha256": "...", "class": "run-record", "embedded": null}
 ],
 "moved_aside": [
  {"path": "png/a__ch02_grey.png", "to": "png/_superseded/20300102T101500Z__a__ch02_grey.png"}
 ],
 "from_earlier_runs": [],
 "embedding_enabled": true,
 "statement": "Provenance is written to metadata and to this manifest only. ...",
 "replaces": "_superseded/20300101T101500Z_1a2b3c__improc_manifest.json"
}
```

* `path` is relative to the folder holding the manifest, with `/` separators. No absolute path is written.
* `step_status` (since 1.5; vEmProc and SEmProc) says how the steps of the run ended: `ok`, `FAILED`, `NOT VERIFIED` or `NOT RUN`; for
  vEmProc, whose steps have a manifest each, one word, for SEmProc one per step. The files of a step that `FAILED` match the manifest all the same;
  `python -m improc verify` therefore names each step that did not end with `ok`, and its exit code is 1.
* `moved_aside` (since 1.4.0) lists the files that the run moved to a `_superseded/` folder, with their earlier and their
  new place: what it wrote again, and what LmProc `render` and `analyse` and (since 1.5) SEmProc `convert`, `render` and `analyse` did not make again; also what an earlier run
  moved that was stopped before it wrote its manifest, when the very file that the last manifest lists (size and SHA-256)
  lies in that folder. A run that only moved files writes a manifest without files.
* `stopped` (since 1.4.0) is `true` in the manifest of a run that was stopped (Ctrl+C, a power cut, a process that is ended
  from outside), and is not there otherwise. Such a run does not come to the point where it writes its manifest. So `lmproc`
  and `lmproc.qc` note the size and the SHA-256 of what is finished, in the folder `_unfinished/` of the output folder:
  the files of a series that `convert` or `analyse` has done, a table or a cache as soon as it is written, and the PNGs when
  `render` has made all of them. A run deletes its notes when it has written its manifest. A run that
  finds notes of another one, there or in a folder below, first writes the manifest of that run from them, and says so:
  `(of a run that was stopped: the 12 file(s) that it had finished)`. It has the record and the run block of the stopped run,
  the time at which it was written (`listed_utc`), and the files as that run had finished them. So a file that was changed
  after that is CHANGED for `improc verify`. When a run with `--jobs 2` or more is ended from outside, and not with Ctrl+C,
  each worker process first finishes the image that it holds, which can take half a minute or more. What it notes after the
  next run has begun is listed by the run after that one.
* `from_earlier_runs` (since 1.4.0) names those of the `files` that this run did not make: it takes them as done, and no
  manifest lists them, because the run that made them was one of 1.3.1 or earlier that was stopped. These are of
  LmProc `convert` the OME-TIFF and the files in `meta/`, of `analyse` the record with its figures and tables, and the
  combined PDF; also `source_hashes.csv` and `content_hashes.csv`, and of `lmproc.qc` the caches and documents that a step
  takes as done. The OME-TIFF has been compared with the SHA-256 in its record then. The others are listed as they are, so a
  change that was made before is not seen. The record and the run block of the manifest are those of the run that lists
  the files; what an image file itself holds names the run that made it.
* A file that any manifest lists, in this folder, below it or above it, never comes into `from_earlier_runs`, whatever its
  SHA-256 is now, and nothing does when one of these manifests cannot be read. So a file that was changed after a manifest
  listed it stays CHANGED (see "Checking a folder"). That is also so for a right file that a run of 1.3.1 or earlier had made
  again and that was stopped: the step has to run with `--force`, to its end.
* `class` is `data` or `run-record`; see "Two classes of output". `classes` explains both in the file itself.
* `sha256` is the hash of the file as the run made it (after any embedding). An OME-TIFF that
  LmProc `convert` hashed for its `conversion.json` in the same run is not read again while its size, times and
  file number are those it had when it was hashed; every other file is hashed when the manifest is written. When a file then
  has other bytes than the run noted for it (since 1.4.0; `_unfinished/`, above), something else changed or damaged it in
  between. It is listed as the run had made it, so it is CHANGED for `improc verify`, and a line `WARNING: ... was changed by
  something else after this run had finished it` on the console says so; one that is gone is MISSING (`was deleted by something
  else`). A file with data of an earlier run that something else changed while a run of `lmproc` or `lmproc.qc` went on is
  not listed by that run, and stays CHANGED too (`... while this run went on`), when the run does not write it, or notes it
  or moves it aside whenever it does. For `lmproc` these are the files with data in `tif/`, `meta/`, `png/` and `analysis/`, the
  combined PDFs, the tables in `work_dir`, and those in `reports/`; for `lmproc.qc` the files that the step never listed. The
  same holds for the files of another step that has its own output folder, with its own manifest, inside one of this run:
  `analysis_AVG/` in a session folder of LmProc, or the folder of `lmproc.qc` or SEmProc in the output root.
  Any other file that changed while a run went on is listed as it is at the end: the tables of `report` in a run with this
  step, most files of a step of `lmproc.qc` in a run of the same step, every file of the class `run-record`
  (`<base>.conversion.json`, for example), every output of SEmProc and vEmProc, and a file that
  no manifest listed before, for example one that somebody saved into the folder in that time. The
  manifest can be used to check that outputs have not changed since: `python -m improc verify <folder>` (see
  "Checking a folder") or, in Python, `improc.provenance.verify_manifest(path)`, which returns the list of missing
  files and of changed files of class `data`. A manifest that a later run moved to `_superseded/`, checked in
  full (`verify_manifest`, `check_manifest`, or the command line with `--include-superseded`), is checked
  against the folder it was written for, in both layouts named below (since 1.1.0; before, every file of such a
  manifest was reported as missing). A file that the later run replaced is then reported as changed, which is
  correct: the superseded manifest describes the earlier run. Where lmproc archived the earlier tables beside the
  manifest (`_superseded/<UTC time>/`), those archived copies are the ones checked. `python -m improc verify
  <folder>` without that option takes from a superseded manifest only the files that no newer manifest lists, and
  checks them where they lie in the folder (see "Checking a folder").
  `verify_manifest(path, base=<folder>)` names the folder explicitly, for a manifest that was copied elsewhere.
* `embedded` says whether the record was also embedded in the file, or why not (`null`: not an embeddable
  format, or written by another process).
* Files unchanged by the run (for example series skipped because already converted, unless no manifest lists them),
  previous versions moved to `_superseded/`, and the folders `_staging/` and `_unfinished/` are not listed. `python -m improc verify <folder>` still checks
  the unchanged files, against the manifest of the run that wrote them (kept in `_superseded/`).
* A previous manifest is never overwritten: it is moved to `_superseded/<UTC time>_<random>__improc_manifest.json`, and
  `replaces` (since 1.4.1) names it in the new one ("" when there was none). **Keep the folders `_superseded/`, or at least the
  manifests in them, and copy them with the archive**: a manifest lists only what its own run made, so the others are needed to
  check the rest.

Output folders per command line:

| command | manifest(s) |
| --- | --- |
| `python -m lmproc` | one in `work_dir`, one in `output_root`, one in `analysis.output_root` (if set); a file is listed only in the innermost of these folders that contains it |
| `python -m lmproc.tools.qa_full_run` (since 1.4.0) | one in `work_dir`, for its tables in `reports/` |
| `python -m emproc.vem` (and the alias `python -m emproc`) | one in each step folder `<work_dir>/<step>/` that the run used (the `work_dir` itself holds only step folders) |
| `python -m emproc.sem` | one in `work_dir` |
| `python -m lmproc.qc <step>` (since 1.2.0) | one in each folder given with `--qc` (`--qc-dir`), `--out`, `--out-dir` or `--work` that holds a file the step created or changed; `avg-build` also writes one in each `<root>/<session>/analysis_AVG/` folder it writes into, never at `--root` itself, where the manifest of the LmProc run lies |

A manifest that cannot be written (for example a read-only output folder) is reported on the error stream with
the reason, and the run ends with **exit code 1** in every arm, also when every step succeeded (since 1.2.0;
before, the exit code was that of the steps). An LmProc run or a QC step that stops with an exception still writes
the manifest of what it wrote before stopping.

### 2. Inside image and document files (secondary)

| format | where | how |
| --- | --- | --- |
| PNG | one `iTXt` chunk, keyword `improc-provenance`, value = the record as JSON, uncompressed | the chunk is inserted before `IEND`; every other chunk (IHDR, PLTE, IDAT, existing text) is copied byte for byte, so the image is not re-encoded |
| OME-TIFF (`lmproc` convert, SEmProc `convert`) | OME-XML in `ImageDescription`: one `MapAnnotation` with `ID="Annotation:ImProcProvenance"` and `Namespace="improc-provenance/2"` (`/1` before 1.2.0), one `<M K="key">value</M>` per field (null as empty), referenced by an `AnnotationRef` in the `Image` | added to the OME-XML **before** the planes are written, then the XML is validated by Bio-Formats; if it does not validate, the XML is written without the record and the skip is logged. The existing read-back checks (tifffile and Bio-Formats, every plane's SHA-256) run on the final file as before. SEmProc checks the XML with its own structure check instead of Bio-Formats, and counts only its own `MapAnnotation` when it verifies the metadata of the file. Because the record is written with the file, the manifest's `embedded` field is empty for these files |
| OME-TIFF written by other tools | same annotation | `improc.provenance.embed_tiff(path)` rewrites only the `ImageDescription` tag value (tifffile `tiffcomment`); image strips and tiles are not read or rewritten |
| plain TIFF (no OME-XML) | not embedded | skipped and logged: changing another tool's description could change how that tool reads the file |
| PDF | document information key `/ImProcProvenance` (the record as JSON) and an XMP packet, which holds text only, so a null value is written as empty (since 1.2.0 the PDF writers of ImProc also leave out the creation date that the plotting library would add, unless `SOURCE_DATE_EPOCH` is set; see "Two runs, the same bytes") (`dc:creator`, `xmp:CreatorTool`, each field in the namespace `https://github.com/reillyperovich/ImProc/ns/provenance/1/`) | written as a PDF **incremental update**: the original file bytes are kept unchanged at the start of the file and only new objects are appended; page content is not touched; existing document information is kept; existing XMP is never replaced. Needs pypdf (present in the `lmproc` environment) |
| CSV, JSON, Markdown, NPZ and other formats | not embedded | covered by the manifest only; table values are never touched |

Writers that embed the record: `lmproc.render` (PNG), `lmproc.analysis` (figure PDF and PNG),
`lmproc.flim` (figure PNG and PDF), `lmproc.combine` (combined PDF), `lmproc.convert` (OME-TIFF),
`lmproc.qc.averages_build` (PDF, page PNGs), `lmproc.qc.averages_summary` (PDF, PNG),
`lmproc.qc.lifetime` (fit QC PDF), `lmproc.qc.review_sheets` (sheet PNGs), and since 1.2.0 SEmProc `convert`
(OME-TIFF) and `render` (PNG previews and frames). vEmProc writes no PNG, PDF or OME-TIFF: the TIFF exports of
`session-read` keep the description written by the export macro (JSON, not OME-XML), so the record is not embedded
there; the manifest shows `tiff: skipped (ImageDescription is not OME-XML)` for each of them. Every other vEmProc
output is a table or a JSON or mesh file, covered by the manifest.

A file that cannot carry the record safely is left as written; the skip is logged (Python logger
`improc.provenance`, level WARNING) and shown in the manifest's `embedded` field. Embedding never stops a run.

### Reading the record back

```python
from improc import provenance as pv
pv.read_png("a.png")             # dict or None
pv.read_tiff("a.ome.tif")        # dict or None (OME MapAnnotation)
pv.read_pdf("a.pdf")             # dict or None (document information); pv.read_pdf_xmp for XMP
pv.verify_manifest("out/improc_manifest.json")   # [] if no listed file is missing and no data file changed
pv.check_manifest("out/improc_manifest.json")    # every listed file with its class and status (same, changed, missing)
```

Without ImProc: the PNG text is visible in any PNG metadata viewer (`PIL.Image.open(p).text`); the
OME annotation is part of the OME-XML in the first `ImageDescription` tag of the file, which a TIFF tag
reader returns as text (with tifffile: `tifffile.TiffFile(p).pages.first.tags[270].value`, as
`improc.provenance.read_tiff` reads it); the PDF fields are in a PDF reader's document properties; and the
manifest is plain JSON.

## Checking a folder

```
python -m improc verify <folder or manifest> [--include-superseded]
```

Re-hashes every file listed in the manifest(s) and compares it with the listed SHA-256. Given a manifest file,
it checks that manifest. Given a folder, it checks every file that any manifest below the folder lists, once,
against the newest manifest that lists it:

* Every current `improc_manifest.json` below the folder is checked in full.
* A run lists only the files it created or changed, so a file that a later run left as it was (a series counted
  as "already done", or every OME-TIFF of a folder in which the later run rewrote only records) is listed only in
  a manifest that was moved to `_superseded/`. Such a file is checked against the newest of the superseded
  manifests that list it, as it lies in the output folder now (not an archived copy of a table in
  `_superseded/<UTC time>/`): the question is whether the delivered file is still what was written. A file that a
  later run replaced, and lists, is checked against that later manifest only.
* LmProc `convert` writes a series that fails a check as `tif/_failed/<base>.ome.tif` (up to 1.3.0
  `tif/<base>.FAILED.ome.tif`). When a later run converts it, that file is moved to the `_superseded/` folder beside it
  and `tif/<base>.ome.tif` is written, or `tif/_failed/<base>.ome.tif` when it fails again. The failed file is then not
  looked for. This holds only while it is gone from its place, its own manifest lists the record of `<base>` (and, for the
  older name, none of a source named `<base>.FAILED`), and a newer manifest lists one of these two files, which is checked
  like every other file. When the later run ended with an error for the series and wrote neither, its manifest must list
  the move (`moved_aside`), or the failed file itself must lie in that `_superseded/` folder, with the size and the
  SHA-256 of its manifest.
* A PNG, a figure or a table that a later LmProc run moved to the `_superseded/` folder beside its place and did not write
  again, because the image has no such channel any more, for example, is not looked for either (since 1.4.0). This holds
  only when the manifest of a later run lists the move (`moved_aside`). The same holds for `mrc/mrc_crosscheck.csv` of vEmProc, which a
  later run without `crosscheck: true` moves aside, and for `earlier_images.csv` of LmProc, which `convert` moves aside when it begins and does not write again when no image has an earlier name any more (since 1.4.1). A run that was stopped lists none, so what
  it moved is MISSING until the next complete run of the step for the same series, which writes the file again or lists the
  move. What a stopped run had made again and noted is CHANGED until the next run in that folder begins, which writes the
  manifest of the stopped one (`stopped`, above). What it had not noted yet, the PNGs of a `render` that was stopped or the
  tables of `report`, for example, is CHANGED until that step has run to its end. A line `NOTE` says so when there are notes
  of a run below the folder: it was stopped, or it goes on. The OME-TIFF and the record of a series are always looked for.
  When such a file is there again and no run says that it made it, somebody has put it back: its listed content is accepted, and another one
  is CHANGED, also after later runs, until a run makes the file again (`--force`). A run lists a file that it finds in no manifest
  only when none lists it, not even as moved aside.
* The other way round is reported as MISSING: a file that passed was moved aside, and the series now has a failed file or
  none. When the file lies in the `_superseded/` folder beside its place with the listed SHA-256, the line says so:
  `(a later run moved it to ...)`. A copy that the manifests list as moved by the run that wrote the file, or by an
  earlier one, is an earlier file with the same bytes and is not named.
* What no manifest can tell: vEmProc writes one manifest into each step folder and none above them, so a step folder that is gone takes its manifest
  with it. A line `NOTE` names the step folders that were checked, and the steps that the same runs were asked for and that are not there (gone, or
  skipped because the configuration has no such section); the exit code does not change. Links to folders are not followed, and a line `NOT CHECKED` names them (both since 1.5).
* Paths are resolved against the output folder of their own manifest, so a file of `work_dir` and a file of
  `output_root` with the same relative path are two files, each checked once.
* Which manifest is newer: a current manifest is newer than every superseded one. The superseded manifests are ordered
  by the start of their runs (`run.created_utc`; `record.created_utc` in manifests of 1.0.0 to 1.1.0), also across
  output folders that lie inside one another and both list the file; if one of them has no such time, all are ordered by
  the UTC time in the file or folder name (`_superseded/<UTC time>_<random>__improc_manifest.json`, `_superseded/<UTC
  time>/improc_manifest.json`).
* Two current manifests that list the same file (a run into a folder, and a later run into a folder inside it) are
  both checked in full, so the older one reports the file as CHANGED, as in 1.2.0. It does so too when the later
  manifest has been superseded since, and it accepts the older content of the file if that was put back.
* The class of a file is the one recorded in the entry that is used (or given by the patterns, for a manifest
  written before classes).

With `--include-superseded` every manifest, current and superseded, is checked in full and in its own right
instead: this also reports, as CHANGED, every data file that a later run replaced on purpose, and reads the archived
copies in `_superseded/<UTC time>/`. A run record that a later run wrote again, and that is as the last run left it, is named and not counted; the same holds for
a manifest in `_superseded/` that is given with its path (`<output folder>/_superseded/<name>`). Use it to ask what an earlier run wrote, not whether the folder is intact.
Up to 1.2.0 the default checked the current manifests only (known issue 43).

It prints, per manifest, the number of files of each class, then one line per file that is not as
listed, with its class (a record that was edited, damaged or emptied after the run is `CHANGED` too, and the last line counts it as `run-record file(s) damaged or edited`, since 1.4.1):

```
manifest improc_manifest.json: 14 files (13 data, 1 run-record)
  CHANGED  data       2030_01_01_Ab_test/tif/a.ome.tif
  changed  run-record run.log  (run record: expected to differ; not counted)
verify: 1 manifest(s), 14 files; 1 data file(s) changed, 0 missing; 1 run-record file(s) changed (not counted): DIFFERENCES FOUND
```

A superseded manifest that supplied files to the default check of a folder has its own line, followed by its
differences, and the summary counts these files; a superseded manifest whose files are all listed by a newer
manifest supplied nothing and is counted at the end:

```
manifest improc_manifest.json: 3 files (1 data, 2 run-record)
manifest _superseded/20300101T101500Z_1a2b3c__improc_manifest.json: 12 of 14 files checked (listed in no newer manifest) (12 data, 0 run-record)
  CHANGED  data       2030_01_01_Ab_test/tif/a.ome.tif
verify: 2 manifest(s), 15 files; 1 data file(s) changed, 0 missing; 0 run-record file(s) changed (not counted); 12 file(s) checked against an earlier run's manifest; 1 superseded manifest(s) not checked (--include-superseded): DIFFERENCES FOUND
```

Files that no manifest lists cannot be checked. Given a folder, the command counts those below it (since 1.4.0), before the
last line, and names the first three. Since 1.4.1 the last line then ends with `OK for the files checked; n file(s) NOT CHECKED`. They were made by a run that was stopped or by a tool that writes no manifest
(`crosscheck_lif --out`, for example), or somebody put them there, like the input tables in a folder of `lmproc.qc`. This
does not change the exit code, with one exception (since 1.4.1): when the manifest that a present one names under `replaces` is
gone, because `_superseded/` was deleted or not copied, it is reported as MISSING, and the exit code is 1. Up to 1.4.0 the result was
OK in that case, and manifests of 1.4.0 or earlier cannot show it. Files in `_superseded/`, `_staging/` and `_unfinished/`, temporary files (`.<random>.tmp`) and the files that
Windows and macOS put into a folder (`Thumbs.db`, `desktop.ini`, `.DS_Store`) are not counted.

```
NOT CHECKED: 8 file(s) that no manifest below this folder lists: 2030_01_01_Ab_test/meta/a.conversion.json, 2030_01_01_Ab_test/meta/a.original_metadata.json, 2030_01_01_Ab_test/meta/a.proj.npz, ... (made by a run that was stopped or by a tool that writes no manifest, or put there by somebody; the same run again, to its end, lists the files of the stopped one; or the folder _superseded/ is not there, which holds the manifests of earlier runs)
```

A folder that is gone with its manifest leaves no trace: vEmProc writes one manifest per step folder and none above them, so when the whole folder
`morpho/` was deleted or not copied, the result is `OK` with one manifest less. Compare the number of manifests in the last line with the number of
steps that ran.

A step of vEmProc or SEmProc that did not end well has a line of its own (since 1.5), although its files match: their hashes were
taken from what the step left. The words are those of `step_status`, and `NOT FINISHED` for a step whose mark in `_unfinished/` is still
there. For SEmProc the newest run that names a step decides. For vEmProc it is the newest manifest of the step, and an earlier one as long
as files are there that no newer manifest lists. A manifest without `step_status` (LmProc, and versions before 1.5) says nothing about
steps, and gives the result that it gave before.

```
  STEP     FAILED       mrc  (in mrc/: the step, or one of the files that it read, ended with an error: outputs can be missing, cut short or of an earlier run. Read its messages, and run it again)
verify: 10 manifest(s), 32 files; 0 data file(s) changed, 0 missing; 0 run-record file(s) changed (not counted); 1 step(s) did not end well: the files match their manifests, but NOT EVERY STEP ENDED WELL
```

Exit code: **0** every file matches (but for the three below), none is missing, and no step is named as above; **1** a file differs,
a listed file is missing, or a step did not end well; **2** wrong command line, a path that does not exist, a folder without a manifest
or only with manifests that list no file, or a manifest that cannot be read. When the first run in a folder was stopped, there
is no manifest until the next run, and a line `NOTE` says so (since 1.4.0). Three
files of class `run-record` are changed by a later command in the same folder: a log (`run.log`), `source_hashes.csv` and
`run_config.used.yaml`. A change of one of them is shown, marked as expected, and does not change the exit code, unless the file
is empty. Every other file of this class, such as `<name>.conversion.json` with the checks of an image, is listed again by the run
that writes it again. Since 1.4.1 one that is not as listed is therefore given as `CHANGED` and counts (up to 1.4.0 it was
"expected to differ", also when it was empty: known issue 189).

## Two classes of output

Every file listed in a manifest has a class:

* `data`: must match the manifest. Two runs of this version on the same source with the same settings give the
  same bytes only when both were made with `--identical-bytes`; without it, a file that carries the embedded record
  (PNG, OME-TIFF, PDF) differs in the run keys of that record.
* `run-record`: describes the run (a log, a clock time, a duration, the folders or the command line); expected to
  differ between runs, and may be rewritten by a later command in the same folder. Whether such a file is as its own
  run left it is still checked (see the exit codes above).

A file is of class `run-record` when its path relative to the manifest's folder (or its file name) matches one of
these patterns (`improc.provenance.RUN_RECORD_PATTERNS`); every other file is `data`:

| pattern | files | why it differs |
| --- | --- | --- |
| `run.log`, `*.log` | the LmProc run log and other logs | clock times and durations; `run.log` is appended to by every later run in the same `work_dir` |
| `conversion_log.csv`, `render_log.csv`, `render_log_round2.csv`, `avg_build_log.csv`, `_log.csv`, `intensity_metrics_log.csv`, `retrieval_log.csv` (whole names) | LmProc `report`; `lmproc.qc` `review-sheets`, `avg-build`, `avg-thumbnails`, `intensity-metrics` and `references` | run times per item and paths of the run |
| `*.conversion.json` | LmProc `convert`: one per converted series | conversion time (`converted_utc`), run times, paths of source and output |
| `*.verify.json` | LmProc `verify`: one per checked file | start time of the step (`started_utc`), run times, paths of the files checked |
| `run_config.used.yaml` | LmProc `work_dir` | the configuration and the command line of the run; differs when a setting differs (for example the thread count) |
| `source_hashes.csv` | LmProc `work_dir` | one row is appended per source file and run |
| `run_info.json` | SEmProc `report/` | the time the report was written and the command line |
| `_cache/*.json` | `lmproc.qc intensity-metrics` | the resumable per-item cache holds the run time of each item |

Manifests written before 1.2.0 have no `class` field; `verify` then classes each file by the same patterns. In a manifest of 1.2.0 to 1.4.0
the tables of an image or a session with `_log_` in its name have the class `run-record` (known issue 140). `verify` takes that class from
a manifest only when the patterns say so too, so a change of such a table counts, and older archives can be checked again.

## Two runs, the same bytes

Since 1.2.0, two runs of one version on the same source, with the same settings and with the switch on in both,
write the same bytes into every file of class `data`. Without the switch (the default), the files that carry the
embedded record (PNG, OME-TIFF, PDF) differ in the four run keys of that record, and SEmProc's
`convert/conversion.csv` in its column `out_sha256` (the SHA-256 of each OME-TIFF); pixel values, table values and
every other data file are the same.

| form of the switch | how |
| --- | --- |
| option | `--identical-bytes` on the command line of `python -m lmproc` (its step `verify` included), `python -m lmproc.qc <step>`, `python -m emproc.vem`, `python -m emproc.sem` and `python -m improc quickstart`. `python -m improc provenance`, `templates` and `verify` and the `lmproc.tools` command lines take it too, so that one script can pass it everywhere; they embed no record, so it changes nothing there (`provenance --show` then shows the example record of a run with the switch) |
| environment | `IMPROC_IDENTICAL_BYTES=1`: bash `export IMPROC_IDENTICAL_BYTES=1`, PowerShell `$env:IMPROC_IDENTICAL_BYTES = "1"`, cmd `set IMPROC_IDENTICAL_BYTES=1`. The option sets this variable, so worker processes inherit it. `0` or empty: off. Any other value is refused with exit code 2 before anything runs |

The manifest's run block says whether the switch was on (`identical_bytes`), the LmProc run log has a line
`identical bytes: on` or `off`, and `python -m improc provenance --show` prints its state.

A different thread count (LmProc `tiff.threads`, `lmproc.qc intensity-metrics --workers`) does not change the
bytes. The tests run each arm twice on synthetic input with the switch, the second time with another thread or
worker count, and compare every file: `tests/lmproc/test_identical_bytes.py` (`convert`, `render`, `analyse`,
`combine`, `verify`), `tests/lmproc/qc/test_run_manifest.py` (the QC chain from `intensity-metrics` to
`avg-summary`), `tests/emproc/test_run_record.py` (every vEmProc step) and the two-folder determinism test of
`tests/emproc/sem/test_sem_steps.py` (SEmProc). Without the switch, the same files check, for the kinds of file
each arm writes (LmProc: PNG, OME-TIFF, PDF; `lmproc.qc`: PNG, PDF; SEmProc: PNG, OME-TIFF; vEmProc embeds no
record), that the files carry the `run_id` and `created_utc` of their run, that two runs give equal pixels and
equal table values, and that their records differ only in the run keys. `tests/lmproc/test_identical_bytes.py` and
`tests/improc/test_run_record.py` check that a worker process (a process pool, as in the FLIM fits, and a
subprocess, as in `lmproc.qc flim-flags`) carries the `run_id` of its run; the EM arms start no worker process.

What was removed from data outputs in 1.2.0, in both modes unless the table says otherwise:

| where | what | now |
| --- | --- | --- |
| every embedded record (PNG, OME-TIFF, PDF), with the switch only | `run_id`, `install_id`, `created_utc`, `config_sha256` | in the manifest's run block (without the switch they stay at the end of the record as well, as in 1.1.0) |
| LmProc OME-TIFF | random OME `UUID`; `converted_utc` in the `lmproc/provenance` comment annotation | name-based UUID of the `conversion_id`; the time is in `<name>.conversion.json` |
| LmProc `proj.npz` and the `lmproc.qc` caches and thumbnails (`.npz`) | the operating system code in each ZIP member header (0 on Windows, 3 elsewhere) | fixed (`improc.provenance.savez`) |
| every PDF written by ImProc | creation date added by the plotting library | left out; with `SOURCE_DATE_EPOCH` set, that time is written |
| LmProc analysis and FLIM figure side files (JSON) | `created_utc` | removed |
| LmProc `combine` cover page | the time of combining (`Combined (UTC)`, `combined_utc`) | removed |
| `lmproc.qc intensity-metrics` | column `seconds` of `per_image_mask.csv`; `created_utc` and `seconds` of `verification_summary.json` | run times in `intensity_metrics_log.csv` (class `run-record`) |
| `lmproc.qc intensity-flags` | `created_utc` of `flag_counts.json` | removed |
| `lmproc.qc intensity-report` | the time in the "Generated by" line and the run time in `INTENSITY_METHODS.md` | removed (run times per item in `intensity_metrics_log.csv`) |
| `lmproc.qc flim-flags` (`lmproc/qc/lifetime.py`) | the time in the header of its CSV tables | removed |
| `lmproc.qc references` (since 1.4.1) | the time in `references.bib` (online runs), each `*.csv.meta.json`, `register_additions.json`, `lifetime_summary.json` and `REFERENCES_NOTES.md` | left out with the switch (`generated`: null) |

What still makes two runs differ, by design or not yet changed:

* **Paths.** Some data outputs hold the paths of the run: the LmProc OME-TIFF (source path in the `lmproc/provenance`
  comment annotation), the text chunks of LmProc render PNGs (`Source`, `OME-TIFF`), and the `lif_path` of FLIM
  summaries. Two runs give the same bytes only when they read the same source path and write to the same output
  path. The tests make both runs write to the same folder (the first run's folder is moved aside).
* **Source file times.** The vEmProc `inventory` and `versions` tables list the modification time of each source
  file in local time; they are the same as long as the source files and the time zone are.
* **Code and libraries.** The LmProc OME-TIFF records the git commit of the code when it runs from a clone, and
  the Bio-Formats version. Compressed outputs (PNG, compressed TIFF, `.npz`) depend on the zlib library of the
  environment. Use the pinned environment files for byte-for-byte comparisons between machines.
* With `SOURCE_DATE_EPOCH` set, PDFs carry that time (two runs with the same value give the same bytes).

## The install id

A random UUID version 4 created the first time ImProc writes a manifest, stored as one line in the file
`install_id` in the per-user configuration folder:

| system | folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\ImProc\` |
| macOS | `~/Library/Application Support/ImProc/` |
| Linux and other POSIX | `$XDG_CONFIG_HOME/improc/` (default `~/.config/improc/`) |

It is drawn from the operating system's random source (`uuid.uuid4`) and is never derived from the host
name, user name, MAC address, machine id, file paths or any hardware identifier; a test fails if it ever
is. Creation is atomic: when several processes start at once they all end with the same id.
Its only purpose is to tell apart runs on different installations; it carries no information about
the installation. It is written into the run block of the manifest and, unless the run asked for identical bytes,
into the record embedded in output files.

| Command | What it does |
|---|---|
| `python -m improc provenance --show` | prints the install id, where it is stored, whether embedding is on, and an example record |
| `python -m improc provenance --reset` | issues a new random id (asks for "yes"; `--yes` skips the question) |
| `python -m improc provenance --explain` | prints what is recorded and what is not |

`--show` prints where this file is stored relative to the folder variable it lies in (for example
`%LOCALAPPDATA%\ImProc\install_id` on Windows, `~/.config/improc/install_id` on Linux), not the full path, so
your user name is not printed and the output can be pasted into a bug report.

After a reset, outputs written earlier keep the old id. Deleting the file has the same effect as a reset at
the next run. The environment variable `IMPROC_CONFIG_DIR` points ImProc to another folder (used by the tests).

## Switching embedding off

Embedding into PNG, OME-TIFF and PDF is on by default. To switch it off for a run:

- Windows cmd: `set IMPROC_EMBED=0`
- PowerShell: `$env:IMPROC_EMBED = "0"`
- bash: `export IMPROC_EMBED=0`

Values `0`, `false`, `no` and `off` switch it off. In Python: `improc.provenance.set_embedding(False)` or
`with improc.provenance.embedding_disabled(): ...`. With embedding off, the files are byte-identical to
files written without ImProc's provenance code. The manifest is written regardless of this switch; it is the primary
record and covers every format. If a manifest cannot be written (for example a read-only folder), the reason is
printed on the error stream and the run ends with exit code 1 (since 1.2.0; before, the run's own exit code was
unchanged).

## Sharing outputs

The record and the manifest hold no absolute path, user name or host name. Many other files that a run writes do hold
the absolute path of the source file or of the output, with every folder name in it, because they record what was read and how
(up to 1.4.0 this section named `run_config.used.yaml`, `run.log`, `*__flim_summary.json` and the console output only):

* LmProc, in `work_dir`: `run_config.used.yaml` (the configuration as used, the command line, the location of the Bio-Formats
  jar), `run.log`, and the tables, such as `catalog_files.csv`, `catalog_series.csv`, `conversion_log.csv`, `display_ranges.csv`,
  `scale_bars.csv`, `scale_bar_missing.csv`, `source_checks.csv`, `source_hashes.csv`, `folder_date_issues.csv`, `analysis_index.csv`,
  `spectral_missing.csv`, `worked_up_images.csv` and `qa_combined_pdfs.csv`, also where a copy lies in `reports/`, and
  `reports/summary.json`. The tables of `qa_full_run` in `reports/`, such as `qa_scale_bars.csv`, and `qa_summary.json`. The table that `lmproc.tools.check_sources --out` writes.
* LmProc, beside the images: every OME-TIFF (the comment annotation `lmproc/provenance`), every PNG of `render` (the text chunks
  `Source` and `OME-TIFF`), `*.conversion.json`, `*__analysis.json`, `*_intensity.json`, `*__rgb_histogram.json`,
  `*__spectral_windows.json` and `*__flim_summary.json` (`lif_path`). **Every combined PDF (`*__analysis_ALL.pdf`): its cover prints the path of the source file.**
* `lmproc.qc`: the table of the items (`*_control_assignment*.csv`, also the copy that `dup-apply` keeps), `review_key*_UNBLINDED.csv`, `flim_flags.csv` and the other FLIM tables, `_cache/`.
* SEmProc: the tables in `catalog/` and `convert/`, `errors.csv` of every step, and `acquisition_table.csv`, `run_info.json` and `summary.md` in `report/`.
* vEmProc: the tables in `inventory/`, `mrc/` and `versions/`, `morphometrics_comparison.csv` and `export_log.txt`.
* The console output of every command.

The metadata that the microscope wrote are kept too, and they can hold the name of the person who recorded the image, and
paths of the microscope PC: in the OME-TIFF, in `*.original_metadata.json` and, in SEmProc, in `metadata_long.csv` and
`micrographs.csv` of `catalog/`. SmartSEM writes the name of the account and a folder under the keys `sv_user_name` and
`sv_image_path`; with `convert.write_original_metadata: false` SEmProc leaves the vendor keys out of the OME-TIFF, not out of the tables. Check all of these before sharing a run folder outside your group.

A run on a copy of the data, with sources, outputs and settings in folders whose paths say nothing (for example `data` and
`results` on a second drive), keeps the names of your folders out. Two things stay. Some of the files above, such as
`*.conversion.json`, the `.json` files of `analyse` and `run_config.used.yaml`, also name the folders of Python and of ImProc, and these
often lie below a folder with your user name. And the metadata of the microscope do not change.

A manifest lists every file that was created or changed in its folder during the run, whatever wrote it, because
files are attributed by comparing the folder before and after the run. Keep other programs' files out of an output
folder while ImProc runs in it. When lmproc runs `catalog` again, it also moves the previous tables, with the
previous manifest among them, to `<work_dir>/_superseded/<UTC time>/`, so a superseded manifest can appear there as
well as under the name given above.

## Status

* Until 1.1.0, SEmProc embedded the record in none of its files, because a per-run `run_id` and `created_utc` inside
  each file would have broken its two-folder determinism test, and `python -m lmproc.qc` wrote no manifest. Since
  1.2.0 both are done: SEmProc embeds the record, its determinism test passes with `--identical-bytes`, and every
  QC step writes a manifest.
* Not checked: the tables that LmProc `catalog` and `report` write into `work_dir` (catalogue tables,
  `content_hashes.csv`, `reports/`) were not compared between two runs, because `catalog` reads vendor formats
  only and the tests generate no vendor file; a reading of the code found no clock value in them (TODO: a two-run
  test on a synthetic vendor file). The FLIM part of `analyse` and the `lmproc.qc` steps
  `flim-flags`, `dup-hash`, `dup-apply` and `references` were not run twice by a test either.
* Not checked: the two-run tests ran on Linux; whether a run on Windows and a run on Linux give the same bytes
  was not compared (the ZIP headers of `.npz` files are made the same; other differences between platforms were
  not searched for). Readers outside this repository that look for `run_id` inside a file find it by default, as
  in 1.1.0, but not in files written with `--identical-bytes`; such readers were not searched for.

## Version history of the format

* `improc-provenance/1`, `improc-manifest/1`: ImProc 1.0.0 (2026-12-07); unchanged in 1.0.1 and 1.1.0.
* `improc-provenance/2`, `improc-manifest/2`: ImProc 1.2.0, unchanged in 1.3.0 and 1.3.1. The record has a fixed key order: the keys
  that are the same in every run, `conversion_id` for conversions, then `run_id`, `install_id`, `created_utc` and
  `config_sha256`, which a run with `--identical-bytes` leaves out. The four run keys are also in the manifest's new
  `run` block, with `identical_bytes`. Each file entry of the manifest gains `class`, and the manifest gains
  `classes`. The readers (`read_png`, `read_tiff`, `read_pdf`, `verify`) read schemas 1 and 2, with or without
  the run keys.
* Since 1.4.0, the manifest has two more lists, `moved_aside` and `from_earlier_runs`, and `stopped` in that of a run that was
  stopped. The name of the schema stays `improc-manifest/2`: no field that was there has changed, and a manifest without
  them is read as before.
* Since 1.4.1, the manifest holds `replaces`, the place of the manifest that it replaces (`""` when there was none), and the block `run` holds `settings_sha256`, the hash of all settings.

Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
