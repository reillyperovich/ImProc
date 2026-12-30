# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/improc/test_published_promises_records.py -- sentences of docs/PROVENANCE.md that had no test of their own.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to
the sentence: when one of them fails, the program is to be put right, not the test.

What is tested (offline; everything is made in a temporary folder; no microscope file)
    TestFilesWithoutARecord    "Where it is written": what happens to files that cannot carry the record (empty, cut off, another kind of
                               file under the name, not there), and to a run when nothing can be embedded at all
    TestReferencesOnline       "Guarantees": what `python -m lmproc.qc references --online` sends. Every request is caught before it
                               leaves (needs requests, so it runs in the lmproc environment only)
    TestFoldersInOutputs       "Sharing outputs": which files of a run hold the names of the folders. SEmProc and vEmProc on their
                               made-up inputs, and the quick start of LmProc where Java and Bio-Formats are there
How to run (repository root, either environment)
    python -m unittest discover -s tests/improc -t . -p test_published_promises_records.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import gzip
import importlib.util
import io
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from improc import provenance as pv  # noqa: E402
from improc import quickstart as qs  # noqa: E402

DOCUMENT = " ".join((ROOT / "docs" / "PROVENANCE.md").read_text(encoding="utf-8").split())


def there(*modules) -> bool:
    return all(importlib.util.find_spec(m) is not None for m in modules)


def load(name: str, path: Path):
    """Import a test helper by its file under a name of its own (two folders of the tests hold a module synth)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


def quiet(fn, *a, **k):
    """(what it returns, what it prints)"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = fn(*a, **k)
    return code, out.getvalue()


class WithFolder(unittest.TestCase):
    NAME = "run"

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.config = Path(d.name).resolve() / "improc_config"      # the install id of this test, not the one of the user
        self.tmp = Path(d.name).resolve() / self.NAME
        self.tmp.mkdir()
        env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: str(self.config)})
        env.start()
        self.addCleanup(env.stop)
        for name in (pv.ENV_EMBED, pv.ENV_IDENTICAL_BYTES, pv.ENV_RUN_NOTES):
            os.environ.pop(name, None)
        pv._install_cache.clear()
        self.addCleanup(pv._install_cache.clear)
        logger = logging.getLogger("improc.provenance")
        self.addCleanup(logger.setLevel, logger.level)


