# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of catalogue rules (dates, LAS X structure, projections, dated annotation windows, scale bars,
duplicates and exclusion), on SYNTHETIC data only. Every session, file and label name is invented.

    conda activate lmproc
    python -m unittest discover -s tests/lmproc -p test_catalog_rules.py -v      (repository root)

Covered:
  1  undated series never crash: LIF child -> parent date, container date,
     otherwise NODATE (held, listed in folder_date_issues.csv); folder_name(None);
     undated.action 'convert' with dated and undated series in one folder; session and image names that are
     all digits; image names in other letters than A to Z, image and session names such as NA (KNOWN_ISSUES 82)
  2  LIF channel descriptions: only the image's OWN ChannelDescription entries
     (synthetic LIF-like XML with nested FLIM-analysis children)
  3  lasx_derived rule (child of an image; '* separated' names)
  4  cs_projection: class, __CSMIP / __DECON__CSMIP names, date from parent
  5  dated annotation windows: every boundary, legacy single cutoff, undated,
     primary-label prefixes (ambiguity, level rule) and their neutral default
  6  scale bars: nice length, drawn length = length_um / um_per_px (+-1 px)
     incl. a 4x block-averaged case, uncalibrated -> no bar + listed,
     PNG text chunks; render_series end-to-end from a synthetic proj.npz
  7  content duplicates: backup copy of a .vsi+.ets and of a .lif detected,
     canonical = non-backup path; same size, different bytes = not duplicate
  8  exclude_paths on whole path components ('_temp' vs '_temp2'), names,
     legacy prefix mode
None of these tests needs Java; they run wherever numpy/pandas/Pillow do.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from lmproc import catalog as cat  # noqa: E402
from lmproc import constructs as cons  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc import scalebar as sbar  # noqa: E402

D = dt.date
TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")


# Invented annotation windows (lmproc.constructs); every name, regex and date is a placeholder.
CONSTRUCTS = {
    "undated_label": "TODO: no acquisition date - construct not assigned",
    "outside_label": "TODO: date outside every construct window",
    "primary_label_prefixes": ["GeneX"],
    "windows": [
        {"name": "vector_1", "start": None, "end": "2030-10-01", "rules": [
            {"match": r"(?i)gx[-_ ]?1(?!\d)", "label": "GeneX1-FP1 (vector 1, C-terminal FP1)", "fp_channel": "green"},
            {"match": r"(?i)gx[-_ ]?4(?!\d)", "label": "GeneX4-FP1 (vector 1, C-terminal FP1)", "fp_channel": "green"},
            {"match": r"(?i)(ctrl|control)", "label": "control (no fusion)", "fp_channel": ""},
            {"match": r"(?i)gxr4", "label": "GeneX4-FP1 (vector 1, C-terminal FP1)", "fp_channel": "green"},
            {"match": r"(?i)fp[-_ ]?mbd", "label": "FP-MBD (expression control; no fusion)", "fp_channel": "green"}]},
        {"name": "not_stated", "start": "2030-10-01", "end": "2030-10-17",
         "label": "TODO: construct not stated for 2030-10-01..16", "fp_channel": ""},
        {"name": "vector_2", "start": "2030-10-17", "end": None, "rules": [
            {"match": r"(?i)gx[-_ ]?1(?!\d)", "label": "GeneX1-FP2 (vector 2, C-terminal FP2)", "fp_channel": "green"},
            {"match": r"(?i)gx[-_ ]?4(?!\d)", "label": "GeneX4-FP3 (vector 2, C-terminal FP3)", "fp_channel": "red"}]},
    ],
}


def base_cfg(tmp):
    """Minimal catalogue config: the template config/lmproc/pipeline.example.yaml with test paths."""
    import yaml
    with open(TEMPLATE, encoding="utf8") as fh:
        cfg = yaml.safe_load(fh)
    assert cfg["timezone"] == "<iana-time-zone>"   # the template holds a placeholder, no site default
    cfg["timezone"] = "Etc/GMT+8"                 # invented test site: fixed UTC-8 (POSIX sign convention)
    # output_root is only used to build path strings here; a short one keeps the
    # MAX_PATH guard from tripping on long temp-folder names
    cfg.update(config_dir=tmp, output_root=os.path.splitdrive(tmp)[0] + os.sep + "o",
               work_dir=os.path.join(tmp, "wd"))
    return cfg


def series_row(**kw):
    """One catalogue series row with neutral defaults."""
    r = dict(series=0, name="img", size_x=64, size_y=64, size_z=1, size_c=1, size_t=1,
             channels="[]", enrich="{}", action="convert", series_class="", derived_rule="",
             parent_acquisition="", acquisition_date=None, path="", rel="", root="R", session="",
             file_class="raw", stem="", ext=".vsi", payload_bytes=1)
    r.update(kw)
    return r


