# Provenance record

ImProc writes a short, documented **provenance record** with its outputs, so that a file found later can
be traced to the tool, version, run and configuration that produced it, and to how ImProc should be cited.
This page lists every field, where it is written for each format, what is never recorded, and how to
inspect, reset or switch off the parts that can be switched off.

Code: `improc/provenance.py`. Command line: `python -m improc provenance`. Tests: `tests/improc/`.

## Guarantees

* **Pixel data and table values are never modified.** Not one byte of an image array, not one number of a
  table. The record is written only into metadata containers (PNG text chunk, OME-XML annotation, PDF
  document information and XMP) and into a separate manifest file. ImProc's claim of lossless conversion,
  verified plane by plane with SHA-256, is therefore unaffected; `tests/improc/` checks that the pixel
  arrays read back with the record and without it are identical.
* **Nothing leaves the machine unless you ask for it.** ImProc has no telemetry, no usage reporting and no
  update check. The record is written to local files only: the provenance code (`improc/`) has no network code,
  and the tests check that it imports no network library and works with network sockets disabled. One command
  of the toolkit uses the network, and only on request: `python -m lmproc.qc references --online` sends DOIs to
  Crossref (and, with `--refresh-open-sources`, article identifiers to Europe PMC). It sends no provenance
  record, no install id and nothing about your data.
* **The record and the manifest identify neither the machine nor the person running ImProc.** Host name,
  user name, MAC address, machine id, hardware identifiers, IP address and absolute file paths are never
  recorded in them. The install id is a random number (see below), not derived from anything on the computer.
  Some other files a run writes do hold paths; see "Sharing outputs" below.
* **Nothing is hidden.** Every field is listed here and printed by `python -m improc provenance --explain`.

## The record (schema `improc-provenance/1`)

One JSON object. The key names are a published format and stay stable within schema version 1.

| key | value |
| --- | --- |
| `tool` | `"ImProc"` |
| `version` | ImProc version, e.g. `"1.0.0"` |
| `arm` | `"lmproc"`, `"vem"` or `"sem"` |
| `step` | the step that wrote the file, e.g. `"render"`, `"analyse.flim"`, `"qc.avg-build"`; in a manifest, the steps requested in the run, comma-separated |
| `run_id` | random UUID version 4, new for every command-line run; worker processes of the same run share it |
| `install_id` | random UUID version 4, created on first use and kept in the per-user configuration folder (see below); `null` if that folder cannot be written |
| `created_utc` | start time of the run, ISO 8601 in UTC, e.g. `"2026-12-07T09:30:00+00:00"` |
| `config_sha256` | SHA-256 of the bytes of the configuration file given with `--config`; `null` if there is none |
| `author` | `"Reilly J. Perovich"` |
| `orcid` | `"0009-0002-2767-9060"` |
| `citation` | how to cite ImProc (text) |
| `repository` | `"https://github.com/reillyperovich/ImProc"` |
| `license` | `"Apache-2.0"` (licence of the code) |
| `schema` | `"improc-provenance/1"` |

Deliberately absent: anything that identifies the machine or the person (see Guarantees), file contents,
data values, the configuration itself (only its hash) and file paths.

## Where it is written

### 1. `improc_manifest.json` (primary, every format)

Written once per command-line run, at the end of the run, in each output folder of the run. It lists every
file the run **created or changed** in that folder (found by comparing the folder before and after the
run), with:

```json
{
 "manifest_schema": "improc-manifest/1",
 "record": { "...": "the record above" },
 "hash_algorithm": "sha256",
 "n_files": 2,
 "files": [
  {"path": "reports/series_status.csv", "size": 1834, "sha256": "...", "embedded": null},
  {"path": "png/a__merge_all.png", "size": 90311, "sha256": "...", "embedded": "png: embedded (iTXt)"}
 ],
 "embedding_enabled": true,
 "statement": "Provenance is written to metadata and to this manifest only. ..."
}
```

* `path` is relative to the folder holding the manifest, with `/` separators. No absolute path is written.
* `sha256` is the hash of the file as it is on disk when the run ends (after any embedding), so the
  manifest can be used to check that outputs have not changed since: `improc.provenance.verify_manifest(path)`
  returns the list of missing or changed files. A manifest that a later run moved to `_superseded/` is checked
  against the folder it was written for, in both layouts named below (since 1.1.0; before, every file of such a
  manifest was reported as missing). A file that the later run replaced is then reported as changed, which is
  correct: the superseded manifest describes the earlier run. Where lmproc archived the earlier tables beside the
  manifest (`_superseded/<UTC time>/`), those archived copies are the ones checked.
  `verify_manifest(path, base=<folder>)` names the folder explicitly, for a manifest that was copied elsewhere.
* `embedded` says whether the record was also embedded in the file, or why not (`null`: not an embeddable
  format, or written by another process).
* Files unchanged by the run (for example series skipped because already converted), previous versions
  moved to `_superseded/`, and `_staging/` folders are not listed.
* A previous manifest is never overwritten: it is moved to `_superseded/<UTC time>_<random>__improc_manifest.json`.

Output folders per command line:

| command | manifest(s) |
| --- | --- |
| `python -m lmproc` | one in `work_dir`, one in `output_root`, one in `analysis.output_root` (if set); a file is listed only in the innermost of these folders that contains it |
| `python -m emproc.vem` (and the alias `python -m emproc`) | one in each step folder `<work_dir>/<step>/` that the run used (the `work_dir` itself holds only step folders) |
| `python -m emproc.sem` | one in `work_dir` |
| `python -m lmproc.qc <step>` | not yet written in 1.1.1; see "Status in 1.1.1" |

