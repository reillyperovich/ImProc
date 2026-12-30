# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_published_promises_inputs.py -- sentences of the public documents about SEmProc and vEmProc, held against inputs
that no other test gives them: other pixel types, names, letters, copies, and configurations with one slip.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (offline; made-up files of emproc.sem.synthetic and tests/emproc/vem/synth.py; no microscope file)
    TestPixelTypes        docs/emproc/sem/WORKFLOW.md, sections 2, 3 and 4: PNG of images with a colour table, histogram of other pixel types
    TestNamesAndCopies    docs/emproc/sem/WORKFLOW.md, section 1: names that mislead, copies of one file in several folders
    TestVendorText        README.md, SEmProc: vendor text with special letters and signs, in every encoding of a sidecar
    TestOneVoxel          docs/emproc/vem/WORKFLOW.md, section 3: an export that differs in one voxel, or lacks a part
    TestOneSlip           README.md: a configuration with one placeholder, one misspelt key or one wrong step name
    TestRecordAndTables   docs/PROVENANCE.md and README.md: tables with and without the record; which run made a file
How to run (repository root, environment-emproc.yml)
    python -m unittest discover -s tests/emproc -t . -p test_published_promises_inputs.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import collections
import contextlib
import copy
import csv
import hashlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import numpy as np
import tifffile
import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import provenance as pv  # noqa: E402


def load(name: str, path: Path):
    """Import a test helper by its file under a name of its own (tests/emproc/vem and tests/emproc/sem both hold a module synth)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


H = load("emproc_promises_sem_helpers", ROOT / "tests" / "emproc" / "sem" / "_helpers.py")
synth = H.synth
NO_SIZE = ("AP_IMAGE_PIXEL_SIZE", "AP_PIXEL_SIZE")          # without these keys no scale bar is drawn over the picture


def rows_of(path) -> list[dict]:
    """The rows of a CSV table; every cell is text, and an empty cell is ''."""
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


class Case(unittest.TestCase):
    """A temporary folder, a folder of the install id of its own, and the default settings of the record."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name).resolve()
        env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.tmp / "improc_config")})
        env.start()
        self.addCleanup(env.stop)
        for name in (pv.ENV_EMBED, pv.ENV_IDENTICAL_BYTES):
            os.environ.pop(name, None)
        self.src, self.work = self.tmp / "src", self.tmp / "work"
        self.src.mkdir()

    def sem(self, steps="all", work=None, sources=None, **sections) -> tuple[int, str]:
        """(exit code, what was printed) of the command line of SEmProc."""
        cfg = H.write_config(self.tmp / "sem.yaml", sources or [self.src], work or self.work, **sections)
        code, out, err = H.run_cli(["--config", str(cfg), "--steps", steps])
        return code, out + err

    def micrographs(self) -> dict:
        """File name of the source -> row of micrographs.csv."""
        return {Path(r["relpath"]).name: r for r in rows_of(self.work / "catalog" / "micrographs.csv")}


class VemCase(Case):
    """The same, with the generator of vEmProc inputs and the command line of vEmProc."""

    def setUp(self):
        super().setUp()
        try:
            self.synth = load("emproc_promises_vem_synth", ROOT / "tests" / "emproc" / "vem" / "synth.py")
            from emproc.vem import cli
        except ImportError as err:
            self.skipTest(f"emproc.vem not importable here ({err})")
        self.cli = cli

    def vem(self, data: dict, steps="all") -> tuple[int, str]:
        path = self.tmp / "vem.yaml"
        path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            code = self.cli.main(["--config", str(path), "--steps", steps])
        return code, said.getvalue()