# --------------------------------------------------------------------------
class TestUndated(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_undated_")
        self.cfg = base_cfg(self.tmp)

    def test_an_image_that_is_filed_under_the_name_of_another_folder_is_in_the_table_of_dates(self):
        """Known issue 473: day 4 of a time series gets the name of the experiment of that day, and folder_date_issues.csv had no row for it."""
        own, other = "2030_11_04_growth", "2030_11_08_drug"
        rows = [series_row(series=k, acquisition_date=f"2030-11-{d:02d}T20:00:00", path=os.path.join("R", x, n + ".vsi"), rel=os.path.join(x, n + ".vsi"), session=x, stem=n)
                for k, (x, n, d) in enumerate([(own, "day0", 4), (own, "day4", 8), (own, "day5", 9), (other, "a", 8)])]
        s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, all_sessions=[own, other])
        self.assertEqual(list(s.name_session), [own, other, own, other])                 # the rule itself is as before
        from lmproc.report import folder_date_issues
        for table in (s, s.astype(str)):                                                 # as catalog has it, and as report reads it
            f = folder_date_issues(table)
            f = f[f.status == "FILED_UNDER_OTHER_FOLDER"]
            self.assertEqual(f[["session_folder", "date_in_name", "acquisition_dates", "n_series", "path", "filed_under"]].values.tolist(),
                             [[own, "2030-11-04", "2030-11-08", 1, rows[1]["path"], other]])
        s = cat.assign_dates_and_names(pd.DataFrame([rows[0], rows[2], rows[3]]), self.cfg, all_sessions=[own, other])
        self.assertNotIn("FILED_UNDER_OTHER_FOLDER", set(folder_date_issues(s).status))

    def test_a_copy_of_a_lost_file_is_known_by_its_content(self):
        """Known issue 474: any converted file of the same name was called the copy of a file without pixels."""
        def write(rel, data):
            path = os.path.join(self.tmp, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
            return path
        a, b = bytes(range(256)) * 400, bytes(reversed(range(256))) * 400
        made = [write("s1/Image_01.vsi", a), write("s2/Image_01.vsi", b), write("s3/scan.oir", a)]
        cases = [("lost/Image_01.vsi", b, "header_only", made[1]),                      # the same bytes: a copy of the second one
                 ("other/image_01.vsi", b[:-1] + b"x", "header_only", ""),              # the same name and size, another recording
                 ("cut/scan.oir", a[:70000], "unreadable", made[2]),                    # a copy that broke off
                 ("short/scan.oir", a[:5000], "unreadable", ""), ("empty/scan.oir", b"", "unreadable", ""),
                 ("gone/scan.oir", b[:70000], "unreadable", ""),
                 ("s3/sub/scan.oir", b[:70000], "unreadable", "")]
        paths = made + [write(rel, data) for rel, data, *_ in cases]
        files = pd.DataFrame(dict(path=paths, name=[os.path.basename(p) for p in paths], file_class=["raw"] * 3 + [c for _, _, c, _ in cases],
                                  session=[os.path.basename(os.path.dirname(p)) for p in paths], rel_in_session=[os.path.basename(p) for p in paths], canonical_copy=""))
        self.assertEqual(cat.converted_copies(files, set(made)), [""] * 3 + [want for *_, want in cases])
        self.assertEqual(cat.converted_copies(files, set()), [""] * len(files))
        two = pd.concat([files.iloc[[0]], files.iloc[[5]].assign(session="S1", rel_in_session="image_01.vsi"),     # the same place in another source
                         files.iloc[[4]].assign(file_class="duplicate", canonical_copy=made[2])])
        self.assertEqual(cat.converted_copies(two, set(made)), ["", made[0], made[2]])
        # two microscopes with a session folder of the same name: the place is the same, the recording is another one
        for c in ("header_only", "unreadable"):
            two = pd.concat([files.iloc[[0]], files.iloc[[4]].assign(session="s1", rel_in_session="Image_01.vsi", file_class=c)])
            for canonical in ("", made[0]):
                self.assertEqual(cat.converted_copies(two.assign(canonical_copy=["", canonical]), set(made)), ["", ""])

    def test_folder_name_none(self):
        self.assertEqual(nm.folder_name(None, "Ab", "x y"), "NODATE_Ab_x_y")

    def test_lif_child_and_container_and_nodate(self):
        sess = "26_10_2030_Stellaris_Ab_assay"
        lif = os.path.join("R", sess, "a.lif")
        other = os.path.join("R", "X_undated", "b.lif")
        rows = [
            # dated acquisition + undated FLIM child -> parent's date
            series_row(series=0, name="Series001", acquisition_date="2030-10-26T20:00:00", path=lif,
                       rel=os.path.join(sess, "a.lif"), session=sess, stem="a", ext=".lif"),
            series_row(series=1, name="Series001/FLIM/Phasor Real", path=lif, rel=os.path.join(sess, "a.lif"),
                       session=sess, stem="a", ext=".lif", series_class="lasx_derived",
                       derived_rule="child of image 'Series001/FLIM'", parent_acquisition="Series001",
                       action="skip:lasx_derived"),
            # undated top-level image in the same single-date container -> container date
            series_row(series=2, name="Image009", path=lif, rel=os.path.join(sess, "a.lif"), session=sess,
                       stem="a", ext=".lif"),
            # a container with no dated series at all -> NODATE, held, never crashes
            series_row(series=0, name="Image001", path=other, rel=os.path.join("X_undated", "b.lif"),
                       session="X_undated", stem="b", ext=".lif"),
        ]
        s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, all_sessions=[sess, "X_undated"])
        # UTC 20:00 on 26 Oct = 13:00 PDT, same day
        self.assertEqual(s.acq_local_date[1], D(2030, 10, 26))
        self.assertTrue(s.date_source[1].startswith("lif-parent-acquisition"))
        self.assertEqual(s.acq_local_date[2], D(2030, 10, 26))
        self.assertEqual(s.date_source[2], "container-file-single-date")
        self.assertIsNone(s.acq_local_date[3])
        self.assertEqual(s.action[3], "hold:NODATE")
        self.assertEqual(s.out_folder[3], "")
        from lmproc.report import folder_date_issues
        fdi = folder_date_issues(s)
        self.assertEqual(fdi[fdi.status == "NODATE"].path.tolist(), [other])

    def test_a_tile_scan_over_midnight_stays_in_one_folder(self):
        """Each tile has its own time since known issue 566; the date of the names is that of the first one."""
        p = os.path.join("R", "S", "m.lif")
        rows = [series_row(series=i, name=name, acquisition_date=when, path=p, rel="S/m.lif", session="S", stem="m", ext=".lif", lif_uuid=uuid)
                for i, (name, when, uuid) in enumerate((("Scan", "2030-10-16T07:59:58", "u"), ("Scan", "2030-10-16T08:00:02", "u"), ("B", "2030-10-16T08:00:09", "v")))]
        s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, all_sessions=["S"])
        self.assertEqual(s.acq_local_date.tolist(), [D(2030, 10, 15), D(2030, 10, 15), D(2030, 10, 16)])

    def test_container_with_two_dates_is_not_defensible(self):
        p = os.path.join("R", "S", "m.lif")
        rows = [series_row(series=0, name="A", acquisition_date="2030-10-15T18:00:00", path=p, rel="S/m.lif",
                           session="S", stem="m", ext=".lif"),
                series_row(series=1, name="B", acquisition_date="2030-10-23T18:00:00", path=p, rel="S/m.lif",
                           session="S", stem="m", ext=".lif"),
                series_row(series=2, name="C", path=p, rel="S/m.lif", session="S", stem="m", ext=".lif")]
        s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, all_sessions=["S"])
        self.assertIsNone(s.acq_local_date[2])
        self.assertTrue(s.date_source[2].startswith("NODATE"))
        self.assertEqual(s.action[2], "hold:NODATE")

    def test_undated_action_convert_lists_undated_series_and_never_crashes(self):
        """undated.action 'convert': undated series keep the action 'convert' (NODATE_ folders).
        A dated session folder that holds dated AND undated series must not crash
        folder_date_issues (pandas >= 3 keeps NaN in Series.astype(str)); the undated
        series are listed as NODATE, and only dated images decide FOLDER_DATE_MISMATCH."""
        cfg = dict(self.cfg, undated={"inherit_container_date": True, "action": "convert"})
        mixed, only_undated, wrong = "26_10_2030_assay_a", "27_10_2030_assay_b", "28_10_2030_assay_c"

        def row(sess, stem, **kw):
            return series_row(name=stem.upper(), path=os.path.join("R", sess, stem + ".vsi"),
                              rel=os.path.join(sess, stem + ".vsi"), session=sess, stem=stem, **kw)
        rows = [row(mixed, "a1", acquisition_date="2030-10-26T20:00:00"),   # 13:00 local, matches the folder
                row(mixed, "a2"),                                            # undated, own container
                row(only_undated, "b1"),                                     # undated, nothing dated in folder
                row(wrong, "c1", acquisition_date="2030-10-15T20:00:00"),    # dated, folder says 28 Oct
                row(wrong, "c2")]                                            # undated
        s = cat.assign_dates_and_names(pd.DataFrame(rows), cfg, all_sessions=[mixed, only_undated, wrong])
        undated = [1, 2, 4]
        self.assertEqual(s.date_status[undated].tolist(), ["NODATE"] * 3)
        self.assertEqual(s.action[undated].tolist(), ["convert"] * 3)        # converted, not held
        from lmproc.report import folder_date_issues
        fdi = folder_date_issues(s)                                          # raised TypeError before the fix
        self.assertEqual(sorted(fdi[fdi.status == "NODATE"].path.tolist()), sorted(s.path[undated].tolist()))
        mism = fdi[fdi.status == "FOLDER_DATE_MISMATCH"]
        # only the folder whose DATED image contradicts its name; undated series neither match nor contradict
        self.assertEqual(mism.session_folder.tolist(), [wrong])
        self.assertEqual(mism.acquisition_dates.tolist(), ["2030-10-15"])  # no 'nan'/'None' among the dates
        self.assertEqual(mism.n_series.tolist(), [2])
        # the same rows with the default hold: undated series are held and still listed
        s_hold = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg,
                                            all_sessions=[mixed, only_undated, wrong])
        self.assertEqual(s_hold.action[undated].tolist(), ["hold:NODATE"] * 3)
        fdi_hold = folder_date_issues(s_hold)
        self.assertEqual(sorted(fdi_hold[fdi_hold.status == "NODATE"].path.tolist()),
                         sorted(s.path[undated].tolist()))
        self.assertEqual(fdi_hold[fdi_hold.status == "FOLDER_DATE_MISMATCH"].session_folder.tolist(), [wrong])

    def test_all_digit_session_and_image_names_read_back_as_text(self):
        """Session folders and image names that are all digits (a date folder such as 20301026, a record number,
        images 001 and 002) stay text when the report and the conversion read the catalogue back. pandas reads a
        column whose every value is all digits as numbers; before read_catalog_csv the report step stopped with
        TypeError in folder_date_issues and leading zeros were lost."""
        from lmproc.report import folder_date_issues, read_catalog_csv
        dated, undated = "20301026", "15579371"

        def row(sess, stem, **kw):
            return series_row(name=stem, path=os.path.join("R", sess, stem + ".vsi"),
                              rel=os.path.join(sess, stem + ".vsi"), session=sess, stem=stem, **kw)
        rows = [row(dated, "001", acquisition_date="2030-10-15T20:00:00"),   # dated; the folder says 26 Oct
                row(undated, "002")]                                         # undated
        cfg = dict(self.cfg, undated={"inherit_container_date": True, "action": "convert"})
        s = cat.assign_dates_and_names(pd.DataFrame(rows), cfg, all_sessions=[dated, undated])
        os.makedirs(self.cfg["work_dir"], exist_ok=True)
        csv_path = os.path.join(self.cfg["work_dir"], "catalog_series.csv")
        s.to_csv(csv_path, index=False)                                      # as lmproc.catalog writes it
        self.assertEqual(pd.read_csv(csv_path).session.dtype.kind, "i")      # the case: pandas alone gives numbers
        back = read_catalog_csv(csv_path)
        self.assertEqual(back.session.tolist(), [dated, undated])
        self.assertEqual(back.stem.tolist(), ["001", "002"])                 # leading zeros kept
        self.assertEqual(back.out_base.tolist(), s.out_base.tolist())
        self.assertEqual(back.series.dtype.kind, "i")                        # numeric columns stay numeric
        fdi = folder_date_issues(back)                                       # raised TypeError before the fix
        self.assertEqual(fdi[fdi.status == "FOLDER_DATE_MISMATCH"].session_folder.tolist(), [dated])
        self.assertEqual(fdi[fdi.status == "FOLDER_DATE_MISMATCH"].date_in_name.tolist(), ["2030-10-26"])
        self.assertEqual(fdi[fdi.status == "NODATE"].session_folder.tolist(), [undated])
        # a frame that already holds the folder names as numbers (read by another tool) is accepted too
        fdi_int = folder_date_issues(back.assign(session=[int(dated), int(undated)]))
        self.assertEqual(fdi_int.session_folder.tolist(), fdi.session_folder.tolist())

    def test_image_names_that_leave_no_output_name(self):
        """Up to 1.3.1 such an image had the output name '', or one that the catalogue gave back as missing, and every
        complete run ended with a TypeError in `convert`. The names that 1.3.1 could use are the same as before."""
        from lmproc.report import read_catalog_csv
        cfg = dict(self.cfg, undated={"action": "convert"})
        os.makedirs(self.cfg["work_dir"], exist_ok=True)
        csv_path = os.path.join(self.cfg["work_dir"], "catalog_series.csv")

        def names(*images):
            """images: (session, file name, series, image name) -> [output name], after the way through the catalogue"""
            s = cat.assign_dates_and_names(pd.DataFrame([
                series_row(name=name, path=os.path.join("R", sess, f), rel=os.path.join(sess, f), session=sess, series=k,
                           stem=os.path.splitext(f)[0], ext=os.path.splitext(f)[1]) for sess, f, k, name in images]),
                cfg, all_sessions=sorted({i[0] for i in images}))
            s.to_csv(csv_path, index=False)
            back = read_catalog_csv(csv_path)
            self.assertEqual((back.out_base.tolist(), back.stem.tolist()), (s.out_base.tolist(), s.stem.tolist()))
            self.assertEqual([x if x == x else "" for x in back.name], [i[3] for i in images])
            return back.sort_index().out_base.tolist()
        control, two = "\u5bfe\u7167", "\u51e6\u7406"                       # two Chinese words
        self.assertEqual(names(("a", control + ".vsi", 0, control), ("a", "ok.vsi", 0, "ok"), ("a", "NA.vsi", 0, "NA")),
                         ["image_81ba15e5", "ok", "image_NA"])
        self.assertEqual(names(("b", control + ".vsi", 0, ""), ("b", "none.vsi", 0, "None")), ["image_81ba15e5", "none"])
        self.assertEqual(nm.stand_in("\u30ac"), nm.stand_in("\u30ab\u3099"))  # one letter, as Windows and as macOS can store it
        self.assertEqual(names(("a", control + ".lif", 0, "NA"), ("a", control + ".lif", 1, two)), ["__s00_NA", "__s01_"])
        first, second = names(("a", control + ".vsi", 0, "x"), ("a", two + ".vsi", 0, "x"))
        self.assertTrue(first.startswith("a__") and second.startswith("a__") and first != second, (first, second))
        for text in pd._libs.parsers.STR_NA_VALUES:                           # what pandas reads as missing
            self.assertTrue(nm.safe(text) in nm.READ_AS_MISSING or nm.safe(text) not in pd._libs.parsers.STR_NA_VALUES, text)

    def test_a_session_called_na_can_be_confirmed(self):
        """Up to 1.3.1 its row in sessions.csv was read back without its name: what the user had confirmed was not used, and
        each run added a row."""
        from lmproc.report import read_catalog_csv
        cfg, path = dict(self.cfg, undated={"action": "convert"}), os.path.join(self.cfg["config_dir"], "sessions.csv")
        rows = pd.DataFrame([series_row(path=os.path.join("R", f), rel=f, session=os.path.dirname(f), series=0, ext=".vsi",
                                        stem=os.path.basename(f)[:-4], name="x")
                             for f in (os.path.join("NA", "a.vsi"), os.path.join("s", "b.vsi"), "None.vsi")])

        def catalogue():
            s = cat.assign_dates_and_names(rows, cfg, all_sessions=["NA", "s"])
            t = pd.read_csv(path, dtype=str, keep_default_na=False)
            return s, t.set_index("session")
        self.assertEqual(sorted(catalogue()[1].index), ["NA", "None", "s"])
        t = catalogue()[1]
        t["organism_confirmed"], t["description_confirmed"] = "At", ["d_" + x for x in t.index]
        t.loc["s", "organism_confirmed"] = "NA"                                # not a name: empty, as before
        t.reset_index().to_csv(path, index=False)
        for _ in range(2):
            s, t = catalogue()
            self.assertEqual(s.out_folder.tolist(), ["NODATE_At_d_NA", "NODATE_Xx_d_s", "NODATE_At_d_None"])
            self.assertEqual((sorted(t.index), t.organism_confirmed[["NA", "None", "s"]].tolist()), (["NA", "None", "s"], ["At", "At", ""]))
        table = os.path.join(self.tmp, "catalog_series.csv")
        s.to_csv(table, index=False)
        back = read_catalog_csv(table)
        self.assertEqual((back.name_session.tolist(), back.session.fillna("").tolist()), (["NA", "s", "None"], ["NA", "s", ""]))