@unittest.skipUnless(there("numpy", "tifffile", "PIL", "matplotlib"), "NumPy, tifffile, Pillow or matplotlib is not here")
class TestFilesWithoutARecord(WithFolder):
    EMBED = {".png": pv.embed_png, ".ome.tif": pv.embed_tiff, ".pdf": pv.embed_pdf}

    def whole(self) -> dict:
        """A right file of each kind, as bytes."""
        import matplotlib
        import numpy as np
        import tifffile
        from matplotlib.backends.backend_pdf import FigureCanvasPdf
        from matplotlib.figure import Figure
        from PIL import Image
        picture = np.random.default_rng(3).integers(0, 255, (48, 60), dtype=np.uint8)
        made = {k: self.tmp / f"whole{k}" for k in self.EMBED}
        Image.fromarray(picture).save(made[".png"])
        tifffile.imwrite(made[".ome.tif"], picture, ome=True, metadata={"axes": "YX"})      # its description stands behind the pixels
        figure = Figure(figsize=(2, 2))
        figure.add_subplot().plot([1, 3, 2])
        with matplotlib.rc_context({"pdf.compression": 6}):
            FigureCanvasPdf(figure).print_pdf(made[".pdf"])
        files = {k: p.read_bytes() for k, p in made.items()}
        for p in made.values():
            p.unlink()
        return files

    def test_an_ome_tiff_whose_pixels_are_cut_off(self):
        """The same sentence, for an OME-TIFF whose description stands in front of the pixels. Up to 1.4.2 the record was written where the
        missing pixels belong, and the file could then be read, with wrong pixels and without an error (known issue 390)."""
        import numpy as np
        import tifffile
        xml = '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06"><Image ID="Image:0"><Pixels ID="Pixels:0"/></Image></OME>'
        a, path = np.arange(1, 5121, dtype="<u2").reshape(64, 80), self.tmp / "a.ome.tif"
        for smaller_copy in (False, True):                      # the pixels at the end are those of the image, or of a copy that it holds
            with self.subTest(smaller_copy=smaller_copy):
                with tifffile.TiffWriter(path) as out:
                    out.write(a, description=xml, metadata=None, subifds=int(smaller_copy))
                    if smaller_copy:
                        out.write(a[::2, ::2], metadata=None, subfiletype=1)
                whole = path.read_bytes()
                for lost in (1, 200, 1500):
                    path.write_bytes(whole[:-lost])
                    with self.assertLogs("improc.provenance", "WARNING") as said:
                        self.assertEqual(pv.embed_tiff(path, "sem", "convert"), "skipped")
                    self.assertIn("cut short", " ".join(said.output))
                    self.assertEqual(path.read_bytes(), whole[:-lost])
                path.write_bytes(whole)                         # the whole file takes it, and its pixels stay
                self.assertEqual(pv.embed_tiff(path, "sem", "convert"), "embedded")
                np.testing.assert_array_equal(tifffile.imread(path, key=0), a)

    def test_a_file_that_cannot_carry_it_stays_as_it_is(self):
        """docs/PROVENANCE.md, "Inside image and document files": "A file that cannot carry the record safely is left as written; the skip is
        logged (Python logger `improc.provenance`, level WARNING) and shown in the manifest's `embedded` field. Embedding never stops a
        run." """
        self.assertIn("A file that cannot carry the record safely is left as written; the skip is logged (Python logger `improc.provenance`, level "
                      "WARNING) and shown in the manifest's `embedded` field. Embedding never stops a run.", DOCUMENT)
        whole = self.whole()
        other = {".png": ".ome.tif", ".ome.tif": ".pdf", ".pdf": ".png"}
        out = self.tmp / "out"
        out.mkdir()
        pv.start_run()
        before = pv.snapshot_roots([out])
        files = {}
        for kind, good in whole.items():
            bad = {"empty": b"", "text": b"This is a text and no picture.\n" * 40, "another": whole[other[kind]], "first bytes": good[:8]}
            bad.update({f"cut at {part} per cent": good[:len(good) * part // 100] for part in (10, 35, 60, 85)})
            files.update({f"{name}{kind}": (kind, data) for name, data in bad.items()})
        import tifffile
        plain = out / "plain.tif"                               # a right TIFF that is no OME-TIFF: its description is not ours to change
        tifffile.imwrite(plain, tifffile.imread(io.BytesIO(whole[".ome.tif"])), description="made by another program", metadata=None)
        files["plain.tif"] = (".ome.tif", plain.read_bytes())
        said = {}
        for name, (kind, data) in files.items():
            (out / name).write_bytes(data)
            with self.subTest(file=name), self.assertLogs("improc.provenance", logging.WARNING) as log:
                said[name] = self.EMBED[kind](out / name, "sem", "render")       # an exception would fail the test here
                self.assertEqual(said[name], "skipped")
                self.assertEqual((out / name).read_bytes(), data, "the file was changed")
            self.assertTrue(any(name in line and "skipped" in line for line in log.output), log.output)
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(files), "something was left behind")

        self.assertEqual(pv.write_run_manifests([out], before, "sem", "render").failed, [])
        listed = {e["path"]: e for e in json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))["files"]}
        self.assertEqual(set(listed), set(files))
        for name, (kind, _data) in files.items():
            self.assertRegex(listed[name]["embedded"] or "", r"^(png|tiff|pdf): skipped \(.{5,}\)$", name)
            self.assertNotIn(str(self.tmp), listed[name]["embedded"])
        self.assertEqual(pv.verify_manifest(out / pv.MANIFEST_NAME), [])

    def test_a_file_that_is_not_there_or_cannot_be_written(self):
        """The same sentences for a file that is gone, a folder under its name, and a disk that takes no more: no exception, the reason in
        the log, and a right file stays as it was."""
        for kind, data in self.whole().items():
            embed = self.EMBED[kind]
            with self.subTest(kind=kind):
                gone, folder, full = self.tmp / f"gone{kind}", self.tmp / f"folder{kind}", self.tmp / f"full{kind}"
                folder.mkdir()
                full.write_bytes(data)
                with self.assertLogs("improc.provenance", logging.WARNING) as log:
                    self.assertEqual(embed(gone, "sem", "render"), "skipped")
                    self.assertEqual(embed(folder, "sem", "render"), "skipped")
                    no_space = OSError(28, "No space left on device")
                    with mock.patch.object(pv, "_atomic_write", side_effect=no_space), mock.patch("tifffile.tiffcomment", side_effect=no_space):
                        self.assertEqual(embed(full, "sem", "render"), "skipped")
                self.assertFalse(gone.exists())
                self.assertEqual(full.read_bytes(), data)
                for p, line in zip((gone, folder, full), log.output, strict=True):
                    self.assertRegex(line, rf"WARNING:improc\.provenance:provenance \w+ skipped: {re.escape(p.name)} \S+")

    def test_xml_that_cannot_carry_it(self):
        """The same sentences for the OME-XML of a file that is still to be written: it comes back as it was."""
        root = '<OME xmlns="http://www.openmicroscopy.org/Schemas/OME/2016-06">{}</OME>'
        good = root.format('<Image ID="Image:0"><Pixels ID="Pixels:0"/></Image>')
        record = pv.record("sem", "convert")
        self.assertNotEqual(pv.embed_ome_xml(good, record), good)

        def stops(_xml):
            raise RuntimeError("the validator stopped")
        for name, xml, validate in (("empty", "", None), ("cut off", good[:-20], None), ("no image", root.format(""), None),
                                    ("not OME", good.replace("OME", "OTHER"), None), ("bytes that are no text", b"\xff\xfe\x00<OME", None),
                                    ("refused", good, lambda _xml: False), ("validator stops", good, stops)):
            with self.subTest(xml=name), self.assertLogs("improc.provenance", logging.WARNING):
                self.assertEqual(pv.embed_ome_xml(xml, record, validate=validate), xml)

    @unittest.skipIf(qs.arm_problem("sem"), "the packages of SEmProc are not here")
    def test_a_run_in_which_nothing_can_be_embedded(self):
        """docs/PROVENANCE.md: "Embedding never stops a run." SEmProc with a record that fits into no file: every step ends well, every picture is
        there, and the manifest says why the PNGs hold no record."""
        from emproc.sem import cli, synthetic
        synthetic.build_tree(self.tmp / "src")
        cfg = synthetic.write_config(self.tmp / "cfg.yaml", [self.tmp / "src"], self.tmp / "work")
        broken = ValueError("made to fail by the test")
        with mock.patch.object(pv, "_png_chunks", side_effect=broken), mock.patch.object(pv, "_insert_ome_annotation", side_effect=broken), \
                self.assertLogs("improc.provenance", logging.WARNING) as log:
            code, said = quiet(cli.main, ["--config", str(cfg), "--steps", "all"])
        self.assertEqual(code, 0, said)
        work = self.tmp / "work"
        entries = json.loads((work / pv.MANIFEST_NAME).read_text(encoding="utf-8"))["files"]
        pngs = [e for e in entries if e["path"].endswith(".png")]
        tifs = [e for e in entries if e["path"].endswith(".ome.tif")]
        self.assertGreaterEqual((len(pngs), len(tifs)), (12, 6))
        self.assertEqual({e["embedded"] for e in pngs}, {"png: skipped (ValueError: made to fail by the test)"})
        self.assertEqual(sum(" ome-xml skipped" in x for x in log.output), len(tifs))
        self.assertEqual({pv.read_tiff(work / e["path"]) for e in tifs}, {None})
        self.assertEqual({pv.read_png(work / e["path"]) for e in pngs}, {None})
        self.assertEqual(pv.verify_manifest(work / pv.MANIFEST_NAME), [])


