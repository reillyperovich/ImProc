# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_provenance.py -- acceptance tests of the disclosed provenance record (improc.provenance).

Covered (offline, synthetic data, standard library + numpy, tifffile, Pillow, matplotlib; pypdf for PDF)
    * byte identity of pixel data: the pixel ARRAY read back from an OME-TIFF, a plain TIFF and PNGs (Pillow
      and matplotlib) is identical with embedding on and off (array SHA-256, not file SHA-256); the PNG keeps
      every original chunk byte for byte; a PDF keeps its original bytes as a prefix; the switch
      (IMPROC_EMBED / embedding_disabled) gives files byte-identical to a plain write;
    * round trip: the record reads back from PNG (iTXt), OME-TIFF (OME MapAnnotation) and PDF (document
      information and XMP); the OME-XML still parses, keeps its structure, and passes emproc.sem's OME
      structure check when that arm is installed;
    * install id: random UUID4; two install folders give different ids; the same folder is stable within a
      process and across processes; `python -m improc provenance --reset --yes` changes it; --reset without
      "yes" does not;
    * install id is not derived from host name, user name or MAC address: the functions that return them are
      patched to raise, so any later derivation from them FAILS this test; the id is version 4; no
      hostname, user name or MAC hex appears in the id, its file or the variable fields of the record;
    * the manifest lists every file the run wrote (CSV and JSON included), each SHA-256 matches a fresh
      hash, unchanged files are not listed, paths are relative and no absolute path is written; a previous
      manifest is kept in _superseded/;
    * concurrency: 8 processes and 16 threads creating the install id at the same time end with one id;
    * no network: the module source imports no network library and works with sockets disabled;
    * end to end (emproc env): `python -m emproc.vem` writes one manifest per step folder and nothing else
      at the work_dir root.
How to run (repository root; either environment)
    python -m unittest discover -s tests/improc -t . -v
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import errno
import getpass
import hashlib
import io
import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import provenance as pv  # noqa: E402

try:
    import tifffile
except ImportError:                                  # pragma: no cover
    tifffile = None
try:
    from PIL import Image
except ImportError:                                  # pragma: no cover
    Image = None
try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except ImportError:
    HAVE_PYPDF = False


def array_sha(a) -> str:
    a = np.ascontiguousarray(a)
    return hashlib.sha256(str(a.dtype).encode() + str(a.shape).encode() + a.tobytes()).hexdigest()


def sub_env(cfg_dir) -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env[pv.ENV_CONFIG_DIR] = str(cfg_dir)
    return env