class TestPixelTypes(Case):
    def test_an_image_with_a_colour_table_keeps_its_stored_values_in_the_png(self):
        """docs/emproc/sem/WORKFLOW.md, section 3: "`png/<id>__valid.png` = the valid rows at their stored grey levels. An 8- or
        16-bit frame keeps its values and bit depth". Images with a colour table (a grey one, a tinted one, a rainbow), and one with a
        data bar; an image stored as WhiteIsZero, whose picture would be the negative, gets none."""
        ramp = np.arange(256, dtype=np.uint16) * 257
        tables = {"grey": [ramp] * 3, "tinted": [ramp, ramp // 2, ramp // 4], "rainbow": [ramp, ramp // 2, np.roll(ramp, 60)]}
        tag, frames = synth.czsem_bytes(drop=NO_SIZE), {}
        for n, name in enumerate([*tables, "white_is_zero", "sixteen_bit"]):
            frame = synth.content(seed=n, dtype=np.uint16 if name == "sixteen_bit" else np.uint8)
            frame[0, :256] = np.arange(256)                                       # every entry of the table occurs
            frames[name] = synth.add_smartsem_zone(frame, 200, 40)                # 200 valid rows
            options = {"photometric": "miniswhite" if name == "white_is_zero" else "minisblack"}
            if name in tables:
                options = {"photometric": "palette", "colormap": np.stack(tables[name])}
            tifffile.imwrite(self.src / f"{name}.tif", frames[name], extratags=[(34118, 2, len(tag), tag, True)], metadata=None, **options)
        self.assertEqual(self.sem("catalog,convert,render")[0], 1)               # the negative
        ids = {Path(n).stem: r["id"] for n, r in self.micrographs().items()}
        self.assertEqual(set(ids), set(frames))
        pictures = self.work / "render" / "png"
        self.assertEqual({p.name for p in pictures.glob("*__valid.png")}, {f"{ids[n]}__valid.png" for n in frames if n != "white_is_zero"})
        for name in set(frames) - {"white_is_zero"}:
            with self.subTest(name), Image.open(pictures / f"{ids[name]}__valid.png") as im:
                self.assertNotIn(im.mode, ("P", "RGB"))
                got, want = np.asarray(im), frames[name][:200]
                self.assertEqual((got.shape, got.dtype.itemsize), (want.shape, want.dtype.itemsize))
                np.testing.assert_array_equal(got, want)

    def test_the_histogram_counts_every_value_of_the_valid_rows(self):
        """docs/emproc/sem/WORKFLOW.md, section 4: "On the valid rows (`emproc/sem/quality.py`): exact histogram
        (`analysis/<id>__hist.csv`)". The file is compared with a count of the source for images of whole numbers with and without a
        sign and of 32-bit floating-point numbers (many values between two whole numbers), and for one with a data bar."""
        base = synth.content(seed=3).astype(np.int64)
        frames = {"uint8 with a data bar": synth.add_smartsem_zone(synth.content(seed=1), 200, 40), "uint16": synth.content(seed=2, dtype=np.uint16),
                  "int16": (base * 200 - 20000).astype(np.int16), "int32": (base * 10 ** 7 - 10 ** 9).astype(np.int32),
                  "float32": (1000 + base / 2 ** 13).astype(np.float32), "small float32": (base * 1e-7 - 1e-5).astype(np.float32)}
        for name, frame in frames.items():
            synth.write_zeiss(self.src / f"{name}.tif", frame=frame)
        code, said = self.sem("catalog,convert,analyse")
        self.assertEqual(code, 0, said)
        for name, row in self.micrographs().items():
            frame = frames[Path(name).stem]
            with self.subTest(name):
                valid = frame[:200] if "bar" in name else frame
                self.assertEqual(row["valid_rows"], str(len(valid)))
                found = [(frame.dtype.type(r["value"]), int(r["count"])) for r in rows_of(self.work / "analyse" / "analysis" / f"{row['id']}__hist.csv")]
                self.assertEqual(len({v for v, _n in found}), len(found), "one value has two rows")
                self.assertEqual({v: n for v, n in found if n}, dict(collections.Counter(valid.ravel())))


class TestNamesAndCopies(Case):
    def test_a_name_that_misleads_changes_nothing(self):
        """docs/emproc/sem/WORKFLOW.md, section 1: "**Recognition by signature only** (never by file name)". Files of each kind under
        names that speak of another kind, with special letters, and a sidecar in UTF-8 that names its image with such letters. (The endings
        .tif, .tiff and .txt are kept, in large letters too.)"""
        image, hitachi = "Blüte µ 花 zeiss.tif", self.src / "hitachi"
        pair = synth.write_hitachi(hitachi, "x", seed=1)
        pair["image"].rename(hitachi / image)
        pair["sidecar"].unlink()
        synth.write_sidecar(hitachi / "notes on zeiss.TXT", synth.sidecar_text(image, {"SampleName": "Blüte 花"}), "utf-8")
        synth.write_zeiss(self.src / "SU8000_hitachi_raw.TIFF", frame=synth.content(seed=2))
        synth.write_zeiss(self.src / "photo of a cat.tif", frame=synth.content(seed=3))
        tifffile.imwrite(self.src / "SmartSEM CZ_SEM Zeiss.tif", synth.content(seed=4), photometric="minisblack", metadata=None)
        (self.src / "SemImageFile.txt").write_text("ImageName=SmartSEM CZ_SEM Zeiss.tif\n[SemImageFile]\nPixelSize=12.5\n", encoding="utf-8")
        code, said = self.sem("catalog")
        self.assertEqual(code, 0, said)
        kinds = {Path(r["relpath"]).name: r["kind"] for r in rows_of(self.work / "catalog" / "files.csv")}
        self.assertEqual(kinds, {image: "hitachi_image", "notes on zeiss.TXT": "hitachi_sidecar", "SU8000_hitachi_raw.TIFF": "zeiss_tiff",
                                 "photo of a cat.tif": "zeiss_tiff", "SmartSEM CZ_SEM Zeiss.tif": "tiff_other", "SemImageFile.txt": "other"})
        rows = self.micrographs()
        self.assertEqual({n: (r["vendor"], r["status"], r["pixel_size_x_nm"]) for n, r in rows.items()},
                         {image: ("hitachi", "ok", "12.5"), "SU8000_hitachi_raw.TIFF": ("zeiss", "ok", "12.5"), "photo of a cat.tif": ("zeiss", "ok", "12.5")})
        self.assertEqual(rows[image]["sample_id"], "Blüte 花")

    def test_copies_of_one_file_are_one_set(self):
        """docs/emproc/sem/WORKFLOW.md, section 1: "Byte-identical files form one set (`kind file` in `duplicates.csv`); the first by
        (source index, path) is the representative and the only row in `micrographs.csv`, whose `duplicate_of` lists the other copies
        (`;`-separated paths). Different files with identical pixels (pixel SHA-256) are listed as `kind pixels` sets but not merged."
        Copies in two source folders, under other names, each of a Hitachi image with a sidecar of its own that says something else."""
        first, second = self.tmp / "z first source", self.tmp / "a second source"      # the order of the names is not that of the sources
        one = synth.write_hitachi(first / "m", "b", seed=1)
        copies = [first / "m" / "b.tif", first / "n" / "a.tif", second / "0.tif"]
        for k, path in enumerate(copies[1:]):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(one["image"], path)
            synth.write_sidecar(path.with_suffix(".txt"), synth.sidecar_text(path.name, {"SampleName": f"label of copy {k}"}))
        zeiss = [first / "z.tif", second / "y.tif"]
        synth.write_zeiss(zeiss[0], frame=synth.content(seed=2))
        shutil.copyfile(zeiss[0], zeiss[1])
        other = synth.write_zeiss(second / "x.tif", frame=synth.content(seed=2), tag=synth.czsem_bytes({"SV_USER_TEXT": "edited"}))      # same pixels
        near = synth.content(seed=2)
        near[5, 5] ^= 1
        alone = synth.write_zeiss(second / "w.tif", frame=near)
        code, said = self.sem("catalog,convert", sources=[first, second])
        self.assertEqual(code, 0, said)

        def same(a, b):
            self.assertEqual([os.path.normcase(x) for x in a], [os.path.normcase(str(x)) for x in b])
        rows = rows_of(self.work / "catalog" / "micrographs.csv")
        same(sorted(r["file"] for r in rows), sorted(map(str, (copies[0], zeiss[0], other, alone))))
        by_file = {Path(r["file"]).name: r for r in rows}
        same(by_file["b.tif"]["duplicate_of"].split(";"), copies[1:])
        same(by_file["z.tif"]["duplicate_of"].split(";"), zeiss[1:])
        self.assertEqual((by_file["x.tif"]["duplicate_of"], by_file["w.tif"]["duplicate_of"]), ("", ""))
        self.assertEqual(by_file["b.tif"]["sample_id"], "synthetic sample")              # the sidecar of the representative
        sets = collections.defaultdict(list)
        for r in rows_of(self.work / "catalog" / "duplicates.csv"):
            sets[r["kind"], r["set_id"]].append(r)
        files = [v for (kind, _set), v in sets.items() if kind == "file"]
        self.assertEqual(sorted(len(v) for v in files), [2, 3])
        for v in files:
            want = copies if len(v) == 3 else zeiss
            same(sorted(r["file"] for r in v), sorted(map(str, want)))
            same([r["file"] for r in v if r["role"] == "representative"], want[:1])
            self.assertEqual(sorted(r["role"] for r in v), ["duplicate"] * (len(v) - 1) + ["representative"])
            self.assertEqual({r["sha256"] for r in v}, {hashlib.sha256(Path(v[0]["file"]).read_bytes()).hexdigest()})
        pixels = [v for (kind, _set), v in sets.items() if kind == "pixels"]
        self.assertEqual(len(pixels), 1)
        same(sorted(r["file"] for r in pixels[0]), sorted(map(str, (zeiss[0], other))))
        self.assertEqual({r["status"] for r in rows_of(self.work / "convert" / "conversion.csv")}, {"ok"})
        self.assertEqual({p.name for p in (self.work / "convert" / "tif").iterdir()}, {f"{r['id']}.ome.tif" for r in rows})      # one each


class TestVendorText(Case):
    # signs that XML or CSV gives a meaning, letters of several scripts, and a text that looks like a character reference
    ODD = {"a": "a < b & c > d \"quoted\" 'single' ]]> --", "b": "x = 1, y = 2; z : 3", "c": "&#181; &amp; %20 \\n", "d": "",
           "e": "long " * 2000 + "end"}

    def entries(self, path: Path) -> tuple[list, tuple]:
        """[(key, text)] of the vendor annotation of an OME-TIFF, read without the program, and its pixel size with the unit."""
        with tifffile.TiffFile(path) as tif:
            root = ET.fromstring(tif.ome_metadata)
        ns = {"o": root.tag[1:].split("}")[0]}
        size = root.find(".//o:Pixels", ns)
        found = [a for a in root.iterfind(".//o:MapAnnotation", ns) if a.get("Namespace") == "emproc.sem/vendor-metadata"]
        self.assertEqual(len(found), 1)
        return [(m.get("K"), m.text or "") for m in found[0].iterfind(".//o:M", ns)], (size.get("PhysicalSizeX"), size.get("PhysicalSizeXUnit"))

    def test_every_key_with_its_text_is_in_the_ome_tiff(self):
        """README.md, SEmProc: "Zeiss SmartSEM and Hitachi SU micrographs to lossless OME-TIFF with pixel size and every vendor key", and
        docs/emproc/sem/WORKFLOW.md, section 2: "every vendor key as `<M K="key">label = value</M>`". Every key and its whole text is
        compared, and not only the number of keys: signs, empty and long texts, and the letters that each encoding can hold."""
        extra = [(f"SV_ODD_{k.upper()}", f"Odd {k}", v) for k, v in self.ODD.items()] + [("SV_ODD_F", "Größe", "5 µm ± 3° “Blüte”")]
        synth.write_zeiss(self.src / "z.tif", frame=synth.content(seed=9), tag=synth.czsem_bytes(extra=extra))
        want = {"z.tif": [(f"_unnamed_{i:02d}", v) for i, v in enumerate(synth.UNNAMED)]
                + [(key.lower(), f"{label} = {value.lstrip(': ').strip()}") for key, label, value in synth.ZEISS_ENTRIES + extra]}
        names = {"utf-16": "Blüte 花 μ 🌿", "utf-8": "Blüte 花 μ 🌿", "utf-8-sig": "Цветок μ", "cp1252": "Größe ± µ “x”"}
        for n, (encoding, letters) in enumerate(names.items()):
            name = f"{encoding}.tif"
            pair = synth.write_hitachi(self.src, encoding, seed=n)
            texts = {"SampleName": letters, "FOV": "4.00 µm", "Comment": self.ODD["a"], "Condition": self.ODD["b"], "UserName": self.ODD["c"],
                     "Media": self.ODD["e"]}
            synth.write_sidecar(pair["sidecar"], synth.sidecar_text(name, texts), encoding)
            want[name] = [(k, texts.get(k, name if k == "ImageName" else v)) for k, v in synth.HITACHI_KEYS]
        code, said = self.sem("catalog,convert")
        self.assertEqual(code, 0, said)
        rows = self.micrographs()
        self.assertEqual(set(rows), set(want))
        for name, row in rows.items():
            with self.subTest(name):
                out = self.work / "convert" / "tif" / f"{row['id']}.ome.tif"
                got, size = self.entries(out)
                self.assertEqual(got, want[name])
                self.assertEqual((float(size[0]), size[1]), (0.0125, "µm"))
                np.testing.assert_array_equal(tifffile.imread(out), tifffile.imread(self.src / name))


class TestOneVoxel(VemCase):
    def test_an_export_that_differs_in_one_voxel_or_lacks_a_slice(self):
        """docs/emproc/vem/WORKFLOW.md, section 3: "`export-compare`: compares decoded objects with an export made inside Dragonfly by
        `macros/emproc/dragonfly_export_session.py`, object by object and voxel for voxel", and "any voxel difference, fails it". One voxel of
        one object after the other is changed, then its last slice or its last column is taken away: this object differs, and no other one."""
        dataset = self.synth.write_dataset(self.tmp)
        data = self.synth.config_dict(dataset, self.work, export=True)
        self.assertEqual(self.vem(data, "session-read")[0], 0)
        export = self.synth.as_dragonfly(self.work / "session_read" / "export_synthetic")
        files = {r["title"]: export / r["output_file"] for r in rows_of(export / "export_manifest.csv")}
        self.assertEqual(set(files), {"image 1", "class_b ROI", "labels 1", "frame 1"})

        def compare() -> tuple:
            code, said = self.vem(data, "export-compare")
            rows = {r["title"]: r for r in rows_of(self.work / "export_compare" / "reader_vs_export_dragonfly_export.csv")}
            self.assertNotIn("identical", {r["result"] for t, r in rows.items() if t not in files})      # objects that were not exported
            return code, {t: rows[t]["result"] for t in files}, {t: rows[t]["voxels_different"] for t in files}, said
        code, result, _n, said = compare()
        self.assertEqual((code, set(result.values())), (0, {"identical"}), said)

        def one_voxel(a):
            a = a.copy()
            a[tuple(n // 3 for n in a.shape)] ^= 1
            return a
        changes = {"one voxel": one_voxel, "no last slice": lambda a: a[:-1], "no last column": lambda a: a[..., :-1]}
        for title, path in files.items():
            whole, array = path.read_bytes(), tifffile.imread(path)
            for change, fn in changes.items():
                if change == "no last slice" and array.ndim == 2:                 # the frame is one slice
                    continue
                with self.subTest(title=title, change=change):
                    tifffile.imwrite(path, fn(array), photometric="minisblack")
                    code, result, different, said = compare()
                    self.assertEqual(code, 1, said)
                    self.assertEqual({t for t, r in result.items() if r != "identical"}, {title})
                    if change == "one voxel":
                        self.assertEqual(different[title], "1")
            path.write_bytes(whole)
        self.assertEqual(compare()[0], 0)


class TestOneSlip(VemCase):
    """README.md: "A configuration with an unfilled `<placeholder>`, an unknown key or an unknown step name is refused before anything starts."
    A whole and right configuration with every key gets one slip, at each place in turn."""
    NAMES = "compare_roi_to_label"                 # its keys are titles of the session, not keys of the program

    @classmethod
    def places(cls, node, path=()):
        """(path, whether it is a mapping) of every value, also of those in lists."""
        for key, value in node.items() if isinstance(node, dict) else enumerate(node):
            here = path + (key,)
            yield here, isinstance(value, dict)
            if isinstance(value, (dict, list)):
                yield from cls.places(value, here)

    @staticmethod
    def parent(data, path):
        for key in path[:-1]:
            data = data[key]
        return data

    def check(self, whole: dict, run):
        """Every slip but those in --steps; returns the function that checks one run."""
        def refused(data, steps, what):
            with self.subTest(what):
                code, said = run(data, steps)
                self.assertEqual(code, 2, said)
                self.assertIn("error: ", said)
                self.assertNotIn("=== step", said)
                self.assertFalse(self.work.exists(), "something was written")
        n = 0
        for path, is_map in list(self.places(whole)):
            if not is_map:
                data = copy.deepcopy(whole)
                self.parent(data, path)[path[-1]] = "<fill this in>"
                refused(data, "all", ("placeholder", *path))
                n += 1
            if isinstance(path[-1], str) and self.NAMES not in path[:-1]:
                data = copy.deepcopy(whole)
                at = self.parent(data, path)
                at[path[-1] + "s"] = at[path[-1]]                                # beside the right key, so that nothing is missing
                refused(data, "all", ("misspelt", *path))
                n += 1
        self.assertGreater(n, 25)
        return refused

    def test_semproc(self):
        """README.md: "A configuration with an unfilled `<placeholder>`, an unknown key or an unknown step name is refused before anything
        starts." SEmProc: every key of its template."""
        synth.write_zeiss(self.src / "a.tif")
        whole = yaml.safe_load((ROOT / "config" / "emproc" / "sem" / "pipeline.example.yaml").read_text(encoding="utf-8"))
        whole.update(sources=[str(self.src)], work_dir=str(self.work), exclude_globs=["*.tmp"])

        def run(data, steps):
            path = self.tmp / "sem.yaml"
            path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
            code, out, err = H.run_cli(["--config", str(path), "--steps", steps])
            return code, out + err
        refused = self.check(whole, run)
        for steps in ("catalog,convrt", "catalog,report,al", "catalog;convert"):
            refused(whole, steps, ("steps", steps))
        self.assertEqual(run(whole, "catalog")[0], 0)                            # without a slip it runs

    def test_vemproc(self):
        """README.md: "A configuration with an unfilled `<placeholder>`, an unknown key or an unknown step name is refused before anything
        starts." vEmProc: every key that the program knows, in a run of all steps."""
        from emproc.vem.config import SESSION_KEYS, STEP_KEYS
        whole = self.synth.config_dict(self.synth.write_dataset(self.tmp), self.work, export=True)
        some = {"inventory_csv": str(self.tmp / "inventory.csv"), "macro_file": str(self.tmp / "macro.py"), "crosscheck": False, "regime_step": 0.15,
                "controls": "enforce", "tag": "t"}
        for section, keys in {"session": SESSION_KEYS, **STEP_KEYS}.items():
            for key in {**keys["required"], **keys["optional"]}:
                if key not in whole[section]:
                    whole[section][key] = some[key]
        refused = self.check(whole, self.vem)
        for steps in ("inventory,mcr", "inventory,sesion-read", "inventory;mrc"):
            refused(whole, steps, ("steps", steps))
        self.assertEqual(self.vem(whole, "inventory")[0], 0)                     # without a slip it runs


class TestRecordAndTables(VemCase):
    def tables(self, work: Path) -> dict:
        """Path below work -> bytes of every table. `out_sha256` is the hash of an OME-TIFF, which holds the record: it is left out."""
        found = {p.relative_to(work).as_posix(): p.read_bytes() for p in sorted(work.rglob("*.csv"))}
        name = "convert/conversion.csv"
        if name in found:
            found[name] = [{k: v for k, v in r.items() if k != "out_sha256"} for r in rows_of(work / name)]
        return found

    def test_no_table_is_changed_by_the_record(self):
        """docs/PROVENANCE.md: "**Pixel data and table values are never modified.** Not one byte of an image array, not one number of a
        table." All steps of both programs with the record and without it (IMPROC_EMBED=0): the same tables, byte for byte. A table is also
        the same after the manifests are written as it was before."""
        H.build_tree(self.src)
        dataset = self.synth.write_dataset(self.tmp)
        real, before = pv.write_run_manifests, {}

        def note(roots, *a, **k):
            for root in map(Path, roots):
                before.update({p: p.read_bytes() for p in root.rglob("*.csv")})
            return real(roots, *a, **k)
        got = {}
        for embed in ("1", "0"):
            os.environ[pv.ENV_EMBED] = embed
            works = self.tmp / "sem" / "work", self.tmp / "vem" / "work"
            with mock.patch.object(pv, "write_run_manifests", note):
                self.assertEqual(self.sem(work=works[0])[0], 0)
                self.vem(self.synth.config_dict(dataset, works[1], export=True))
            self.assertEqual({p: p.read_bytes() for w in works for p in w.rglob("*.csv")}, before)
            pictures = sorted((works[0] / "render" / "png").glob("*.png"))
            self.assertEqual({pv.read_png(p) is not None for p in pictures}, {embed == "1"})      # the switch did what it says
            got[embed] = {w.parent.name: self.tables(w) for w in works}
            for w in works:                                                      # the second run has the same paths
                shutil.rmtree(w)
            before.clear()
        self.assertGreater(len(got["1"]["sem"]), 12)
        self.assertGreater(len(got["1"]["vem"]), 20)
        for arm in ("sem", "vem"):
            self.assertEqual(set(got["1"][arm]), set(got["0"][arm]))
            self.assertEqual([n for n, t in got["1"][arm].items() if t != got["0"][arm][n]], [], arm)

    def manifests(self, work: Path) -> dict:
        return {p.parent: json.loads(p.read_text(encoding="utf-8")) for p in sorted(work.rglob(pv.MANIFEST_NAME)) if "_superseded" not in p.parts}

    def test_a_file_leads_to_the_run_and_the_settings_that_made_it(self):
        """README.md: "listing each output file with its SHA-256 alongside the tool version and a hash of the settings used, so a figure or
        table can be traced back to the run that produced it as long as it is the file that ImProc wrote: a program that crops, saves or
        converts it drops the record". Runs of both programs that differ in one setting of the analysis; then a picture is saved again by another
        program, and a number of a table is changed."""
        from improc import __version__
        from improc import cli as improc_cli
        synth.write_zeiss(self.src / "a.tif", frame=synth.content(seed=1))
        dataset, runs = self.synth.write_dataset(self.tmp), {}

        def vem(max_objects):
            data = self.synth.config_dict(dataset, self.work)
            data["morpho"]["max_objects"] = max_objects
            code, said = self.vem(data, "morpho")
            self.assertEqual(code, 0, said)

        def sem(max_px):
            code, said = self.sem(render={"max_px": max_px})
            self.assertEqual(code, 0, said)
        for arm, step, settings in (("sem", sem, (2048, 128, 2048)), ("vem", vem, (10, 0, 10))):
            for n, value in enumerate(settings):
                step(value)
                kept = self.tmp / f"kept {arm} {n}"
                shutil.move(str(self.work), str(kept))                           # the same folder in the configuration of each run
                runs[arm, n] = self.manifests(kept)
                for folder, manifest in runs[arm, n].items():
                    listed = {e["path"]: e["sha256"] for e in manifest["files"]}
                    there = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*")
                             if p.is_file() and p.name != pv.MANIFEST_NAME}
                    self.assertEqual(listed, there)                              # every file, and none that is not there
                    self.assertEqual(manifest["record"]["version"], __version__)
            hashes = [{m["run"]["settings_sha256"] for m in runs[arm, n].values()} for n in range(3)]
            self.assertEqual([len(x) for x in hashes], [1, 1, 1])
            self.assertNotEqual(hashes[0], hashes[1], arm)                       # one setting differs
            self.assertEqual(hashes[0], hashes[2], arm)
        run_ids = {key: {m["run"]["run_id"] for m in found.values()} for key, found in runs.items()}
        self.assertEqual(len(set.union(*run_ids.values())), 6)
        for n in range(3):                                                       # a picture found alone names its run
            for picture in (self.tmp / f"kept sem {n}").rglob("*.png"):
                self.assertEqual({pv.read_png(picture)["run_id"]}, run_ids["sem", n])

        def verify(folder) -> tuple[int, str]:
            said = io.StringIO()
            with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                code = improc_cli.main(["verify", str(folder)])
            return code, said.getvalue()
        changed = [("sem", next((self.tmp / "kept sem 0").rglob("*__valid.png"))), ("vem", next((self.tmp / "kept vem 0").rglob("morphometrics.csv")))]
        for arm, path in changed:
            folder = self.tmp / f"kept {arm} 0"
            self.assertEqual(verify(folder)[0], 0)
            if path.suffix == ".png":
                with Image.open(path) as im:
                    pixels = im.copy()
                Image.fromarray(np.asarray(pixels)).save(path)                   # as an image program saves it: the same pixels, no record
                self.assertIsNone(pv.read_png(path))
            else:
                text = path.read_text(encoding="utf-8")
                path.write_text(text.replace("1", "2", 1), encoding="utf-8", newline="")
            code, said = verify(folder)
            self.assertEqual(code, 1, said)
            self.assertIn(path.name, said)


if __name__ == "__main__":
    unittest.main()
