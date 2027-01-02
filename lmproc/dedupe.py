# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.dedupe - (i) separator-aware path exclusion, (ii) duplicate detection
BY CONTENT, so that the same pixels are never converted twice even when a
backup copy (e.g. backup/, <name>_backup_*/) sits under the same
source root as the original.

Passes (lmproc.catalog.classify_files / build_catalog):
    (a)  content key (this module, find_content_duplicates)
    (a2) pixel-only key: .ets / .oif .tif planes (find_pixel_duplicates)
    (b)  same session path, different content: kept + flagged (catalog)
    (c)  series level: LIF memory-block hash, decoded-plane hash (catalog)

(i) EXCLUSION (config `exclude_paths`, `exclude_dir_names`, `exclude_match`)
    exclude_paths      absolute paths; a directory is pruned when its path
                       EQUALS an entry or lies BELOW it, compared on whole
                       path components (case-insensitive on Windows, '/' and
                       '\\' equivalent, trailing separators ignored). So
                       '...\\_temp' prunes '...\\_temp\\x' but NOT '...\\_temp2'.
    exclude_dir_names  directory names pruned wherever they occur (whole
                       component, case-insensitive), e.g. ['_temp'].
    exclude_match      'components' (default) or 'prefix' = the earlier
                       raw string-prefix behaviour, kept only so an old run
                       can be reproduced exactly.

(ii) CONTENT DUPLICATES (config `duplicates`)
    Pixel-bearing files of one container (pixel_files):
        .vsi  -> the .vsi + every file in its _<stem>_/ folder (the .ets)
        .oif  -> the .oif + every file in its '<name>.oif.files' companion
                 folder (FluoView per-plane .tif + .pty/.roi/.lut/.bmp)
        .lif  -> the .lif + '<stem>.lifext' when present (LAS X extension
                 file; config duplicates.lif_include_lifext, default true)
        .oir  -> the .oir + the files <stem>_00001, _00002 ... in which a long
                 recording goes on (since 1.4.2; lmproc/complete.py, oir_parts)
        other single-file formats -> the file itself
    content key = SHA-256 over the sorted list of (path relative to the
    container, size, SHA-256 of the file). Two containers are duplicates
    when their keys are equal. Only containers whose total payload size
    collides with another container are hashed (a different size cannot be
    the same content), so the cost is proportional to the duplicated bytes.
    Hashes are cached in <work_dir>/content_hashes.csv keyed by (path, bytes,
    mtime_ns) and reused by later runs; `duplicates.hash_seed_manifest` (a
    raw integrity manifest path,size,mtime_ns,sha256) pre-fills the cache.

    Canonical copy of each duplicate group (the one converted):
        0. a copy that is complete (lmproc/complete.py) wins over one that was cut
           short: that one is refused (since 1.4.1, known issue 209)
        1. a path listed in `duplicates.prefer` (path prefix, components) wins
        1b. `duplicates.rank_patterns` (list of {name, regex}): the first regex
           that matches the path ('/' separators) gives its rank; lower rank
           wins; unmatched paths rank last (e.g. dated session folders of the
           main source > other folders of the main source > a second copy > backups)
        1c. a file NAME matching `duplicates.deprioritize_name_patterns` (e.g.
           cellSens 'Process_NNN.vsi' processing outputs) loses to one that
           does not
        2. paths NOT matching any `duplicates.backup_patterns` regex (searched
           on each path component) win over backup paths
        3. shortest full path
        4. lower source-root priority (order in `sources`), then path text
    Every other member is classed `duplicate` and listed in duplicates.csv
    with its canonical copy, the shared content key and the rule that chose.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import os
import re
import unicodedata

import pandas as pd

from improc.provenance import note_finished


# --------------------------------------------------------------------------
# (i) exclusion
# --------------------------------------------------------------------------
def one_form(text) -> str:
    """A name with each accented letter as one sign. macOS can store such a letter as two signs, which look the same on the screen: what a person
    writes in the configuration must fit both (known issue 604). For comparisons with the configuration only: on Linux two folders can have
    names that differ in nothing else."""
    return unicodedata.normalize("NFC", str(text))


def norm_parts(path: str) -> tuple:
    """Path -> tuple of normalised components (absolute, case-folded on NT)."""
    p = os.path.normcase(os.path.abspath(path))
    p = p.replace("\\", "/")
    return tuple(x for x in p.split("/") if x)