# --------------------------------------------------------------------------
LIF_XML = """
<Element Name="Series001">
 <Data><Image><ImageDescription><Channels>
  <ChannelDescription LUTName="Gray"><ChannelProperty><Key>DetectorName</Key><Value>Trans PMT</Value></ChannelProperty></ChannelDescription>
  <ChannelDescription LUTName="Green"><ChannelProperty><Key>DetectorName</Key><Value>HyD NDD 1</Value></ChannelProperty>
     <ChannelProperty><Key>DigitalGatingMode</Key><Value>Intensity</Value></ChannelProperty></ChannelDescription>
  <ChannelDescription LUTName="Rainbow" Unit="s"><ChannelProperty><Key>ChannelType</Key><Value>MeanArrivalTime</Value></ChannelProperty></ChannelDescription>
 </Channels></ImageDescription></Image></Data>
 <Children>
  <Element Name="FLIM"><Data><Image><ImageDescription><Channels>
     <ChannelDescription LUTName="Gray"/><ChannelDescription LUTName="Gray"/>
   </Channels></ImageDescription></Image></Data>
   <Children><Element Name="Phasor Real"><Data><Image><ImageDescription><Channels>
     <ChannelDescription LUTName="Gray"/></Channels></ImageDescription></Image></Data></Element></Children>
  </Element>
 </Children>
</Element>
"""


