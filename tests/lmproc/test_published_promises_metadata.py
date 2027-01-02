# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_published_promises_metadata.py -- sentences of the documents of LmProc on the metadata, dates, channels and pictures of
a converted image, on folders that cannot be read and on the network, that had no test of their own or a test of a part only.

Each test gives the sentence word for word, and the document it stands in, in its docstring. The tests hold the program to the
sentence: when one of them fails, the program is to be put right, not the test.

What is tested (whole runs on small made files of five formats; needs Java and Bio-Formats; no microscope file, no network)
    TestWholeRun      one run of all steps over a .lif, .czi, .lsm, .oir and .oif:
                      every detail of the image that Bio-Formats gives is in the OME-TIFF, or its change is in metadata_corrections.csv;
                      every picture of an image shows a channel on the one range that display_ranges.csv states;
                      no Python code of the run asks for a name in the network or opens a connection
    TestChannels      other pixels give the same roles and colours; a name in no table stays grey and is in no merge
    TestRange         which pixels are drawn at full brightness, for a few bright points and for a bright structure
    TestDates         the day of a .lif, .lsm and .oir in the time zone of the configuration, and an image without a date
    TestFolders       a folder that may not be opened is in access_denied.csv and run.log
    TestSchema        an image whose OME-XML breaks the OME schema is refused (known issue 26)
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_published_promises_metadata.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import numpy as np
import pandas as pd
import tifffile
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lif_files as lif  # noqa: E402
import test_analysis as ta  # noqa: E402
import test_core_failure_reporting as core  # noqa: E402
import test_czi_names as czi  # noqa: E402
import test_plane_times as times  # noqa: E402
import vendor_files as vendor  # noqa: E402

STEPS = ("catalog", "convert", "render", "analyse", "report")
NETWORK = {"on": False, "asked": []}


def hook(event, args):
    """What Python itself reports of every connection and of every name that it asks for (an audit hook cannot be taken away again)."""
    if NETWORK["on"] and event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr", "socket.sendto",
                                   "urllib.Request", "http.client.connect", "ftplib.connect", "smtplib.connect"):
        NETWORK["asked"].append((event, repr(args[1:])[:200]))


sys.addaudithook(hook)


def lif_time(when: dt.datetime) -> str:
    """The time of an image as LAS X writes it: tenths of a microsecond since 1601, hexadecimal."""
    n = int((when - dt.datetime(1601, 1, 1)).total_seconds()) * 10 ** 7
    return f'<TimeStampList NumberOfTimeStamps="1">{n:x}</TimeStampList></Image>'


class Folders:
    """A source folder, an output folder and the configuration of a run."""

    def __init__(self, **changes):
        self.keep = tempfile.TemporaryDirectory()
        tmp = os.path.realpath(self.keep.name)
        self.src, self.out = os.path.join(tmp, "src", "2030_01_01_test"), os.path.join(tmp, "out")
        for folder in (self.src, os.path.join(tmp, "cfg")):
            os.makedirs(folder)
        self.cfg = ta.base_cfg(self.out)
        self.cfg.update(sources=[os.path.dirname(self.src)], config_dir=os.path.join(tmp, "cfg"), timezone="Etc/UTC",
                        undated={"inherit_container_date": True, "action": "convert"}, **changes)
        self.wd = self.cfg["work_dir"]

    def run(self, *steps):
        """({step: number of failed items}, the lines of run.log)."""
        from improc import provenance as pv
        from lmproc import cli
        logs = []
        pv.start_run(None)
        failed = cli.run_steps(core.ns(), self.cfg, self.wd, list(steps), core.VERSIONS, lambda *x, at=None: logs.append(" ".join(map(str, x))))
        return failed, logs

    def series(self):
        return pd.read_csv(os.path.join(self.wd, "catalog_series.csv"), dtype=str, keep_default_na=False)

    def report(self, name):
        return pd.read_csv(os.path.join(self.wd, "reports", name), dtype=str, keep_default_na=False)

    def find(self, name):
        return next(os.path.join(d, name) for d, _, names in os.walk(self.out) if name in names and "_superseded" not in d)

    def pictures(self, base):
        """{variant: pixels} of the pictures that `render` made of one image, without the scale bar being looked for."""
        found = {}
        for d, _, names in os.walk(self.out):
            if os.path.basename(d) == "png" and "_superseded" not in d:
                found.update({n[len(base) + 2:-4]: np.asarray(Image.open(os.path.join(d, n)).convert("RGB")) for n in names
                              if n.startswith(base + "__") and n.endswith(".png")})
        return found