def is_under(path: str, prefix: str) -> bool:
    """True when `path` equals `prefix` or lies below it (whole components)."""
    a, b = norm_parts(path), norm_parts(prefix)
    return len(a) >= len(b) and a[: len(b)] == b


def as_in_sources(paths, sources) -> tuple:
    """(the exclude paths written as `sources` writes the same folders, those that lie in no source). The scan compares the text of paths: up to
    1.4.2 `exclude_paths: \\\\server\\share\\old` excluded nothing beside `sources` with the drive letter of the same share, without a word (known issue 580). An entry
    stays in the list as it is, and its other form is added, but only where its text lies in no source: a link inside one source is left out as
    a link, and the folder to which it points stays, because it can be another source that nobody wanted to leave out."""
    out, outside = [], []
    for p in paths or []:
        if not p:
            continue
        out.append(p)
        if any(is_under(one_form(p), one_form(s)) or is_under(one_form(s), one_form(p)) for s in sources):
            continue
        real, found = norm_parts(os.path.realpath(p)), False
        for s in sources:
            of = norm_parts(os.path.realpath(s))
            if real[:len(of)] == of:
                found = True
                out.append(os.path.join(s, os.path.relpath(os.path.realpath(p), os.path.realpath(s))))
        if not found:
            outside.append(p)
    return list(dict.fromkeys(out)), outside


def last_component(path: str) -> str:
    """Final component of a path, with '\\' and '/' both read as separators (as in
    norm_parts), case kept. '' for a path with no component."""
    parts = [x for x in os.path.normpath(path).replace("\\", "/").split("/") if x]
    return parts[-1] if parts else ""


def make_excluder(exclude_paths=(), exclude_dir_names=(), mode: str = "components"):
    """Return f(dir_path) -> reason string ('' = keep).

    exclude_dir_names match a whole folder name, case-insensitive on every
    platform (str.casefold), as config/lmproc/pipeline.example.yaml documents;
    exclude_paths match whole components (norm_parts: case-folded on Windows only).
    The reason string names the folder as found on disk."""
    paths = [e for e in (exclude_paths or []) if e]
    names = {one_form(n).casefold() for n in (exclude_dir_names or []) if n}
    if mode not in ("components", "prefix"):
        raise ValueError(f"exclude_match must be 'components' or 'prefix', not {mode!r}")
    legacy = [one_form(os.path.normcase(os.path.abspath(e))) for e in paths]

    def excluded(d: str) -> str:
        name = last_component(d)
        if name and one_form(name).casefold() in names:
            return f"exclude_dir_names:{name}"
        if mode == "prefix":
            nd = one_form(os.path.normcase(os.path.abspath(d)))
            for e, raw in zip(legacy, paths):
                if nd.startswith(e):
                    return f"exclude_paths(prefix):{raw}"
            return ""
        for e in paths:
            if is_under(one_form(d), one_form(e)):
                return f"exclude_paths:{e}"
        return ""
    return excluded


# --------------------------------------------------------------------------
# (ii) content duplicates
# --------------------------------------------------------------------------
def pixel_files(path: str, lif_include_lifext: bool = True) -> list:
    """Files that carry the pixels of one container (see module doc)."""
    out = [path]
    low = path.lower()
    if low.endswith(".vsi"):
        stem = os.path.splitext(os.path.basename(path))[0]
        d = os.path.join(os.path.dirname(path), f"_{stem}_")
        if os.path.isdir(d):
            for dp, _, fn in os.walk(d):
                out += [os.path.join(dp, f) for f in fn]
    elif low.endswith(".oif"):
        d = path + ".files"
        if os.path.isdir(d):
            for dp, _, fn in os.walk(d):
                out += [os.path.join(dp, f) for f in fn]
    elif low.endswith(".lif") and lif_include_lifext:
        ext = os.path.splitext(path)[0] + ".lifext"
        if os.path.isfile(ext):
            out.append(ext)
    elif low.endswith(".oir"):
        from .complete import oir_parts
        with contextlib.suppress(OSError):                 # no such folder: the .oir itself is missing, too
            out += oir_parts(path)
    return out


