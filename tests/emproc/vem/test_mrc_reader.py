# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of the MRC reader's byte order and voxel modes, the optional cross-check with a second reader,
and the setting session_read.controls (changed after 1.1.0, planned as 1.2.0).

Purpose
    * Byte order: the same volume written little-endian and big-endian, with and without the machine
      stamp, gives the same header values and the same voxels; a header that is plausible in neither
      order is refused with a message naming the stamp. 1.1.0 read every header as little-endian.
    * Voxel modes: modes 0, 1, 2 and 6 are read in both orders; modes 3, 12 and an unknown mode are
      refused with a message naming the mode, and make the step `mrc` return 1. A truncated file is
      still reported as incomplete.
    * Cross-check: crosscheck_mrc compares the header fields and a SHA-256 of the voxels with a second
      reader. Here the second reader is a stand-in with the interface of the library mrcfile that
      parses the file on its own (numpy record dtype), so the comparison logic is tested offline;
      the test against the real library is skipped where mrcfile is not installed. Without the
      library the step records the cross-check as "not run" and keeps its exit code.
    * session_read.controls: a session whose image record holds x and y swapped passes every hard
      check and fails the layout controls: exit code 1 under `enforce` (the default), 0 under
      `report` (the behaviour of 1.1.0). Any other value is refused by the configuration check.
Inputs
    MRC files of 5 x 4 x 3 voxels and a synthetic session, written by the tests (no microscope data).
How to run
    python -m unittest discover -s tests/emproc -t .
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
import pandas as pd
from scipy import ndimage as ndi

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import synth  # noqa: E402
from emproc.vem import mrc  # noqa: E402
from emproc.vem.config import Config, ConfigError  # noqa: E402
from emproc.vem.steps import NOT_DECIDED, load_step, session_read  # noqa: E402

SHAPE = (3, 4, 5)                      # (nz, ny, nx); nx != ny
VOXEL_NM = (1.5, 2.0, 2.5)             # x, y, z
STAMP = {"<": b"\x44\x44\x00\x00", ">": b"\x11\x11\x00\x00"}
TYPE_OF_MODE = {0: "u1", 1: "i2", 2: "f4", 6: "u2", 12: "f2", 3: "i2", 7: "u1"}   # 3: complex, two i2 per voxel


def volume(mode: int) -> np.ndarray:
    """Known voxel values for a mode, shape SHAPE (mode 3: one complex value = two int16 per voxel)."""
    n = int(np.prod(SHAPE))
    k = np.arange(n * (2 if mode == 3 else 1))
    values = {0: k % 251, 1: k * 37 - 400, 2: k * 0.25 - 3.0, 6: (k * 700) % 65535, 12: k * 0.5,
              3: k - 7, 7: k % 13}[mode]
    shape = SHAPE + ((2,) if mode == 3 else ())
    return values.astype(TYPE_OF_MODE[mode]).reshape(shape)


def mrc_bytes(mode: int, order: str = "<", machine_stamp: bytes | None = None, map_stamp: bool = True,
              nx: int | None = None, cut: int = 0) -> bytes:
    """An MRC file written byte by byte in byte order `order`; machine_stamp None = the stamp of that order."""
    nz, ny, nx0 = SHAPE
    nx = nx0 if nx is None else nx
    h = bytearray(1024)
    struct.pack_into(order + "4i", h, 0, nx, ny, nz, mode)
    struct.pack_into(order + "3i", h, 28, nx0, ny, nz)                        # grid sampling
    struct.pack_into(order + "3f", h, 40, *(n * v * 10 for n, v in zip((nx0, ny, nz), VOXEL_NM)))   # cell, Angstrom
    struct.pack_into(order + "3i", h, 64, 1, 2, 3)                            # axis order
    struct.pack_into(order + "i", h, 108, 20140)                              # MRC2014 version
    if map_stamp:
        h[208:212] = b"MAP "
    h[212:216] = STAMP[order] if machine_stamp is None else machine_stamp
    vol = volume(mode)
    data = bytes(h) + vol.astype(vol.dtype.newbyteorder(order)).tobytes()
    return data[: len(data) - cut] if cut else data