class FakeLifImage:
    """Stand-in for liffile.LifImage (only what lasx_derived_rule reads)."""

    def __init__(self, path, parent=None):
        self.path, self.name, self.parent_image = path, path.split("/")[-1], parent


class TestLif(unittest.TestCase):
    def test_own_channels_only(self):
        el = ET.fromstring(LIF_XML)
        self.assertEqual(len(list(el.iter("ChannelDescription"))), 6)     # old recursive count
        props = cat.channel_props_of(el)
        self.assertEqual(len(props), 3)                                   # the image's own channels
        self.assertEqual(props[0]["DetectorName"], "Trans PMT")
        roles = [c["role"] for c in __import__("lmproc.channels", fromlist=["x"]).classify_lif(props)]
        self.assertEqual(roles, ["TL", "FL", "FLIM_AUX"])

    def test_lasx_derived_rules(self):
        top = FakeLifImage("Series001")
        flim = FakeLifImage("Series001/FLIM", top)
        child = FakeLifImage("Series001/FLIM/Phasor Real", flim)
        sep = FakeLifImage("Series005 separated")
        sep2 = FakeLifImage("Series001 separated 2")      # LAS X numbers repeated separations
        names = {"Series001", "Series001/FLIM", "Series001/FLIM/Phasor Real", "Series005 separated"}
        import yaml
        with open(TEMPLATE, encoding="utf8") as fh:
            dcfg = yaml.safe_load(fh)["lasx_derived"]
        self.assertEqual(cat.lasx_derived_rule(top, names, dcfg), ("", ""))
        rule, parent = cat.lasx_derived_rule(child, names, dcfg)
        self.assertTrue(rule.startswith("child of image"))
        self.assertEqual(parent, "Series001")                    # top-level ancestor acquisition
        rule, parent = cat.lasx_derived_rule(sep, names, dcfg)
        self.assertTrue(rule.startswith("name~"))
        self.assertIn("no image named 'Series005'", parent)       # parent absent -> said so
        self.assertEqual(cat.lasx_derived_rule(sep2, names, dcfg)[1], "Series001")


