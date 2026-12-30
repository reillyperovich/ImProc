# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tools/compare_bioformats.py -- what two releases of Bio-Formats give for the same image files.

Purpose
    The Bio-Formats release decides how every vendor file is decoded. Run this before the release that is fixed in
    lmproc/bf.py (BIOFORMATS) is changed, on as many real files of each format as you have, and explain every line of the
    table in CHANGELOG.md. No code of ImProc takes part in the reading, so a workaround of ImProc cannot hide a difference
    (for example the cache of the Imaris reader, KNOWN_ISSUES 90, is on here).

Usage (the environment of LmProc; one Java process holds one release, so each is read by a command of its own)
    python tools/compare_bioformats.py read    <bioformats_package.jar> <folder for the results> <file or folder> ...
    python tools/compare_bioformats.py compare <results of the old release> <results of the new release> [--csv <table>]
    Example:
        python tools/compare_bioformats.py read bf-8.0.0/bioformats_package.jar out/8.0.0 files/
        python tools/compare_bioformats.py read bf-9.0.0/bioformats_package.jar out/9.0.0 files/
        python tools/compare_bioformats.py compare out/8.0.0 out/9.0.0 --csv differences.csv
    `read` takes [--heap 3g] and [--part K/N]: with --part 1/3, 2/3 and 3/3, three processes share the files. A file whose
    result is there already is passed over, so a stopped run is continued by the same command. One folder holds the results
    of one jar: a result of another one ends the command.

What is read and compared
    Of each series at its full resolution: the sizes, pixel type, dimension order, significant bits, number and sizes of
    the smaller resolutions (not their planes), and the SHA-256 of every plane; of each file: the files that belong to it,
    the OME-XML attribute by attribute and whether it is valid, and the original metadata key by key. An error is a result too.

Output
    read: one <name>.json per file. compare: a summary, and with --csv one row per file and kind of difference: file, format,
    what, how many, example_old, example_new.
Exit codes: 0 the results are the same (read: every file has a result, also when that is an error); 1 something differs;
    2 wrong use: a file, folder or jar that is not there, or two folders without a result.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import collections
import csv
import hashlib
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

VENDOR = (".lif", ".vsi", ".oif", ".oib", ".oir", ".czi", ".lsm", ".nd2", ".ims")
BYTES_PER_PIXEL = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 8}         # by the pixel type number of FormatTools
MAX_READ = 256 * 2 ** 20                                                    # a larger plane is read in bands of rows


# ---------------------------------------------------------------- read
def wrong_use(text: str) -> SystemExit:
    """The end of a command that was not used rightly: the reason on stderr, and exit code 2 (known issue 472)."""
    print(f"compare_bioformats: {text}", file=sys.stderr)
    return SystemExit(2)


def source_files(paths: list) -> list:
    """[(name of the result, path)] of the files, and of the vendor files in the folders; the largest first."""
    found = {}
    for top in paths:
        if os.path.isfile(top):
            found[os.path.abspath(top)] = os.path.basename(top)
            continue
        if not os.path.isdir(top):
            raise wrong_use(f"no file or folder {top}")
        for folder, _, names in os.walk(top):
            for name in names:
                if name.lower().endswith(VENDOR):
                    path = os.path.join(folder, name)
                    found[os.path.abspath(path)] = os.path.relpath(path, top)
    names = collections.Counter(found.values())
    twice = [n for n, k in names.items() if k > 1]
    if twice:
        raise wrong_use(f"two files would have the result {twice[0]}; give one folder that holds both")
    return [(name.replace(os.sep, "__") + ".json", path)
            for path, name in sorted(found.items(), key=lambda f: (-os.path.getsize(f[0]), f[1]))]


def error_text(err: Exception) -> str:
    return re.sub(r"\s+", " ", f"{type(err).__name__}: {err}")[:400]