def run_quiet(fn, *args):
    """Call a step function with its printed report captured; return (result, console)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = fn(*args)
    return result, buf.getvalue()


class StandInReader:
    """Stand-in for the library mrcfile: the interface crosscheck_mrc uses (mmap -> header, voxel_size, data).

    It parses the file on its own with a numpy record dtype, takes the byte order from the machine
    stamp (little-endian when the stamp is not 0x11, as mrcfile does in permissive mode) and reads
    mode 0 as signed 8-bit, as mrcfile does. `alter` makes it differ: "nz" adds one slice to the
    header, "voxel" changes one voxel."""

    def __init__(self, alter: str | None = None):
        self.alter = alter
        self.opened = []

    def mmap(self, path, mode="r", permissive=False):
        assert mode == "r" and permissive
        self.opened.append(str(path))
        raw = Path(path).read_bytes()
        o = ">" if raw[212] == 0x11 else "<"
        dt = np.dtype({"names": ["nx", "ny", "nz", "mode", "mx", "my", "mz", "cx", "cy", "cz", "nsymbt"],
                       "formats": [o + "i4"] * 7 + [o + "f4"] * 3 + [o + "i4"],
                       "offsets": [0, 4, 8, 12, 28, 32, 36, 40, 44, 48, 92], "itemsize": 1024})
        rec = np.frombuffer(raw[:1024], dtype=dt)[0]
        head = SimpleNamespace(**{k: int(rec[k]) for k in ("nx", "ny", "nz", "mode", "nsymbt")}, dtype=dt)
        size = SimpleNamespace(x=float(rec["cx"]) / int(rec["mx"]), y=float(rec["cy"]) / int(rec["my"]),
                               z=float(rec["cz"]) / int(rec["mz"]))
        code = {0: "i1", 1: "i2", 2: "f4", 6: "u2"}[head.mode]
        data = np.frombuffer(raw[1024 + head.nsymbt:], dtype=o + code).reshape(head.nz, head.ny, head.nx).copy()
        if self.alter == "nz":
            head.nz += 1
        if self.alter == "voxel":
            data[1, 2, 3] += 1
        return contextlib.nullcontext(SimpleNamespace(header=head, voxel_size=size, data=data))


class ByteOrder(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="vemproc_mrc_"))          # rule: nothing is deleted

    def write(self, name: str, data: bytes) -> Path:
        path = self.dir / name
        path.write_bytes(data)
        return path

    def test_both_byte_orders_give_the_same_header_and_voxels(self):
        cases = {"le.mrc": ("<", None, "little", "machine stamp"),
                 "be.mrc": (">", None, "big", "machine stamp"),
                 "le_blank.mrc": ("<", b"\0\0\0\0", "little", "machine stamp blank"),
                 "be_blank.mrc": (">", b"\0\0\0\0", "big", "machine stamp blank")}
        for mode in (0, 1, 2, 6):
            hashes = set()
            for name, (order, stamp, expect, source) in cases.items():
                with self.subTest(mode=mode, file=name):
                    path = self.write(f"m{mode}_{name}", mrc_bytes(mode, order, stamp))
                    hd = mrc.read_mrc_header(path)
                    self.assertEqual((hd["nx"], hd["ny"], hd["nz"], hd["mode"]), (5, 4, 3, mode))
                    self.assertEqual((hd["voxel_x_nm"], hd["voxel_y_nm"], hd["voxel_z_nm"]), VOXEL_NM)
                    self.assertEqual(hd["byte_order"], expect)
                    self.assertTrue(hd["byte_order_source"].startswith(source), hd["byte_order_source"])
                    self.assertTrue(hd["complete"] and hd["mode_supported"])
                    vol = mrc.open_mrc(path)
                    self.assertEqual(vol.shape, SHAPE)
                    np.testing.assert_array_equal(np.asarray(vol), volume(mode))
                    hashes.add(mrc.voxel_sha256(path))
            self.assertEqual(len(hashes), 1, f"mode {mode}: the voxel hash depends on the byte order")

    def test_big_endian_header_is_not_read_as_little_endian(self):
        # 1.1.0 unpacked this header as little-endian: nx would have been 83,886,080
        hd = mrc.read_mrc_header(self.write("be.mrc", mrc_bytes(0, ">")))
        self.assertEqual((hd["nx"], hd["byte_order"]), (5, "big"))

    def test_unrecognised_stamp_and_implausible_header_is_refused(self):
        path = self.write("bad.mrc", mrc_bytes(0, "<", machine_stamp=b"\x99\x99\0\0", nx=0))
        with self.assertRaisesRegex(ValueError, r"byte order unknown: the machine stamp is not recognised \(99 99 00 00\)"):
            mrc.read_mrc_header(path)

    def test_unrecognised_stamp_with_plausible_header_names_the_stamp(self):
        hd = mrc.read_mrc_header(self.write("odd.mrc", mrc_bytes(2, ">", machine_stamp=b"\x99\x99\0\0")))
        self.assertEqual(hd["byte_order"], "big")
        self.assertIn("not recognised (99 99 00 00)", hd["byte_order_source"])
        self.assertEqual(hd["machine_stamp"], "99 99 00 00")

    def test_truncated_big_endian_file(self):
        path = self.write("cut.mrc", mrc_bytes(1, ">", b"\0\0\0\0", cut=7))
        hd = mrc.read_mrc_header(path)
        self.assertEqual((hd["byte_order"], hd["complete"], hd["expected_bytes"] - hd["actual_bytes"]), ("big", False, 7))
        with self.assertRaisesRegex(ValueError, "truncated"):
            mrc.open_mrc(path)


class VoxelModes(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="vemproc_mrc_"))

    def test_modes_not_read_are_refused_with_the_mode_named(self):
        for mode, words, complete in [(12, "16-bit float", True), (3, "complex signed 16-bit", True),
                                      (7, "unknown mode", None)]:
            with self.subTest(mode=mode):
                path = self.dir / f"mode{mode}.mrc"
                path.write_bytes(mrc_bytes(mode, ">"))
                hd = mrc.read_mrc_header(path)
                self.assertFalse(hd["mode_supported"])
                self.assertEqual(hd["complete"], complete)          # size known for MRC2014 modes, not for mode 7
                with self.assertRaisesRegex(ValueError, rf"MRC voxel mode {mode} \({words}.*modes read: 0 "):
                    mrc.open_mrc(path)
                with self.assertRaisesRegex(ValueError, rf"expected 8-bit MRC \(mode 0\), got mode {mode}"):
                    mrc.open_mrc_uint8(path)

    def test_step_fails_on_a_mode_not_read_and_reads_the_others(self):
        files = {"le_mode0.mrc": mrc_bytes(0, "<"), "be_mode2.mrc": mrc_bytes(2, ">"),
                 "be_mode6_blank.mrc": mrc_bytes(6, ">", b"\0\0\0\0"), "mode12.mrc": mrc_bytes(12, "<")}
        code, console, hd = run_mrc_step(self.dir, files)
        self.assertEqual(code, 1, console)
        self.assertIn("FAILED: 1 MRC file(s) with a voxel mode that is not read", console)
        self.assertIn("voxel mode 12 (16-bit float (not read))", console)
        self.assertNotIn("incomplete or with an unreadable header", console)
        self.assertEqual(hd.loc["be_mode2.mrc", "byte_order"], "big")
        self.assertEqual(hd.loc["be_mode6_blank.mrc", "byte_order"], "big")
        self.assertEqual(bool(hd.loc["mode12.mrc", "mode_supported"]), False)
        self.assertTrue(hd.drop("mode12.mrc").mode_supported.astype(bool).all())
        self.assertTrue(hd.complete.astype(bool).all())

    def test_step_passes_on_supported_modes_in_both_orders(self):
        files = {f"m{m}_{n}.mrc": mrc_bytes(m, o) for m in (0, 1, 2, 6) for n, o in (("le", "<"), ("be", ">"))}
        code, console, hd = run_mrc_step(self.dir, files)
        self.assertEqual(code, 0, console)
        self.assertEqual(sorted(hd.byte_order.unique()), ["big", "little"])


def run_mrc_step(base: Path, files: dict, **section) -> tuple[int, str, pd.DataFrame]:
    """Write `files` into a source folder, run inventory and mrc; return (code, console, header table by file)."""
    src, work = base / "source", base / "work"
    src.mkdir()
    for name, data in files.items():
        (src / name).write_bytes(data)
    cfg = Config({"work_dir": str(work), "inventory": {"roots": [str(src)]}, "mrc": dict(section)})
    cfg.check_step("mrc")
    assert run_quiet(load_step("inventory").run, cfg)[0] == 0
    code, console = run_quiet(load_step("mrc").run, cfg)
    hd = pd.read_csv(work / "mrc" / "mrc_headers.csv")
    hd["file"] = hd.path.map(lambda p: Path(p).name)
    return code, console, hd.set_index("file")


class CrossCheck(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="vemproc_mrc_"))
        self.files = {"le_mode0.mrc": mrc_bytes(0, "<"), "be_mode1.mrc": mrc_bytes(1, ">"),
                      "le_mode2_blank.mrc": mrc_bytes(2, "<", b"\0\0\0\0", map_stamp=False),
                      "be_mode6.mrc": mrc_bytes(6, ">"), "cut.mrc": mrc_bytes(0, "<", cut=3)}

    def table(self) -> pd.DataFrame:
        cc = pd.read_csv(self.dir / "work" / "mrc" / "mrc_crosscheck.csv")
        cc["file"] = cc.path.map(lambda p: Path(p).name)
        return cc

    def test_agreeing_reader(self):
        stand_in = StandInReader()
        with mock.patch.object(mrc, "second_reader", return_value=stand_in):
            code, console, _hd = run_mrc_step(self.dir, self.files, crosscheck=True)
        self.assertEqual(code, 1, console)                           # cut.mrc is incomplete: the 1.1.0 failure
        self.assertIn("FAILED: 1 MRC file(s) incomplete", console)
        self.assertNotIn("second reader differs", console)
        cc = self.table()
        self.assertEqual(sorted(Path(p).name for p in stand_in.opened), sorted(set(self.files) - {"cut.mrc"}))
        compared = cc[cc.file != "cut.mrc"]
        self.assertEqual(set(compared.result), {"agree"})
        self.assertEqual(len(compared), 4 * 10)                     # ten fields per file
        self.assertEqual(list(cc[cc.file == "cut.mrc"].result), ["not compared"])
        sha = compared[compared.field == "voxel_sha256"].set_index("file")
        self.assertEqual(sha.loc["le_mode0.mrc", "improc"], mrc.array_sha256(volume(0)))

    def test_a_stack_of_volumes_is_named(self):
        """Known issue 471: space group 401 and 2 slices per volume: the depth is that of 2 slices, not of all sections."""
        def with_group(group: int, mz: int) -> bytes:
            data = bytearray(mrc_bytes(0))
            struct.pack_into("<i", data, 88, group)
            struct.pack_into("<i", data, 36, mz)
            data[208:212] = b"MAP "
            return bytes(data)

        nz = SHAPE[0]
        code, console, hd = run_mrc_step(self.dir, {"stack.mrc": with_group(401, 2), "one.mrc": with_group(401, nz), "volume.mrc": with_group(1, 2)})
        self.assertEqual(code, 0, console)
        named = {n for n, t in hd.voxel_size_note.fillna("").items() if "stack of volumes" in t}
        self.assertEqual(named, {"stack.mrc"}, console)
        self.assertIn(f"{nz} sections are {nz / 2:g} volumes of 2 slices", hd.voxel_size_note["stack.mrc"])

    def test_a_size_that_is_no_size_is_no_difference(self):
        """A header with -10 Angstrom per voxel (a public file has it): the size is left empty and named; the second reader gives the
        stored -1 nm. Both read the same header, so the step must not say that they differ. A real size against none does differ."""
        def with_x(cell_x: float) -> bytes:
            data = bytearray(mrc_bytes(0))
            struct.pack_into("<f", data, 40, cell_x)
            return bytes(data)

        nx = SHAPE[2]
        with mock.patch.object(mrc, "second_reader", return_value=StandInReader()):
            code, console, hd = run_mrc_step(self.dir, {"minus.mrc": with_x(-10.0 * nx), "zero.mrc": with_x(0.0)}, crosscheck=True)
        self.assertEqual(code, 0, console)
        self.assertTrue(hd.voxel_x_nm.isna().all())
        self.assertIn("no voxel size stored for X", hd.voxel_size_note["minus.mrc"])
        cc = self.table()
        self.assertEqual(set(cc.result), {"agree"}, cc.to_string())
        self.assertEqual(float(cc[(cc.file == "minus.mrc") & (cc.field == "voxel_x_nm")].second_reader.iloc[0]), -1.0)

        class OtherSize(StandInReader):
            def mmap(self, *args, **kwargs):
                opened = super().mmap(*args, **kwargs)
                opened.enter_result.voxel_size.x = 10.0
                return opened
        path = self.dir / "one.mrc"
        path.write_bytes(with_x(0.0))
        rows = {r["field"]: r["result"] for r in mrc.crosscheck_mrc(path, OtherSize())}
        self.assertEqual(rows["voxel_x_nm"], "DIFFER")

    def test_differing_reader_fails_the_step(self):
        for alter, field in (("nz", "nz"), ("voxel", "voxel_sha256")):
            with self.subTest(alter=alter):
                base = Path(tempfile.mkdtemp(prefix="vemproc_mrc_"))
                files = {k: v for k, v in self.files.items() if k != "cut.mrc"}
                with mock.patch.object(mrc, "second_reader", return_value=StandInReader(alter)):
                    code, console, _hd = run_mrc_step(base, files, crosscheck=True)
                self.assertEqual(code, 1, console)
                self.assertIn("FAILED: the second reader differs on 4 MRC file(s)", console)
                cc = pd.read_csv(base / "work" / "mrc" / "mrc_crosscheck.csv")
                self.assertEqual(set(cc[cc.result == "DIFFER"].field), {field})

    def test_reader_that_cannot_open_a_file_fails_the_step(self):
        class Refusing:
            def mmap(self, path, mode="r", permissive=False):
                raise ValueError("cannot read this file")
        with mock.patch.object(mrc, "second_reader", return_value=Refusing()):
            code, console, _hd = run_mrc_step(self.dir, {"a.mrc": mrc_bytes(0)}, crosscheck=True)
        self.assertEqual(code, 1, console)
        cc = self.table()
        self.assertEqual(list(cc.result), ["ERROR"])
        self.assertIn("cannot read this file", cc.second_reader[0])

    def test_without_the_library_the_cross_check_is_not_run(self):
        files = {k: v for k, v in self.files.items() if k != "cut.mrc"}
        with mock.patch.object(mrc, "second_reader", return_value=None):
            code, console, _hd = run_mrc_step(self.dir, files, crosscheck=True)
        self.assertEqual(code, 0, console)
        self.assertIn("cross-check NOT RUN: the library mrcfile is not installed", console)
        cc = self.table()
        self.assertEqual(list(cc.result), ["not run"] * 4)

    def test_cross_check_is_off_by_default(self):
        code, console, _hd = run_mrc_step(self.dir, {"a.mrc": mrc_bytes(0)})
        self.assertEqual(code, 0, console)
        self.assertFalse((self.dir / "work" / "mrc" / "mrc_crosscheck.csv").exists())

    def test_the_sign_of_8_bit_voxels_is_named_as_not_checked(self):
        """The two readers return different numbers above 127 and the bytes are compared: the row must say so (since 1.4.1)."""
        with mock.patch.object(mrc, "second_reader", return_value=StandInReader()):
            run_mrc_step(self.dir, {k: v for k, v in self.files.items() if k != "cut.mrc"}, crosscheck=True)
        cc = self.table().fillna("")
        note = cc[cc.field == "voxel_sha256"].set_index("file").note
        self.assertIn("whether they are signed is not checked", note["le_mode0.mrc"])
        self.assertNotIn("signed", note["be_mode1.mrc"])

    def test_cross_check_of_an_earlier_run_is_moved_aside(self):
        """Without crosscheck: true the table describes the volumes as they were then: not beside new headers (since 1.4.1)."""
        with mock.patch.object(mrc, "second_reader", return_value=StandInReader()):
            run_mrc_step(self.dir, {"a.mrc": mrc_bytes(0)}, crosscheck=True)
        out = self.dir / "work" / "mrc"
        old = (out / "mrc_crosscheck.csv").read_bytes()
        cfg = Config({"work_dir": str(self.dir / "work"), "mrc": {}})
        code, console = run_quiet(load_step("mrc").run, cfg)
        self.assertEqual(code, 0, console)
        self.assertFalse((out / "mrc_crosscheck.csv").exists())
        moved = list((out / "_superseded").glob("*__mrc_crosscheck.csv"))
        self.assertEqual([p.read_bytes() for p in moved], [old])
        self.assertIn("does not belong to these headers", console)
        self.assertEqual(run_quiet(load_step("mrc").run, cfg)[0], 0)              # nothing left to move

    def test_the_cross_check_that_was_moved_aside_is_not_missing(self):
        """python -m improc verify: the run that moved the table says so in its manifest, so nothing is lost."""
        from emproc.vem import cli as vem_cli
        from improc import cli as improc_cli
        data, work = self.dir / "data", self.dir / "work"
        data.mkdir()
        (data / "a.mrc").write_bytes(mrc_bytes(0))
        config = self.dir / "p.yaml"

        def runs(crosscheck):
            config.write_text(json.dumps({"work_dir": str(work), "inventory": {"roots": [str(data)]}, "mrc": {"crosscheck": crosscheck}}))
            code, console = run_quiet(vem_cli.main, ["--config", str(config), "--steps", "inventory,mrc"])
            self.assertEqual(code, 0, console)
            return run_quiet(improc_cli.main, ["verify", str(work)])
        with mock.patch.object(mrc, "second_reader", return_value=StandInReader()):
            self.assertEqual(runs(True)[0], 0)
            for _ in range(2):                                              # the run that moves it, and one after that
                code, text = runs(False)
                self.assertEqual(code, 0, text)
        table = next((work / "mrc" / "_superseded").glob("*__mrc_crosscheck.csv"))
        table.rename(work / "mrc" / "mrc_crosscheck.csv")
        self.assertEqual(run_quiet(improc_cli.main, ["verify", str(work)])[0], 0)
        (work / "mrc" / "mrc_headers.csv").unlink()                         # a table that is really gone is still missing
        self.assertEqual(run_quiet(improc_cli.main, ["verify", str(work)])[0], 1)

    def test_bytes_that_the_header_calls_signed_are_read_signed(self):
        for order in "<>":
            with self.subTest(order=order):
                raw = bytearray(mrc_bytes(0, order))
                raw[1024:1026] = b"\xc4\x05"                        # -60 and 5, or 196 and 5
                endian = {"<": "little", ">": "big"}[order]            # a file of its own each time: Windows writes to none that is still open
                path = self.dir / f"plain_{endian}.mrc"
                path.write_bytes(raw)
                self.assertEqual(mrc.open_mrc(path)[0, 0, :2].tolist(), [196, 5])
                struct.pack_into(order + "2i", raw, 152, 1146047817, 1)     # the stamp of IMOD and its flag "bytes are signed"
                path = self.dir / f"signed_{endian}.mrc"
                path.write_bytes(raw)
                self.assertEqual(mrc.open_mrc(path)[0, 0, :2].tolist(), [-60, 5])
                self.assertEqual(mrc.read_mrc_header(path)["voxel_mode"], "8-bit, signed (IMOD flag)")
                vol = mrc.open_mrc_uint8(path)                       # for truez: value + 128
                self.assertEqual((vol[0, 0, :2].tolist(), vol.shape, vol.dtype), ([68, 133], SHAPE, np.uint8))
                self.assertTrue(np.array_equal(vol[1:], (mrc.open_mrc(path)[1:].astype(int) + 128)))

    def test_a_minimum_below_zero_shows_signed_bytes(self):
        """Known issue 371. The library mrcfile writes signed bytes under mode 0, without the stamp of IMOD, and the statistics of the voxels."""
        signed = "8-bit, signed (the header gives a minimum below 0)"
        for i, (order, stats, imod, first) in enumerate((
                ("<", (-105, 94, 5.4), None, -60), (">", (-105, 94, 5.4), None, -60),
                ("<", (0, 255, 99.5), None, 196), ("<", (0, 0, 0), None, 196),                      # unsigned, or never filled in
                ("<", (0, -1, -2), None, 196), ("<", (-1, -2, -3), None, 196),                       # "not known" in MRC2014
                ("<", (-105, 255, 9), None, 196), ("<", (-1e9, 1e9, 0), None, 196), ("<", (-0.5, 94, 5), None, 196), ("<", (float("nan"),) * 3, None, 196),
                ("<", (-105, 94, 5.4), 0, 196))):                                                    # IMOD says that they are unsigned
            with self.subTest(order=order, stats=stats, imod=imod):
                raw = bytearray(mrc_bytes(0, order))
                raw[1024:1026] = b"\xc4\x05"
                struct.pack_into(order + "3f", raw, 76, *stats)
                if imod is not None:
                    struct.pack_into(order + "2i", raw, 152, 1146047817, imod)
                path = self.dir / f"minimum_{i}.mrc"
                path.write_bytes(raw)
                self.assertEqual(mrc.open_mrc(path)[0, 0, :2].tolist(), [first, 5])
                self.assertEqual(mrc.read_mrc_header(path)["voxel_mode"] == signed, first < 0)
                self.assertEqual(mrc.open_mrc_uint8(path)[0, 0, 0], 68 if first < 0 else 196)

    def test_statistics_that_are_not_those_of_the_voxels_do_not_make_them_signed(self):
        """Left-over or placeholder statistics below 0 in the header of unsigned voxels, in the first, the middle or the last slice."""
        one = int(np.prod(SHAPE[1:]))
        files = {}
        for name, stats, where in (("leftover", (-90, 120, 3), 0), ("middle", (-90, 120, 3), SHAPE[0] // 2), ("last", (-90, 120, 3), SHAPE[0] - 1),
                                   ("ones", (-1, -1, -1), 0), ("zeros", (-1, 0, 0), 0), ("type", (-128, 127, 0), 0)):
            raw = bytearray(mrc_bytes(0, "<"))
            raw[1024:] = bytes(len(raw) - 1024)
            raw[1024 + where * one] = 130                                           # -126 as a signed byte
            struct.pack_into("<3f", raw, 76, *stats)
            files[f"{name}.mrc"] = bytes(raw)
        code, console, table = run_mrc_step(self.dir, files)
        self.assertEqual(code, 0)
        self.assertEqual(set(table.voxel_mode), {mrc.UNFIT_MINIMUM})
        self.assertEqual(console.count("If the program that wrote it writes signed bytes"), len(files))
        for path in table.path:
            self.assertEqual(int(mrc.open_mrc(path)[:].max()), 130, path)

    def test_a_volume_whose_last_slices_were_never_copied_is_named(self):
        whole = mrc_bytes(1, ">")
        one = int(np.prod(SHAPE[1:])) * 2                                           # bytes of one slice
        code, console, table = run_mrc_step(self.dir, {"half.mrc": whole[:-2 * one] + bytes(2 * one), "whole.mrc": whole})
        self.assertEqual(code, 0)
        self.assertEqual({Path(p).name: n for p, n in zip(table.path, table.zero_slices_at_end)}, {"half.mrc": 2, "whole.mrc": 0})
        self.assertRegex(console, r"WARNING: .*half.mrc: the last 2 of 3 slices hold only zeros")
        self.assertNotRegex(console, r"whole.mrc: the last")

    def test_the_console_names_the_reason_of_a_refused_file(self):
        code, console, _table = run_mrc_step(self.dir, {"zeros.mrc": bytes(3000), "cut.mrc": self.files["cut.mrc"]})
        self.assertEqual(code, 1)
        self.assertRegex(console, "zeros.mrc: byte order unknown")
        self.assertRegex(console, r"cut.mrc: \d+ bytes, the header promises \d+")

    def test_folder_names_are_text(self):
        """A folder called 20260101 or NA was read back as a number or as a missing value (up to 1.4.0): TypeError."""
        for name in ("20260101", "001", "NA", "1e5"):
            with self.subTest(folder=name):
                src, work = self.dir / name / "source", self.dir / name / "work"
                (src / name).mkdir(parents=True)
                (src / name / "v.mrc").write_bytes(mrc_bytes(0))
                cfg = Config({"work_dir": str(work), "inventory": {"roots": [str(src)]}, "mrc": {}})
                self.assertEqual(run_quiet(load_step("inventory").run, cfg)[0], 0)
                code, console = run_quiet(load_step("mrc").run, cfg)
                self.assertEqual(code, 0, console)
                self.assertEqual(pd.read_csv(work / "mrc" / "mrc_headers.csv").path.tolist(), [str(src / name / "v.mrc")])

    def test_setting_must_be_true_or_false(self):
        cfg = Config({"work_dir": str(self.dir / "work"), "mrc": {"crosscheck": "yes"}})
        with self.assertRaisesRegex(ConfigError, "'mrc.crosscheck' must be true or false"):
            cfg.check_step("mrc")


@unittest.skipUnless(importlib.util.find_spec("mrcfile"),
                     "mrcfile is not installed: it is a new dependency that waits for the maintainer's yes")
class CrossCheckWithTheLibrary(unittest.TestCase):
    """The real comparison with mrcfile, on stamped files of both byte orders and the four modes read."""

    def test_library_agrees(self):
        import mrcfile
        base = Path(tempfile.mkdtemp(prefix="vemproc_mrc_"))
        for mode in (0, 1, 2, 6):
            for order in "<>":
                with self.subTest(mode=mode, order=order):
                    path = base / f"m{mode}_{'le' if order == '<' else 'be'}.mrc"
                    path.write_bytes(mrc_bytes(mode, order))
                    rows = mrc.crosscheck_mrc(path, mrcfile)
                    self.assertEqual({r["result"] for r in rows}, {"agree"}, rows)


class SessionReadControls(unittest.TestCase):
    """A layout error that only the controls see: exit code 1 under enforce, 0 under report."""

    @classmethod
    def setUpClass(cls):
        cls.base = Path(tempfile.mkdtemp(prefix="vemproc_controls_"))
        synth.write_session(cls.base / "swapped.ORSSession", corrupt="image_layout")

    def run_step(self, name: str, **section) -> tuple[int, str, pd.DataFrame]:
        work = self.base / f"work_{name}"
        cfg = Config({"work_dir": str(work), "session": {"path": str(self.base / "swapped.ORSSession"), "tag": "t"},
                      "session_read": {"label_controls": 2, **section}})
        cfg.check_step("session_read")
        code, console = run_quiet(session_read.run, cfg)
        return code, console, pd.read_csv(work / "session_read" / "reader_validation_t.csv")

    def check_table(self, checks: pd.DataFrame) -> None:
        hard, control = checks[checks.kind == "hard"], checks[checks.kind == "control"]
        self.assertTrue(hard.passed.all(), hard[~hard.passed].to_string())          # the decoding itself is sound
        self.assertFalse(control.passed.all(), control.to_string())                 # the layout is not

    def test_failed_control_under_enforce_gives_exit_code_1(self):
        for name, section in (("default", {}), ("enforce", {"controls": "enforce"})):
            with self.subTest(setting=name):
                code, console, checks = self.run_step(name, **section)
                self.check_table(checks)
                self.assertEqual(code, 1, console)
                self.assertIn("layout control(s) failed (session_read.controls: enforce", console)

    def test_failed_control_under_report_keeps_exit_code_0(self):
        code, console, checks = self.run_step("report", controls="report")
        self.check_table(checks)
        self.assertEqual(code, 0, console)
        self.assertIn("reported only (session_read.controls: report)", console)

    def regions(self, name: str, contrast: float, exchanged: bool = False, seed: int = 0, scale: int = 1, cells: int = 3) -> tuple[int, str, pd.DataFrame]:
        """One run on a textured image with round regions of radius 10 x scale, whose grey values are `contrast` standard deviations above it."""
        rng = np.random.default_rng(seed)
        ny, nx, r = 100 * scale, 140 * scale, 10 * scale
        z, y, x = np.mgrid[:12, :ny, :nx]
        grey = ndi.gaussian_filter(rng.normal(size=z.shape), (0, 1.5, 1.5))
        grey /= grey.std()
        texture = grey
        masks = [(z - 6) ** 2 * 9 * scale ** 2 + (y - rng.integers(r + 1, ny - r - 1)) ** 2 + (x - rng.integers(r + 1, nx - r - 1)) ** 2 <= r * r for _ in range(cells)]
        for m in masks:
            grey = np.where(m, texture + contrast, grey)
        if exchanged:                                      # as a reader would see them that takes x for y
            masks = [m.transpose(0, 2, 1).reshape(m.shape) for m in masks]
        path = synth.write_objects(self.base / f"{name}.ORSSession", channels=[("day 0", np.clip(120 + 25 * grey, 0, 255).astype(np.uint8))],
                                   rois=[(f"cell {i}", m) for i, m in enumerate(masks)])
        cfg = Config({"work_dir": str(self.base / f"work_{name}"), "session": {"path": str(path), "tag": "t"}, "session_read": {}})
        code, console = run_quiet(session_read.run, cfg)
        table = pd.read_csv(self.base / f"work_{name}" / "session_read" / "reader_validation_t.csv")
        return code, console, table[table.check.str.contains("ROI")]

    def test_regions_without_a_grey_level_of_their_own_fail_no_right_session(self):
        """Known issue 507: 0.05 standard deviations were taken for more than chance, whatever the size of the region and the texture."""
        for seed in range(12):
            with self.subTest(seed=seed):
                code, console, rows = self.regions(f"none_{seed}", 0.0, seed=seed)
                self.assertEqual((code, rows.check.str.contains("ROI 'cell").sum()), (0, 3), console)
                rows = rows[rows.check.str.contains("ROI '|ROIs together")]
                self.assertTrue(rows.note.str.contains("in image 'day 0'").all(), rows.note.tolist())

    def test_exchanged_regions_that_stand_out_still_fail(self):
        for seed in range(6):
            for contrast in (0.6, 3.0):
                with self.subTest(seed=seed, contrast=contrast):
                    self.assertEqual(self.regions(f"wrong_{seed}", contrast, exchanged=True, seed=seed)[0], 1)
                    self.assertEqual(self.regions(f"right_{seed}", contrast, seed=seed)[0], 0)

    def edges(self, name, image, rois=(), multis=(), exchanged=False):
        """Exit code and layout controls of a session with these uint8 arrays."""
        turn = (lambda m: np.ascontiguousarray(m.transpose(0, 2, 1)).reshape(m.shape)) if exchanged else (lambda m: m)
        path = synth.write_objects(self.base / f"{name}.ORSSession", channels=[("em", np.clip(image, 1, 255).astype(np.uint8))],
                                   rois=[(n, turn(m)) for n, m in rois], multis=[(n, turn(m), t) for n, m, t in multis])
        code, console = run_quiet(session_read.run, Config({"work_dir": str(self.base / name), "session": {"path": str(path), "tag": "t"}, "session_read": {}}))
        return code, console

    def test_an_edge_shading_or_scan_lines_fail_no_right_session(self):
        """Known issue 541: with x and y exchanged a row becomes a column, and lies on the bright edge."""
        z, y, x = np.mgrid[:4, :150, :200]
        for seed in range(4):
            rng = np.random.default_rng(seed)
            tissue = ndi.gaussian_filter(rng.normal(size=z.shape), (1, 3, 3))
            tissue = 128 + 20 * tissue / tissue.std() + rng.normal(0, 6, z.shape)
            cells = [(f"cell {i}", (y - cy) ** 2 + (x - cx) ** 2 <= 400) for i, (cy, cx) in enumerate([(75, 100), (60, 45), (90, 150)])]
            standing_out = tissue + 40 * np.any([m for _n, m in cells], axis=0)
            low = [(f"v{i}", (y - 145) ** 2 + (x - rng.integers(6, 175)) ** 2 <= 16) for i in range(20)]
            wall = np.where(y < 75, 1, 2).astype(np.uint8)
            lines = 128 + rng.normal(0, 20, z.shape) + rng.normal(0, 10, (4, 150, 1))
            for name, image, more in (("resin", np.where(x >= 184, 235, tissue), dict(rois=[("layer", y >= 140)])),
                                      ("padding", np.where(x >= 190, 1, tissue), dict(rois=[("layer", y >= 140)])),
                                      ("many", np.where(x >= 186, 235, tissue + 20 * np.any([m for _n, m in cells], axis=0)), dict(rois=cells + low)),
                                      ("shading", tissue + 40 * x / 200, dict(multis=[("L", wall, {1: "a", 2: "b"})])),
                                      ("lines", lines, {})):
                with self.subTest(seed=seed, name=name):
                    code, console = self.edges(f"{name}_{seed}", image, **more)
                    self.assertIn(code, (0, NOT_DECIDED), console)
            code, console = self.edges(f"told_{seed}", np.where(x >= 184, 235, tissue), rois=[("layer", y >= 140)])
            self.assertIn("WARNING: no layout control of a region or label image was decisive", console)      # known issue 544
            code, console = self.edges(f"decided_{seed}", standing_out, rois=cells)
            self.assertNotIn("was decisive", console)
            for name, more in (("wrong_layer", dict(rois=[("layer", y >= 75)])), ("wrong_labels", dict(multis=[("L", wall, {1: "a", 2: "b"})]))):
                with self.subTest(seed=seed, name=name):                       # known issue 545: a layer across the image has no grey value left without the rows
                    code, console = self.edges(f"{name}_{seed}", tissue + 40 * (y >= 75), exchanged=True, **more)
                    self.assertEqual(code, 1, console)
                    self.assertIn("it falls into strips", console)
                    self.assertEqual(self.edges(f"{name}_{seed}_right", tissue + 40 * (y >= 75), **more)[0], 0)
            for name, image in (("wrong", standing_out), ("wrong_resin", np.where(x >= 184, 235, standing_out))):
                with self.subTest(seed=seed, name=name):
                    self.assertEqual(self.edges(f"{name}_{seed}", image, rois=cells, exchanged=True)[0], 1)

    def test_the_borders_of_a_right_region_never_speak_for_the_wrong_order(self):
        for ny, nx in ((60, 90), (150, 200), (100, 400), (300, 200), (400, 50)):
            y, x = np.mgrid[:ny, :nx]
            for name, m in dict(layer=y > ny // 3, column=x > nx // 3, box=(abs(y - ny / 2) < 9) & (abs(x - nx / 2) < 7), disc=(y - ny / 2) ** 2 + (x - nx / 2) ** 2 < 150,
                                line=y == 7, wavy=y > ny / 2 + 6 * np.sin(x / 9), wedge=y * nx > x * ny).items():
                with self.subTest(shape=(ny, nx), name=name):
                    begin, end, _lab = synth.volume_to_runs(np.stack([m, m]).astype(np.uint8))
                    self.assertLess(session_read.shape_of_region((2, ny, nx), begin, end)[0], session_read.STRIPS)

    def test_the_second_look_takes_32_slices_at_most(self):
        z, y, x = np.mgrid[:70, :60, :90]
        image = np.where(x >= 82, 235, 120 + np.random.default_rng(0).normal(0, 9, z.shape))
        seen, real = [], session_read.Levelled.__getitem__
        with mock.patch.object(session_read.Levelled, "__getitem__", lambda self, k: seen.append(k) or real(self, k)):
            code, console = self.edges("deep", image, rois=[("layer", y >= 56)], multis=[("L", np.where(y < 30, 1, 2).astype(np.uint8), {1: "a", 2: "b"})])
        self.assertEqual(code, 0, console)
        self.assertTrue(seen)
        self.assertLessEqual(len(seen), 32 * 9)

    def test_exchanged_regions_in_an_image_of_more_than_256_columns_fail(self):
        """The limit is calculated on a reduced image: a first version gave a larger one, and hardly any wrong order failed."""
        for exchanged in (True, False):
            self.assertEqual(self.regions("large", 2.0, exchanged=exchanged, scale=3)[0], int(exchanged))
        rng = np.random.default_rng(3)
        image = ndi.gaussian_filter(rng.normal(size=(2, 300, 520)), (0, 6, 6))
        z, y, x = np.mgrid[:2, :520, :300]                                  # laid out with x and y exchanged
        begin, end, _label = synth.volume_to_runs(((y - 200) ** 2 + (x - 90) ** 2 <= 900).astype(np.uint8))
        full, reduced = (session_read.chance_contrast(image, begin, end, side=side) for side in (520, 128))
        self.assertLess(abs(reduced / full - 1), 0.1)

    def test_one_of_many_like_cells_is_judged_with_the_others(self):
        """Exchanged, one of many like cells stands out no more than any other place does; all of them together do."""
        found = 0
        for seed in range(6):
            found += self.regions(f"many_wrong_{seed}", 2.0, exchanged=True, seed=seed, cells=25)[0]
            code, console, rows = self.regions(f"many_right_{seed}", 2.0, seed=seed, cells=25)
            self.assertEqual(code, 0, console)
        self.assertEqual(found, 6)

    def test_other_values_are_refused(self):
        cfg = Config({"work_dir": str(self.base / "work_x"), "session": {"path": "s.ORSSession"},
                      "session_read": {"controls": "warn"}})
        with self.assertRaisesRegex(ConfigError, "'session_read.controls' must be one of: enforce, report"):
            cfg.check_step("session_read")


if __name__ == "__main__":
    unittest.main()