### 2. Inside image and document files (secondary)

| format | where | how |
| --- | --- | --- |
| PNG | one `iTXt` chunk, keyword `improc-provenance`, value = the record as JSON, uncompressed | the chunk is inserted before `IEND`; every other chunk (IHDR, PLTE, IDAT, existing text) is copied byte for byte, so the image is not re-encoded |
| OME-TIFF (`lmproc` convert) | OME-XML in `ImageDescription`: one `MapAnnotation` with `ID="Annotation:ImProcProvenance"` and `Namespace="improc-provenance/1"`, one `<M K="key">value</M>` per field (null as empty), referenced by an `AnnotationRef` in the `Image` | added to the OME-XML **before** the planes are written, then the XML is validated by Bio-Formats; if it does not validate, the XML is written without the record and the skip is logged. The existing read-back checks (tifffile and Bio-Formats, every plane's SHA-256) run on the final file as before |
| OME-TIFF written by other tools | same annotation | `improc.provenance.embed_tiff(path)` rewrites only the `ImageDescription` tag value (tifffile `tiffcomment`); image strips and tiles are not read or rewritten |
| plain TIFF (no OME-XML) | not embedded | skipped and logged: changing another tool's description could change how that tool reads the file |
| PDF | document information key `/ImProcProvenance` (the record as JSON) and an XMP packet (`dc:creator`, `xmp:CreatorTool`, each field in the namespace `https://github.com/reillyperovich/ImProc/ns/provenance/1/`) | written as a PDF **incremental update**: the original file bytes are kept unchanged at the start of the file and only new objects are appended; page content is not touched; existing document information is kept; existing XMP is never replaced. Needs pypdf (present in the `lmproc` environment) |
| CSV, JSON, Markdown, NPZ and other formats | not embedded | covered by the manifest only; table values are never touched |

Writers that embed the record: `lmproc.render` (PNG), `lmproc.analysis` (figure PDF and PNG),
`lmproc.flim` (figure PNG and PDF), `lmproc.combine` (combined PDF), `lmproc.convert` (OME-TIFF),
`lmproc.qc.averages_build` (PDF, page PNGs), `lmproc.qc.averages_summary` (PDF, PNG),
`lmproc.qc.lifetime` (fit QC PDF), `lmproc.qc.review_sheets` (sheet PNGs). vEmProc and SEmProc embed the record in
none of their files; their outputs are covered by the manifest.

A file that cannot carry the record safely is left as written; the skip is logged (Python logger
`improc.provenance`, level WARNING) and shown in the manifest's `embedded` field. Embedding never stops a run.

### Reading the record back

```python
from improc import provenance as pv
pv.read_png("a.png")             # dict or None
pv.read_tiff("a.ome.tif")        # dict or None (OME MapAnnotation)
pv.read_pdf("a.pdf")             # dict or None (document information); pv.read_pdf_xmp for XMP
pv.verify_manifest("out/improc_manifest.json")   # [] if every listed file is unchanged
```

Without ImProc: the PNG text is visible in any PNG metadata viewer (`PIL.Image.open(p).text`), the
OME annotation in OMERO, Fiji (Bio-Formats metadata) or any XML viewer, the PDF fields in a PDF
reader's document properties, and the manifest is plain JSON.

## The install id

A random UUID version 4 created the first time ImProc writes a record, stored as one line in the file
`install_id` in the per-user configuration folder:

| system | folder |
| --- | --- |
| Windows | `%LOCALAPPDATA%\ImProc\` |
| macOS | `~/Library/Application Support/ImProc/` |
| Linux and other POSIX | `$XDG_CONFIG_HOME/improc/` (default `~/.config/improc/`) |

It is drawn from the operating system's random source (`uuid.uuid4`) and is never derived from the host
name, user name, MAC address, machine id, file paths or any hardware identifier; a test fails if it ever
is. Creation is atomic: when several processes start at once they all end with the same id.
Its only purpose is to tell apart outputs from different installations; it carries no information about
the installation.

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
printed on the error stream and the run's own exit code is unchanged.

## Sharing outputs

The record and the manifest hold no absolute path, user name or host name. Some other files that a run writes do,
because they record what was read and how: in an lmproc `work_dir`, `run_config.used.yaml` (the configuration as
used, the command line, the location of the Bio-Formats jar) and `run.log`; the `lif_path` field of each
`*__flim_summary.json`; and the console output of every command. Check these before sharing a run folder outside
your group.

A manifest lists every file that was created or changed in its folder during the run, whatever wrote it, because
files are attributed by comparing the folder before and after the run. Keep other programs' files out of an output
folder while ImProc runs in it. When lmproc runs `catalog` again, it also moves the previous tables, with the
previous manifest among them, to `<work_dir>/_superseded/<UTC time>/`, so a superseded manifest can appear there as
well as under the name given above.

## Status in 1.1.1

* `python -m emproc.sem` writes a manifest but embeds the record in none of its files (PNG or OME-TIFF).
  SEmProc's determinism test requires two runs into different folders to give byte-identical outputs,
  which a per-run `run_id` and `created_utc` inside each file would break; the manifest is left out of that
  comparison. SEmProc's own `report/run_info.json` records the configuration hash and versions as before.
* `python -m lmproc.qc <step>` embeds the record in its PDFs and PNGs but does not yet write a manifest.

## Version history of the format

* `improc-provenance/1`, `improc-manifest/1`: ImProc 1.0.0 (2026-12-07); unchanged in 1.0.1, 1.1.0 and 1.1.1.

Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
