# Macros for vEmProc (emproc.vem)

This folder stays at `macros/emproc/` after the volume-EM code moved to `emproc/vem/`: the only macro is a
Dragonfly macro used by vEmProc, and the code finds it at this path.

Macros that run inside other programs, one file per task, each with a header (purpose, inputs,
outputs, parameters, how to run).

| File | Runs in | Status |
|---|---|---|
| `dragonfly_export_session.py` | Dragonfly Python Console | run inside Dragonfly 2027.1.0.2243 on one real session; other versions untested (see below) |

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060

---

## `dragonfly_export_session.py`

Exports every image channel, ROI and multi-ROI of the session that is open in Dragonfly to TIFF
(one file per object) plus `export_manifest.csv` and `export_log.txt`. It is the reference
against which the open-source session reader (`emproc.vem.caifz`) is checked voxel for voxel by the
step `export-compare` of the vEmProc command line (`python -m emproc.vem`).

### What has and has not been tested

- **Run inside Dragonfly once**, on 2026-12-06: Dragonfly 2027.1.0.2243 (bundled Python
  3.14.3), one real session (container format 1619). 120 objects exported (undo buffers left
  out with `SKIP_TITLE_PREFIXES = ("undoROI",)`), 0 errors, 0 voxel-count mismatches,
  1.78 GiB written. `export-compare` then found 119 of 119 exported
  objects that are stored in the session voxel-identical to the open-source reader.
- **Not tested**: other Dragonfly versions (method names can differ between versions; the calls
  were written from the method database that ships with Dragonfly and are cited in the macro
  header), and the folder-chooser dialog (used only when `OUTPUT_DIR` is empty).
- **Tested outside Dragonfly**, by the unit tests in `tests/emproc/vem/test_macro.py` on synthetic
  data: TIFF writing and the manifest (written and read back voxel-identical through the steps
  `session-read` and `export-compare`), and the macro's own control flow against a stand-in
  object model with the same method names, including the fallback route and the `exec(...)`
  entry point. This shows the file's logic runs. It does not show what Dragonfly's methods
  return.
- Dragonfly bundles its own Python, numpy and tifffile. Record the Dragonfly version from the
  About box with every export.

### Before you start

1. Disk space. Without compression every object needs `nx * ny * nz` bytes times the bytes per
   voxel of its data type (one byte for 8-bit images, ROIs and multi-ROIs with up to 255
   labels). The step `session-read` lists every object with its grid, so an upper bound can be
   computed before exporting. ROI and multi-ROI files are written with lossless zlib
   compression and are usually far smaller. Measured once: 120 objects of a session with a
   grid of about 0.66 billion voxels took 1.78 GiB.
2. Choose an output folder on a local disk. If the data are unpublished: not a network share,
   not a synced folder, not inside a git repository.
3. Dragonfly keeps hidden undo buffers titled `undoROI...`. To leave them out, set
   `SKIP_TITLE_PREFIXES = ("undoROI",)` in the macro. Leave `INCLUDE_NON_REPRESENTABLE = True`:
   objects flagged "not representable" can include label frames that are annotation.

### Step by step

1. Copy `macros/emproc/dragonfly_export_session.py` to a folder **outside the repository** (the
   files of the repository stay unchanged) and open the copy in a text editor. In the block
   `USER SETTINGS` set `OUTPUT_DIR` to the output folder, written as a raw Python string
   (`OUTPUT_DIR = r"<your output folder>"`), and usually `SKIP_TITLE_PREFIXES = ("undoROI",)`.
   Save the copy.
2. Start Dragonfly and load the session (**File > Load Session**).
3. Open the Python Console (**Utilities > Python Console**).
4. Paste this single line into the console, with the real path to the macro, and press Enter:

   ```python
   exec(open(r"<path to your copy of dragonfly_export_session.py>", encoding="utf-8").read(), {"__name__": "__main__"})
   ```

   The dictionary at the end is required: the export starts only when the file runs under the
   name `__main__`, and what name Dragonfly's console uses by default is not known.