class IsolatedConfig(unittest.TestCase):
    """Every test uses its own install folder (IMPROC_CONFIG_DIR) and a fresh cache."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.cfg = self.dir / "cfg"
        self._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.cfg)})
        self._env.start()
        os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)            # the default mode, whatever the shell has set
        pv._install_cache.clear()
        pv.set_embedding(None)

    def tearDown(self):
        self._env.stop()
        pv._install_cache.clear()
        pv.set_embedding(None)
        self.tmp.cleanup()


# ------------------------------------------------------------------------------------------------
@unittest.skipUnless(tifffile is not None and Image is not None, "tifffile and Pillow needed")
class TestPixelIdentity(IsolatedConfig):
    def ome_tiff(self, path):
        img = (np.arange(3 * 2 * 40 * 56) * 37 % 65521).astype(np.uint16).reshape(3, 2, 40, 56)
        tifffile.imwrite(path, img, ome=True, metadata={"axes": "ZCYX", "PhysicalSizeX": 0.1, "PhysicalSizeY": 0.1},
                         compression="zlib")
        return img

    def test_ome_tiff_array_identical_on_and_off(self):
        on, off = self.dir / "on.ome.tif", self.dir / "off.ome.tif"
        img = self.ome_tiff(on)
        self.ome_tiff(off)
        self.assertEqual(pv.embed_tiff(on, "lmproc", "convert"), "embedded")
        with pv.embedding_disabled():
            self.assertEqual(pv.embed_tiff(off, "lmproc", "convert"), "disabled")
        with tifffile.TiffFile(on) as a, tifffile.TiffFile(off) as b:
            self.assertTrue(a.is_ome and b.is_ome)
            self.assertEqual(len(a.pages), len(b.pages))
            self.assertEqual(a.series[0].shape, b.series[0].shape)
            self.assertEqual(array_sha(a.asarray()), array_sha(b.asarray()))
            self.assertEqual(array_sha(a.asarray()), array_sha(img))
            for pa, pb in zip(a.pages, b.pages):              # every plane, not only the stack
                self.assertEqual(array_sha(pa.asarray()), array_sha(pb.asarray()))
        self.assertIsNotNone(pv.read_tiff(on))
        self.assertIsNone(pv.read_tiff(off))

    def test_ome_xml_written_before_pixels_array_identical(self):
        """The lmproc.convert path: the record is added to the OME-XML before the planes are written."""
        img = (np.arange(64 * 64) % 4093).astype(np.uint16).reshape(64, 64)
        xml = ('<?xml version="1.0" encoding="UTF-8"?><OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">'
               '<Image ID="Image:0" Name="x"><Pixels ID="Pixels:0" DimensionOrder="XYCZT" Type="uint16" SizeX="64" '
               'SizeY="64" SizeC="1" SizeZ="1" SizeT="1"><Channel ID="Channel:0:0" SamplesPerPixel="1"/>'
               '<TiffData IFD="0" PlaneCount="1"/></Pixels></Image></OME>').encode("utf-8")
        paths = {}
        for name, on in (("on", True), ("off", False)):
            pv.set_embedding(on)
            desc = pv.embed_ome_xml(xml, pv.record("lmproc", "convert"))
            paths[name] = self.dir / f"{name}.ome.tif"
            with tifffile.TiffWriter(paths[name], ome=False) as tw:
                tw.write(img, description=desc, metadata=None, compression="zlib", photometric="minisblack")
        pv.set_embedding(None)
        with tifffile.TiffFile(paths["on"]) as a, tifffile.TiffFile(paths["off"]) as b:
            self.assertEqual(array_sha(a.pages.first.asarray()), array_sha(b.pages.first.asarray()))
            self.assertEqual(array_sha(a.pages.first.asarray()), array_sha(img))
        self.assertEqual(pv.read_tiff(paths["on"])["step"], "convert")

    def test_plain_tiff_is_skipped_and_unchanged(self):
        p = self.dir / "plain.tif"
        tifffile.imwrite(p, np.ones((8, 8), np.uint8))
        before = p.read_bytes()
        self.assertEqual(pv.embed_tiff(p, "lmproc", "x"), "skipped")
        self.assertEqual(p.read_bytes(), before)

    def test_png_array_identical_and_chunks_kept(self):
        a = (np.arange(48 * 64 * 3) % 253).astype(np.uint8).reshape(48, 64, 3)
        on, off = self.dir / "on.png", self.dir / "off.png"
        for p in (on, off):
            Image.fromarray(a).save(p, compress_level=6)
        plain = off.read_bytes()
        self.assertEqual(pv.embed_png(on, "lmproc", "render"), "embedded")
        with pv.embedding_disabled():
            pv.embed_png(off, "lmproc", "render")
        self.assertEqual(off.read_bytes(), plain)                # switch off: byte-identical file
        with Image.open(on) as ia, Image.open(off) as ib:
            self.assertEqual(array_sha(np.asarray(ia)), array_sha(np.asarray(ib)))
            self.assertEqual(array_sha(np.asarray(ia)), array_sha(a))
        # every original chunk is present, byte for byte, in the original order
        orig = [(t, d) for t, d, _s, _e in pv._png_chunks(plain)]
        new = [(t, d) for t, d, _s, _e in pv._png_chunks(on.read_bytes()) if not (t == b"iTXt" and d.startswith(b"improc-provenance\0"))]
        self.assertEqual(orig, new)

    def test_matplotlib_png_array_identical(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(2, 2))
        ax.imshow(np.arange(100).reshape(10, 10))
        on, off = self.dir / "fig_on.png", self.dir / "fig_off.png"
        fig.savefig(on, dpi=50, metadata={"Author": "A"})
        fig.savefig(off, dpi=50, metadata={"Author": "A"})
        plt.close(fig)
        pv.embed_png(on, "lmproc", "analyse")
        with Image.open(on) as ia, Image.open(off) as ib:
            self.assertEqual(array_sha(np.asarray(ia)), array_sha(np.asarray(ib)))
            self.assertEqual(ia.info.get("Author"), "A")          # existing text kept


# ------------------------------------------------------------------------------------------------
class TestRoundTrip(IsolatedConfig):
    @unittest.skipUnless(Image is not None, "Pillow needed")
    def test_png(self):
        p = self.dir / "a.png"
        Image.fromarray(np.zeros((4, 4), np.uint8)).save(p)
        rec = pv.record("lmproc", "render")
        pv.embed_png(p, rec=rec)
        self.assertEqual(pv.read_png(p), rec)
        with Image.open(p) as im:                               # standard readers see it too
            self.assertEqual(json.loads(im.text[pv.PNG_KEYWORD]), rec)

    @unittest.skipUnless(tifffile is not None, "tifffile needed")
    def test_tiff(self):
        p = self.dir / "a.ome.tif"
        tifffile.imwrite(p, np.zeros((2, 8, 8), np.uint8), ome=True, metadata={"axes": "CYX"})
        rec = pv.record("vem", "export", conversion_id="0" * 64)    # the optional key round-trips too
        pv.embed_tiff(p, rec=rec)
        self.assertEqual(pv.read_tiff(p), rec)
        with tifffile.TiffFile(p) as tif:
            xml = tif.ome_metadata
        self.assertEqual(xml.count(pv.OME_ANNOTATION_ID), 2)    # annotation + its reference from Image
        self.assertIn(f'<AnnotationRef ID="{pv.OME_ANNOTATION_ID}"/></Image>', xml)

    def test_ome_xml_structure_variants(self):
        rec = pv.record("sem", "convert")
        ns = 'xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"'
        base = f'<OME {ns}><Image ID="Image:0"><Pixels ID="Pixels:0"/></Image>{{sa}}{{roi}}</OME>'
        for sa in ("", '<StructuredAnnotations><CommentAnnotation ID="Annotation:0"><Value>v</Value></CommentAnnotation></StructuredAnnotations>'):
            for roi in ("", '<ROI ID="ROI:0"><Union><Rectangle ID="Shape:0" X="0" Y="0" Width="1" Height="1"/></Union></ROI>'):
                out = pv.embed_ome_xml(base.format(sa=sa, roi=roi), rec)
                self.assertEqual(pv.read_ome_xml(out), rec)
                self.assertEqual(out.count("<StructuredAnnotations>"), 1)
                if roi:
                    self.assertLess(out.index("</StructuredAnnotations>"), out.index("<ROI"))
                if sa:
                    self.assertIn('<CommentAnnotation ID="Annotation:0">', out)
        # refused input comes back unchanged (and the refusal is logged)
        bad = "<OME><Image ID='Image:0'/></OME>"
        self.assertIs(pv.embed_ome_xml(bad, rec), bad)
        refused = base.format(sa="", roi="")
        self.assertEqual(pv.embed_ome_xml(refused, rec, validate=lambda x: False), refused)
        self.assertEqual(pv.EMBED_LOG[-1]["status"], "skipped")

    def test_sem_ome_writer_structure_check_accepts_record(self):
        try:
            from emproc.sem import ometiff
        except ImportError:
            self.skipTest("emproc.sem not importable in this environment")
        xml, _ = ometiff.build_ome_xml("x", (32, 48), "uint8", 0.01, 0.01, "SE",
                                       [("k", "v \u00b5m")], (20, 12), "")
        new = pv.embed_ome_xml(xml.encode("utf-8"), pv.record("sem", "convert"))
        self.assertNotEqual(new, xml.encode("utf-8"))
        self.assertEqual(ometiff.check_structure(new), [])
        self.assertEqual(pv.read_ome_xml(new)["arm"], "sem")

    @unittest.skipUnless(HAVE_PYPDF, "pypdf not installed in this environment")
    def test_pdf(self):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from pypdf import PdfReader
        p = self.dir / "a.pdf"
        fig, ax = plt.subplots()
        ax.plot([0, 1], [1, 0])
        fig.savefig(p, metadata={"Author": "Reilly J. Perovich", "Title": "t"})
        plt.close(fig)
        original = p.read_bytes()
        text0 = PdfReader(str(p)).pages[0].extract_text()
        rec = pv.record("lmproc", "analyse")
        self.assertEqual(pv.embed_pdf(p, rec=rec), "embedded")
        self.assertTrue(p.read_bytes().startswith(original))  # incremental: nothing rewritten
        self.assertEqual(pv.read_pdf(p), rec)
        xmp = pv.read_pdf_xmp(p)
        as_text = {k: "" if v is None else v for k, v in rec.items()}   # XMP holds text: null is written as empty
        self.assertEqual({k: xmp[k] for k in rec}, as_text)
        self.assertEqual(xmp["run_id"], pv.run_record()["run_id"])   # by default the file names its run (as 1.1.0)
        rd = PdfReader(str(p))
        self.assertEqual(rd.metadata.get("/Author"), "Reilly J. Perovich")   # existing keys kept
        self.assertEqual(len(rd.pages), 1)
        self.assertEqual(rd.pages[0].extract_text(), text0)
        self.assertEqual(pv.embed_pdf(p, rec=rec), "skipped")   # a second call never stacks records
        # with identical bytes (IMPROC_IDENTICAL_BYTES=1) neither the document information nor the XMP holds a run key
        q = self.dir / "b.pdf"
        q.write_bytes(original)
        with mock.patch.dict(os.environ, {pv.ENV_IDENTICAL_BYTES: "1"}):
            same = pv.record("lmproc", "analyse")
        self.assertEqual(pv.embed_pdf(q, rec=same), "embedded")
        self.assertEqual(pv.read_pdf(q), same)
        self.assertFalse(set(pv.RUN_KEYS) & set(pv.read_pdf_xmp(q)))

    def test_record_keys_and_values(self):
        """Schema improc-provenance/2: by default the embedded record ends with the run keys of run_record() (run
        id, install id, start time, configuration hash), as in 1.1.0; with identical bytes (IMPROC_IDENTICAL_BYTES=1)
        it holds only values that are the same in every run of one version, and the run keys are in the manifest
        only."""
        pv.start_run(b"x")
        rec = pv.record("lmproc", "render")
        self.assertEqual(tuple(rec), pv.RECORD_KEYS + pv.RUN_KEYS)
        self.assertEqual((rec["tool"], rec["author"], rec["orcid"], rec["license"], rec["schema"]),
                         ("ImProc", "Reilly J. Perovich", "0009-0002-2767-9060", "Apache-2.0", "improc-provenance/2"))
        self.assertEqual(rec["repository"], "https://github.com/reillyperovich/ImProc")
        self.assertEqual({k: rec[k] for k in pv.RUN_KEYS}, pv.run_record())
        self.assertEqual(tuple(pv.record("lmproc", "convert", conversion_id="c")),
                         pv.RECORD_KEYS + ("conversion_id",) + pv.RUN_KEYS)
        os.environ[pv.ENV_IDENTICAL_BYTES] = "1"
        same = pv.record("lmproc", "render")
        self.assertEqual(tuple(same), pv.RECORD_KEYS)
        self.assertEqual(same, {k: rec[k] for k in pv.RECORD_KEYS})
        run = pv.run_record()
        self.assertEqual(tuple(run), pv.RUN_KEYS)
        self.assertEqual(run["config_sha256"], hashlib.sha256(b"x").hexdigest())
        self.assertEqual(uuid.UUID(run["run_id"]).version, 4)
        self.assertRegex(run["created_utc"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00$")
        self.assertEqual(pv.run_record(config=b"y")["config_sha256"], hashlib.sha256(b"y").hexdigest())
        pv.start_run(None)
        self.assertIsNone(pv.run_record()["config_sha256"])
        self.assertEqual(pv.record("lmproc", "render"), same)          # another run: the same record
        self.assertEqual(tuple(pv.record("lmproc", "convert", conversion_id="c")),
                         pv.RECORD_KEYS + ("conversion_id",))

    def test_new_run_new_run_id(self):
        a = pv.start_run()["run_id"]
        b = pv.start_run()["run_id"]
        self.assertNotEqual(a, b)
        self.assertEqual(pv.run_record()["run_id"], b)


# ------------------------------------------------------------------------------------------------
class TestInstallId(IsolatedConfig):
    def test_two_dirs_differ_same_dir_stable(self):
        a1 = pv.install_id(self.dir / "one")
        b = pv.install_id(self.dir / "two")
        pv._install_cache.clear()
        a2 = pv.install_id(self.dir / "one")                    # re-read from disk
        self.assertNotEqual(a1, b)
        self.assertEqual(a1, a2)
        self.assertEqual((self.dir / "one" / "install_id").read_text(encoding="ascii"), a1 + "\n")

    def test_stable_across_processes(self):
        first = pv.install_id()
        out = subprocess.run([sys.executable, "-c", "from improc import provenance as p; print(p.install_id())"],
                             capture_output=True, text=True, env=sub_env(self.cfg), cwd=str(ROOT), timeout=120)
        self.assertEqual(out.stdout.strip(), first, out.stderr)

    def test_cli_reset_changes_id_and_needs_yes(self):
        first = pv.install_id()
        cmd = [sys.executable, "-m", "improc", "provenance"]
        no = subprocess.run(cmd + ["--reset"], input="no\n", capture_output=True, text=True,
                            env=sub_env(self.cfg), cwd=str(ROOT), timeout=120)
        self.assertEqual(no.returncode, 1, no.stderr)
        pv._install_cache.clear()
        self.assertEqual(pv.install_id(), first)
        yes = subprocess.run(cmd + ["--reset"], input="yes\n", capture_output=True, text=True,
                             env=sub_env(self.cfg), cwd=str(ROOT), timeout=120)
        self.assertEqual(yes.returncode, 0, yes.stderr)
        pv._install_cache.clear()
        second = pv.install_id()
        self.assertNotEqual(second, first)
        self.assertIn(second, yes.stdout)
        forced = subprocess.run(cmd + ["--reset", "--yes"], capture_output=True, text=True,
                                env=sub_env(self.cfg), cwd=str(ROOT), timeout=120)
        self.assertEqual(forced.returncode, 0, forced.stderr)
        pv._install_cache.clear()
        self.assertNotIn(pv.install_id(), (first, second))
        self.assertEqual(uuid.UUID(pv.install_id()).version, 4)

    def test_cli_show_and_explain(self):
        iid = pv.install_id()
        show = subprocess.run([sys.executable, "-m", "improc", "provenance", "--show"], capture_output=True,
                              text=True, env=sub_env(self.cfg), cwd=str(ROOT), timeout=120)
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertIn(iid, show.stdout)
        # the printed location never holds the absolute path (which would carry the account name)
        stored = [line for line in show.stdout.splitlines() if line.startswith("stored in")][0]
        self.assertNotIn(str(self.cfg), stored)
        self.assertIn("IMPROC_CONFIG_DIR", stored)
        self.assertTrue(stored.rstrip().endswith("install_id"), stored)
        exp = subprocess.run([sys.executable, "-m", "improc", "provenance", "--explain"], capture_output=True,
                             text=True, env=sub_env(self.cfg), cwd=str(ROOT), timeout=120)
        self.assertEqual(exp.returncode, 0, exp.stderr)
        for word in ("NOT recorded", "host name", "MAC address", "network", "install_id", "IMPROC_EMBED"):
            self.assertIn(word, exp.stdout)

    def test_explain_names_every_field_of_a_manifest(self):
        """Eight fields were not in --explain, although docs/PROVENANCE.md says that it prints every field."""
        out = self.dir / "out"
        out.mkdir()
        pv.start_run(b"x")
        pv.note_settings({"a": 1})
        pv.snapshot_roots([out], "lmproc", "render")
        (out / "a.csv").write_text("a", encoding="utf-8")
        pv.note_finished([out / "a.csv"])                                  # and the run is stopped
        pv.start_run(b"x")
        before = pv.snapshot_roots([out], "lmproc", "render")               # the next run writes its manifest
        docs = [json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))]
        (out / "b.csv").write_text("b", encoding="utf-8")
        pv.write_run_manifests([out], before, "lmproc", "render", status={out: {"render": "ok"}})
        docs.append(json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8")))
        self.assertIn("step_status", docs[1])                               # known issue 501: not in --explain
        self.assertTrue(docs[0]["stopped"])
        self.assertEqual(docs[0]["run"]["settings_sha256"], pv.config_sha256({"0": {"a": 1}}))
        self.assertNotIn("settings_sha256", docs[1]["run"])
        fields = {k for d in docs for block in (d, d["run"], d["record"], *d["files"]) for k in block}
        text = (ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8")
        for name in sorted(fields):
            self.assertRegex(pv.EXPLAIN, rf"\b{name}\b")
            self.assertRegex(text, rf"\b{name}\b")

    def test_the_hash_of_all_settings(self):
        """config_sha256 is that of one file; a setting changed in a file that it names left it as it was."""
        def of(*settings):
            pv.start_run(b"the same file")
            pv.note_settings(*settings)
            return pv.run_block()
        one, two, again_one = of({"a": 1}, lambda: {"p": 1.0}), of({"a": 1}, lambda: {"p": 50.0}), of({"a": 1}, lambda: {"p": 1.0})
        self.assertEqual(one["config_sha256"], two["config_sha256"])
        self.assertNotEqual(one["settings_sha256"], two["settings_sha256"])
        self.assertEqual(one["settings_sha256"], again_one["settings_sha256"])
        self.assertNotIn("settings_sha256", pv.record("lmproc", "render"))     # in the manifest only
        self.assertNotIn("settings_sha256", of(lambda: 1 / 0))                 # not read: no hash, and the run goes on

    def test_the_citation_is_the_one_of_the_documents(self):
        cff = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertIn(f"\ndoi: {pv.DOI}\n", cff)
        self.assertTrue(pv.CITATION.endswith(f"[Computer software]. Zenodo. https://doi.org/{pv.DOI}"), pv.CITATION)
        for name in ("README.md", "NOTICE"):
            words = " ".join((ROOT / name).read_text(encoding="utf-8").replace("*", "").replace("\n> ", " ").split())
            self.assertIn(f"Zenodo. https://doi.org/{pv.DOI}", words, name)

    def test_display_path_hides_the_account_folder(self):
        from improc.cli import display_path
        home = Path.home()
        blank = {pv.ENV_CONFIG_DIR: "", "LOCALAPPDATA": "", "APPDATA": "", "XDG_CONFIG_HOME": ""}
        with mock.patch.dict(os.environ, blank):
            shown = display_path(home / ".config" / "improc" / "install_id")
        self.assertTrue(shown.startswith("~"), shown)
        self.assertNotIn(str(home), shown)
        local = self.dir / "Users" / "someone" / "AppData" / "Local"
        with mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: "", "LOCALAPPDATA": str(local)}):
            shown = display_path(local / "ImProc" / "install_id")
        self.assertNotIn("someone", shown)
        self.assertIn("LOCALAPPDATA", shown)
        # a path inside none of those folders is printed as it is (home moved away: on Windows the
        # temporary folder of the tests lies inside the home folder and %LOCALAPPDATA%)
        outside = self.dir / "elsewhere" / "install_id"
        with mock.patch.dict(os.environ, blank), mock.patch("improc.cli.Path.home", return_value=self.dir / "home"):
            self.assertEqual(display_path(outside), str(outside))

    def test_invalid_file_is_moved_aside_not_deleted(self):
        (self.cfg).mkdir(parents=True)
        (self.cfg / "install_id").write_text("not-a-uuid\n", encoding="ascii")
        with mock.patch.object(pv, "_read_valid", side_effect=lambda p, wait_s=2.0: pv._parse_uuid4(p.read_text())):
            iid = pv.install_id()
        self.assertEqual(uuid.UUID(iid).version, 4)
        kept = list(self.cfg.glob("install_id.invalid-*"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text(encoding="ascii"), "not-a-uuid\n")

    def test_not_derived_from_host_user_or_mac(self):
        """FAILS if the id is ever derived from host name, user name, MAC address or machine id."""
        def boom(*_a, **_k):
            raise AssertionError("install_id must not read machine or user identifiers")
        with mock.patch.object(socket, "gethostname", boom), mock.patch.object(socket, "getfqdn", boom), \
                mock.patch.object(getpass, "getuser", boom), mock.patch.object(uuid, "getnode", boom), \
                mock.patch.object(uuid, "uuid1", boom), mock.patch.object(uuid, "uuid3", boom), \
                mock.patch.object(uuid, "uuid5", boom), mock.patch.object(platform, "node", boom), \
                mock.patch.object(platform, "uname", boom):
            ids = [pv.install_id(self.dir / f"d{i}") for i in range(5)]
            rec = pv.record("lmproc", "render")
            run = pv.run_record()
        self.assertEqual(len(set(ids)), 5)                        # random, not a function of the machine
        for iid in ids:
            u = uuid.UUID(iid)
            self.assertEqual((u.version, u.variant), (4, uuid.RFC_4122))
        def safe(fn):
            try:
                return str(fn()).lower()
            except Exception:                                    # e.g. no user name in a sandbox
                return ""
        forbidden = {safe(socket.gethostname), safe(getpass.getuser), safe(lambda: f"{uuid.getnode():012x}"),
                     safe(platform.node)}
        forbidden |= {os.environ.get(k, "").lower() for k in ("COMPUTERNAME", "USERNAME", "USER", "HOSTNAME")}
        forbidden = {f for f in forbidden if len(f) >= 3}
        variable = [run[k] or "" for k in pv.RUN_KEYS]
        for iid in ids + variable:
            text = iid.lower().replace("-", "")
            for f in forbidden:
                self.assertNotIn(f.replace("-", ""), text)
        content = (self.dir / "d0" / "install_id").read_text(encoding="ascii")
        self.assertRegex(content, r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\n$")
        # the record and the run block carry no path of this machine
        dumped = json.dumps([rec, run])
        self.assertNotIn(str(Path.home()).replace("\\", "\\\\"), dumped)
        self.assertNotIn(str(self.dir).replace("\\", "\\\\"), dumped)


# ------------------------------------------------------------------------------------------------
class TestConcurrency(IsolatedConfig):
    def test_processes_end_with_one_id(self):
        go = self.dir / "go"
        code = ("import os, sys, time\nfrom improc import provenance as p\n"
                f"while not os.path.exists({str(go)!r}): time.sleep(0.005)\n"
                "print(p.install_id())\n")
        procs = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, env=sub_env(self.cfg), cwd=str(ROOT)) for _ in range(8)]
        time.sleep(1.5)                                          # let every process reach the start line
        go.write_text("go")
        outs = [p.communicate(timeout=120) for p in procs]
        ids = {o.strip() for o, _e in outs}
        self.assertEqual(len(ids), 1, outs)
        self.assertEqual((self.cfg / "install_id").read_text(encoding="ascii").strip(), ids.pop())
        self.assertEqual([f.name for f in self.cfg.iterdir()], ["install_id"])   # no temporary file left

    def test_threads_end_with_one_id(self):
        folder = self.dir / "threads"
        barrier, got = threading.Barrier(16), []

        def worker():
            barrier.wait()
            got.append(pv.install_id(folder))
        ts = [threading.Thread(target=worker) for _ in range(16)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(len(set(got)), 1)
        self.assertEqual((folder / "install_id").read_text(encoding="ascii").strip(), got[0])

    def test_link_unsupported_fallback_still_one_id(self):
        """Exclusive-create fallback (file systems without hard links)."""
        folder, got = self.dir / "nolink", []
        barrier = threading.Barrier(8)

        def worker():
            barrier.wait()
            pv._install_cache.clear()
            got.append(pv.install_id(folder))
        with mock.patch.object(os, "link", side_effect=OSError("no hard links")):
            ts = [threading.Thread(target=worker) for _ in range(8)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        self.assertEqual(len(set(got)), 1)


# ------------------------------------------------------------------------------------------------
class TestManifest(IsolatedConfig):
    def test_lists_every_file_written_and_hashes_match(self):
        out = self.dir / "out"
        (out / "sub").mkdir(parents=True)
        (out / "old.csv").write_text("a,b\n1,2\n", encoding="utf-8")         # existed before: not listed
        roots = [out]
        before = pv.snapshot_roots(roots)
        pv.start_run(b"config: x\n")
        written = {"t.csv": b"x,y\n1,2.5\n", "sub/d.json": b'{"k": [1, 2]}\n', "sub/raw.bin": bytes(range(256))}
        for rel, data in written.items():
            (out / rel).write_bytes(data)
        if Image is not None:
            Image.fromarray(np.zeros((4, 4), np.uint8)).save(out / "p.png")
            pv.embed_png(out / "p.png", "lmproc", "render")
            written["p.png"] = None
        (out / "_superseded").mkdir()
        (out / "_superseded" / "x.csv").write_text("moved aside", encoding="utf-8")
        m = pv.write_run_manifests(roots, before, "lmproc", "render,report")
        self.assertEqual(m, [out / pv.MANIFEST_NAME])
        doc = json.loads(m[0].read_text(encoding="utf-8"))
        self.assertEqual(sorted(e["path"] for e in doc["files"]), sorted(written))
        self.assertEqual(doc["n_files"], len(written))
        for e in doc["files"]:
            p = out / e["path"]
            self.assertEqual(e["sha256"], hashlib.sha256(p.read_bytes()).hexdigest())
            self.assertEqual(e["size"], p.stat().st_size)
        self.assertEqual(pv.verify_manifest(m[0]), [])
        self.assertEqual(tuple(doc["record"]), pv.RECORD_KEYS + pv.RUN_KEYS)     # as embedded: run keys by default
        self.assertEqual(tuple(doc["run"]), pv.RUN_KEYS + ("identical_bytes",))
        self.assertIs(doc["run"]["identical_bytes"], False)
        self.assertEqual({k: doc["record"][k] for k in pv.RUN_KEYS}, {k: doc["run"][k] for k in pv.RUN_KEYS})
        self.assertEqual(doc["run"]["config_sha256"], hashlib.sha256(b"config: x\n").hexdigest())
        self.assertEqual(doc["record"]["step"], "render,report")
        self.assertEqual(doc["manifest_schema"], "improc-manifest/2")
        self.assertEqual(doc["moved_aside"], [])
        self.assertEqual({e["class"] for e in doc["files"]}, {"data"})
        if Image is not None:
            self.assertEqual([e["embedded"] for e in doc["files"] if e["path"] == "p.png"], ["png: embedded (iTXt)"])
        text = m[0].read_text(encoding="utf-8")
        self.assertNotIn(str(self.dir).replace("\\", "\\\\"), text)            # no absolute path
        self.assertNotIn(str(self.dir), text)
        # table values untouched: the bytes are exactly what the writer wrote
        self.assertEqual((out / "t.csv").read_bytes(), written["t.csv"])
        # a tampered file is detected
        (out / "t.csv").write_bytes(b"x,y\n1,2.6\n")
        self.assertEqual(pv.verify_manifest(m[0]), ["t.csv: changed"])

    def test_an_error_on_a_file_is_listed_without_its_folders(self):
        """A program that holds the file open: the error of the system names the file and the temporary one, with their folders."""
        out = self.dir / "out"
        out.mkdir()
        before = pv.snapshot_roots([out])

        def held(a, b):
            raise PermissionError(errno.EACCES, "Permission denied", str(a), None, str(b))
        refused = [mock.patch.object(pv.os, "replace", side_effect=held), mock.patch.object(pv.time, "sleep")]
        made = {}
        if Image is not None:
            Image.fromarray(np.zeros((4, 4), np.uint8)).save(out / "a.png")
            made["a.png"] = pv.embed_png
        if tifffile is not None:
            tifffile.imwrite(out / "a.tiff", np.zeros((4, 4), np.uint8), ome=True, metadata={"axes": "YX"})
            made["a.tiff"] = pv.embed_tiff
            refused.append(mock.patch.object(tifffile, "tiffcomment", side_effect=lambda f, comment: held(f, f)))
        if HAVE_PYPDF:
            w = pypdf.PdfWriter()
            w.add_blank_page(20, 20)
            w.write(str(out / "a.pdf"))
            made["a.pdf"] = pv.embed_pdf
        if not made:
            self.skipTest("Pillow, tifffile or pypdf needed")
        with contextlib.ExitStack() as held_open, self.assertLogs("improc.provenance", "WARNING"):
            for r in refused:
                held_open.enter_context(r)
            self.assertEqual({f: embed(out / f, "lmproc", "render") for f, embed in made.items()}, dict.fromkeys(made, "skipped"))
        text = pv.write_run_manifests([out], before, "lmproc", "render")[0].read_text(encoding="utf-8")
        self.assertEqual({e["path"]: e["embedded"] for e in json.loads(text)["files"]},
                         {f: f"{f[2:]}: skipped (PermissionError: [Errno {errno.EACCES}] Permission denied)" for f in made})
        self.assertNotIn(self.dir.name, text)

    def test_rerun_keeps_previous_manifest(self):
        out = self.dir / "o"
        out.mkdir()
        for i in range(2):
            before = pv.snapshot_roots([out])
            (out / f"f{i}.csv").write_text(f"{i}\n", encoding="utf-8")
            pv.write_run_manifests([out], before, "vem", "inventory")
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual([e["path"] for e in doc["files"]], ["f1.csv"])
        self.assertEqual(len(list((out / "_superseded").glob(f"*__{pv.MANIFEST_NAME}"))), 1)

    def test_what_a_run_moved_aside_is_listed_in_the_innermost_folder(self):
        """note_moved, also for a run that moved a file and wrote none; a folder that the run left as it was gets no
        manifest, and the moves of one run are not those of the next."""
        outer, inner = self.dir / "w", self.dir / "w" / "out"
        pv.start_run(None)
        (inner / "png/_superseded").mkdir(parents=True)
        (outer / "run.log").write_text("x", encoding="utf-8")
        before = pv.snapshot_roots([outer, inner])
        moves = [("a__x.png", "1__a__x.png"), ("b__x.png", "1__b__x.png")]
        pv.note_moved(inner / "png" / moves[0][0], inner / "png/_superseded" / moves[0][1])
        pv.note_moved("\\\\?\\" + str(inner / "png" / moves[1][0]), "\\\\?\\" + str(inner / "png/_superseded" / moves[1][1]))
        self.assertEqual(pv.write_run_manifests([outer, inner], before, "lmproc", "render"), [inner / pv.MANIFEST_NAME])
        doc = json.loads((inner / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual((doc["files"], doc["moved_aside"]),
                         ([], [{"path": f"png/{a}", "to": f"png/_superseded/{b}"} for a, b in moves]))
        self.assertEqual(pv.manifest_entries(inner / pv.MANIFEST_NAME)[1], [])
        pv.start_run(None)
        self.assertEqual(pv.write_run_manifests([outer, inner], pv.snapshot_roots([outer, inner]), "lmproc", "render"), [])
        with self.assertRaises(ValueError):                                  # never a path outside the folder
            pv.write_manifest(outer, [], pv.record("lmproc", "x"), moved=[(self.dir / "a", self.dir / "b")])

    def test_what_a_stopped_run_moved_is_said_once(self):
        """note_absent: only for a file that the last manifest which names it still lists, and that is not there."""
        out = self.dir / "out"
        (out / "png/_superseded").mkdir(parents=True)

        def aside(n, stamp="20300101T000000Z", text=None):
            """The file as a run that is stopped moves it, or an earlier one of the name with another content."""
            to = out / "png/_superseded" / f"{stamp}__{n}"
            if text is None:
                (out / "png" / n).rename(to)
            else:
                to.write_text(text, encoding="utf-8")

        def run(moved=(), absent=(), write=()):
            time.sleep(0.02)                                                 # the clock of Windows ticks every 16 ms
            pv.start_run(None)
            before = pv.snapshot_roots([out])
            for n in write:
                (out / "png" / n).write_text(pv.current_run()["run_id"], encoding="utf-8")
            for note, names in ((pv.note_moved, moved), (pv.note_absent, absent)):
                for n in names:
                    note(out / "png" / n, out / "png/_superseded" / ("20300101T000009Z__" + n))
            if not pv.write_run_manifests([out], before, "lmproc", "render"):
                return None
            doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
            return [(m["path"], m["to"].rpartition("/")[2]) for m in doc["moved_aside"]]
        names = ["a.png", "b.png", "c.png"]
        self.assertEqual(run(write=names), [])
        for n in names[:2]:                                                  # a run that was stopped moved two of them
            aside(n)
        aside("b.png", "20300101T000009Z", "another run, stopped too")       # the newest is not the one that is listed
        self.assertEqual(run(moved=["a.png"], absent=["a.png", "a.png", "b.png", "c.png", "d.png"]),
                         [("png/a.png", "20300101T000009Z__a.png"), ("png/b.png", "20300101T000000Z__b.png")])
        self.assertIsNone(run(absent=names))                                 # c is there, a and b were said
        self.assertEqual(run(write=["a.png"]), [])
        aside("a.png", "20300101T000003Z")
        self.assertEqual(run(absent=names), [("png/a.png", "20300101T000003Z__a.png")])      # it was made again in between
        aside("c.png", "20300101T000004Z", "an earlier c")
        (out / "png/c.png").unlink()
        self.assertIsNone(run(absent=names))                                 # it was lost, not moved

    def test_a_move_after_a_manifest_of_1_1_0(self):
        """It has no block "run" and holds the time in "record"."""
        out = self.dir / "out"
        (out / "png/_superseded").mkdir(parents=True)
        (out / "png/a.png").write_text("a", encoding="utf-8")
        pv.start_run(None)
        self.assertEqual(len(pv.write_run_manifests([out], {}, "lmproc", "render")), 1)
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        doc["record"]["created_utc"] = doc.pop("run")["created_utc"]
        (out / pv.MANIFEST_NAME).write_text(json.dumps(doc), encoding="utf-8")
        before = pv.snapshot_roots([out])
        to = out / "png/_superseded/20300101T000000Z__a.png"
        (out / "png/a.png").rename(to)
        pv.start_run(None)
        pv.note_absent(out / "png/a.png", to)
        self.assertEqual(len(pv.write_run_manifests([out], before, "lmproc", "render")), 1)
        doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual([m["path"] for m in doc["moved_aside"]], ["png/a.png"])

    def test_another_spelling_of_the_folder(self):
        """The catalogue names the folder through a link, or by a drive letter for a network path: no move was listed."""
        out, link = self.dir / "out", self.dir / "link"
        (out / "png/_superseded").mkdir(parents=True)
        try:
            os.symlink(out, link, target_is_directory=True)
        except OSError as e:                                                 # Windows without the right to make one
            self.skipTest(f"no symbolic link: {e}")
        for root, named in ((out, link), (link, out)):
            pv.start_run(None)
            before = pv.snapshot_roots([root])
            pv.note_moved(named / "png/a.png", named / "png/_superseded/1__a.png")
            pv.note_moved(self.dir / "elsewhere/a.png", self.dir / "elsewhere/_superseded/1__a.png")
            self.assertEqual(pv.write_run_manifests([root], before, "lmproc", "render").failed, [])
            doc = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
            self.assertEqual(doc["moved_aside"], [{"path": "png/a.png", "to": "png/_superseded/1__a.png"}])

    def test_nested_roots_and_outside_files(self):
        outer, inner = self.dir / "w", self.dir / "w" / "out"
        inner.mkdir(parents=True)
        before = pv.snapshot_roots([outer, inner])
        (outer / "run.log").write_text("x", encoding="utf-8")
        (inner / "a.csv").write_text("1", encoding="utf-8")
        pv.write_run_manifests([outer, inner, None], before, "lmproc", "convert")
        o = json.loads((outer / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        i = json.loads((inner / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual([e["path"] for e in o["files"]], ["run.log"])
        self.assertEqual([e["path"] for e in i["files"]], ["a.csv"])
        with self.assertRaises(ValueError):
            pv.write_manifest(inner, [outer / "run.log"], pv.record("lmproc", "x"))

    def test_no_output_no_manifest(self):
        out = self.dir / "empty"
        out.mkdir()
        self.assertEqual(pv.write_run_manifests([out, self.dir / "absent"], pv.snapshot_roots([out]), "vem", "x"), [])
        self.assertFalse((self.dir / "absent").exists())


# ------------------------------------------------------------------------------------------------
class TestManifestDigestOfThisRun(IsolatedConfig):
    """A file that the run has hashed itself (file_sha256_remembered) is not read again for the manifest, but
    only while it is still the file that was hashed; in every other case the manifest hashes the file."""

    def setUp(self):
        super().setUp()
        pv.start_run(b"config: x\n")
        self.out = self.dir / "out"
        self.out.mkdir()
        self.before = pv.snapshot_roots([self.out])
        self.big = self.out / "big.bin"
        self.big.write_bytes(b"A" * 5000)
        (self.out / "small.csv").write_bytes(b"1\n")

    def manifest(self):
        """(entries by path, names of the files that were read for the manifest)"""
        read = []
        real = pv.file_sha256

        def counting(path, *a, **k):
            read.append(Path(path).name)
            return real(path, *a, **k)

        with mock.patch.object(pv, "file_sha256", counting):
            m = pv.write_run_manifests([self.out], self.before, "lmproc", "convert")
        self.assertEqual(m.failed, [])
        doc = json.loads(m[0].read_text(encoding="utf-8"))
        return {e["path"]: e for e in doc["files"]}, sorted(read)

    def test_a_file_hashed_in_this_run_is_not_read_again(self):
        sha = pv.file_sha256_remembered(self.big)
        self.assertEqual(sha, hashlib.sha256(b"A" * 5000).hexdigest())
        files, read = self.manifest()
        self.assertEqual(read, ["small.csv"])
        self.assertEqual((files["big.bin"]["size"], files["big.bin"]["sha256"]), (5000, sha))
        self.assertEqual(files["small.csv"]["sha256"], hashlib.sha256(b"1\n").hexdigest())
        self.assertEqual(pv.verify_manifest(self.out / pv.MANIFEST_NAME), [])

    def test_without_it_every_file_is_read(self):
        files, read = self.manifest()
        self.assertEqual(read, ["big.bin", "small.csv"])
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"A" * 5000).hexdigest())

    def test_a_file_written_again_is_read_again(self):
        pv.file_sha256_remembered(self.big)
        st = os.stat(self.big)
        self.big.write_bytes(b"B" * 5000)                                # the same size
        os.utime(self.big, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        files, read = self.manifest()
        self.assertEqual(read, ["big.bin", "small.csv"])
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"B" * 5000).hexdigest())

    def test_another_size_or_a_replaced_file_is_read_again(self):
        pv.file_sha256_remembered(self.big)
        with open(self.big, "ab") as fh:
            fh.write(b"C")
        files, read = self.manifest()
        self.assertIn("big.bin", read)
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"A" * 5000 + b"C").hexdigest())
        # replaced by another file of the same size and the same modification time
        pv.file_sha256_remembered(self.big)
        st = os.stat(self.big)
        other = self.out / "other.tmp2"
        other.write_bytes(b"D" * 5001)
        os.utime(other, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(other, self.big)
        self.assertEqual(os.stat(self.big).st_mtime_ns, st.st_mtime_ns)
        files, read = self.manifest()
        self.assertIn("big.bin", read)
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"D" * 5001).hexdigest())

    def test_a_digest_is_not_kept_for_the_next_run(self):
        pv.file_sha256_remembered(self.big)
        pv.start_run(b"config: y\n")
        files, read = self.manifest()
        self.assertEqual(read, ["big.bin", "small.csv"])

    def test_a_file_that_changes_while_it_is_hashed_is_not_kept(self):
        real = pv.file_sha256

        def hash_then_change(path, *a, **k):
            sha = real(path, *a, **k)
            with open(path, "ab") as fh:
                fh.write(b"E")
            return sha

        with mock.patch.object(pv, "file_sha256", hash_then_change):
            pv.file_sha256_remembered(self.big)
        files, read = self.manifest()
        self.assertIn("big.bin", read)
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"A" * 5000 + b"E").hexdigest())

    # digests handed from a worker process of the same run to the process that writes the manifest
    def handed(self):
        """What another process of this run hands over after it hashed big.bin; nothing is kept here."""
        sha = pv.file_sha256_remembered(self.big)
        handed = pv.hand_over_digests()
        self.assertEqual(handed["run_id"], pv.current_run()["run_id"])
        self.assertEqual([f[2] for f in handed["files"]], [sha])
        self.assertEqual(pv.hand_over_digests()["files"], [])            # handed over once
        return json.loads(json.dumps(handed)), sha                       # plain values, as through a pipe

    def test_handed_over_digest_is_not_kept_by_the_process_that_handed_it(self):
        self.handed()
        files, read = self.manifest()
        self.assertEqual(read, ["big.bin", "small.csv"])

    def test_digest_of_the_same_run_and_the_unchanged_file_is_taken(self):
        handed, sha = self.handed()
        self.assertEqual(pv.take_digests(handed), 1)
        files, read = self.manifest()
        self.assertEqual(read, ["small.csv"])
        self.assertEqual(files["big.bin"]["sha256"], sha)
        self.assertEqual(pv.verify_manifest(self.out / pv.MANIFEST_NAME), [])

    def test_files_moved_aside_are_handed_over_too(self):
        pv.note_moved(self.out / "a", self.out / "_superseded/1__a")
        handed = json.loads(json.dumps(pv.hand_over_digests()))
        self.assertEqual(pv.hand_over_digests()["moved"], [])
        pv.take_digests(handed)
        self.manifest()
        doc = json.loads((self.out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assertEqual(doc["moved_aside"], [{"path": "a", "to": "_superseded/1__a"}])

    def test_digest_of_another_run_is_not_taken(self):
        pv.note_moved(self.out / "a", self.out / "_superseded/1__a")
        handed, _ = self.handed()
        pv.start_run(b"config: y\n")
        self.assertEqual(pv.take_digests(handed), 0)
        self.assertEqual(pv.hand_over_digests()["moved"], [])
        files, read = self.manifest()
        self.assertEqual(read, ["big.bin", "small.csv"])

    def test_digest_of_a_file_changed_since_is_not_taken(self):
        handed, _ = self.handed()
        st = os.stat(self.big)
        self.big.write_bytes(b"B" * 5000)                                # the same size
        os.utime(self.big, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
        self.assertEqual(pv.take_digests(handed), 0)
        files, read = self.manifest()
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"B" * 5000).hexdigest())

    def test_file_changed_after_the_digest_was_taken_is_read_again(self):
        handed, _ = self.handed()
        self.assertEqual(pv.take_digests(handed), 1)
        with open(self.big, "ab") as fh:
            fh.write(b"C")
        files, read = self.manifest()
        self.assertIn("big.bin", read)
        self.assertEqual(files["big.bin"]["sha256"], hashlib.sha256(b"A" * 5000 + b"C").hexdigest())

    def test_what_is_not_a_handed_over_digest_is_not_taken(self):
        handed, sha = self.handed()
        key, state, _ = handed["files"][0]
        for bad in (None, {}, {"run_id": handed["run_id"]}, {"run_id": handed["run_id"], "files": [[key, state]]},
                    {"run_id": handed["run_id"], "files": [[key, state, "abc"]]},
                    {"run_id": handed["run_id"], "files": [[key, state[:2], sha]]},
                    {"run_id": handed["run_id"], "files": [[str(self.out / "absent.bin"), state, sha]]}):
            self.assertEqual(pv.take_digests(bad), 0, bad)
        files, read = self.manifest()
        self.assertEqual(read, ["big.bin", "small.csv"])


class TestNoNetwork(IsolatedConfig):
    def test_source_imports_no_network_library(self):
        for name in ("provenance.py", "cli.py", "__init__.py", "__main__.py"):
            src = (ROOT / "improc" / name).read_text(encoding="utf-8")
            for lib in ("socket", "urllib", "http", "requests", "httpx", "ftplib", "smtplib", "ssl", "asyncio"):
                self.assertIsNone(re.search(rf"^\s*(import|from)\s+{lib}\b", src, re.M), (name, lib))

    def test_works_with_sockets_disabled(self):
        def blocked(*_a, **_k):
            raise AssertionError("network access attempted")
        with mock.patch.object(socket, "socket", blocked), mock.patch.object(socket, "create_connection", blocked), \
                mock.patch.object(socket, "getaddrinfo", blocked):
            before = pv.snapshot_roots([self.dir / "n"])
            (self.dir / "n").mkdir()
            (self.dir / "n" / "a.csv").write_text("1", encoding="utf-8")
            if Image is not None:
                Image.fromarray(np.zeros((2, 2), np.uint8)).save(self.dir / "n" / "a.png")
                self.assertEqual(pv.embed_png(self.dir / "n" / "a.png", "lmproc", "render"), "embedded")
            self.assertEqual(len(pv.write_run_manifests([self.dir / "n"], before, "lmproc", "x")), 1)


# ------------------------------------------------------------------------------------------------
class TestVemCliEndToEnd(IsolatedConfig):
    def test_manifest_per_step_folder(self):
        try:
            import yaml
            sys.path.insert(0, str(ROOT / "tests" / "emproc" / "vem"))
            import synth
            from emproc.vem import cli
        except ImportError as err:
            self.skipTest(f"emproc.vem not importable here ({err})")
        data = synth.write_dataset(self.dir / "data")
        work = self.dir / "work"
        cfg = synth.config_dict(data, work, export=False)
        path = self.dir / "c.yaml"
        path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--config", str(path), "--steps", "inventory,mrc,versions"])
        # the synthetic dataset holds a truncated volume, which `mrc` reports as a failure (exit code 1);
        # every step still runs and still writes its manifest, which is what this test checks
        self.assertEqual(code, 1)
        self.assertEqual(sorted(p.name for p in work.iterdir()), ["inventory", "mrc", "versions"])
        for step in ("inventory", "mrc", "versions"):
            m = work / step / pv.MANIFEST_NAME
            doc = json.loads(m.read_text(encoding="utf-8"))
            on_disk = sorted(p.relative_to(work / step).as_posix() for p in (work / step).rglob("*")
                             if p.is_file() and p.name != pv.MANIFEST_NAME)
            self.assertEqual(sorted(e["path"] for e in doc["files"]), on_disk)
            self.assertEqual(pv.verify_manifest(m), [])
            self.assertEqual(doc["record"]["arm"], "vem")
            self.assertEqual(doc["run"]["config_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()


class TestSupersededManifest(IsolatedConfig):
    """1.1.0: a manifest that a later run moved to _superseded/ is checked against the folder it was written for."""

    def write_twice(self):
        out = self.dir / "out"
        out.mkdir()
        roots = [out]
        before = pv.snapshot_roots(roots)
        pv.start_run(b"config: first\n")
        (out / "a.csv").write_text("x\n1\n", encoding="utf-8")
        (out / "b.csv").write_text("y\n2\n", encoding="utf-8")
        first = pv.write_run_manifests(roots, before, "lmproc", "convert")[0]
        self.assertEqual(pv.verify_manifest(first), [])
        before = pv.snapshot_roots(roots)
        pv.start_run(b"config: second\n")
        (out / "c.csv").write_text("z\n3\n", encoding="utf-8")
        second = pv.write_run_manifests(roots, before, "lmproc", "render")[0]
        moved = sorted((out / "_superseded").glob("*__" + pv.MANIFEST_NAME))
        self.assertEqual(len(moved), 1)
        return out, moved[0], second

    def test_base_of_a_current_and_of_a_superseded_manifest(self):
        out, moved, second = self.write_twice()
        self.assertEqual(pv.manifest_base(second), out)
        self.assertEqual(pv.manifest_base(moved), out)
        # the layout that a pipeline's own housekeeping uses: _superseded/<UTC>/improc_manifest.json
        self.assertEqual(pv.manifest_base(out / "_superseded" / "20300101T000000Z" / pv.MANIFEST_NAME), out)

    def test_superseded_manifest_verifies_from_where_it_lies(self):
        out, moved, second = self.write_twice()
        self.assertEqual(sorted(e["path"] for e in json.loads(moved.read_text(encoding="utf-8"))["files"]), ["a.csv", "b.csv"])
        self.assertEqual(pv.verify_manifest(moved), [])                       # before 1.1.0: both reported as missing
        self.assertEqual(pv.verify_manifest(second), [])

    def test_a_file_replaced_by_a_later_run_is_reported_as_changed(self):
        out, moved, _second = self.write_twice()
        (out / "a.csv").write_text("x\n999\n", encoding="utf-8")
        self.assertEqual(pv.verify_manifest(moved), ["a.csv: changed"])
        (out / "b.csv").unlink()
        self.assertEqual(pv.verify_manifest(moved), ["a.csv: changed", "b.csv: missing"])

    def test_an_explicit_base_wins(self):
        out, moved, _second = self.write_twice()
        elsewhere = self.dir / "elsewhere"
        elsewhere.mkdir()
        self.assertEqual(pv.verify_manifest(moved, base=elsewhere), ["a.csv: missing", "b.csv: missing"])

    def test_tables_archived_beside_a_superseded_manifest_are_the_ones_checked(self):
        # lmproc copies the earlier tables and their manifest to _superseded/<UTC>/ before it rewrites them
        out = self.dir / "out2"
        (out / "reports").mkdir(parents=True)
        roots = [out]
        before = pv.snapshot_roots(roots)
        pv.start_run(b"config: first\n")
        (out / "series.csv").write_text("a\n1\n", encoding="utf-8")
        (out / "reports" / "r.md").write_text("first", encoding="utf-8")
        (out / "kept.bin").write_bytes(b"not archived, not rewritten")
        first = pv.write_run_manifests(roots, before, "lmproc", "catalog")[0]
        arch = out / "_superseded" / "20300101T000000Z"
        (arch / "reports").mkdir(parents=True)
        for rel in ("series.csv", "reports/r.md", pv.MANIFEST_NAME):
            (arch / rel).write_bytes((out / rel).read_bytes())
        (out / "series.csv").write_text("a\n2\n", encoding="utf-8")          # the later run rewrites the tables
        (out / "reports" / "r.md").write_text("second", encoding="utf-8")
        self.assertEqual(pv.verify_manifest(first), ["reports/r.md: changed", "series.csv: changed"])
        self.assertEqual(pv.verify_manifest(arch / pv.MANIFEST_NAME), [])      # archived copies + the file left in place
        (arch / "series.csv").write_text("a\n3\n", encoding="utf-8")
        self.assertEqual(pv.verify_manifest(arch / pv.MANIFEST_NAME), ["series.csv: changed"])