@unittest.skipUnless(there("requests", "yaml", "tifffile", "pandas"), "requests is not here (it is in the lmproc environment)")
class TestReferencesOnline(WithFolder):
    NAME = "folderofthisuser"
    PRIVATE = {"USER": "nameofthisuser", "USERNAME": "nameofthisuser", "LOGNAME": "nameofthisuser", "HOSTNAME": "nameofthishost",
               "COMPUTERNAME": "nameofthishost"}

    def test_only_the_identifiers_of_the_list_are_sent(self):
        """docs/PROVENANCE.md, "Guarantees": "`python -m lmproc.qc references --online` sends DOIs to Crossref (and, with `--refresh-open-sources`,
        article identifiers to Europe PMC)", and: "None of them sends a provenance record, an install id or anything about your data". The
        identifiers are those of the table that the package holds (lmproc/qc/references/retrieval_log.csv)."""
        self.assertIn("`python -m lmproc.qc references --online` sends DOIs to Crossref (and, with `--refresh-open-sources`, article identifiers to "
                      "Europe PMC)", DOCUMENT)
        self.assertIn("None of them sends a provenance record, an install id or anything about your data", DOCUMENT)
        import requests
        from lmproc.qc import cli
        with open(ROOT / "lmproc" / "qc" / "references" / "retrieval_log.csv", encoding="utf-8-sig", newline="") as fh:
            listed = list(csv.DictReader(fh))
        crossref = "https://api.crossref.org/works/"
        dois = {crossref + r["doi"] for r in listed}
        bibtex = {f"{crossref}{r['doi']}/transform/application/x-bibtex" for r in listed if r["in_register"] == "yes"}
        europe = {f"https://www.ebi.ac.uk/europepmc/webservices/rest/{r['cache_file'][5:-4]}/fullTextXML" for r in listed
                  if r["cache_file"].startswith("EPMC_")}
        self.assertTrue(all(re.search(r"/PMC\d+/", x) for x in europe))
        self.assertGreater(min(len(dois), len(bibtex), len(europe)), 2)

        out = self.tmp / "qc"
        (out / "_source_cache").mkdir(parents=True)
        (out / "04_control_assignment.csv").write_text("item_id,treatment\nitemofthisuser,treatmentofthisuser\n", encoding="utf-8")
        sent = []

        def send(_adapter, request, **_kw):                     # what requests would write to the connection
            sent.append(request)
            answer = requests.Response()
            answer.status_code, answer.request, answer.url = 200, request, request.url
            answer._content = (b"@article{key_2030,\n DOI={10.1/x}\n}" if request.url.endswith("x-bibtex") else
                               b'{"message": {"title": ["a title"], "author": [{"family": "Name"}], "abstract": "words"}}')
            return answer
        no_connection = mock.Mock(side_effect=AssertionError("a connection was opened"))
        switches = ["references", "--out", str(out), "--allow-unverified"]
        with mock.patch.dict(os.environ, {**self.PRIVATE, "NETRC": str(self.tmp / "no_netrc")}), \
                mock.patch.object(requests.adapters.HTTPAdapter, "send", send), mock.patch("time.sleep"), \
                mock.patch.object(socket, "gethostname", return_value="nameofthishost"), \
                mock.patch.object(socket, "create_connection", no_connection), mock.patch.object(socket.socket, "connect", no_connection):
            self.assertEqual(quiet(cli.main, switches)[0], 0)
            self.assertEqual(sent, [], "a request without --online")
            code, said = quiet(cli.main, [*switches, "--online"])
            self.assertEqual(code, 0, said)
            self.assertEqual({r.url for r in sent}, dois | bibtex)
            code, said = quiet(cli.main, [*switches, "--online", "--refresh-open-sources"])
            self.assertEqual(code, 0, said)
            install_id = pv.install_id()
        self.assertEqual({r.url for r in sent}, dois | bibtex | europe)
        usual = dict(requests.utils.default_headers())          # the name and version of requests, and which answers it can read
        self.assertEqual(set(usual), {"User-Agent", "Accept-Encoding", "Accept", "Connection"})
        run_id = json.loads((out / pv.MANIFEST_NAME).read_text(encoding="utf-8"))["run"]["run_id"]
        self.assertTrue(install_id and run_id)
        for r in sent:
            self.assertEqual((r.method, r.body, dict(r.headers)), ("GET", None, usual), r.url)
            text = r.url + json.dumps(dict(r.headers))
            for word in ("ofthisuser", "ofthishost", install_id, run_id, str(self.tmp), pv.record("lmproc", "qc")["orcid"]):
                self.assertNotIn(word, text)