def read_file(path: str) -> dict:
    """Everything that the running release gives for one file. An error ends the file and is in "error"; that of a plane
    stands in place of its SHA-256."""
    from loci.common.services import ServiceFactory
    from loci.formats import FormatTools, ImageReader, MetadataTools
    from loci.formats.services import OMEXMLService
    start = time.time()
    out = {"file": os.path.basename(path), "bioformats": str(FormatTools.VERSION), "series": []}
    service, reader = ServiceFactory().getInstance(OMEXMLService), ImageReader()
    sizes = lambda axes: [int(getattr(reader, "getSize" + a)()) for a in axes]
    try:
        store = MetadataTools.createOMEXMLMetadata()
        reader.setOriginalMetadataPopulated(True)
        reader.setMetadataStore(store)
        reader.setFlattenedResolutions(False)
        reader.setId(path)
        out["format"] = str(reader.getFormat())
        out["used_files"] = sorted(os.path.relpath(str(f), os.path.dirname(os.path.abspath(path)))
                                   for f in reader.getUsedFiles(False))
        xml = str(service.getOMEXML(store))
        out["ome_xml_valid"] = bool(service.validateOMEXML(xml))
        # the original metadata stand in "metadata", and other annotations have identifiers that depend on them
        out["ome_xml"] = re.sub(r"<StructuredAnnotations.*?</StructuredAnnotations>", "", xml, flags=re.S)
        out["global_metadata"] = {str(k): str(v) for k, v in dict(reader.getGlobalMetadata()).items()}
        for s in range(reader.getSeriesCount()):
            reader.setSeries(s)
            reader.setResolution(0)
            one = {"size": sizes("XYZCT"), "planes": int(reader.getImageCount()), "rgb": int(reader.getRGBChannelCount()),
                   "interleaved": bool(reader.isInterleaved()), "little": bool(reader.isLittleEndian()),
                   "order": str(reader.getDimensionOrder()), "type": int(reader.getPixelType()),
                   "bits": int(reader.getBitsPerPixel()), "thumbnail": bool(reader.isThumbnailSeries()), "resolutions": []}
            for level in range(reader.getResolutionCount()):
                reader.setResolution(level)
                one["resolutions"].append(sizes("XYZ"))
            reader.setResolution(0)
            one["metadata"] = {str(k): str(v) for k, v in dict(reader.getSeriesMetadata()).items()}
            width, height = one["size"][:2]
            rows = max(1, min(height, MAX_READ // (width * BYTES_PER_PIXEL[one["type"]] * one["rgb"])))
            one.update(band_rows=rows, sha256=[], planes_all_zero=0)
            for i in range(one["planes"]):
                digest, zeros = hashlib.sha256(), True
                try:
                    for y in range(0, height, rows):
                        part = bytes(reader.openBytes(i, 0, y, width, min(rows, height - y)))
                        digest.update(part)
                        zeros = zeros and not part.strip(b"\0")
                    one["sha256"].append(digest.hexdigest())
                    one["planes_all_zero"] += zeros
                except Exception as err:
                    one["sha256"].append("ERROR " + error_text(err))
            out["series"].append(one)
    except Exception as err:
        out["error"] = error_text(err)
    finally:
        try:
            reader.close()
        except Exception:                                      # nothing is lost: the file was only read
            pass
    out["seconds"] = round(time.time() - start, 1)
    return out


def read(jar: str, out: str, paths: list, heap: str, part: str) -> int:
    m = re.fullmatch(r"(\d+)/(\d+)", part)
    if not m or not 1 <= int(m[1]) <= int(m[2]):
        raise wrong_use("--part is K/N with K from 1 to N")
    if not os.path.isfile(jar):
        raise wrong_use(f"no file {jar}")
    files = source_files(paths)[int(m[1]) - 1::int(m[2])]
    import jpype
    import jpype.imports  # noqa: F401  (makes `from loci...` work)
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from lmproc.bf import find_jvm
    jpype.startJVM(find_jvm(), f"-Xmx{heap}", "-Djava.awt.headless=true", classpath=[os.path.abspath(jar)])
    from loci.common import DebugTools
    DebugTools.setRootLevel("ERROR")
    from loci.formats import FormatTools
    this = {"bioformats": str(FormatTools.VERSION), "jar_sha256": hashlib.sha256(Path(jar).read_bytes()).hexdigest()}
    os.makedirs(out, exist_ok=True)
    kept = 0
    for name, path in files:
        target = os.path.join(out, name)
        if os.path.exists(target):
            there = json.loads(Path(target).read_text(encoding="utf8"))
            for key, value in this.items():
                if there.get(key, value) != value:
                    raise wrong_use(f"{target} is a result of another file of Bio-Formats ({key} {there[key]}, "
                                     f"not {value}): take one folder for each")
            kept += 1
            continue
        result = {**read_file(path), **this}
        with open(target + ".tmp", "w", encoding="utf8") as fh:
            json.dump(result, fh)
        os.replace(target + ".tmp", target)
        print(f"Bio-Formats {result['bioformats']}  {result['seconds']:7.1f} s  {name[:-5]}  "
              f"{result.get('error', '')[:150]}", flush=True)
    print(f"Bio-Formats {this['bioformats']}: {len(files)} file(s), {kept} of them read before")
    return 0


# ---------------------------------------------------------------- compare
def flat(xml: str) -> dict:
    """OME-XML as {path with the number of each element @ attribute: value}."""
    out = {}

    def walk(element, path):
        here = f"{path}/{element.tag.split('}')[-1]}"
        out.update({f"{here}@{k.split('}')[-1]}": v for k, v in element.attrib.items()})
        if (element.text or "").strip():
            out[here] = element.text.strip()
        count = collections.Counter()
        for child in element:
            tag = child.tag.split("}")[-1]
            walk(child, f"{here}[{count[tag]}]")
            count[tag] += 1

    walk(ET.fromstring(xml), "")
    return out


def differences(old: dict, new: dict) -> list:
    """[(what, how many, example of the old, example of the new)] for the results of one file."""
    rows = []

    def values(what, a, b, group=lambda k: ""):
        """The keys whose value differs, counted by group."""
        by = collections.defaultdict(list)
        for k in sorted(set(a) | set(b)):
            if a.get(k) != b.get(k):
                by[group(k)].append((a.get(k), b.get(k)))
        rows.extend((what + g, len(v), *v[0]) for g, v in by.items())

    for key in ("error", "format", "ome_xml_valid"):
        if old.get(key) != new.get(key):
            rows.append((key, 1, old.get(key), new.get(key)))
    used = [sorted(r.get("used_files") or []) for r in (old, new)]
    if used[0] != used[1]:
        rows.append(("used_files", 1, *used))
    if len(old["series"]) != len(new["series"]):
        rows.append(("number of series", 1, len(old["series"]), len(new["series"])))
    for s, (a, b) in enumerate(zip(old["series"], new["series"])):
        for key in a:
            if key not in ("sha256", "metadata") and a[key] != b.get(key):
                rows.append((f"series {s}: {key}", 1, a[key], b.get(key)))
        wrong = [(p, q) for p, q in zip(a["sha256"], b["sha256"]) if p != q]
        if wrong:
            rows.append((f"series {s}: PLANES (of {len(a['sha256'])})", len(wrong), *wrong[0]))
    if old.get("ome_xml") and new.get("ome_xml"):
        values("OME-XML ", flat(old["ome_xml"]), flat(new["ome_xml"]), lambda k: re.sub(r"\[\d+\]", "", k))
    if not (old.get("error") or new.get("error")):
        merged = [dict(r.get("global_metadata") or {}) for r in (old, new)]
        for whole, r in zip(merged, (old, new)):
            for s, series in enumerate(r["series"]):
                whole.update({f"series {s} {k}": v for k, v in series["metadata"].items()})
        kind = {k: "new key" if k not in merged[0] else "key that is gone" if k not in merged[1] else "other value"
                for k in set(merged[0]) | set(merged[1])}
        values("original metadata: ", merged[0], merged[1], kind.get)
    return rows


def compare(old_dir: str, new_dir: str, table: str | None) -> int:
    names = [{n for n in os.listdir(d) if n.endswith(".json")} for d in (old_dir, new_dir)]
    if not names[0] and not names[1]:                    # nothing against nothing is not "the same"
        raise wrong_use(f"no result (*.json) of `read` in {old_dir} and {new_dir}")
    alone = sorted(names[0] ^ names[1])
    total, kinds, out = collections.Counter(), collections.defaultdict(set), []
    releases = [set(), set()]
    for name in sorted(names[0] & names[1]):
        old, new = (json.loads(Path(d, name).read_text(encoding="utf8")) for d in (old_dir, new_dir))
        for found, x in zip(releases, (old, new)):
            found.add((x["bioformats"], x.get("jar_sha256", "")))
        fmt = new.get("format") or old.get("format") or os.path.splitext(name[:-5])[1]
        total["files"] += 1
        total["files that both can open"] += not (old.get("error") or new.get("error"))
        if not (old.get("error") or new.get("error")):
            total["series of these files"] += len(old["series"])
            total["planes of these files"] += sum(len(s["sha256"]) for s in old["series"])
            total["planes that both can read"] += sum(not p.startswith("ERROR") and not q.startswith("ERROR") for a, b in
                                                      zip(old["series"], new["series"]) for p, q in zip(a["sha256"], b["sha256"]))
        rows = differences(old, new)
        total["files with a difference"] += bool(rows)
        total["planes that differ"] += sum(n for what, n, _, _ in rows if "PLANES" in what)
        for what, n, a, b in rows:
            kinds[(fmt, re.sub(r"\d+", "N", what))].add(name)
            out.append((name[:-5], fmt, what, n, str(a)[:300], str(b)[:300]))
    for d, found in zip((old_dir, new_dir), releases):
        if len(found) > 1:
            raise wrong_use(f"{d} holds results of more than one file of Bio-Formats: {sorted(found)}")
    print("Bio-Formats " + " against ".join(next(iter(found))[0] if found else "?" for found in releases))
    if releases[0] == releases[1] and releases[0]:
        print("WARNING: both folders hold the results of one and the same Bio-Formats")
    for (fmt, what), files in sorted(kinds.items()):
        print(f"{len(files):4d} file(s)  {fmt}  {what}")
    print("; ".join(f"{k}: {v:,}" for k, v in total.items()))
    if alone:
        print(f"NOT COMPARED: {len(alone)} result(s) are in one folder only: {', '.join(alone[:5])}")
    if table:
        with open(table, "w", encoding="utf8", newline="") as fh:
            csv.writer(fh).writerows([("file", "format", "what", "how_many", "example_old", "example_new"), *out])
    return int(bool(out or alone))


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="step", required=True)
    p = sub.add_parser("read")
    p.add_argument("jar")
    p.add_argument("out")
    p.add_argument("files", nargs="+")
    p.add_argument("--heap", default="3g", help="memory for Java (default 3g)")
    p.add_argument("--part", default="1/1", help="K/N: only this part of the files")
    p = sub.add_parser("compare")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("--csv")
    a = ap.parse_args(argv)
    if a.step == "read":
        return read(a.jar, a.out, a.files, a.heap, a.part)
    for d in (a.old, a.new):
        if not os.path.isdir(d):
            raise wrong_use(f"no folder {d}")
    return compare(a.old, a.new, a.csv)


if __name__ == "__main__":
    sys.exit(main())