# --------------------------------------------------------------------------
class TestCsProjection(unittest.TestCase):
    def test_class_and_names(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_csmip_")
        cfg = base_cfg(tmp)
        self.assertEqual(cat.container_class("x_01_Maximum_Z", ".vsi", cfg), "cs_projection")
        self.assertEqual(cat.container_class("x_01_5ADVMLE", ".vsi", cfg), "deconvolved")
        self.assertEqual(cat.projection_rule("x_04_5ADVMLE_Maximum_Z", cfg), ("x_04_5ADVMLE", True))
        sess = "23_10_2030_SpinSR_Ab_assay_b"
        mk = lambda stem, cls, date=None: series_row(  # noqa: E731
            name=stem, path=os.path.join("R", sess, stem + ".vsi"), rel=os.path.join(sess, stem + ".vsi"),
            session=sess, stem=stem, file_class=cls, acquisition_date=date)
        rows = [mk("z_04", "raw", "2030-10-23T19:00:00"),
                mk("z_04_5ADVMLE", "deconvolved", "2030-11-01T19:00:00"),      # deconvolution run later
                mk("z_04_5ADVMLE_Maximum_Z", "cs_projection", "2030-11-02T19:00:00"),
                mk("z_04_Maximum_Z", "cs_projection", "2030-11-02T19:00:00")]
        s = cat.assign_dates_and_names(pd.DataFrame(rows), cfg, all_sessions=[sess])
        self.assertEqual(s.out_base.tolist(), ["z_04", "z_04_5ADVMLE__DECON", "z_04_5ADVMLE_Maximum_Z__DECON__CSMIP",
                                               "z_04_Maximum_Z__CSMIP"])
        self.assertEqual(set(s.acq_local_date), {D(2030, 10, 23)})   # all filed with the raw parent
        self.assertEqual(s.out_folder.nunique(), 1)
        self.assertEqual(s.date_source[2], "projected-image-parent(deconvolution)")


# --------------------------------------------------------------------------
class TestParentImages(unittest.TestCase):
    """The raw image that gives a deconvolved file its date (catalog.ParentImages). Up to 1.4.0: the first one of that name in the session,
    or the only one in all sessions."""

    def setUp(self):
        self.cfg = base_cfg(tempfile.mkdtemp(prefix="lmproc_parents_"))

    def found(self, children, raws, unusable=(), copies=(), **child):
        """{rel of a child: (parent, day, date_source)} and the log. children: rels; raws: {rel: day or (day, row columns)}; unusable: raw
        files without rows; copies: {rel of a duplicate: rel of its canonical copy}."""
        def row(rel, day, cls, **kw):
            stem = os.path.splitext(os.path.basename(rel))[0]
            return series_row(**{**dict(path="R/" + rel, rel=rel, stem=stem, name=stem, session=rel.split("/")[0], file_class=cls,
                                        ext=os.path.splitext(rel)[1], acquisition_date=f"2030-01-{day:02d}T19:00:00"), **kw})
        rows = [row(c, 28, "cs_projection" if "Maximum_Z" in c else "deconvolved", **child) for c in children]
        for rel, day in raws.items():
            day, more = day if isinstance(day, tuple) else (day, {})
            rows.append(row(rel, day, "raw", **more))
        files = pd.DataFrame([dict(path=r["path"], session=r["session"], file_class=r["file_class"], canonical_copy="") for r in rows]
                             + [dict(path="R/" + p, session=p.split("/")[0], file_class="unreadable", canonical_copy="") for p in unusable]
                             + [dict(path="R/" + p, session=p.split("/")[0], file_class="duplicate", canonical_copy="R/" + c)
                                for p, c in dict(copies).items()])
        said = []
        s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, files=files, log=said.append)
        return ([(r.raw_parent[2:], r.acq_local_date.day, r.date_source.split("(", 1)[-1] if "(" in r.date_source else "")
                 for r in s.iloc[:len(children)].itertuples()], "\n".join(said))

    NONE = ("", 28, "deconvolution-time;no-parent)")

    def test_the_image_in_the_same_folder(self):
        got, said = self.found(["p/day2/Image_01_decon.vsi", "p/day1/Image_01_decon.vsi", "p/day2/Image_01_Maximum_Z.vsi"],
                               {"p/day1/Image_01.vsi": 5, "p/day2/Image_01.vsi": 6})
        self.assertEqual(got, [("p/day2/Image_01.vsi", 6, ""), ("p/day1/Image_01.vsi", 5, ""), ("p/day2/Image_01.vsi", 6, "")])
        self.assertEqual(said, "")

    def test_the_image_beside_it_is_a_duplicate(self):
        for copies in ({"p/day2/Image_01.vsi": "b/Image_01.vsi"}, {"p/day2/Image_01.vsi": "c/x.vsi", "c/x.vsi": "b/Image_01.vsi"}):
            got, said = self.found(["p/day2/Image_01_decon.vsi"], {"p/day1/Image_01.vsi": 5, "b/Image_01.vsi": 6}, copies=copies)
            self.assertEqual((got, said), ([("b/Image_01.vsi", 6, "")], ""))
        # the deconvolved file in the catalogue is the copy in a folder without the raw image; its other copy lies beside it
        got, said = self.found(["b/Image_01_decon.vsi"], {"p/day1/Image_01.vsi": 5, "p/day2/Image_01.vsi": 6},
                               copies={"p/day2/Image_01_decon.vsi": "b/Image_01_decon.vsi"})
        self.assertEqual((got, said), ([("p/day2/Image_01.vsi", 6, "")], ""))

    def test_the_catalog_step_shows_the_rule_which_files_are_copies(self):
        """Up to 1.4.0 a raw image that has a copy in another folder was not seen beside its deconvolution, which got the image of day1."""
        top = os.path.realpath(self.cfg["config_dir"])
        src = os.path.join(top, "raw")
        days = {"p/day1/Image_01.czi": 5, "p/day2/Image_01.czi": 9, "b/Image_01.czi": 9, "p/day2/Image_01_decon.czi": 28}
        for rel, day in days.items():
            path = os.path.join(src, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(f"pixels of day {day}")                               # two files of day 9: exact copies

        def probe(r, _):
            rel = os.path.relpath(r["path"], src).replace(os.sep, "/")
            return [series_row(name=os.path.splitext(r["name"])[0], pixel_type="uint8", acquisition_date=f"2030-01-{days[rel]:02d}T19:00:00")], {}
        said = []
        with mock.patch.object(cat, "start_jvm"), mock.patch.object(cat, "probe_file", side_effect=probe):
            res = cat.build_catalog(dict(self.cfg, sources=[src], output_root=os.path.join(top, "out")), log=said.append)
        copy = res["files"].set_index("path").loc[os.path.join(src, "p", "day2", "Image_01.czi")]
        self.assertEqual((copy.file_class, copy.canonical_copy), ("duplicate", os.path.join(src, "b", "Image_01.czi")))
        child = res["series"].set_index("stem").loc["Image_01_decon"]
        self.assertEqual((child.raw_parent, child.acq_local_date, child.date_source), (copy.canonical_copy, D(2030, 1, 9), "raw-parent"))
        self.assertEqual([x for x in said if "WARNING" in x], [])

    def test_the_image_beside_it_cannot_be_used(self):
        got, _ = self.found(["p/day2/cells_decon.vsi"], {"p/day1/cells.vsi": 5}, unusable=["p/day2/cells.vsi"])
        self.assertEqual(got, [self.NONE])
        got, _ = self.found(["p/day2/cells_decon.vsi"], {"p/day1/cells.vsi": 5, "p/day2/cells.vsi": (5, dict(acquisition_date=None))})
        self.assertEqual(got, [self.NONE])

    def test_an_image_that_is_younger_is_not_the_parent_in_any_place(self):
        """The deconvolved image is of day 28; an image of day 30 with its name cannot be what it was made of, also when it lies beside it."""
        for raw in ("p/day1/cells.vsi", "p/day2/cells.vsi", "q/cells.vsi"):
            with self.subTest(raw):
                self.assertEqual(self.found(["p/day2/cells_decon.vsi"], {raw: 30})[0], [self.NONE])
        self.assertEqual(self.found(["p/day2/cells_decon.vsi"], {"p/day2/cells.vsi": 28})[0], [("p/day2/cells.vsi", 28, "")])

    def test_the_day_of_an_lsm_an_oif_or_an_oib_counts_too(self):
        """These files give the clock of the microscope's computer and no UTC time (acq_utc is empty), so nothing was compared for them."""
        for ext, more in ((".lsm", {}), (".oib", dict(acquisition_date=None)), (".oif", dict(acquisition_date=None))):
            for day, parent in ((30, False), (28, True), (5, True)):
                with self.subTest(ext, day=day):
                    raw = "q/cells" + ext
                    clock = {} if ext == ".lsm" else dict(enrich=json.dumps(dict(acquisition_local=f"2030-01-{day:02d} 19:00:00")))
                    got = self.found(["p/day2/cells_decon.vsi"], {raw: (day, {**more, **clock})})[0]
                    self.assertEqual(got, [(raw, day, "another session)") if parent else self.NONE])

    def test_two_formats_beside_it(self):
        got, _ = self.found(["p/a_decon.vsi"], {"p/a.czi": 5, "p/a.vsi": 6})
        self.assertEqual(got, [("p/a.vsi", 6, "")])
        got, _ = self.found(["p/a_decon.vsi"], {"p/a.czi": 5, "p/a.lif": 6})
        self.assertEqual(got, [self.NONE])

    def test_another_folder_of_the_session(self):
        got, said = self.found(["p/decon/Image_01_decon.vsi"], {"p/raw/Image_01.vsi": 5})
        self.assertEqual(got, [("p/raw/Image_01.vsi", 5, "another folder)")])
        self.assertIn("WARNING: 1 deconvolved or projected image(s)", said)
        self.assertIn("R/p/decon/Image_01_decon.vsi of R/p/raw/Image_01.vsi", said)
        many = {"p/day1/raw/Image_01.vsi": 5, "p/day2/raw/Image_01.vsi": 6}
        got, _ = self.found(["p/day2/decon/Image_01_decon.vsi"], many)                       # the nearest one
        self.assertEqual(got, [("p/day2/raw/Image_01.vsi", 6, "another folder)")])
        self.assertEqual(self.found(["p/decon/Image_01_decon.vsi"], many)[0], [self.NONE])     # which one is not known
        for other in (dict(size_x=32), dict(acquisition_date="2030-01-30T00:00:00")):          # another size; younger than its deconvolution
            got, said = self.found(["p/decon/a_decon.vsi", "p/decon/a_Maximum_Z.vsi"], {"p/raw/a.vsi": (5, other)})
            self.assertEqual([g[:2] for g in got], [("", 28)] * 2)
            self.assertIn("WARNING: 2 deconvolved or projected image(s) are filed under the day on which they were made themselves, and get the names of that day", said)
            self.assertIn("R/p/decon/a_decon.vsi (there is R/p/raw/a.vsi)", said)
        tree = {f"p/raw/{x}/Image_01.vsi": 5 for x in "AB"}                                    # two folder trees of one day: the raw image in the folder of the same name
        got, said = self.found(["p/decon/B/Image_01_decon.vsi", "p/decon/A/Image_01_decon.vsi", "p/mip/B/Image_01_Maximum_Z.vsi"], tree)
        self.assertEqual([g[:2] for g in got], [("p/raw/B/Image_01.vsi", 5), ("p/raw/A/Image_01.vsi", 5), ("p/raw/B/Image_01.vsi", 5)])
        self.assertNotIn("made themselves", said)
        got, said = self.found(["p/decon/Image_01_decon.vsi"], tree)                           # of which of the two?
        self.assertEqual(got, [self.NONE])
        self.assertIn("(there is R/p/raw/A/Image_01.vsi, R/p/raw/B/Image_01.vsi)", said)
        self.assertEqual(self.found(["p/decon/B/Image_01_decon.vsi"], {"p/raw/A/Image_01.vsi": 5, "p/raw/B/Image_01.vsi": 6})[0], [self.NONE])
        tree = {f"p/raw/{x}/Image_01.vsi": 5 for x in ("1/2", "2/1", "2/2")}                   # the whole path below raw/ and decon/ counts, in its order
        self.assertEqual(self.found(["p/decon/2/1/Image_01_decon.vsi"], tree)[0][0][0], "p/raw/2/1/Image_01.vsi")
        got, said = self.found(["p/decon/2/1/Image_01_decon.vsi"], {k: v for k, v in tree.items() if "2/1" not in k}, unusable=["p/raw/2/1/Image_01.vsi"])
        self.assertEqual((got, "not readable" in said), ([self.NONE], True), said)             # the right one is there and cannot be read: no other is taken
        self.assertEqual(self.found(["p/decon/2/1/Image_01_decon.vsi"], {"p/raw/2/2/Image_01.vsi": 5}, unusable=["p/raw/2/1/Image_01.vsi"])[0], [self.NONE])
        self.assertEqual(self.found(["p/decon/2/1/Image_01_decon.vsi"], {"p/raw/2/2/Image_01.vsi": 5, "p/raw/1/2/Image_01.vsi": 5})[0], [self.NONE])
        got, _ = self.found(["p/decon/d/A/Image_01_decon.vsi"], {"p/best/Image_01.vsi": 5, "p/raw/d/B/Image_01.vsi": 5}, copies={"p/raw/d/A/Image_01.vsi": "p/best/Image_01.vsi"})
        self.assertEqual(got[0][:2], ("p/best/Image_01.vsi", 5))                               # the raw image is an exact copy: the one in the catalogue stands for it
        for kind in (dict(copies={"p/d2/a_decon.vsi": "p/a_decon.vsi"}), dict(unusable=["p/d2/a_decon.vsi"])):         # a projection beside a copy, or beside one that cannot be read
            raws = {"p/d1/a.vsi": 5, "p/d2/a.vsi": 9}
            got, _ = self.found(["p/d2/a_decon_Maximum_Z.vsi", "p/d1/a_decon.vsi", *(["p/a_decon.vsi"] if "copies" in kind else [])], raws, **kind)
            self.assertEqual(got[0][1], 9, got)
        self.assertEqual(self.found(["p/decon/a_decon.vsi"], {"p/raw/a.vsi": (5, dict(size_x=32))}, action="skip:thumbnail")[1], "")    # it is not converted
        # the raw image of the deconvolved file was not found, that of its projection is: the day of the raw image, not that of the deconvolution
        got, _ = self.found(["p/decon/Image_01_decon_Maximum_Z.vsi", "talk/Image_01_decon.vsi"], {"p/raw/Image_01.vsi": 5}, copies={"p/decon/Image_01_decon.vsi": "talk/Image_01_decon.vsi"})
        self.assertEqual(got[0][:2], ("p/raw/Image_01.vsi", 5))
        days = {"p/raw/day1/Image_01.vsi": 6, "p/raw/day2/Image_01.vsi": 7}
        got, said = self.found([f"p/{x}.vsi" for x in ("raw/day1/Image_01_decon_Maximum_Z", "raw/day2/Image_01_decon_Maximum_Z", "decon/day1/Image_01_decon", "decon/day2/Image_01_decon")], days)
        self.assertEqual([g[:2] for g in got[:2]], [*days.items()], said)
        # known issue 299: a folder filled from two others. Which of two deconvolved images was projected is not known, and the raw image beside it can be of the other sample
        flat = {"p/a.vsi": 5, "p/x/a.vsi": 6, "p/y/a.vsi": 7}
        got, said = self.found(["p/a_decon_Maximum_Z.vsi", "p/x/a_decon.vsi", "p/y/a_decon.vsi"], flat)
        self.assertEqual([g[1] for g in got], [5, 6, 7])
        self.assertIn("WARNING: 1 projection(s) of a deconvolved image got the date of the raw image of their name", said)
        self.assertIn("R/p/a_decon_Maximum_Z.vsi of R/p/a.vsi (there is R/p/x/a_decon.vsi, R/p/y/a_decon.vsi)", said)
        self.assertEqual(self.found(["p/a_decon_Maximum_Z.vsi", "p/x/a_decon.vsi", "p/y/a_decon.vsi"], dict.fromkeys(flat, 5))[1], "")      # all of one day
        got, said = self.found(["p/decon/a_decon_Maximum_Z.vsi", "p/decon/a_decon.vsi"], {"p/raw/a.vsi": (5, dict(size_x=32))})                # neither is found: both are named
        self.assertEqual([g[1] for g in got], [28, 28])
        self.assertIn("WARNING: 2 deconvolved or projected image(s) are filed under the day on which they were made themselves", said)

    def test_another_session(self):
        got, said = self.found(["B/leaf 3_decon.vsi"], {"A/leaf 3.vsi": 5})
        self.assertEqual(got, [("A/leaf 3.vsi", 5, "another session)")])
        self.assertIn("R/B/leaf 3_decon.vsi of R/A/leaf 3.vsi", said)
        self.assertEqual(self.found(["B/leaf 3_decon.vsi"], {"A/leaf 3.vsi": (5, dict(size_z=7))})[0], [self.NONE])
        self.assertEqual(self.found(["C/leaf 3_decon.vsi"], {"A/leaf 3.vsi": 5, "B/leaf 3.vsi": 6})[0], [self.NONE])
        for name in ("Image_01", "Snap-12", "Experiment-3", "Series001", "0007", "Z-Stack 2", "New"):     # names that every folder can have
            got, said = self.found([f"B/{name}_decon.vsi"], {f"A/{name}.vsi": 5})
            self.assertEqual((got, f"R/B/{name}_decon.vsi (there is R/A/{name}.vsi)" in said, "another session folder" in said), ([self.NONE], True, True), said)
        for name in ("Image leaf", "GFP_01", "scan leaf 2", "wt1"):
            self.assertIsNone(cat.GIVEN_BY_THE_PROGRAM.fullmatch(name), name)

    def test_a_file_of_several_images(self):
        both = [series_row(path="R/s/e.lif", rel="s/e.lif", stem="e", ext=".lif", session="s", series=k, name=n, acquisition_date=f"2030-01-0{d}T12:00:00")
                for k, (n, d) in enumerate((("one", 5), ("two", 6)))]
        for name, day in (("two", 6), ("one", 5), ("three", 28)):
            child = series_row(path="R/s/e_decon.lif", rel="s/e_decon.lif", stem="e_decon", ext=".lif", session="s", name=name, file_class="deconvolved",
                               acquisition_date="2030-01-28T12:00:00")
            s = cat.assign_dates_and_names(pd.DataFrame([child, *both]), self.cfg)
            self.assertEqual(s.acq_local_date[0], D(2030, 1, day), name)


# --------------------------------------------------------------------------
class TestConstructWindows(unittest.TestCase):
    def setUp(self):
        self.cc = CONSTRUCTS

    def lab(self, rel, d):
        return cons.construct_label(rel, d, self.cc)

    def test_boundaries(self):
        g1, g4 = "S/4DGX_45_1_20x_GX1_Z_01.vsi", "S/4DGX_45_1_20x_GX4_Z_01.vsi"
        self.assertEqual(self.lab(g1, D(2030, 9, 30))["construct"], "GeneX1-FP1 (vector 1, C-terminal FP1)")
        self.assertEqual(self.lab(g4, D(2030, 9, 30))["construct_fp_channel"], "green")
        for d in (D(2030, 10, 1), D(2030, 10, 16)):
            x = self.lab(g1, d)
            self.assertEqual(x["construct"], "TODO: construct not stated for 2030-10-01..16")
            self.assertEqual(x["construct_source"], "window-label")
        x1, x4 = self.lab(g1, D(2030, 10, 17)), self.lab(g4, D(2030, 10, 17))
        self.assertEqual(x1["construct"], "GeneX1-FP2 (vector 2, C-terminal FP2)")
        self.assertEqual(x1["construct_fp_channel"], "green")
        self.assertEqual(x4["construct"], "GeneX4-FP3 (vector 2, C-terminal FP3)")
        self.assertEqual(x4["construct_fp_channel"], "red")
        self.assertEqual(self.lab(g4, "2030-11-03")["construct_fp_channel"], "red")   # ISO string input

    def test_lif_image_name_is_most_specific(self):
        x = cons.construct_label("26_10_2030_Stellaris_Ab_assay/26_10_2030_Project.lif",
                                 D(2030, 10, 26), self.cc, image_name="45_GX4_1")
        self.assertEqual((x["construct_source"], x["construct_fp_channel"]), ("image", "red"))
        y = cons.construct_label("S/26_10_2030_Project.lif", D(2030, 10, 26), self.cc)
        self.assertEqual(y["construct"], "")                  # no token anywhere -> no label

    def test_kept_early_rules_and_undated(self):
        self.assertTrue(self.lab("GX4_ctrl/FP-MBD_01.vsi", D(2030, 3, 6))["construct"].startswith("FP-MBD"))
        self.assertTrue(self.lab("S/gxr4_x.vsi", D(2030, 3, 6))["construct"].startswith("GeneX4-FP1"))
        self.assertEqual(self.lab("S/x_ctrl.vsi", D(2030, 3, 6))["construct"], "control (no fusion)")
        self.assertTrue(self.lab("S/GX1.vsi", None)["construct"].startswith("TODO: no acquisition date"))
        self.assertTrue(self.lab("S/GX1.vsi", float("nan"))["construct"].startswith("TODO"))

    def test_legacy_single_cutoff(self):
        legacy = {"before": "2030-10-01", "rules": [{"match": "(?i)gx1", "label": "GeneX1-FP1", "fp_channel": "green"}]}
        self.assertEqual(cons.construct_label("S/GX1.vsi", D(2030, 9, 1), legacy)["construct"], "GeneX1-FP1")
        self.assertEqual(cons.construct_label("S/GX1.vsi", D(2030, 10, 1), legacy)["construct"],
                         cons.LEGACY_AFTER_LABEL)

    def test_primary_prefixes_ambiguity(self):
        """Two different PRIMARY labels at one level are never resolved silently; without
        configured prefixes the first matching rule of that level wins."""
        x = self.lab("S/GX1_GX4_x.vsi", D(2030, 3, 6))
        self.assertEqual(x["construct"], "AMBIGUOUS: GeneX1-FP1 (vector 1, C-terminal FP1) / "
                                         "GeneX4-FP1 (vector 1, C-terminal FP1)")
        neutral = dict(CONSTRUCTS, primary_label_prefixes=[])
        self.assertEqual(cons.construct_label("S/GX1_GX4_x.vsi", D(2030, 3, 6), neutral)["construct"],
                         "GeneX1-FP1 (vector 1, C-terminal FP1)")
        no_key = {k: v for k, v in CONSTRUCTS.items() if k != "primary_label_prefixes"}
        self.assertEqual(cons.construct_label("S/GX1_GX4_x.vsi", D(2030, 3, 6), no_key)["construct"],
                         "GeneX1-FP1 (vector 1, C-terminal FP1)")

    def test_primary_label_wins_below_file_level(self):
        """At a sub-folder level a primary label beats a non-primary one listed first; with no
        prefixes the rule order decides."""
        rules = [{"match": "(?i)ctrl", "label": "control (no fusion)", "fp_channel": ""},
                 {"match": "(?i)gx4", "label": "GeneX4-FP1", "fp_channel": "green"}]
        self.assertEqual(cons.match_rules("S/GX4_ctrl/x.vsi", rules, primary_prefixes=["GeneX"]),
                         ("GeneX4-FP1", "green", "subfolder"))
        self.assertEqual(cons.match_rules("S/GX4_ctrl/x.vsi", rules), ("control (no fusion)", "", "subfolder"))
        # at file level the non-primary label (the file names its own control) wins either way
        self.assertEqual(cons.match_rules("S/GX4_ctrl.vsi", rules, primary_prefixes=["GeneX"])[0], "control (no fusion)")


# --------------------------------------------------------------------------
def white_run_length(arr):
    """Longest horizontal run of pure-white pixels in the bottom 20 % (the bar)."""
    h = arr.shape[0]
    best = 0
    for y in range(int(h * 0.8), h):
        row = np.all(arr[y] == 255, axis=-1)
        run = cur = 0
        for v in row:
            cur = cur + 1 if v else 0
            run = max(run, cur)
        best = max(best, run)
    return best


class TestScaleBar(unittest.TestCase):
    rc = {"scale_bar": {}}          # defaults

    def test_nice_length(self):
        sb = sbar.settings(self.rc)
        # 2048 px x 0.1 um = 204.8 um wide; 15 % = 30.7 um -> 20 (|10.7|) vs 50 (|19.3|) -> 20
        self.assertEqual(sbar.nice_length_um(2048, 0.1, sb), 20.0)
        # 1000 px x 1 um: 150 um target -> 100 (|50|) vs 200 (|50| tie -> shorter) -> 100
        self.assertEqual(sbar.nice_length_um(1000, 1.0, sb), 100.0)
        self.assertEqual(sbar.format_um(0.5), "0.5 \u00b5m")

    def _check(self, w, h, px, binf):
        arr = np.zeros((h, w, 3), np.uint8)
        out, rec, why = sbar.bar_for(arr, px, px, binf, {"scale_bar": {"label": False}})
        self.assertEqual(why, "")
        want = rec["scale_bar_um"] / (px * binf)
        self.assertAlmostEqual(rec["um_per_px_png"], px * binf)
        self.assertLessEqual(abs(white_run_length(out) - want), 1.0)
        # outline: dark (not black, not white) pixels surround the bar
        self.assertTrue((out == 20).all(axis=-1).any())
        return rec

    def test_bar_pixel_length_full_res(self):
        rec = self._check(512, 512, 0.2, 1)
        self.assertEqual(rec["scale_bar_um"], 20.0)          # 102.4 um wide, 15 % = 15.4 -> 20

    def test_bar_pixel_length_downsampled(self):
        # a 4x block-averaged PNG of a 0.1 um/px image: 0.4 um per PNG pixel
        rec = self._check(1024, 600, 0.1, 4)
        self.assertEqual(rec["bin"], 4)
        self.assertAlmostEqual(rec["um_per_px_png"], 0.4)

    def test_label_drawn_on_bright_background(self):
        arr = np.full((400, 400, 3), 250, np.uint8)           # bright TL-like
        out, rec, why = sbar.bar_for(arr, 0.5, 0.5, 1, self.rc)
        # 200 um wide, 15 % = 30 um -> 20 um (|10|) beats 50 um (|20|)
        self.assertEqual(rec["label"], "20 \u00b5m")
        self.assertTrue((out < 100).any())                    # dark outline/stroke visible on bright image

    def test_label_font_has_micro_sign(self):
        # the label must never show a missing-glyph box for the micro sign
        f, name, ok = sbar.label_font(sbar.settings(self.rc), 24)
        _, rec, _ = sbar.bar_for(np.zeros((300, 300, 3), np.uint8), 0.5, 0.5, 1, self.rc)
        if ok:
            self.assertTrue(sbar.has_glyph(f, "\u00b5"))
            self.assertTrue(rec["label"].endswith("\u00b5m"))
        else:
            self.assertTrue(rec["label"].endswith(" um"))
        self.assertFalse(sbar.has_glyph(f, "\U0010FFFD"))

    def test_uncalibrated_and_implausible(self):
        arr = np.zeros((64, 64, 3), np.uint8)
        for px, frag in ((None, "uncalibrated"), (float("nan"), "uncalibrated"), (0.0, "not positive"),
                         (10000.0, "plausible")):
            out, rec, why = sbar.bar_for(arr, px, px, 1, self.rc)
            self.assertIn(frag, why)
            self.assertIs(out, arr)                              # untouched

    def test_anisotropy_recorded(self):
        _, rec, why = sbar.bar_for(np.zeros((200, 200, 3), np.uint8), 0.2, 0.25, 1, self.rc)
        self.assertEqual(why, "")
        self.assertTrue(rec["anisotropic"])
        self.assertEqual(rec["axis_used"], "X")

    def test_render_series_writes_bars_and_lists_missing(self):
        from PIL import Image
        from lmproc import render as rd
        tmp = tempfile.mkdtemp(prefix="lmproc_sb_")
        chans = [dict(index=0, name="GFP SD", role="FL", colour="green"),
                 dict(index=1, name="DIC SD", role="TL", colour="grey")]
        cfg = {"render": {"fl_percentiles": [1, 99.99], "tl_percentiles": [0.5, 99.5],
                          "merges": {"merge_all": {"colours": ["*", "TL"]}}, "single_channels": True,
                          "scale_bar": {}}}
        rng = np.random.default_rng(1)
        for base, px in (("cal", 0.65), ("uncal", None)):
            meta = os.path.join(tmp, "F", "meta")
            os.makedirs(meta, exist_ok=True)
            np.savez_compressed(os.path.join(meta, base + ".proj.npz"),
                                t0=rng.random((2, 300, 400)).astype(np.float32) * 1000, bin=np.int32(2),
                                meta=np.bytes_(json.dumps(dict(channels=chans, bin=2, size_t=1, size_z=5,
                                                               physical_size_x_um=px, physical_size_y_um=px))))
            with open(os.path.join(meta, base + ".conversion.json"), "w", encoding="utf8") as fh:
                json.dump(dict(status="ok"), fh)                  # no PNG is made of an image without a record
            row = dict(out_base=base, out_tif=os.path.join(tmp, "F", "tif", base + ".ome.tif"),
                       out_png_dir=os.path.join(tmp, "F", "png"), out_folder="F", path="src", series=0,
                       enrich=float("nan"), construct="")
            bars, miss = [], []
            pngs, _ = rd.render_series(row, cfg, {"lmproc": "t"}, bars=bars, bars_missing=miss)
            n = len({x["png"] for x in pngs})
            self.assertEqual(n, 4)        # merge_all, ch00 green, ch00 grey, ch01 grey
            if px:
                self.assertEqual((len(bars), len(miss)), (n, 0))
                im = Image.open(bars[0]["png"])
                self.assertAlmostEqual(float(im.text["ScaleBar_um_per_px"]), 1.3)    # 0.65 x bin 2
                self.assertEqual(float(im.text["ScaleBar_um"]), bars[0]["scale_bar_um"])
                self.assertLessEqual(abs(white_run_length(np.asarray(im.convert("RGB")))
                                         - bars[0]["scale_bar_um"] / 1.3), 1.0)
            else:
                self.assertEqual((len(bars), len(miss)), (0, n))
                self.assertEqual(Image.open(miss[0]["png"]).text["ScaleBar"], "none")


# --------------------------------------------------------------------------
class TestDedupeAndExclude(unittest.TestCase):
    def test_is_under_components(self):
        self.assertTrue(dd.is_under(r"root\a\_temp\x", r"root\a\_temp"))
        self.assertTrue(dd.is_under(r"root\a\_temp", "root/a/_temp/"))
        self.assertFalse(dd.is_under(r"root\a\_temp2", r"root\a\_temp"))
        ex = dd.make_excluder([r"root\a\_temp"], ["_scratch"])
        self.assertTrue(ex(r"root\a\_temp\x"))
        self.assertEqual(ex(r"root\a\_temp2"), "")
        self.assertTrue(ex(r"root\b\c\_SCRATCH"))
        legacy = dd.make_excluder([r"root\a\_temp"], mode="prefix")
        self.assertTrue(legacy(r"root\a\_temp2"))                # old behaviour, reproducible on request

    def test_walk_prunes_and_records(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_walk_")
        for d in ("S/_temp", "S/_temp2", "S/keep"):
            os.makedirs(os.path.join(tmp, d))
            open(os.path.join(tmp, d, "f.txt"), "w").close()
        den, exc = [], []
        df = cat.walk_sources([tmp, os.path.join(tmp, "missing_root")], [os.path.join(tmp, "S", "_temp")],
                              denied=den, excluded=exc)
        got = sorted(os.path.relpath(os.path.dirname(p), tmp).replace("\\", "/") for p in df.path)
        self.assertEqual(got, ["S/_temp2", "S/keep"])
        self.assertEqual(len(exc), 1)
        self.assertEqual([d["path"] for d in den], [os.path.join(tmp, "missing_root")])

    @unittest.skipUnless(sys.platform.startswith("linux"), "other systems have no such names")
    def test_a_name_that_is_not_utf8(self):
        """Known issue 356: one such name ended the whole step with a UnicodeEncodeError when a table was written."""
        with tempfile.TemporaryDirectory() as tmp:
            top = os.fsencode(tmp)
            os.mkdir(top + b"/Bl\xe4tter")
            for name in (b"/good.lif", b"/Gr\xf6sse.czi", b"/Gr\xf6sse.txt", b"/Bl\xe4tter/a.lsm", "/Größe.lif".encode()):
                with open(top + name, "wb") as fh:
                    fh.write(b"x" * 100)
            df = cat.walk_sources([tmp], denied=(den := []), excluded=(exc := []))
            self.assertEqual(sorted(df.name), ["Größe.lif", "good.lif"])
            self.assertEqual(sorted(d["path"] for d in den), [os.path.join(tmp, "Bl\\xe4tter"), os.path.join(tmp, "Gr\\xf6sse.czi")])
            self.assertEqual({d["error"] for d in den}, {cat.NOT_TEXT})
            self.assertEqual([(d["path"], d["rule"]) for d in exc], [(os.path.join(tmp, "Gr\\xf6sse.txt"), "a name that is not UTF-8 text")])
            for t in (df, pd.DataFrame(den), pd.DataFrame(exc)):
                t.to_csv(os.path.join(tmp, "t.csv"), index=False)                      # each can be written

    def _vsi(self, folder, stem, payload):
        os.makedirs(os.path.join(folder, f"_{stem}_", "stack1"), exist_ok=True)
        with open(os.path.join(folder, stem + ".vsi"), "wb") as fh:
            fh.write(b"VSIHEADER" + stem.encode())
        with open(os.path.join(folder, f"_{stem}_", "stack1", "frame_t.ets"), "wb") as fh:
            fh.write(payload)

    def test_content_duplicates(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_dup_")
        root = os.path.join(tmp, "data")
        self._vsi(os.path.join(root, "26_10_2030_spinSR"), "img_01", b"\x01" * 4096)
        self._vsi(os.path.join(root, "Old_backup", "old", "26_10_2030_spinSR"), "img_01", b"\x01" * 4096)
        # same size, different bytes -> NOT a duplicate
        self._vsi(os.path.join(root, "other"), "img_01", b"\x02" * 4096)
        os.makedirs(os.path.join(root, "backup_x"))
        for d in ("26_10_2030_Stellaris", "backup_x"):
            os.makedirs(os.path.join(root, d), exist_ok=True)
            with open(os.path.join(root, d, "p.lif"), "wb") as fh:
                fh.write(b"LIF" * 1000)
        cfg = base_cfg(tmp)
        files = cat.classify_files(cat.walk_sources([root]), cfg, cache_csv=os.path.join(tmp, "h.csv"),
                                   log=lambda *a: None)
        dup = files[files.file_class == "duplicate"]
        self.assertEqual(sorted(os.path.relpath(p, root).split(os.sep)[0] for p in dup.path),
                         ["Old_backup", "backup_x"])
        self.assertTrue(all("backup" not in c for c in dup.canonical_copy))
        self.assertEqual(int((files.file_class == "raw").sum()), 3)     # 2 vsi originals + 1 lif
        self.assertTrue(os.path.exists(os.path.join(tmp, "h.csv")))      # hash cache persisted

    def test_canonical_rules(self):
        o = dd.canonical_order([(r"R\a\b\long\x.vsi", 0), (r"R\x.vsi", 0)], {})
        self.assertEqual(o[0], (r"R\x.vsi", "shortest path"))
        o = dd.canonical_order([(r"R\backup\x.vsi", 0), (r"R\a\b\c\x.vsi", 0)], {"backup_patterns": ["(?i)backup"]})
        self.assertEqual(o[0][0], r"R\a\b\c\x.vsi")
        o = dd.canonical_order([(r"R\x.vsi", 0), (r"R\keep\deep\x.vsi", 0)], {"prefer": [r"R\keep"]})
        self.assertEqual(o[0], (r"R\keep\deep\x.vsi", "duplicates.prefer"))


if __name__ == "__main__":
    unittest.main()