def pixel_only_files(path: str) -> list:
    """The files that hold ONLY pixel planes (no editable header), or [] when
    the format has no such separation here:
        .vsi -> the .ets files of _<stem>_/ (the .vsi header is rewritten by
                cellSens when a file is re-opened/saved: thumbnails, display
                settings, annotations - the .ets pixel planes are not)
        .oif -> the .tif planes of '<name>.oif.files'
    .lif pixel identity is decided per image (lmproc.catalog.lif_series_duplicates)."""
    low = path.lower()
    if low.endswith(".vsi"):
        return sorted(f for f in pixel_files(path) if f.lower().endswith(".ets"))
    if low.endswith(".oif"):
        return sorted(f for f in pixel_files(path) if f.lower().endswith((".tif", ".tiff")))
    return []


def pixel_key(path: str, cache: "HashCache") -> str:
    """SHA-256 over (name relative to the pixel folder, size, sha256) of
    pixel_only_files(path); '' when there are none."""
    fs = pixel_only_files(path)
    if not fs:
        return ""
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    items = []
    for f in fs:
        rel = os.path.relpath(f, os.path.dirname(path)).replace("\\", "/")
        if rel.startswith(f"_{stem}_/"):
            rel = "_<stem>_/" + rel[len(stem) + 3:]
        elif rel.lower().startswith(name.lower() + ".files/"):
            rel = "<container>.files/" + rel[len(name) + 7:]
        items.append(f"{rel.lower()}\t{os.path.getsize(f)}\t{cache.get(f)}")
    return hashlib.sha256("\n".join(sorted(items)).encode()).hexdigest()


def payload_bytes(path: str, lif_include_lifext: bool = True) -> int:
    """Total size of pixel_files(path) (missing members count 0)."""
    tot = 0
    for f in pixel_files(path, lif_include_lifext):
        try:
            tot += os.path.getsize(f)
        except OSError:
            pass
    return tot