def layers(data: bytes):
    """The bytes of a file, and all that lies packed in it: members of a ZIP or .npz, gzip, text of a PNG, streams and pages of a PDF."""
    yield data
    if data[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for name in z.namelist():
                yield name.encode("utf-8")
                yield from layers(z.read(name))
    elif data[:2] == b"\x1f\x8b":
        yield from layers(gzip.decompress(data))
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        for kind, payload, _start, _end in pv._png_chunks(data):
            if kind in (b"zTXt", b"iTXt"):                      # keyword, 0, some short fields, and then the text, packed or not
                for i in range(payload.index(b"\0"), len(payload)):
                    with contextlib.suppress(zlib.error):
                        yield zlib.decompress(payload[i:])
                        break
    elif data[:4] == b"%PDF":
        for m in re.finditer(rb"stream\r?\n", data):
            with contextlib.suppress(zlib.error):
                yield zlib.decompressobj().decompress(data[m.end():])
        if there("pypdf"):
            from pypdf import PdfReader
            for page in PdfReader(io.BytesIO(data)).pages:
                yield re.sub(r"\s", "", page.extract_text()).encode("utf-8")


class TestFoldersInOutputs(WithFolder):
    """The runs work in a folder with a name that occurs nowhere else: a file that holds it holds a whole path."""
    NAME = "zqfolderofthisuser7"

    def holding_it(self, folder: Path) -> set:
        words = [self.NAME.encode(c) for c in ("utf-8", "utf-16-le", "utf-16-be")]
        found = set()
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                self.assertNotIn(self.NAME, p.relative_to(folder).as_posix())
                if any(w in part for part in layers(p.read_bytes()) for w in words):
                    found.add(p.relative_to(folder).as_posix())
        return found

    def check(self, folder: Path, arm: str, named: dict, always: set):
        """named: {pattern of the path: words of the document that name such files}. always: files that a run always writes and that hold
        a path, so that a search that finds nothing cannot pass."""
        section = DOCUMENT.split("## Sharing outputs", 1)[1].split("## Status", 1)[0]
        point = re.search(rf"\* {arm}.*?(?= \* | The metadata that the microscope wrote)", section).group(0)
        for words in named.values():
            self.assertIn(words, point)
        found = self.holding_it(folder)
        self.assertLessEqual(always, found)
        self.assertEqual(sorted(n for n in found if not any(re.fullmatch(p, n) for p in named)), [],
                         f"files with the names of the folders that docs/PROVENANCE.md, \"Sharing outputs\", does not name for {arm}")
        manifests = [p for p in folder.rglob("*improc_manifest.json")]
        self.assertTrue(manifests)
        self.assertEqual([n for n in found if n.endswith("improc_manifest.json")], [])

    def test_the_search_itself(self):
        """A name is found in every kind of file that is searched."""
        name = self.NAME.encode("ascii")
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("a.txt", name)

        def chunk(kind, payload):
            return len(payload).to_bytes(4, "big") + kind + payload + zlib.crc32(kind + payload).to_bytes(4, "big")
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"zTXt", b"Source\0\0" + zlib.compress(name)) + chunk(b"IEND", b"")
        for i, data in enumerate((name, self.NAME.encode("utf-16"), packed.getvalue(), gzip.compress(name), png)):
            (self.tmp / f"{i}.bin").write_bytes(data)
        (self.tmp / "without.bin").write_bytes(b"nothing")
        self.assertEqual(self.holding_it(self.tmp), {f"{i}.bin" for i in range(5)})

    @unittest.skipIf(qs.arm_problem("sem"), "the packages of SEmProc are not here")
    def test_semproc(self):
        """docs/PROVENANCE.md, "Sharing outputs": "The record and the manifest hold no absolute path, user name or host name. Many other files that
        a run writes do hold the absolute path of the source file or of the output", and the list of them: "SEmProc: the tables in
        `catalog/` and `convert/`, `errors.csv` of every step, and `acquisition_table.csv`, `run_info.json` and `summary.md` in `report/`." """
        self.assertIn("The record and the manifest hold no absolute path, user name or host name.", DOCUMENT)
        code, said = quiet(qs.main, str(self.tmp / "first"), "sem")
        self.assertEqual(code, 0, said)
        self.check(self.tmp / "first" / "sem" / "work", "SEmProc",
                   {r"(catalog|convert)/[\w-]+\.csv": "the tables in `catalog/` and `convert/`", r"\w+/errors\.csv": "`errors.csv` of every step",
                    r"report/(acquisition_table\.csv|run_info\.json|summary\.md)":
                    "`acquisition_table.csv`, `run_info.json` and `summary.md` in `report/`"},
                   {"catalog/files.csv", "convert/conversion.csv", "report/run_info.json", "report/summary.md"})

    @unittest.skipUnless(there("numpy", "pandas", "yaml", "tifffile", "scipy", "skimage", "zstandard"), "the packages of vEmProc are not here")
    def test_vemproc(self):
        """docs/PROVENANCE.md, "Sharing outputs": "vEmProc: the tables in `inventory/`, `mrc/` and `versions/`, `morphometrics_comparison.csv` and
        `export_log.txt`." Every step, with the exported pictures, twice, so that there are files of an earlier run too."""
        from emproc.vem import cli
        synth = load("improc_promises_vem_synth", ROOT / "tests" / "emproc" / "vem" / "synth.py")
        data, work = synth.write_dataset(self.tmp / "data"), self.tmp / "work"
        cfg = self.tmp / "cfg.yaml"
        synth.write_config(data, work, cfg, export=True)
        for _run in range(2):
            quiet(cli.main, ["--config", str(cfg), "--steps", "all"])
        steps = {p.name for p in work.iterdir()}                # the made-up data hold a damaged file, so the exit code is 1
        self.assertLessEqual({"inventory", "mrc", "truez", "session_index", "session_read", "morpho", "traced", "versions", "mesh"}, steps)
        self.assertTrue(list(work.rglob("*.tif")))
        self.check(work, "vEmProc",
                   {r"(inventory|mrc|versions)/(_superseded/)?[\w-]+\.csv": "the tables in `inventory/`, `mrc/` and `versions/`",
                    r"morpho/(_superseded/)?\w*morphometrics_comparison\w*\.csv": "`morphometrics_comparison.csv`"},
                   {"inventory/inventory.csv", "mrc/mrc_headers.csv"})

    @unittest.skipIf(qs.arm_problem("lm"), "the packages of LmProc, Java or Bio-Formats are not here")
    def test_lmproc_beside_the_images(self):
        """docs/PROVENANCE.md, "Sharing outputs": "LmProc, beside the images: every OME-TIFF (the comment annotation `lmproc/provenance`), every PNG of
        `render` (the text chunks `Source` and `OME-TIFF`), `*.conversion.json`" (and files of `analyse`, which the quick start does not make)."""
        env = dict(os.environ, PYTHONPATH=str(ROOT))            # in a process of its own, because it starts Java
        env.pop("PYTHONSAFEPATH", None)
        r = subprocess.run([sys.executable, "-m", "improc", "quickstart", str(self.tmp / "first"), "--arm", "lm"], cwd=str(self.tmp), env=env,
                           capture_output=True, text=True, errors="replace", timeout=300)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = self.tmp / "first" / "lm" / "out"
        pictures = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.suffix in (".png", ".tif")}
        self.assertGreater(len(pictures), 5)
        self.check(out, "LmProc, beside the images",
                   {r".+/tif/[^/]+\.ome\.tif": "every OME-TIFF (the comment annotation `lmproc/provenance`)",
                    r".+/png/[^/]+\.png": "every PNG of `render` (the text chunks `Source` and `OME-TIFF`)",
                    r".+/meta/[^/]+\.conversion\.json": "`*.conversion.json`"}, pictures)


if __name__ == "__main__":
    unittest.main()