5. Watch the console. One line is printed per object (`exported`, `skipped ...` or `ERROR`). The
   last line reads `export finished: N exported, E error(s), M voxel-count mismatch(es), ...`.
   Measured once: about 1 h 50 min for 120 objects; each label image on the full grid
   (about 0.66 billion voxels) took about 4.5 minutes, during which the Dragonfly window does not repaint
   and looks frozen. Wait for the next console line; do not close Dragonfly.
6. Close Dragonfly **without saving the session**. The macro only reads objects. If its fallback
   route was needed (the log then says `getAsNDArray(0) failed, trying getAsChannel`), it created
   a temporary channel and deleted it again; not saving guarantees the session file is unchanged.
7. It is safe to run the macro again into the same folder, so an interrupted export can be resumed: a file is left
   as it is (`SKIP_EXISTING = True`) when the manifest of the run before has the same object with the same grid,
   voxel size, label names and number of voxels of every label, and, for an image, when the file holds the same values. Its counts are kept in the manifest. Any other file is written again.
   Since 1.5 an export in parts keeps the rows of the earlier parts, and an object that could not be exported keeps its row with `ERROR` until a later run exports it. Up to 1.4.2 every existing file
   was left, also with a voxel size that was corrected in Dragonfly afterwards, and the counts of the first run were lost.
   After painting or erasing, export into a new folder: a change that keeps the number of voxels of every label, such as an object that was moved, is not seen.

If the console refuses the line in step 4, Dragonfly may offer another way to execute a Python
file (for example a script-runner plugin). That route is untested as well.

### What a good result looks like

- `export finished: ... 0 error(s), 0 voxel-count mismatch(es)`.
- In `export_manifest.csv`, column `counts_match` is `True` for every exported ROI and multi-ROI.
  The macro compares the voxels in each array it writes with Dragonfly's own counts
  (`getTotalVoxelCount`, `getLabelSize`), so this is a check made inside Dragonfly.
- The numbers of ROIs and multi-ROIs equal those listed by the step `session-read` for the
  same session. Channels can be more: Dragonfly 2027.1 returns a channel titled
  `volume_roi_channel <multi-ROI title>` that it creates when it loads the session and that is
  not stored in the session file. `export-compare` lists such objects as
  `runtime-only (not compared)`. Any other difference in the counts is worth reporting: it would
  mean Dragonfly does not return every stored object.

### How to report errors

Open an issue at https://github.com/reillyperovich/ImProc/issues and attach these two small text files
from the output folder. They contain object titles and numbers, no image data. `export_log.txt` also holds the path of the
output folder in its first line and other paths in the traceback of a failure, often with your user name. The issue is public, so
check that the titles and paths are fit to share, or replace them, before attaching:

1. `export_manifest.csv`
2. `export_log.txt` (it holds the full Python traceback of every failure)

and, in your message:

3. the complete red error text from the Python Console if the macro stopped before writing a log
   (for example `ModuleNotFoundError` or `AttributeError: ... has no attribute ...`), copied as
   text, not as a screenshot;
4. the Dragonfly version from the About box;
5. whether the console line in step 4 was pasted unchanged.

The most likely failures are a method that is named or called differently in the installed
version (an `AttributeError` or `TypeError` naming the method), and an array that is not
`(z, y, x)` (the macro then reports `array shape ... is not (nz, ny, nx)`). Both are quick to
fix once the exact message is known.

An export into a folder that holds an earlier one: a file that holds an object of this run under a former name goes to `_superseded/`
(since 1.5), and other TIFFs with the names of the macro that are in no row of `export_manifest.csv` are named in `export_log.txt`: look what they are before you use them.

### After a successful export

Set `export_compare.export_dir` in the configuration to the output folder and run the
voxel-for-voxel check from the repository root:

```
python -m emproc.vem --config <your pipeline.yaml> --steps export-compare
```

It writes `reader_vs_export_<tag>.csv` with one row per exported object and, since 1.5, one per object of the session without an
exported file (column `result`: `identical`, `different`, `not matched`, `runtime-only (not compared)`,
`export failed (not compared)`, `written by this reader (not compared)` or `not in the export (not compared)`) and prints every exported object
that is not identical. Exit code 0 means at least one object was compared and every compared
object is voxel-identical; runtime-only objects do not count. Exit code 1 means a difference, an
unmatched stored object, an object the macro failed to export, or nothing compared (the last two: `NOT VERIFIED`).