def file_sha256(path: str, chunk: int = 16 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def hash_rows(csv_path: str, key: tuple, log=None) -> dict:
    """{(path, bytes, time): SHA-256} of a table to which rows are only added (content_hashes.csv, source_hashes.csv); key:
    the column of the time and its type. A row that is not complete is passed over: a full disk or a power cut can leave a
    part of one. log: a table that cannot be read (closed to this user, locked) is named and counts as empty, because it only
    saves reading the files again; without log it is an OSError."""
    out, (column, kind) = {}, key
    if not os.path.exists(csv_path):
        return out
    if log is not None:
        try:
            return hash_rows(csv_path, key)
        except OSError as e:
            log(f"WARNING: {csv_path} cannot be read ({type(e).__name__}: {e.strerror or e}). If it is open in another program, close it there. "
                "This run reads the source files again to compare them")
            return out
    with open(csv_path, encoding="utf-8", errors="replace", newline="") as fh, contextlib.suppress(csv.Error):
        for r in csv.DictReader(fh):
            with contextlib.suppress(TypeError, ValueError):
                k = (r.get("path"), int(r.get("bytes")), kind(r.get(column)))
                if re.fullmatch("[0-9a-f]{64}", r.get("sha256") or ""):
                    out[k] = r["sha256"]
    return out


def check_hash_table(csv_path: str, log=print) -> bool:
    """Called once in a run, before it uses such a table. A row is taken for the hash of a file without reading the file, so
    the rows have to be those that a run wrote. Rows behind those that the last manifest lists are dropped. A table that is
    changed in another way is moved to `_superseded/`, and the files are hashed again (lmproc.tables). False: it could not be
    moved, and this run neither reads the table nor adds a row to it, so that it does not become one that a run has listed."""
    from .tables import drop_unlisted_rows, set_aside_changed
    folder, name = os.path.split(csv_path)
    drop_unlisted_rows(name, folder, log)
    return not set_aside_changed([name], folder, log, "Files are hashed again", readable=False) or not os.path.exists(csv_path)


def add_hash_row(csv_path: str, row: dict) -> None:
    """Add a row to such a table, on a line of its own also behind a part of a row, and note the table for the manifest."""
    size = os.path.getsize(csv_path) if os.path.exists(csv_path) else 0
    if size:
        with open(csv_path, "r+b") as fh:
            fh.seek(-1, os.SEEK_END)
            if fh.read(1) != b"\n":
                fh.write(b"\n")
    pd.DataFrame([row]).to_csv(csv_path, mode="a", header=not size, index=False)
    note_finished([csv_path])


def keep_hash_row(csv_path: str, row: dict, log, refused: list) -> None:
    """add_hash_row for a table that can be locked (open in another program, write-protected, full disk). The file was read and its hash
    is known, so the run goes on with it. Up to 1.4.0 the error went on to source_state, which took it for a source file that cannot be
    read: a replaced file counted as the one that was converted. refused: the tables that took no row, so that a step says it once."""
    try:
        add_hash_row(csv_path, row)
    except OSError as e:
        if csv_path not in refused:
            refused.append(csv_path)
            with contextlib.suppress(OSError):     # run.log on the same full disk: its error must not be taken for one of the source file
                log(f"WARNING: {csv_path} cannot be written ({type(e).__name__}: {e.strerror or e}). If it is open in another program, close it there. "
                    "This run compares the source files all the same; a later run reads them again")


class HashCache:
    """(path, bytes, mtime_ns) -> sha256, persisted as CSV (append-only).

    mtime is kept as INTEGER nanoseconds (st_mtime_ns): a float st_mtime
    cannot round-trip nanosecond timestamps. Rows of older caches that only
    have a float 'mtime' column are ignored (those files are re-hashed).
    `seed(csv)` adds rows of an integrity manifest (columns path, size,
    mtime_ns, sha256; e.g. <work_dir>/pre_run_raw_manifest.csv) so files
    hashed there are not read again; a row is only used while the file's
    size and mtime_ns are unchanged. A hash that cannot be written into the table (keep_hash_row) is used all the same:
    up to 1.4.1 its file counted as one that cannot be read, and two equal files were converted twice (KNOWN_ISSUES 261).
    """

    def __init__(self, csv_path: str | None, seed_csv: str | None = None, log=print):
        self.csv, self.log, self.refused = csv_path, log, []           # refused: the table, when it takes no row (keep_hash_row)
        self.d = hash_rows(csv_path, ("mtime_ns", int), log) if csv_path else {}
        self.n_seeded = 0
        if seed_csv:
            self.seed(seed_csv)

    def seed(self, manifest_csv: str) -> int:
        if not (manifest_csv and os.path.exists(manifest_csv)):
            return 0
        t = pd.read_csv(manifest_csv, dtype=str)
        for r in t.itertuples():
            self.d[(r.path, int(r.size), int(r.mtime_ns))] = r.sha256
        self.n_seeded += len(t)
        return len(t)

    def get(self, path: str) -> str:
        st = os.stat(path)
        k = (path, int(st.st_size), int(st.st_mtime_ns))
        if k not in self.d:
            self.d[k] = file_sha256(path)
            if self.csv:
                keep_hash_row(self.csv, dict(path=k[0], bytes=k[1], mtime_ns=str(k[2]), sha256=self.d[k]), self.log, self.refused)
        return self.d[k]


def content_key(path: str, cache: HashCache, lif_include_lifext: bool = True) -> str:
    """SHA-256 over (relative name, size, sha256) of every pixel-bearing file.
    The container's own name is replaced by '<container>', the cellSens
    pixel folder _<stem>_ by '_<stem>_', the FluoView companion folder
    '<name>.oif.files' by '<container>.files', the LAS X '<stem>.lifext'
    by '<container>ext' and '<stem>_00001' of a long .oir by '<container>_00001', so a renamed copy with identical bytes is still
    recognised as the same content."""
    base = os.path.dirname(path)
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    items = []
    for f in pixel_files(path, lif_include_lifext):
        rel = os.path.relpath(f, base).replace("\\", "/")
        if f == path:
            rel = "<container>"
        elif rel.startswith(f"_{stem}_/"):
            rel = "_<stem>_/" + rel[len(stem) + 3:]
        elif rel.lower().startswith(name.lower() + ".files/"):
            rel = "<container>.files/" + rel[len(name) + 7:]
        elif rel.lower() == (stem + ".lifext").lower():
            rel = "<container>ext"
        elif name.lower().endswith(".oir"):                # one of its further files (pixel_files)
            rel = "<container>" + rel[len(stem):]
        items.append(f"{rel.lower()}\t{os.path.getsize(f)}\t{cache.get(f)}")
    return hashlib.sha256("\n".join(sorted(items)).encode()).hexdigest()


def rank_of(path: str, rank_patterns: list) -> tuple:
    """(rank, name) of the first duplicates.rank_patterns entry matching the
    path (separators normalised to '/'); (len(patterns), '') when none."""
    p = one_form(path).replace("\\", "/")
    for i, rp in enumerate(rank_patterns or []):
        rx = rp["regex"] if isinstance(rp, dict) else rp
        if re.search(one_form(rx), p):
            return i, (rp.get("name", rx) if isinstance(rp, dict) else rx)
    return len(rank_patterns or []), ""


CUT_COPY = "this copy is incomplete"               # rule_text of canonical_order


def is_incomplete(path: str) -> bool:
    """True when the file itself shows that a part of it is missing (lmproc/complete.py): `convert` then refuses it."""
    from . import complete
    try:
        return complete.check(path)["outcome"] == complete.INCOMPLETE
    except OSError:
        return False


def same_file(a: str, b: str) -> bool:
    """Whether two paths lead to one file, by a link of any kind: device and number of the file, or, on a drive that gives no numbers, the resolved path."""
    try:
        x, y = os.stat(a), os.stat(b)
    except OSError:
        return False
    if x.st_ino and y.st_ino:
        return (x.st_dev, x.st_ino) == (y.st_dev, y.st_ino)
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def linked_files(a: str, b: str) -> tuple:
    """(how many files of the container a are files of the container b, how many a has): when all are, a is no second copy of the data, and deleting
    b would delete a too (known issue 366)."""
    its, other = pixel_files(a), {}
    for f in pixel_files(b):
        other.setdefault(os.path.basename(f), []).append(f)
    others = [f for fs in other.values() for f in fs]
    return sum(any(same_file(f, g) for g in (other.get(os.path.basename(f)) or others)) for f in its), len(its)


def canonical_order(paths_prio: list, dcfg: dict, incomplete=None) -> list:
    """Sort [(path, root_priority)] so that element 0 is the canonical copy.
    Returns [(path, rule_text)] in that order; rule_text names the FIRST
    criterion that separates the canonical copy from the runner-up.
    incomplete: is_incomplete, for copies whose files are not the same byte for byte: a copy that was cut short is refused, so the images of
    the whole one were not converted at all when it stood behind (known issue 209)."""
    prefer = [p for p in (dcfg.get("prefer") or []) if p]
    pats = [re.compile(one_form(x)) for x in (dcfg.get("backup_patterns") or [])]
    ranks = dcfg.get("rank_patterns") or []

    def is_backup(p):
        return any(any(rx.search(c) for rx in pats) for c in re.split(r"[\\/]", one_form(p)))

    depri = [re.compile(one_form(x)) for x in (dcfg.get("deprioritize_name_patterns") or [])]

    def key(pp):
        p, prio = pp
        pref = 0 if any(is_under(one_form(p), one_form(x)) for x in prefer) else 1
        low = 1 if any(rx.search(one_form(os.path.basename(p))) for rx in depri) else 0
        return (1 if p in cut else 0, pref, rank_of(p, ranks)[0], low, 1 if is_backup(p) else 0, len(p), prio, p.lower())
    cut = {p for p, _ in paths_prio if incomplete(p)} if incomplete and len(paths_prio) > 1 else set()
    ordered = sorted(paths_prio, key=key)
    names = [CUT_COPY, "duplicates.prefer", "rank", "deprioritize_name_patterns (processing-output name)",
             "non-backup path preferred", "shortest path", "source-root order", "path text"]
    k0 = key(ordered[0])

    def why(pp):                      # first criterion separating canonical from pp
        k = key(pp)
        for i, nm_ in enumerate(names):
            if k0[i] != k[i]:
                if nm_ == "rank":
                    return (f"rank_patterns: '{rank_of(ordered[0][0], ranks)[1]}' over "
                            f"'{rank_of(pp[0], ranks)[1] or 'unranked'}'")
                return nm_
        return "identical sort key"
    # element 0 carries the rule that beat the runner-up; others their own
    out = [(ordered[0][0], why(ordered[1]) if len(ordered) > 1 else "single copy")]
    return out + [(p, why((p, prio))) for p, prio in ordered[1:]]


def find_content_duplicates(df: pd.DataFrame, classes: set, dcfg: dict, cache_csv: str | None,
                            log=print, unhashed: list | None = None) -> pd.DataFrame:
    """
    df: catalog_files frame (needs path, payload_bytes, root_priority,
    file_class). Returns rows {path, canonical, content_sha256,
    payload_bytes, rule} for every NON-canonical member of a group.
    unhashed: when a list is given, (path, reason) of every container whose
    pixel files could not be hashed is appended to it. Such a container is
    kept (identity not proven), and the caller records that its duplicate
    check was not done (lmproc.catalog writes it to catalog_files.csv).
    """
    if not dcfg.get("by_content", True):
        return pd.DataFrame(columns=["path", "canonical", "content_sha256", "payload_bytes", "rule"])
    cand = df[df.file_class.isin(classes) & (df.payload_bytes > 0)]
    sizes = cand.payload_bytes.value_counts()
    coll = cand[cand.payload_bytes.isin(sizes[sizes > 1].index)]
    cache = HashCache(cache_csv, dcfg.get("hash_seed_manifest"), log)
    if cache.n_seeded:
        log(f"  content dedupe: {cache.n_seeded} file hashes seeded from {dcfg.get('hash_seed_manifest')}")
    log(f"  content dedupe: {len(coll)} of {len(cand)} containers share a payload size -> hashing")
    keys = {}
    for r in coll.itertuples():
        try:
            keys[r.path] = content_key(r.path, cache, dcfg.get("lif_include_lifext", True))
        except OSError as e:                     # unreadable member file: cannot prove identity
            log(f"  content dedupe: cannot hash {r.path}: {e!r}"[:300])
            if unhashed is not None:
                unhashed.append((r.path, f"content duplicate check not done: a pixel file could not be hashed "
                                         f"({type(e).__name__}: {e})"[:300]))
    rows = []
    tmp = coll[coll.path.isin(keys)].assign(key=lambda x: x.path.map(keys))
    for k, g in tmp.groupby("key"):
        if len(g) < 2:
            continue
        order = canonical_order(list(zip(g.path, g.root_priority)), dcfg)
        canon = order[0][0]
        for p, rule in order[1:]:
            rows.append(dict(path=p, canonical=canon, content_sha256=k,
                             payload_bytes=int(g.payload_bytes.iloc[0]), rule=rule))
    return pd.DataFrame(rows, columns=["path", "canonical", "content_sha256", "payload_bytes", "rule"])


def find_pixel_duplicates(df: pd.DataFrame, classes: set, dcfg: dict, cache_csv: str | None,
                          log=print, unhashed: list | None = None) -> pd.DataFrame:
    """
    Second pass (after find_content_duplicates, on the containers still in
    `classes`): containers whose PIXEL-ONLY files (pixel_only_files) are
    byte-identical although the header differs (e.g. a .vsi re-saved by
    cellSens). Same output columns + 'header_sha256' of both headers is not
    needed: the header difference is stated in `rule`. Canonical copy by
    canonical_order (same rules as content duplicates). unhashed: as in
    find_content_duplicates.
    """
    cols = ["path", "canonical", "pixel_sha256", "payload_bytes", "rule"]
    if not dcfg.get("by_pixels", True):
        return pd.DataFrame(columns=cols)
    cand = df[df.file_class.isin(classes) & df.ext.isin([".vsi", ".oif"])]
    sizes = {}
    for r in cand.itertuples():
        fs = pixel_only_files(r.path)
        try:
            sizes.update({r.path: sum(os.path.getsize(f) for f in fs)} if fs else {})
        except OSError as e:                       # a path that is too long for Windows (known issue 572): the image is refused by the catalogue
            log(f"  pixel dedupe: {r.path}: a pixel file cannot be opened: {e!r}"[:300])
    ser = pd.Series(sizes, dtype="int64")
    vc = ser.value_counts()
    coll = ser[ser.isin(vc[vc > 1].index)]
    cache = HashCache(cache_csv, dcfg.get("hash_seed_manifest"), log)
    log(f"  pixel dedupe: {len(coll)} of {len(ser)} containers share a pixel-file size -> hashing")
    keys = {}
    for p in coll.index:
        try:
            keys[p] = pixel_key(p, cache)
        except OSError as e:
            log(f"  pixel dedupe: cannot hash {p}: {e!r}"[:300])
            if unhashed is not None:
                unhashed.append((p, f"pixel duplicate check not done: a pixel file could not be hashed "
                                    f"({type(e).__name__}: {e})"[:300]))
    prio = dict(zip(df.path, df.root_priority))
    rows = []
    by_key = {}
    for p, k in keys.items():
        if k:
            by_key.setdefault(k, []).append(p)
    for k, ps in by_key.items():
        if len(ps) < 2:
            continue
        order = canonical_order([(p, prio.get(p, 0)) for p in ps], dcfg, is_incomplete)
        canon = order[0][0]
        for p, rule in order[1:]:
            rows.append(dict(path=p, canonical=canon, pixel_sha256=k, payload_bytes=int(sizes[p]),
                             rule=rule + "; pixel files identical, header file differs"))
    return pd.DataFrame(rows, columns=cols)