class WithBioFormats(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        why = core.java_missing()
        if why:
            raise unittest.SkipTest(why)
        from lmproc.bf import start_jvm
        start_jvm()

    def folders(self, **changes):
        f = Folders(**changes)
        self.addCleanup(f.keep.cleanup)
        return f


# units of the OME schema that occur here -> (the unit they are compared in, factor)
UNITS = {"ms": ("s", 1e-3), "s": ("s", 1.0), "nm": ("\u00b5m", 1e-3), "\u00b5m": ("\u00b5m", 1.0), "mm": ("\u00b5m", 1e3)}


def details(ome, number: int) -> dict:
    """{path of the element with its number, and the attribute: value} of one <Image> of an OME-XML and of the <Instrument> (objective,
    detectors, lasers, filters) that it names. Numbers are numbers, and a value with a
    unit is one pair. Left out: where the planes lie in the file, and references to annotations (LmProc adds its own)."""
    out = {}

    def walk(e, path):
        attributes = dict(e.attrib)
        for k in [k for k in attributes if k.endswith("Unit") and k[:-4] in attributes]:
            unit, factor = UNITS.get(attributes[k], (attributes[k], 1.0))
            attributes[k[:-4]] = (round(float(attributes[k[:-4]]) * factor, 9), unit)
            del attributes[k]
        for k, v in attributes.items():
            try:
                v = v if isinstance(v, tuple) else float(v)
            except ValueError:
                pass
            out[f"{path}@{k}"] = v
        if (e.text or "").strip():
            out[path] = e.text.strip()
        count = {}
        for c in e:
            tag = c.tag.rpartition("}")[2]
            if tag not in ("AnnotationRef", "TiffData", "MetadataOnly", "BinData"):
                walk(c, f"{path}/{tag}[{count.setdefault(tag, 0)}]")
                count[tag] += 1
    image = [e for e in ome if e.tag.endswith("}Image")][number]
    walk(image, "Image")
    named = {e.get("ID") for e in image if e.tag.endswith("}InstrumentRef")}
    for e in ome:
        if e.tag.endswith("}Instrument") and e.get("ID") in named:
            walk(e, "Instrument")
    return out


def field_of(path: str) -> str:
    """The name that metadata_corrections.csv uses for a detail: `Channel[1].Name`, `Pixels.TimeIncrement`, `Plane.DeltaT`, `Image.Name`."""
    channel = re.match(r"Image/Pixels\[0\]/(Channel\[\d+\])(?:/(\w+)\[\d+\])*?(?:/(LightSourceSettings)\[0\])?(?:@(\w+))?$", path)
    if channel:
        return f"{channel[1]}.{channel[3] or channel[4]}"
    element, _, attribute = path.partition("@")
    return f"{re.sub(r'.*/', '', element).split('[')[0]}.{attribute}"


class TestWholeRun(WithBioFormats):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.f = f = Folders()
        cls.addClassCleanup(f.keep.cleanup)
        stamp = lif_time(dt.datetime(2030, 6, 1, 12))
        lif.write_lif(os.path.join(f.src, "a.lif"), [(n, x.replace("</Image>", stamp), p) for n, x, p in (
            lif.sequential("scan"),                                     # the three dyes are given to the wrong channels
            lif.sequential("colours", luts=("Blue", "Red", "Green")),   # what belongs to which channel cannot be known: taken out
            lif.image("one", ("Blue", "Green"), lif.setting({1: ("Leica/DAPI", "Blue"), 2: ("Leica/FITC", "Green")}, {405: 1})))])
        channels = '<Channel Id="Channel:{0}" Name="{1}"><Fluor>{1}</Fluor><EmissionWavelength>{2}</EmissionWavelength></Channel>'
        czi.write_czi(os.path.join(f.src, "z.czi"), [(czi.picture(k), {"C": k}) for k in range(2)], info=(
            "<Image><AcquisitionDateAndTime>2030-01-06T10:30:00Z</AcquisitionDateAndTime><Dimensions><Channels>"
            + channels.format(0, "EGFP", 509) + channels.format(1, "mCherry", 610) + "</Channels></Dimensions></Image>"))
        vendor.write_lsm(os.path.join(f.src, "l.lsm"), np.stack([vendor.image((2, 16, 24), seed=k) for k in range(4)]), z=2, t=2)
        times.write_oir(os.path.join(f.src, "o.oir"), [0.0, 2500.0, 4000.0])        # Bio-Formats gives the times 0, 2 and 4 s
        vendor.write_oif(os.path.join(f.src, "f.oif"), {f"C00{c}Z00{z}": vendor.image((16, 24), seed=9 * c + z) for c in (1, 2) for z in (1, 2)},
                         {"X": 24, "Y": 16, "C": 2, "Z": 2}, "XYCZ")
        NETWORK.update(on=True, asked=[])
        try:
            cls.failed, cls.logs = f.run(*STEPS)
        finally:
            NETWORK["on"] = False
        cls.rows = [r for _, r in f.series().iterrows()]

    def test_the_run_itself(self):
        self.assertFalse([k for k, v in self.failed.items() if v], self.logs)
        self.assertEqual({(os.path.basename(r.path), r.action) for r in self.rows}, {(n, "convert") for n in ("a.lif", "z.czi", "l.lsm", "o.oir", "f.oif")})

    def test_every_detail_is_that_of_the_original_or_its_change_is_listed(self):
        """lmproc/README.md: "empty OME fields are filled from vendor keys, non-empty fields are not overwritten, with two corrections of what
        Bio-Formats gives to the wrong channel", further corrections since 1.4.1, and "every change is listed in `metadata_corrections.csv`".
        Compared with what Bio-Formats itself gives for the source file, without LmProc."""
        from loci.common.services import ServiceFactory
        from loci.formats import ImageReader, MetadataTools
        from loci.formats.services import OMEXMLService
        service = ServiceFactory().getInstance(OMEXMLService)
        listed = {}
        for r in self.f.report("metadata_corrections.csv").itertuples():
            listed.setdefault(r.image, []).append(r.field)
        seen = set()
        for row in self.rows:
            with self.subTest(image=row.out_base):
                reader, store = ImageReader(), MetadataTools.createOMEXMLMetadata()
                reader.setMetadataStore(store)
                try:
                    reader.setId(row.path)
                    given = ET.fromstring(str(service.getOMEXML(store)))
                finally:
                    reader.close()
                a = details(given, int(row.series))
                with tifffile.TiffFile(row.out_tif) as tf:
                    b = details(ET.fromstring(tf.ome_metadata), 0)
                self.assertTrue([k for k in a if k.startswith("Instrument/")] or not row.path.endswith((".lif", ".oif")))
                self.assertGreater(len(a), 20)
                changed = {field_of(k) for k in {*a, *b} if a.get(k) != b.get(k)}
                rows = {re.sub(r"\((corrected|removed)\)$", "", x) for x in listed.get(row.out_base, [])}
                self.assertEqual(changed, rows)
                seen |= {re.sub(r"\[\d\]", "", x) for x in changed}
        # the changes that these files are made for were there to be found
        self.assertLessEqual({"Channel.Name", "Channel.ExcitationWavelength", "Channel.LightSourceSettings", "Plane.DeltaT", "Pixels.TimeIncrement"}, seen)

    def test_one_range_for_a_channel_in_every_picture(self):
        """WORKFLOW.md, section 3.3: "One linear display range per channel and projection, shared by every PNG of that image so that a channel looks
        the same alone and in merges: lo, hi = percentiles of the projection", "v = clip((x - lo)/(hi - lo), 0, 1), no gamma", and "Merge = additive RGB
        of v x colour, clipped to [0, 1], x 255". Every picture of the .lif and .czi images is made again from the OME-TIFF."""
        table = self.f.report("display_ranges.csv")
        colours = {"blue": (0, 0, 1), "green": (0, 1, 0), "red": (1, 0, 0), "grey": (1, 1, 1)}
        compared = set()
        for row in (r for r in self.rows if r.path.endswith((".lif", ".czi"))):
            planes = tifffile.imread(row.out_tif).astype(float)
            mine = table[table["base"] == row.out_base]
            for c, of_channel in mine.groupby("channel"):
                self.assertGreater(len(of_channel), 2)                     # alone in colour, alone in grey, in a merge
                self.assertEqual(len(set(zip(of_channel["lo"], of_channel["hi"]))), 1, (row.out_base, c))
                for value, per_cent in ((of_channel["lo"].iloc[0], 1), (of_channel["hi"].iloc[0], 99.99)):
                    self.assertAlmostEqual(float(value), np.percentile(planes[int(c)], per_cent), places=2)
            pictures = self.f.pictures(row.out_base)
            self.assertEqual(set(pictures), set(mine["variant"]))
            for variant, shown in mine.groupby("variant"):
                want = np.zeros((*planes.shape[1:], 3))
                for r in shown.itertuples():
                    v = np.clip((planes[int(r.channel)] - float(r.lo)) / (float(r.hi) - float(r.lo)), 0, 1)
                    want += v[..., None] * np.array(colours["grey" if variant.endswith("_grey") else r.colour])
                self.assertLessEqual(np.abs(pictures[variant] - np.clip(want, 0, 1) * 255).max(), 1.0, (row.out_base, variant))
                compared.add((row.out_base, variant))
        self.assertGreater(len(compared), 20)

    def test_no_connection_is_made(self):
        """README.md: "Every other command makes no network connection". All steps of LmProc, as Python itself reports it; what Java does is in
        test_published_promises.py."""
        self.assertEqual(NETWORK["asked"], [])
        import socket                                        # the hook does report one: a name that is this computer
        NETWORK.update(on=True, asked=[])
        try:
            socket.getaddrinfo("127.0.0.1", 9)
        finally:
            NETWORK["on"] = False
        self.assertEqual([e for e, _ in NETWORK["asked"]], ["socket.getaddrinfo"])
        NETWORK["asked"] = []


class TestChannels(WithBioFormats):
    # two names that the table holds, and names that it does not: other languages, and short names of somebody's own
    NAMES = {"EGFP": ("FL", "green"), "mCherry": ("FL", "red"), "Lichtbild": ("UNKNOWN", ""), "Kanal 7": ("UNKNOWN", ""), "champ clair": ("UNKNOWN", ""), "marker_x": ("UNKNOWN", "")}

    def write(self, f, pixels):
        """A .czi with these names, and a .lif with three dyes. pixels(shape) gives the pixels of one channel."""
        info = "<Image><AcquisitionDateAndTime>2030-01-06T10:30:00Z</AcquisitionDateAndTime><Dimensions><Channels>" + "".join(
            f'<Channel Id="Channel:{c}" Name="{n}"/>' for c, n in enumerate(self.NAMES)) + "</Channels></Dimensions></Image>"
        czi.write_czi(os.path.join(f.src, "z.czi"), [(pixels((24, 20)), {"C": c}) for c in range(len(self.NAMES))], info=info)
        lif.write_lif(os.path.join(f.src, "a.lif"), [lif.sequential("scan", pixels=np.stack([pixels((16, 24)) for _ in range(3)]))])

    def test_other_pixels_give_the_same_roles_and_colours(self):
        """WORKFLOW.md, section 3.1: "Channel roles and colours (`channels.py`), from vendor metadata only; pixel values are never looked at." """
        random, found = np.random.default_rng(5), []
        for pixels in (lambda shape: random.integers(1, 60000, shape).astype("uint16"),               # noise
                       lambda shape: np.zeros(shape, "uint16"),                                        # nothing
                       lambda shape: (40000 - random.poisson(300, shape)).astype("uint16")):            # bright and even, like transmitted light
            f = self.folders()
            self.write(f, pixels)
            f.run("catalog")
            found.append({(r.ext, r.series): json.loads(r.channels) for r in f.series().itertuples()})
        self.assertEqual({k: len(v) for k, v in found[0].items()}, {(".lif", "0"): 3, (".czi", "0"): len(self.NAMES)})
        self.assertEqual({c["role"] for c in found[0][".lif", "0"]}, {"FL"})
        self.assertEqual(found[1], found[0])
        self.assertEqual(found[2], found[0])

    def test_a_name_in_no_table_is_grey_and_in_no_merge(self):
        """The same section: "`UNKNOWN` (not recognised: grey only, never merged, flagged for a person)"."""
        f = self.folders()
        random = np.random.default_rng(6)
        self.write(f, lambda shape: random.integers(1, 60000, shape).astype("uint16"))
        failed, logs = f.run("catalog", "convert", "render", "report")
        self.assertFalse([k for k, v in failed.items() if v], logs)
        row = next(r for r in f.series().itertuples() if r.ext == ".czi")
        self.assertEqual({c["name"]: (c["role"], c["colour"] or "") for c in json.loads(row.channels)}, self.NAMES)
        table = f.report("display_ranges.csv")
        shown = {}
        for r in table[table["base"] == row.out_base].itertuples():
            shown.setdefault(r.name, set()).add(r.variant)
        for name, (role, _) in self.NAMES.items():
            if role == "UNKNOWN":
                self.assertEqual([v.endswith("_grey") for v in shown[name]], [True], (name, shown[name]))
                (variant,) = shown[name]
                picture = f.pictures(row.out_base)[variant]
                np.testing.assert_array_equal(picture, picture[..., :1].repeat(3, axis=-1))
            else:
                self.assertTrue([v for v in shown[name] if v.startswith("merge")])
        flagged = f.report("channel_table.csv")
        self.assertEqual({r.name for r in flagged[flagged["role"] == "UNKNOWN"].itertuples()}, {n for n, (role, _) in self.NAMES.items() if role == "UNKNOWN"})


class TestRange(WithBioFormats):
    def test_the_brightest_pixels(self):
        """WORKFLOW.md, section 3.3: "bright structures that cover more than 0.01 % of the image are not clipped; the brightest 0.01 % of the pixels (26 of
        512 x 512) are drawn at full brightness, and `display_ranges.csv` has their share (`saturated_fraction`)". So a few bright points on an even
        background are all white, whatever their values (known issue 202), and a structure of 1 % keeps its steps."""
        even = np.random.default_rng(7).integers(100, 110, (2, 512, 512)).astype("uint16")
        points, structure = even
        points[100:120:4, 100:120:4] = np.arange(1000, 26000, 1000).reshape(5, 5)          # 25 points, each with another value
        structure[200:250, 200:252] = np.linspace(1000, 4000, 52)                          # 2600 pixels in 52 steps
        f = self.folders()
        czi.write_czi(os.path.join(f.src, "z.czi"), [(points, {"C": 0}), (structure, {"C": 1})], info=(
            "<Image><AcquisitionDateAndTime>2030-01-06T10:30:00Z</AcquisitionDateAndTime></Image>"))
        failed, logs = f.run("catalog", "convert", "render", "report")
        self.assertFalse([k for k, v in failed.items() if v], logs)
        got = [p[..., 0] for _, p in sorted(f.pictures("z").items())]
        self.assertEqual(len(got), 2)
        table = f.report("display_ranges.csv").sort_values("channel")
        self.assertEqual(set(got[0][100:120:4, 100:120:4].ravel()), {255})
        self.assertLess(float(table["hi"].iloc[0]), 1000)
        self.assertLess(float(table["saturated_fraction"].iloc[0]), 0.1)
        steps = got[1][200:250, 200:252]
        self.assertGreaterEqual(len(set(steps[0])), 50)
        self.assertLess(steps[0, 0], 80)
        self.assertLess(float(table["saturated_fraction"].iloc[1]), 0.0003)                # the brightest step, 50 pixels, is the highest value


class TestDates(WithBioFormats):
    def test_the_day_in_the_zone_of_the_configuration(self):
        """lmproc/README.md: "dates come from the file metadata (UTC converted to the configured time zone); an undated series is held". A .lif states UTC;
        a .lsm the clock of its computer, which is used as it is. The .czi and the .oif have such a test elsewhere."""
        f = self.folders()
        f.cfg.update(timezone="Etc/GMT+8", undated={"inherit_container_date": True, "action": "hold"})                     # 8 hours behind UTC
        early, late = lif_time(dt.datetime(2030, 1, 6, 7, 59)), lif_time(dt.datetime(2030, 1, 6, 8, 1))
        for name, images in {"dated": [("early", early), ("late", late), ("none", "</Image>")], "one_day": [("a", late), ("none", "</Image>")],
                             "undated": [("none", "</Image>")]}.items():
            made = []
            for k, (image, stamp) in enumerate(images):
                n, xml, _ = lif.sequential(image)
                made.append((n, xml.replace("</Image>", stamp), np.random.default_rng([k, len(name)]).integers(1, 999, (3, 16, 24)).astype("<u2").tobytes()))
            lif.write_lif(os.path.join(f.src, name + ".lif"), made)
        _, logs = f.run("catalog")
        got = {(r.stem, r.series): (r.acq_local_date, r.action) for r in f.series().itertuples()}
        self.assertEqual(got, {
            ("dated", "0"): ("2030-01-05", "convert"), ("dated", "1"): ("2030-01-06", "convert"),
            ("dated", "2"): ("", "hold:NODATE"),                                    # two days in this file: neither is taken
            ("one_day", "0"): ("2030-01-06", "convert"), ("one_day", "1"): ("2030-01-06", "convert"),         # the only day of the file
            ("undated", "0"): ("", "hold:NODATE")}, logs)


class TestFolders(WithBioFormats):
    def test_a_folder_that_may_not_be_opened_is_listed(self):
        """WORKFLOW.md, section 3.1: "Folders that cannot be listed are recorded in `access_denied.csv` and `run.log`; they are not treated as absent."
        The system refuses to list one folder here, in the place where it would do so for a person without the right (a real right can be taken
        away on some systems only, and not from an administrator)."""
        f = self.folders()
        closed = os.path.join(f.src, "closed")
        os.makedirs(closed)
        for folder, name in ((f.src, "a"), (closed, "b")):
            lif.write_lif(os.path.join(folder, name + ".lif"), [lif.sequential(name)])
        real = os.scandir

        def scandir(path="."):
            if os.path.normcase(os.path.abspath(os.fspath(path))) == os.path.normcase(closed):
                raise PermissionError(13, "Permission denied", os.fspath(path))
            return real(path)
        with mock.patch("os.scandir", scandir):
            failed, logs = f.run("catalog")
        table = pd.read_csv(os.path.join(f.wd, "access_denied.csv"), dtype=str, keep_default_na=False)
        self.assertEqual([(os.path.normcase(r.path), r.error, r.errno) for r in table.itertuples()],
                         [(os.path.normcase(closed), "PermissionError: Permission denied", "13")])
        self.assertTrue([x for x in logs if "denied: " in x and closed in x], logs)
        self.assertTrue(failed["catalog"])                                        # and the run does not end with exit code 0
        self.assertEqual({r.stem for r in f.series().itertuples()}, {"a"})


class TestSchema(WithBioFormats):
    def test_an_image_whose_ome_xml_breaks_the_schema_is_refused(self):
        """KNOWN_ISSUES.md, Limits of the checks: "ImProc can find such a fault (by the second decoder, the schema check or a read error) and refuse
        the series". Entry 26: Bio-Formats 8.0.0 gave a dichroic of some .czi an
        ID without its prefix. 9.0.0 does not, so such an ID is put in here, after Bio-Formats has read the file; its own validator judges it."""
        from lmproc import convert
        f = self.folders()
        czi.write_czi(os.path.join(f.src, "z.czi"), [(czi.picture(1), {})], info=(
            "<Image><AcquisitionDateAndTime>2030-01-06T10:30:00Z</AcquisitionDateAndTime></Image>"))
        real = convert.ome_xml_with_tiffdata

        def with_the_fault(service, meta, *more, **named):
            meta.setInstrumentID("Instrument:0", 0)
            meta.setDichroicID("0", 0, 0)                                         # `Dichroic:0` would be right
            return real(service, meta, *more, **named)
        with mock.patch.object(convert, "ome_xml_with_tiffdata", with_the_fault):
            failed, logs = f.run("catalog", "convert")
        self.assertTrue(failed["convert"], logs)
        with open(f.find("z.conversion.json"), encoding="utf8") as fh:
            record = json.load(fh)
        self.assertEqual((record["status"], record["verification"]["ome_xml_schema_valid"]), ("FAILED_VERIFICATION", False))
        self.assertEqual([os.path.basename(d) for d, _, names in os.walk(f.out) for n in names if n.endswith(".ome.tif")], ["_failed"])
        f.run("catalog", "convert")                                               # without the fault the same file is converted
        with open(f.find("z.conversion.json"), encoding="utf8") as fh:
            self.assertEqual(json.load(fh)["status"], "ok")


if __name__ == "__main__":
    unittest.main(verbosity=2)
