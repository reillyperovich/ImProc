# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests of catalogue rules for Olympus FluoView, Leica LIF and cellSens files: channel rules, local
capture dates, file classes, content and series-level duplicates, session containers, dated
annotation windows, exclusion and the hash cache. SYNTHETIC data and invented names only.

    conda activate lmproc
    python -m unittest discover -s tests/lmproc -p test_catalog_formats.py -v      (repository root)

Covered
  1  Olympus FluoView .oif channel rules (lmproc.channels.classify_oif) on mocked
     Bio-Formats original metadata: transmitted light (LightType / 'TDn'),
     dye -> colour (Alexa Fluor 405/488/568/647), 2-photon RXD without dye ->
     UNKNOWN (grey only), unknown dye -> UNKNOWN, wavelengths 0 -> None
  2  FluoView LOCAL capture date -> local date without UTC shift
     (naming.parse_local_date; catalog.assign_dates_and_names)
  3  .oif file classes: companion folder files (.tif planes, .pty, ...) are
     sidecars (never derived_tif); .oif without companion folder -> header_only;
     loose .tif/.png -> derived_tif / other BY EXTENSION
  4  content dedupe: .oif + .oif.files copy detected (renamed copy too); one
     changed companion byte -> not a duplicate; .lif + .lifext key; canonical
     rank rule (dated session of the main root > other folder of the main root >
     second copy > backup copy) and the per-copy rule text
  5  same session path, different content -> both kept, flagged; header-only
     copy never canonical; .vsi re-saved by cellSens (same .ets, different
     header) = one pixel set; LIF images shared by two grown LAS X projects
     (series level, pixel-block hash mocked)
  6  session containers ('backup_*' / 'lab save ...')
  7  annotation window no_match_label (stain-only) and a window without a label rule
  8  excluded_paths.csv reasons; HashCache seeded from a manifest (mtime_ns int)
None of these tests needs Java.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from improc import provenance as pv  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import channels as ch  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import naming as nm  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")

# Invented test configuration on top of the template: two source roots 'site/main' and
# 'site/second_copy', session containers 'backup_*' and 'lab save*', and dated annotation windows
# for an invented gene family 'GeneX' in vectors A, B and C. Every name and date is a placeholder.
TEST_KEYS = {
    "timezone": "Etc/GMT+8",   # fixed UTC-8 (POSIX sign: Etc/GMT+8 = UTC-8); invented test site
    "session_containers": ["(?i)^backup_", "(?i)^lab save"],
    "deconvolved_suffixes": ["_5ADVMLE_deconvolve", "_5ADVMLEdeconvolve", "_deconvolve", "_5ADVMLE", "_deconvo",
                             "_deconv", "_decon", "_CI", "_ADVMLE"],
    "duplicates": {
        "by_content": True, "by_pixels": True, "lif_series": True, "decoded_series": True, "decode_threads": 8,
        "lif_include_lifext": True, "backup_patterns": ["(?i)backup"], "prefer": [],
        "rank_patterns": [
            {"name": "main dated session folder", "regex": r"(?i)/site/main/\d{1,2}_\d{1,2}_20\d{2}[^/]*/"},
            {"name": "main other (non-backup) folder", "regex": r"(?i)/site/main/(?!backup_)[^/]+/"},
            {"name": "second copy", "regex": r"(?i)/site/second_copy/"},
            {"name": "backup copy", "regex": r"(?i)/site/main/backup_[^/]*/"}],
        "same_rel_path": "flag", "deprioritize_name_patterns": [r"(?i)^Process_\d+\.vsi$"],
        "hash_seed_manifest": None},
    "constructs": {
        "undated_label": "TODO: no acquisition date - construct not assigned",
        "outside_label": "TODO: date outside every construct window",
        "primary_label_prefixes": ["GeneX"],
        "windows": [
            {"name": "vector_A", "start": None, "end": "2030-10-01", "rules": [
                {"match": r"(?i)(?<!vecb)(?<!vecb[-_ ])gx[-_ ]?1(?!\d)", "label": "GeneX1-FP1 (vector A, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)(?<!vecb)(?<!vecb[-_ ])gx[-_ ]?4(?!\d)", "label": "GeneX4-FP1 (vector A, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)vecb[-_ ]?(ht[-_ ]?)?gx[-_ ]?1(?!\d)", "label": "GeneX1-FP1 (vector B, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)vecb[-_ ]?(ht[-_ ]?)?gx[-_ ]?4(?!\d)", "label": "GeneX4-FP1 (vector B, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)(ctrl|control)", "label": "control (no fusion)", "fp_channel": ""},
                {"match": r"(?i)gxr4", "label": "GeneX4-FP1 (vector A, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)fp[-_ ]?mbd", "label": "FP-MBD (expression control; no fusion)", "fp_channel": "green"}]},
            {"name": "vector_A_2030-10-01_16", "start": "2030-10-01", "end": "2030-10-17", "rules": [
                {"match": r"(?i)gx[-_ ]?1(?!\d)", "label": "GeneX1-FP1 (vector A, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)gx[-_ ]?4(?!\d)", "label": "GeneX4-FP1 (vector A, C-terminal FP1)", "fp_channel": "green"},
                {"match": r"(?i)(ctrl|control)", "label": "control (no fusion)", "fp_channel": ""},
                {"match": r"(?i)gxr4", "label": "GeneX4-FP1 (vector A, C-terminal FP1)", "fp_channel": "green"}]},
            {"name": "vector_C", "start": "2030-10-17", "end": None,
             "no_match_label": "stain-only (no fusion construct)", "no_match_fp_channel": "", "rules": [
                {"match": r"(?i)gx[-_ ]?1(?!\d)", "label": "GeneX1-FP2 (vector C, C-terminal FP2)", "fp_channel": "green"},
                {"match": r"(?i)gx[-_ ]?4(?!\d)", "label": "GeneX4-FP3 (vector C, C-terminal FP3)", "fp_channel": "red"}]},
        ]},
}


def load_run_cfg():
    """The template with the invented TEST_KEYS (a fresh copy on every call)."""
    import copy
    import yaml
    with open(TEMPLATE, encoding="utf8") as fh:
        cfg = yaml.safe_load(fh)
    cfg.update(copy.deepcopy(TEST_KEYS))
    return cfg


def write(path, data: bytes):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


def oif_md(channels):
    """Mocked FV1000Reader global metadata for a list of channel dicts."""
    g = {"[Acquisition Parameters Common] ImageCaputreDate": "'2028-10-18 23:40:59'"}
    for k, c in enumerate(channels, 1):
        pre = f"[Channel {k} Parameters] "
        for key, v in c.items():
            g[pre + key] = v
    return g


def make_oif(folder, name, planes=(b"A" * 100, b"B" * 100)):
    """Synthetic .oif + '<name>.oif.files' companion folder (bytes only)."""
    p = os.path.join(folder, name + ".oif")
    write(p, b"[FileInformation]\nsynthetic\n")
    for i, b in enumerate(planes, 1):
        write(os.path.join(p + ".files", f"s_C{i:03d}.tif"), b)
        write(os.path.join(p + ".files", f"s_C{i:03d}.pty"), b"pty%d" % i)
    write(os.path.join(p + ".files", "s_LUT1.lut"), b"lut")
    return p


# --------------------------------------------------------------------------
class TestOifChannels(unittest.TestCase):
    INFO = dict(is_rgb=False, size_c=5, ome_channel_names=["CHS1", "CHS2", "CH3", "TD1", "RXD1"])

    def test_roles_colours(self):
        g = oif_md([
            {"CH Name": "CHS1", "DyeName": "Alexa Fluor 405", "LightType": "Fluorescence",
             "ExcitationWavelength": "405", "EmissionWavelength": "422", "BF Name": "(null)"},
            {"CH Name": "CHS2", "DyeName": "Alexa Fluor 488", "LightType": "Fluorescence",
             "ExcitationWavelength": "473", "EmissionWavelength": "520"},
            {"CH Name": "CH3", "DyeName": "Alexa Fluor 647", "LightType": "Fluorescence",
             "ExcitationWavelength": "635", "EmissionWavelength": "668", "BF Name": "BA660-730"},
            {"CH Name": "TD1", "DyeName": "", "LightType": "Transmitted Light",
             "ExcitationWavelength": "559", "EmissionWavelength": "0"},
            {"CH Name": "RXD1", "DyeName": "None", "LightType": "Fluorescence",
             "ExcitationWavelength": "785", "EmissionWavelength": "0"},
        ])
        t = ch.classify_oif(self.INFO, g)
        self.assertEqual([c["role"] for c in t], ["FL", "FL", "FL", "TL", "UNKNOWN"])
        self.assertEqual([c["colour"] for c in t], ["blue", "green", "magenta", "grey", None])
        self.assertEqual(t[0]["name"], "CHS1 (Alexa Fluor 405)")
        self.assertEqual(t[2]["barrier_filter"], "BA660-730")
        self.assertEqual(t[0]["barrier_filter"], "")          # '(null)' -> empty
        self.assertEqual(t[1]["ex_nm"], 473.0)
        self.assertIsNone(t[3]["em_nm"])                      # 0 = not recorded
        self.assertIn("non-descanned", t[4]["rule"])
        self.assertEqual(t[4]["dye"], "")

    def test_td_name_without_lighttype_and_unknown_dye(self):
        info = dict(is_rgb=False, size_c=3, ome_channel_names=["TD2", "CH1", None])
        g = oif_md([{"CH Name": "TD2"}, {"CH Name": "CH1", "DyeName": "MysteryDye 999"},
                    {"DyeName": "Alexa Fluor 568"}])
        t = ch.classify_oif(info, g)
        self.assertEqual((t[0]["role"], t[0]["colour"]), ("TL", "grey"))
        self.assertEqual((t[1]["role"], t[1]["colour"]), ("UNKNOWN", None))
        self.assertEqual((t[2]["role"], t[2]["colour"]), ("FL", "red"))
        self.assertEqual(t[2]["detector"], "ch2")              # neither CH Name nor OME name

    def test_rgb(self):
        t = ch.classify_oif(dict(is_rgb=True, size_c=3), {})
        self.assertEqual(t[0]["role"], "RGB")

    def test_existing_dye_rules_unchanged(self):
        self.assertEqual(ch.classify_name("GFP SD")[:2], ("FL", "green"))
        self.assertEqual(ch.classify_name("Cy5 SD")[:2], ("FL", "magenta"))
        self.assertEqual(ch.classify_name("DAPI SD")[:2], ("FL", "blue"))
        self.assertEqual(ch.classify_name("Alexa 488")[:2], ("FL", "green"))
        self.assertEqual(ch.classify_name("BF_Mono")[:2], ("TL", "grey"))       # BX53 brightfield
        self.assertEqual(ch.classify_name("eBFP2")[:2], ("FL", "blue"))         # not brightfield


# --------------------------------------------------------------------------
class TestOifDates(unittest.TestCase):
    def test_parse_local_date(self):
        self.assertEqual(nm.parse_local_date("'2028-10-18 23:40:59'"), dt.date(2028, 10, 18))
        self.assertEqual(nm.parse_local_date("2028-10-18T01:00:00"), dt.date(2028, 10, 18))
        self.assertIsNone(nm.parse_local_date("2028-10-18T01:00:00+00:00"))   # not a local stamp
        self.assertIsNone(nm.parse_local_date(""))
        self.assertIsNone(nm.parse_local_date("garbage"))

    def test_enrichment_and_no_utc_shift(self):
        g = oif_md([{"CH Name": "TD1"}])
        g["[Acquisition Parameters Common] LaserWavelength01"] = "473"
        g["[Acquisition Parameters Common] LaserWavelength02"] = "785"
        e = cat.oif_enrichment({}, g)
        self.assertEqual(e["acquisition_local"], "2028-10-18 23:40:59")
        self.assertEqual(e["laser_wavelengths_nm"], ["473", "785"])
        # 23:40 local would be the NEXT day if wrongly treated as UTC -> UTC-8
        # (no: UTC 23:40 = 15:40 at UTC-8, same day; use an early stamp to catch a shift)
        e2 = dict(e, acquisition_local="2028-10-18 01:30:00")
        tmp = tempfile.mkdtemp(prefix="lmproc_oifdate_")
        cfg = load_run_cfg()
        cfg.update(config_dir=tmp, output_root=os.path.splitdrive(tmp)[0] + os.sep + "o")
        s = pd.DataFrame([dict(series=0, name="Series 1", size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                               channels="[]", enrich=json.dumps(e2), action="convert", series_class="",
                               derived_rule="", parent_acquisition="", acquisition_date=None,
                               path=os.path.join("R", "labdata", "oct_18_2028", "a.oif"),
                               rel=os.path.join("labdata", "oct_18_2028", "a.oif"), root="R",
                               session="labdata", session_container="", rel_in_session="oct_18_2028\\a.oif",
                               file_class="raw", stem="a", ext=".oif", payload_bytes=1)])
        out = cat.assign_dates_and_names(s, cfg, all_sessions=["labdata"])
        self.assertEqual(str(out.acq_local_date.iloc[0]), "2028-10-18")   # UTC->PDT would give 10-17
        self.assertIn("FluoView", out.date_source.iloc[0])
        self.assertTrue(out.out_folder.iloc[0].startswith("2028_10_18_"))


# --------------------------------------------------------------------------
class TestFileClasses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_cls_")
        self.root = os.path.join(self.tmp, "data")
        self.cfg = load_run_cfg()
        self.cfg.update(sources=[self.root], work_dir=os.path.join(self.tmp, "wd"))
        self.cfg["duplicates"] = dict(self.cfg["duplicates"], hash_seed_manifest=None)

    def test_companion_sidecars_and_extensions(self):
        make_oif(os.path.join(self.root, "labdata", "oct_18_2028"), "img1")
        lone = os.path.join(self.root, "labdata", "oct_18_2028", "lonely.oif")
        write(lone, b"[FileInformation]\n")
        write(os.path.join(self.root, "exports", "pic.tif"), b"t")
        write(os.path.join(self.root, "exports", "pic.png"), b"p")
        write(os.path.join(self.root, "exports", "pic.jpg"), b"j")
        df = cat.walk_sources([self.root])
        f = cat.classify_files(df, self.cfg).set_index("name")
        self.assertEqual(f.loc["img1.oif", "file_class"], "raw")
        self.assertEqual(f.loc["lonely.oif", "file_class"], "header_only")
        self.assertEqual(f.loc["s_C001.tif", "file_class"], "sidecar")      # NOT derived_tif
        self.assertEqual(f.loc["s_LUT1.lut", "file_class"], "sidecar")
        self.assertEqual(f.loc["pic.tif", "file_class"], "derived_tif")
        self.assertEqual(f.loc["pic.png", "file_class"], "other")
        self.assertIn("not probed", f.loc["pic.jpg", "reason"])
        # payload = .oif + every companion file
        exp = sum(os.path.getsize(x) for x in dd.pixel_files(os.path.join(
            self.root, "labdata", "oct_18_2028", "img1.oif")))
        self.assertEqual(int(f.loc["img1.oif", "payload_bytes"]), exp)
        self.assertEqual(len(dd.pixel_files(os.path.join(self.root, "labdata", "oct_18_2028", "img1.oif"))), 6)


# --------------------------------------------------------------------------
class TestDedupeE(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_dedE_")
        self.R1 = os.path.join(self.tmp, "site", "main")
        self.R2 = os.path.join(self.tmp, "site", "second_copy")
        self.cfg = load_run_cfg()
        self.cfg.update(sources=[self.R1, self.R2], work_dir=os.path.join(self.tmp, "wd"))
        self.cfg["duplicates"] = dict(self.cfg["duplicates"], hash_seed_manifest=None)

    def classify(self):
        df = cat.walk_sources([self.R1, self.R2], session_containers=self.cfg["session_containers"])
        return cat.classify_files(df, self.cfg)

    def test_oif_copies_and_rank(self):
        a = make_oif(os.path.join(self.R1, "lab save 2028 dec", "labdata", "oct_18_2028"), "x")
        b = make_oif(os.path.join(self.R1, "backup_2029_03", "labdata", "oct_18_2028"), "x")
        c = make_oif(os.path.join(self.R1, "backup_2029_03", "renamed"), "y")      # renamed copy
        d = make_oif(os.path.join(self.R1, "backup_2029_03", "other"), "z",
                     planes=(b"A" * 100, b"C" * 100))                                         # 1 plane differs
        f = self.classify().set_index("path")
        self.assertEqual(f.loc[a, "file_class"], "raw")
        for p in (b, c):
            self.assertEqual(f.loc[p, "file_class"], "duplicate")
            self.assertEqual(f.loc[p, "canonical_copy"], a)
            self.assertIn("main other (non-backup) folder", f.loc[p, "reason"])
        self.assertEqual(f.loc[d, "file_class"], "raw")
        dup = cat.duplicates_csv(f.reset_index())
        self.assertEqual(sorted(dup.path), sorted([b, c]))

    def test_lif_lifext_and_session_rank(self):
        sess = "26_10_2030_Stellaris_Ab_assay"
        p1 = os.path.join(self.R1, sess, "P.lif")
        p2 = os.path.join(self.R2, sess, "P.lif")
        p3 = os.path.join(self.R1, "backup_2029_11", sess, "P.lif")
        for p in (p1, p2, p3):
            write(p, b"L" * 50)
            write(p[:-4] + ".lifext", b"X" * 20)
        f = self.classify().set_index("path")
        self.assertEqual(f.loc[p1, "file_class"], "raw")
        self.assertEqual(f.loc[p2, "canonical_copy"], p1)
        self.assertIn("'main dated session folder' over 'second copy'", f.loc[p2, "reason"])
        self.assertIn("over 'backup copy'", f.loc[p3, "reason"])
        self.assertEqual(int(f.loc[p1, "payload_bytes"]), 70)
        self.assertEqual(f.loc[p1[:-4] + ".lifext", "file_class"], "sidecar")
        # all three share a session; sessions of backup copies skip the container
        self.assertEqual(f.loc[p3, "session"], sess)
        self.assertEqual(f.loc[p3, "session_container"], "backup_2029_11")

    def test_lifext_differs_not_duplicate_and_flagged(self):
        sess = "23_10_2030_Stellaris_Ab_x"
        p1 = os.path.join(self.R1, sess, "P.lif")
        p2 = os.path.join(self.R2, sess, "P.lif")
        for p, x in ((p1, b"X"), (p2, b"Y")):
            write(p, b"L" * 50)
            write(p[:-4] + ".lifext", x * 20)
        f = self.classify().set_index("path")
        self.assertEqual(f.loc[p1, "file_class"], "raw")
        self.assertEqual(f.loc[p2, "file_class"], "raw")       # different pixels are never dropped
        self.assertEqual(f.loc[p2, "duplicate_relation"], "same-session-path-different-content")
        self.assertEqual(f.loc[p2, "canonical_copy"], p1)
        self.assertEqual(f.loc[p1, "duplicate_relation"], "")

    def test_the_further_files_of_a_long_oir_are_a_part_of_its_content(self):
        """KNOWN_ISSUES 265: up to 1.4.1 only the .oir itself was compared. A whole recording could be called the copy of one that lacks a further file."""
        def recording(folder, name="long", parts=(b"P" * 30, b"Q" * 10)):
            path = os.path.join(self.R1, folder, name + ".oir")
            write(path, b"O" * 50)
            for i, data in enumerate(parts, 1):
                write(os.path.join(self.R1, folder, f"{name}_{i:05d}"), data)
            return path
        whole, renamed = recording("a"), recording("bb", "other_name")
        cut = recording("c", parts=(b"P" * 30,))                              # its path is as short as that of `whole`
        changed = recording("dd", parts=(b"P" * 30, b"R" * 10))                # as large as `whole`, one part differs
        exchanged = recording("ee", parts=(b"Q" * 10, b"P" * 30))              # the same parts in another order
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            f = self.classify().set_index("path")
        warned = [x for x in out.getvalue().splitlines() if "begin with the same file" in x]
        self.assertEqual(len(warned), 1, out.getvalue())
        self.assertIn("WARNING: 4 .oir recordings", warned[0])                 # the copy of `whole` is not among them
        self.assertIn(f"{whole} (2 further file(s), 90 bytes in all)", warned[0])
        self.assertIn(f"{cut} (1 further file(s), 80 bytes in all)", warned[0])
        self.assertNotIn(renamed, warned[0])
        self.assertIn("can be incomplete", f.loc[cut, "reason"])
        self.assertEqual([f.loc[p, "file_class"] for p in (whole, renamed, cut, changed, exchanged)], ["raw", "duplicate", "raw", "raw", "raw"])
        self.assertEqual(f.loc[renamed, "canonical_copy"], whole)
        self.assertEqual([int(f.loc[p, "payload_bytes"]) for p in (whole, cut)], [90, 80])

    def test_vsi_same_pixels_different_header(self):
        """cellSens re-saved .vsi: header bytes differ, .ets identical -> one copy."""
        s1 = os.path.join(self.R1, "labdata2", "dec_19_2028", "slide1")
        s2 = os.path.join(self.R1, "backup_2029_11", "22_09_2029_CD_x", "control")
        for folder, hdr in ((s1, b"H1" * 10), (s2, b"H2-longer" * 10)):
            write(os.path.join(folder, "c_01.vsi"), hdr)
            write(os.path.join(folder, "_c_01_", "stack1", "frame_t_0.ets"), b"P" * 64)
        # a third copy whose .ets differs by one byte is NOT a duplicate
        s3 = os.path.join(self.R1, "backup_2029_08", "22_09_2029_CD_x", "control")
        write(os.path.join(s3, "c_01.vsi"), b"H3")
        write(os.path.join(s3, "_c_01_", "stack1", "frame_t_0.ets"), b"P" * 63 + b"Q")
        f = self.classify().set_index("path")
        a, b, c = (os.path.join(x, "c_01.vsi") for x in (s1, s2, s3))
        self.assertEqual(f.loc[a, "file_class"], "raw")
        self.assertEqual(f.loc[b, "file_class"], "duplicate")
        self.assertEqual(f.loc[b, "duplicate_relation"], "same-pixels-different-header")
        self.assertEqual(f.loc[b, "canonical_copy"], a)
        self.assertIn("header file differs", f.loc[b, "reason"])
        self.assertEqual(f.loc[c, "file_class"], "raw")

    def test_header_only_never_canonical(self):
        sess = "dec_06_2028_session_d"
        p1 = os.path.join(self.R1, "lab save 2028 dec", "labdata", sess, "z_5ADVMLE.vsi")
        p2 = os.path.join(self.R1, "backup_2029_03", "labdata", sess, "z_5ADVMLE.vsi")
        write(p1, b"HDR")
        write(p2, b"HDR")
        write(os.path.join(os.path.dirname(p2), "_z_5ADVMLE_", "stack1", "frame_t.ets"), b"E" * 30)
        f = self.classify().set_index("path")
        self.assertEqual(f.loc[p1, "file_class"], "header_only")
        self.assertEqual(f.loc[p1, "duplicate_relation"], "same-session-path-incomplete-copy")
        self.assertEqual(f.loc[p1, "canonical_copy"], p2)
        self.assertEqual(f.loc[p2, "file_class"], "deconvolved")

    def test_lif_series_level(self):
        """LAS X project grown between copies: shared images skipped in the
        non-canonical container only when the pixel-block hashes agree."""
        rows = []
        a = os.path.join(self.R1, "mp", "P.lif")
        b = os.path.join(self.R1, "backup_2029_11", "mp", "P.lif")
        for path in (a, b):
            for nme in ("Image001", "Image002"):
                rows.append(dict(path=path, name=nme, ext=".lif", file_class="raw", action="convert",
                                 lif_uuid="u-" + nme, lif_index=0, size_x=8, size_y=8, size_z=1, size_c=2,
                                 size_t=1, pixel_type="uint8", acquisition_date="2029-09-23T18:00:00"))
        rows.append(dict(path=b, name="Image003", ext=".lif", file_class="raw", action="convert",
                         lif_uuid="u-3", lif_index=0, size_x=8, size_y=8, size_z=1, size_c=2, size_t=1,
                         pixel_type="uint8", acquisition_date="2029-09-23T19:00:00"))
        s = pd.DataFrame(rows)
        files = pd.DataFrame(dict(path=[a, b], root_priority=[0, 0]))
        fake = {(a, "Image001"): "h1", (b, "Image001"): "h1", (a, "Image002"): "h2", (b, "Image002"): "DIFF"}
        orig = cat.lif_block_sha256
        cat.lif_block_sha256 = lambda p, n, k: fake[(p, n)]
        try:
            out = cat.lif_series_duplicates(s, files, self.cfg, log=lambda *x: None)
        finally:
            cat.lif_block_sha256 = orig
        o = out.set_index(["path", "name"])
        self.assertEqual(o.loc[(b, "Image001"), "action"], "skip:duplicate-series")
        self.assertEqual(o.loc[(b, "Image001"), "duplicate_of"], f"{a}::Image001")
        self.assertEqual(o.loc[(a, "Image001"), "action"], "convert")
        self.assertEqual(o.loc[(b, "Image002"), "action"], "convert")            # different pixels kept
        self.assertTrue(o.loc[(b, "Image002"), "duplicate_of"].startswith("DIFFERENT-PIXELS"))
        self.assertEqual(o.loc[(b, "Image003"), "action"], "convert")            # only in b
        t = cat.duplicate_series_csv(out)
        self.assertEqual(len(t), 2)
        self.assertEqual(set(out.duplicate_check), {""})

    def test_a_lif_series_that_could_not_be_compared_is_in_the_tables(self):
        """KNOWN_ISSUES 22: such an image is kept; up to 1.3.1 only one line of the log said so."""
        a = os.path.join(self.R1, "mp", "P.lif")
        b = os.path.join(self.R1, "backup_2029_11", "mp", "P.lif")
        s = pd.DataFrame([dict(path=p, name=n, ext=".lif", file_class="raw", action="convert", lif_uuid="u-" + n,
                               lif_index=0, size_x=8, size_y=8, size_z=1, size_c=1, size_t=1, pixel_type="uint8",
                               acquisition_date="2029-09-23T18:00:00") for p in (a, b) for n in ("I1", "I2")])
        files = pd.DataFrame(dict(path=[a, b], root_priority=[0, 0]))

        def sha(path, name, k):
            if (path, name) in ((b, "I1"), (a, "I2")):               # I2: the block of the canonical copy
                raise ValueError("block outside the file")
            return "h"
        logs = []
        with mock.patch.object(cat, "lif_block_sha256", sha):
            out = cat.lif_series_duplicates(s, files, self.cfg, log=logs.append)
        self.assertEqual(set(out.action), {"convert"})
        o = out.set_index(["path", "name"]).duplicate_check
        self.assertEqual((o[(a, "I1")], "block outside the file" in o[(b, "I1")], "block outside the file" in o[(a, "I2")],
                          f"the same image in {a}" in o[(b, "I2")]), ("", True, True, True))
        self.assertTrue([x for x in logs if "duplicate check NOT done for 3 series" in x], logs)
        t = cat.duplicate_series_csv(out)
        self.assertEqual((t.duplicate_relation.unique().tolist(), len(t)), (["duplicate-check-not-done (kept)"], 3))
        self.assertTrue(t.reason.str.startswith("not done (kept): ").all())

    def test_tiles_of_a_tile_scan_are_not_called_damaged(self):
        """Tile 2 to N have no place in the .lif file (KNOWN_ISSUES 1): nothing is read, and the reason says so."""
        a = os.path.join(self.R1, "mp", "P.lif")
        b = os.path.join(self.R1, "backup_2029_11", "mp", "P.lif")
        s = pd.DataFrame([dict(path=p, name="TileScan 1", ext=".lif", file_class="raw", action="convert", lif_entry=0,
                               lif_tile=k if k < 3 else float("nan"), size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                               pixel_type="uint8", acquisition_date="2029-09-23T18:00:00",
                               **(dict(lif_uuid="u", lif_index=0) if k == 0 else {})) for p in (a, b) for k in range(4)])
        files = pd.DataFrame(dict(path=[a, b], root_priority=[0, 0]))
        logs, read = [], []
        with mock.patch.object(cat, "lif_block_sha256", lambda *x: read.append(x) or "h"):
            out = cat.lif_series_duplicates(s, files, self.cfg, log=logs.append)
        self.assertEqual((len(read), out.action.tolist()), (2, ["convert"] * 4 + ["skip:duplicate-series"] + ["convert"] * 3))
        self.assertEqual(out.duplicate_check.tolist(), 2 * [
            "", "not compared (kept): tile 2 of a tile scan; only tile 1 is compared",
            "not compared (kept): tile 3 of a tile scan; only tile 1 is compared",
            "not compared (kept): no LAS X entry was found for this series"])
        text = "\n".join(logs)
        self.assertEqual(("6 series (tile 2 to N of a tile scan" in text, "NOT done" in text, "cannot hash" in text),
                         (True, False, False), text)

    def test_decoded_series_level(self):
        """cellSens copies with identical DECODED planes but different .ets bytes."""
        a = os.path.join(self.R1, "labdata2", "dec_19_2028", "slide1", "c_01.vsi")
        b = os.path.join(self.R1, "backup_2029_11", "22_09_2029_CD_x", "control", "c_01.vsi")
        c = os.path.join(self.R1, "backup_2029_08", "22_09_2029_CD_x", "control", "c_01.vsi")
        base = dict(name="Cy5 SD, GFP SD", ext=".vsi", file_class="raw", action="convert", series=0, size_x=8,
                    size_y=8, size_z=1, size_c=2, size_t=1, pixel_type="uint16",
                    acquisition_date="2029-09-22T19:16:56")
        rows = [dict(base, path=p) for p in (a, b, c)]
        rows.append(dict(base, path=b, series=1, name="macro image", action="skip:thumbnail", acquisition_date=None))
        s = pd.DataFrame(rows)
        files = pd.DataFrame(dict(path=[a, b, c], root_priority=[0, 0, 0], file_class="raw", reason="",
                                  duplicate_relation="", canonical_copy=""))
        fake = {a: "same", b: "same", c: "other"}
        orig = cat.decoded_series_sha256
        cat.decoded_series_sha256 = lambda p, k: fake[p]
        try:
            out = cat.decoded_series_duplicates(s, files, self.cfg, log=lambda *x: None)
        finally:
            cat.decoded_series_sha256 = orig
        acts = dict(zip(zip(out.path, out.series), out.action))
        self.assertEqual(acts[(a, 0)], "convert")
        self.assertEqual(acts[(b, 0)], "skip:duplicate-series")
        self.assertEqual(acts[(c, 0)], "convert")
        f2 = cat.mark_duplicate_containers(files, out).set_index("path")
        self.assertEqual(f2.loc[b, "file_class"], "duplicate")
        self.assertEqual(f2.loc[b, "duplicate_relation"], "same-decoded-pixels")
        self.assertEqual(f2.loc[b, "canonical_copy"], a)
        self.assertEqual(f2.loc[c, "file_class"], "raw")

    def test_a_copy_with_another_pixel_size_is_converted_too(self):
        """Same pixels, but a copy was calibrated again: both are converted and named. Up to 1.4.2 one was left out, and up to 1.4.1 without a word (KNOWN_ISSUES 269)."""
        both = {".vsi": (cat.decoded_series_duplicates, "decoded_series_sha256"), ".lif": (cat.lif_series_duplicates, "lif_block_sha256")}
        for ext, (find, digest) in both.items():
            a, b = (os.path.join(self.R1, d, "c_01" + ext) for d in ("x", "y_longer"))
            files = pd.DataFrame(dict(path=[a, b], root_priority=[0, 0]))
            for here, there, said in (((0.2, 0.2, None), (0.1, 0.1, None), "X 0.2 um here, 0.1 um there; Y 0.2 um here, 0.1 um there"),
                                      ((None, 0.1, 1.0), (0.1, 0.1, 1.0), "X none here, 0.1 um there"), ((0.1, 0.1, 2.0), (0.1, 0.1, 1.0), "Z 2 um here, 1 um there"),
                                      ((0.1, 0.1, 1.0), (0.1, 0.1 * (1 + 1e-9), 1.0), ""), ((None,) * 3, (None,) * 3, "")):
                rows = [dict(path=p, name="n", ext=ext, file_class="raw", action="convert", series=0, size_x=8, size_y=8, size_z=2, size_c=1, size_t=1, lif_uuid="u",
                             lif_index=0, pixel_type="uint16", acquisition_date="2029-09-22T19:16:56", **{f"physical_size_{ax}_um": v for ax, v in zip("xyz", um)})
                        for p, um in ((a, there), (b, here))]
                logs = []
                with self.subTest(ext=ext, here=here, there=there), mock.patch.object(cat, digest, return_value="same"):
                    out = find(pd.DataFrame(rows), files, self.cfg, log=logs.append)
                    self.assertEqual(list(out.action), ["convert", "convert" if said else "skip:duplicate-series"])
                    warned = [x for x in logs if x.startswith("WARNING")]
                    self.assertEqual(len(warned), bool(said), logs)
                    self.assertEqual(out.duplicate_of[1].startswith("SAME-PIXELS-OTHER-SIZE: same pixels as " + a), bool(said))
                    self.assertEqual(out.duplicate_check[0], "")
                    self.assertEqual(out.duplicate_check[1].endswith(": " + said) if said else out.duplicate_check[1] == "", True, out.duplicate_check[1])
                    if said:
                        self.assertIn(f"{b} series 0: same pixels, but another pixel size than {a} series 0: {said}. Both are converted", warned[0])
                        row = cat.duplicate_series_csv(out).iloc[0]
                        self.assertEqual((row.duplicate_relation, row.reason), ("same-pixels-OTHER-PIXEL-SIZE (kept)", out.duplicate_check[1]))
                        kept = cat.mark_duplicate_containers(files.assign(file_class="raw", reason="", duplicate_relation="", canonical_copy=""), out)
                        self.assertEqual(list(kept.file_class), ["raw", "raw"])

    def test_of_four_copies_with_two_sizes_two_are_converted(self):
        """a 0.1, b 0.2, c 0.2, d 0.1 um: a and b are converted; c is a copy of b, and d of a."""
        for ext, find, digest, end in ((".vsi", cat.decoded_series_duplicates, "decoded_series_sha256", "::s0"), (".lif", cat.lif_series_duplicates, "lif_block_sha256", "::n")):
            paths = [os.path.join(self.R1, d, "c_01" + ext) for d in ("x", "y_longer", "z_much_longer", "z_the_longest_one")]
            rows = [dict(path=p, name="n", ext=ext, file_class="raw", action="convert", series=0, size_x=8, size_y=8, size_z=2, size_c=1, size_t=1, lif_uuid="u", lif_index=0,
                         pixel_type="uint16", acquisition_date="2029-09-22T19:16:56", physical_size_x_um=um) for p, um in zip(paths, (.1, .2, .2, .1))]
            with self.subTest(ext=ext), mock.patch.object(cat, digest, return_value="same"):
                out = find(pd.DataFrame(rows), pd.DataFrame(dict(path=paths, root_priority=0)), self.cfg, log=lambda *x: None)
                self.assertEqual(list(out.action), ["convert", "convert", "skip:duplicate-series", "skip:duplicate-series"])
                self.assertEqual(list(out.duplicate_of[2:]), [paths[1] + end, paths[0] + end])

    def test_a_copy_with_other_channels_is_named(self):
        """Same pixels, but the dye was corrected in one of the files: nothing said that names and colours differ (known issue 452)."""
        def channels(*its):
            return json.dumps([dict(index=k, name=n, dye=d, role="FP", colour=c, rule="any") for k, (n, d, c) in enumerate(its)])
        green, red = ("AF488", "Alexa Fluor 488", "green"), ("AF647", "Alexa Fluor 647", "magenta")
        a, b = (os.path.join(self.R1, d, "c_01.lif") for d in ("x", "y_longer"))
        files = pd.DataFrame(dict(path=[a, b], root_priority=[0, 0]))
        for here, there, um, said in ((channels(green), channels(green), 0.1, []), (None, channels(green), 0.1, []),
                                      (channels(red), channels(green), 0.1, ["channel 0 is AF647, Alexa Fluor 647, magenta here, AF488, Alexa Fluor 488, green there"]),
                                      (channels(green, red), channels(green, ("AF647", None, None)), 0.1, ["channel 1 is AF647, Alexa Fluor 647, magenta here, AF647 there"]),
                                      (channels(red), channels((None, None, None)), 0.1, ["magenta here, no name there"])):
            rows = [dict(path=p, name="n", ext=".lif", file_class="raw", action="convert", series=0, size_x=8, size_y=8, size_z=2, size_c=1, size_t=1, lif_uuid="u", lif_index=0,
                         pixel_type="uint16", acquisition_date="2029-09-22T19:16:56", physical_size_x_um=x, channels=c) for p, x, c in ((a, 0.1, there), (b, um, here))]
            logs = []
            with self.subTest(said=said), mock.patch.object(cat, "lif_block_sha256", return_value="same"):
                out = cat.lif_series_duplicates(pd.DataFrame(rows), files, self.cfg, log=logs.append)
                self.assertEqual(list(out.action), ["convert", "skip:duplicate-series"])            # as before
                warned = [x for x in logs if x.startswith("WARNING")]
                self.assertEqual(len(warned), len(said), logs)
                for line, words in zip(warned, said):
                    self.assertIn(words + ". The ", line)
                    self.assertIn(words, out.duplicate_check[1])
                if said:
                    self.assertIn(f"same pixels, but other channels than {a} series 0, which is converted: channel", warned[-1])
                    self.assertIn("The names and colours of the channels are those of the converted file", warned[-1])

    def test_process_name_never_canonical(self):
        """Identical pixels in block_*.vsi and Process_*.vsi (cellSens processing output) -> block_* kept."""
        f = os.path.join(self.R1, "bx53_maps", "Folder_20300305")
        a, b = os.path.join(f, "Process_223.vsi"), os.path.join(f, "block_463_stain.vsi")
        for p, hdr in ((a, b"H1"), (b, b"H2" * 5)):
            write(p, hdr)
            write(os.path.join(f, "_" + os.path.basename(p)[:-4] + "_", "stack1", "frame_t.ets"), b"P" * 32)
        fr = self.classify().set_index("path")
        self.assertEqual(fr.loc[b, "file_class"], "raw")
        self.assertEqual(fr.loc[a, "file_class"], "duplicate")
        self.assertEqual(fr.loc[a, "canonical_copy"], b)
        self.assertIn("deprioritize_name_patterns", fr.loc[a, "reason"])

    def test_rank_of_patterns(self):
        rp = self.cfg["duplicates"]["rank_patterns"]
        self.assertEqual(dd.rank_of(r"x\site\main\02_11_2030_x\a.vsi", rp)[0], 0)
        self.assertEqual(dd.rank_of(r"x\site\main\mp\a.lif", rp)[0], 1)
        self.assertEqual(dd.rank_of(r"x\site\second_copy\02_11_2030_x\a.vsi", rp)[0], 2)
        self.assertEqual(dd.rank_of(r"x\site\main\backup_2029_11\mp\a.lif", rp)[0], 3)
        # a folder named like the root but under another parent must not match it
        self.assertEqual(dd.rank_of(r"x\profiles\main\AppData\x\a.lif", rp)[0], 4)
        self.assertEqual(dd.rank_of(r"x\elsewhere\a.lif", rp)[0], 4)


# --------------------------------------------------------------------------
class FakePlaneSource:
    """Stands for lmproc.bf.Source: planes of invented bytes per path, and a count of the plane bytes that are
    being read at one moment (class-wide, as the Java heap is one per process)."""
    planes = {}            # path -> list of bytes objects
    declared = {}          # path -> size_x given to the catalogue (plane bytes = size_x, uint8, 1 sample)
    lock = None
    now = 0
    peak = 0
    alone_broken = []      # planes larger than the budget that were read beside another plane
    budget = 0

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def series_info(self, s):
        return {"size_x": self.declared[self.path], "size_y": 1, "rgb_channel_count": 1, "pixel_type": "uint8",
                "image_count": len(self.planes[self.path])}

    def read_plane(self, s, i):
        import time

        import numpy as np
        cls, n = FakePlaneSource, self.declared[self.path]
        with cls.lock:
            cls.now += n
            cls.peak = max(cls.peak, cls.now)
            if cls.budget and n > cls.budget and cls.now != n:
                cls.alone_broken.append(self.path)
        time.sleep(0.002)
        with cls.lock:
            if cls.budget and n > cls.budget and cls.now != n:
                cls.alone_broken.append(self.path)
            cls.now -= n
        return np.frombuffer(self.planes[self.path][i], dtype="uint8")


class TestDecodedHashWithinTheJavaHeap(unittest.TestCase):
    """The decoded-hash pass of the catalogue holds one whole plane per thread. With 8 threads and a 1 GB heap it
    ran out of Java heap on planes of 227 to 499 MB; the error was caught, the series kept, and a duplicate was
    then not found. The planes read at one moment now stay within a share of the heap, and a series that still
    runs out is read again alone."""

    def setUp(self):
        import threading
        self.tmp = tempfile.mkdtemp()
        self.cfg = load_run_cfg()
        F = FakePlaneSource
        F.planes, F.declared, F.lock, F.now, F.peak, F.alone_broken, F.budget = {}, {}, threading.Lock(), 0, 0, [], 0
        self.logged = []
        self._source, self._heap = cat.Source, cat.jvm_max_heap
        cat.Source = FakePlaneSource

    def tearDown(self):
        import shutil
        cat.Source, cat.jvm_max_heap = self._source, self._heap
        shutil.rmtree(self.tmp, ignore_errors=True)

    def tables(self, n_pairs, size):
        """n_pairs acquisitions, each in two containers with the same decoded planes; planes of `size` bytes."""
        rows, paths = [], []
        for k in range(n_pairs):
            data = [bytes([k + 1]) * 16, bytes([k + 101]) * 16, bytes([k + 51]) * 16]
            for folder in ("main", "backup_1"):
                p = os.path.join(self.tmp, "site", folder, f"c_{k:02d}.vsi")
                FakePlaneSource.planes[p], FakePlaneSource.declared[p] = data, size
                paths.append(p)
                rows.append(dict(name="Cy5", ext=".vsi", file_class="raw", action="convert", series=0, size_x=size,
                                 size_y=1, size_z=1, size_c=3, size_t=1, pixel_type="uint8", path=p,
                                 acquisition_date=f"2029-09-22T19:{k:02d}:00"))
        files = pd.DataFrame(dict(path=paths, root_priority=0, file_class="raw", reason="",
                                  duplicate_relation="", canonical_copy=""))
        return pd.DataFrame(rows), files

    def expected(self, path):
        h = hashlib.sha256()
        for b in FakePlaneSource.planes[path]:
            h.update(b)
        return "decoded:" + h.hexdigest()

    def run_pass(self, s, files, heap):
        cat.jvm_max_heap = lambda: heap
        FakePlaneSource.budget = int(heap * cat.PLANE_HEAP_SHARE)
        return cat.decoded_series_duplicates(s, files, self.cfg, log=self.logged.append)

    def test_plane_bytes(self):
        self.assertEqual(cat.plane_bytes({"size_x": 10, "size_y": 20, "rgb_channel_count": 3,
                                          "pixel_type": "uint16"}), 1200)
        self.assertEqual(cat.plane_bytes({"size_x": 10, "size_y": 20, "rgb_channel_count": 1,
                                          "pixel_type": "float"}), 800)
        # a pixel type that is not known is counted as the largest, never as smaller
        self.assertEqual(cat.plane_bytes({"size_x": 10, "size_y": 20, "pixel_type": "?"}), 3200)

    def test_without_a_known_heap_all_threads_read_at_once(self):
        s, files = self.tables(8, 100)
        out = self.run_pass(s, files, 0)
        self.assertGreater(FakePlaneSource.peak, 100)
        self.assertEqual(sorted(out.series_pixel_sha256), sorted(self.expected(p) for p in out.path))

    def test_planes_read_at_one_moment_stay_within_the_share_of_the_heap(self):
        s, files = self.tables(8, 100)                    # 16 series, 8 threads, planes of 100 bytes
        out = self.run_pass(s, files, 1000)               # share 0.25 -> 250 bytes: two planes at most
        self.assertLessEqual(FakePlaneSource.peak, 250)
        self.assertEqual(FakePlaneSource.peak, 200)       # and the pass still reads more than one at a time
        for p, got, act in zip(out.path, out.series_pixel_sha256, out.action):
            self.assertEqual(got, self.expected(p))       # the digest of a pass with one thread
            self.assertEqual(act, "skip:duplicate-series" if "backup_1" in p else "convert")
        self.assertEqual([m for m in self.logged if "cannot read" in m], [])

    def test_a_plane_larger_than_the_share_is_read_alone(self):
        s, files = self.tables(6, 600)                    # share of 1000 is 250: every plane is larger
        out = self.run_pass(s, files, 1000)
        self.assertEqual(FakePlaneSource.alone_broken, [])
        self.assertEqual(FakePlaneSource.peak, 600)
        self.assertEqual(list(out.series_pixel_sha256), [self.expected(p) for p in out.path])
        self.assertEqual(int((out.action == "skip:duplicate-series").sum()), 6)

    def test_small_and_large_planes_together(self):
        s, files = self.tables(6, 100)
        big = [p for p in files.path if "c_00" in p or "c_03" in p]
        for p in big:
            FakePlaneSource.declared[p] = 900
            s.loc[s.path == p, "size_x"] = 900
        out = self.run_pass(s, files, 1000)
        self.assertEqual(FakePlaneSource.alone_broken, [])
        self.assertEqual(list(out.series_pixel_sha256), [self.expected(p) for p in out.path])
        self.assertEqual(int((out.action == "skip:duplicate-series").sum()), 6)

    def test_a_series_out_of_java_heap_is_read_again_alone_and_the_duplicate_is_found(self):
        s, files = self.tables(3, 100)
        hit = files.path[3]
        real, calls = cat.decoded_series_sha256, []

        def once_out_of_heap(p, k):
            calls.append(p)
            if p == hit and calls.count(p) == 1:
                raise RuntimeError("java.lang.OutOfMemoryError: Java heap space")
            return real(p, k)
        cat.decoded_series_sha256 = once_out_of_heap
        try:
            out = self.run_pass(s, files, 1000)
        finally:
            cat.decoded_series_sha256 = real
        self.assertEqual(calls.count(hit), 2)
        self.assertEqual(calls[-1], hit)                  # after every other series
        self.assertEqual(list(out.series_pixel_sha256), [self.expected(p) for p in out.path])
        self.assertEqual(out.action[out.path == hit].item(), "skip:duplicate-series")
        self.assertEqual(len([m for m in self.logged if "read again alone" in m and hit in m]), 1)
        self.assertEqual([m for m in self.logged if "cannot read" in m], [])

    def test_a_series_that_runs_out_of_heap_alone_too_is_reported_and_kept(self):
        s, files = self.tables(2, 100)
        hit = files.path[1]
        real, calls = cat.decoded_series_sha256, []

        def always_out_of_heap(p, k):
            calls.append(p)
            if p == hit:
                raise RuntimeError("java.lang.OutOfMemoryError: Java heap space")
            return real(p, k)
        cat.decoded_series_sha256 = always_out_of_heap
        try:
            out = self.run_pass(s, files, 1000)
        finally:
            cat.decoded_series_sha256 = real
        self.assertEqual(calls.count(hit), 2)             # once more, not for ever
        self.assertEqual(out.action[out.path == hit].item(), "convert")
        self.assertEqual(out.series_pixel_sha256[out.path == hit].item(), "")
        msgs = [m for m in self.logged if "cannot read" in m]
        self.assertEqual(len(msgs), 1)
        self.assertIn("OutOfMemoryError", msgs[0])

    def test_another_error_is_not_read_again(self):
        s, files = self.tables(2, 100)
        hit = files.path[1]
        real, calls = cat.decoded_series_sha256, []

        def broken(p, k):
            calls.append(p)
            if p == hit:
                raise ValueError("broken container")
            return real(p, k)
        cat.decoded_series_sha256 = broken
        try:
            out = self.run_pass(s, files, 1000)
        finally:
            cat.decoded_series_sha256 = real
        self.assertEqual(calls.count(hit), 1)
        self.assertEqual(out.action[out.path == hit].item(), "convert")
        self.assertEqual(len([m for m in self.logged if "cannot read" in m and "broken container" in m]), 1)

    def test_the_limit_ends_with_the_pass(self):
        s, files = self.tables(2, 100)
        self.run_pass(s, files, 1000)
        self.assertLessEqual(cat._plane_gate.budget, 0)
        cat.Source = None                                 # the pass now fails outside the per-series handling

        def boom():
            raise RuntimeError("no heap figure")
        cat.jvm_max_heap = boom
        with self.assertRaises(RuntimeError):
            cat.decoded_series_duplicates(s, files, self.cfg, log=self.logged.append)
        self.assertLessEqual(cat._plane_gate.budget, 0)

    def test_gate_alone(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        gate, lock, seen = cat.PlaneGate(10), threading.Lock(), {"now": 0, "peak": 0}

        def work(n):
            import time
            with gate.hold(n):
                with lock:
                    seen["now"] += min(n, 10)
                    seen["peak"] = max(seen["peak"], seen["now"])
                time.sleep(0.001)
                with lock:
                    seen["now"] -= min(n, 10)
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(work, [3, 4, 50, 1, 9, 2, 5, 10, 7, 3] * 10))
        self.assertLessEqual(seen["peak"], 10)
        self.assertEqual(gate.used, 0)


class TestSessionsAndConstructs(unittest.TestCase):
    def test_split_session(self):
        cont = load_run_cfg()["session_containers"]
        self.assertEqual(cat.split_session(r"backup_2029_08\15_08_2029_Cd\ctrl\a.vsi", cont),
                         ("15_08_2029_Cd", "backup_2029_08", r"ctrl" + os.sep + "a.vsi"))
        self.assertEqual(cat.split_session(r"lab save 2028 dec\labdata\a.oif", cont)[0], "labdata")
        self.assertEqual(cat.split_session(r"mp\a.lif", cont), ("mp", "", "a.lif"))
        self.assertEqual(cat.split_session(r"a.lif", cont), ("", "", "a.lif"))

    def _label(self, rel, date, name="x"):
        tmp = tempfile.mkdtemp(prefix="lmproc_cons_")
        cfg = load_run_cfg()
        cfg.update(config_dir=tmp, output_root=os.path.splitdrive(tmp)[0] + os.sep + "o")
        utc = f"{date}T20:00:00"           # 20:00 UTC = 12:00 at UTC-8 (test zone), same day
        s = pd.DataFrame([dict(series=0, name=name, size_x=8, size_y=8, size_z=1, size_c=1, size_t=1,
                               channels="[]", enrich="{}", action="convert", series_class="", derived_rule="",
                               parent_acquisition="", acquisition_date=utc, path=os.path.join("R", rel),
                               rel=rel, root="R", session=rel.split(os.sep)[0], session_container="",
                               rel_in_session="", file_class="raw", stem=os.path.splitext(os.path.basename(rel))[0],
                               ext=os.path.splitext(rel)[1], payload_bytes=1)])
        out = cat.assign_dates_and_names(s, cfg, all_sessions=[rel.split(os.sep)[0]])
        return out.construct.iloc[0], out.construct_source.iloc[0]

    def test_windows(self):
        j = os.path.join
        lab, src = self._label(j("23_10_2030_SpinSR_Ab_x_stain", "stain_01.vsi"), "2030-10-23")
        self.assertTrue(lab.startswith("stain-only"))
        self.assertEqual(src, "window-no-match")
        lab, _ = self._label(j("23_10_2030_SpinSR_Ab_x", "GX1_01.vsi"), "2030-10-23")
        self.assertTrue(lab.startswith("GeneX1-FP2"))
        lab, _ = self._label(j("16_10_2030_spinSR_Ab_y", "gx4_01.vsi"), "2030-10-16")
        self.assertTrue(lab.startswith("GeneX4-FP1"))
        lab, _ = self._label(j("16_10_2030_spinSR_Ab_y", "other_01.vsi"), "2030-10-16")
        self.assertEqual(lab, "")                          # no stain-only rule before 2030-10-17
        lab, _ = self._label(j("06_03_2030_SD_x", "GX4_01.vsi"), "2030-03-06")
        self.assertTrue(lab.startswith("GeneX4-FP1"))
        # a vector prefix before the gene token selects the vector-B label (look-behind in the rules)
        lab, src = self._label(j("15_08_2029_Cd_x", "vecBGX1", "vecBGX1_01.vsi"), "2029-08-15")
        self.assertEqual(lab, "GeneX1-FP1 (vector B, C-terminal FP1)")
        lab, src = self._label(j("22_09_2029_CD_x", "vecB_GX4_g", "img_01.vsi"), "2029-09-22")
        self.assertEqual((lab, src), ("GeneX4-FP1 (vector B, C-terminal FP1)", "subfolder"))
        lab, _ = self._label(j("03_10_2029_x", "betaplant", "vecBgx1_06_20_2029_CD_20x.vsi"), "2029-10-06")
        self.assertEqual(lab, "GeneX1-FP1 (vector B, C-terminal FP1)")
        lab, _ = self._label(j("15_08_2029_Cd_x", "vecAGX1", "vecAGX1_01.vsi"), "2029-08-15")
        self.assertEqual(lab, "GeneX1-FP1 (vector A, C-terminal FP1)")


# --------------------------------------------------------------------------
class TestLasxParentCase(unittest.TestCase):
    """liffile resolves parent_image case-insensitively; lmproc must use the
    exact XML nesting ('S_IMG_1' vs 'S_Img_1' in one LAS X project)."""

    def build(self):
        import types
        import xml.etree.ElementTree as ET
        root = ET.Element("LMSDataContainerHeader")
        top = ET.SubElement(root, "Element", Name="project")
        kids = ET.SubElement(top, "Children")
        ims = []

        def image(parent_children, name, path):
            el = ET.SubElement(parent_children, "Element", Name=name)
            ET.SubElement(ET.SubElement(el, "Data"), "Image")
            ch_ = ET.SubElement(el, "Children")
            ims.append(types.SimpleNamespace(path=path, name=name, xml_element=el, parent_image=None))
            return ch_
        a = image(kids, "S_IMG_1", "S_IMG_1")
        b = image(kids, "S_Img_1", "S_Img_1")
        fa = image(a, "FLIM", "S_IMG_1/FLIM")
        fb = image(b, "FLIM", "S_Img_1/FLIM")
        image(fa, "Intensity", "S_IMG_1/FLIM/Intensity")
        image(fb, "Intensity", "S_Img_1/FLIM/Intensity")
        byp = {im.path: im for im in ims}
        # emulate liffile's case-insensitive resolution (the bug)
        for im in ims:
            if "/" in im.path:
                pp = im.path.rsplit("/", 1)[0].lower()
                im.parent_image = next(x for x in ims if x.path.lower() == pp)
        return root, ims, byp

    def test_exact_nesting(self):
        root, ims, byp = self.build()
        self.assertIs(byp["S_Img_1/FLIM"].parent_image, byp["S_IMG_1"])      # emulated bug
        par = cat.xml_image_parents(ims, root)
        self.assertIs(par[id(byp["S_Img_1/FLIM"])], byp["S_Img_1"])
        self.assertIs(par[id(byp["S_Img_1/FLIM/Intensity"])], byp["S_Img_1/FLIM"])
        self.assertIsNone(par[id(byp["S_Img_1"])])
        names = set(byp)
        rule, top = cat.lasx_derived_rule(byp["S_Img_1/FLIM/Intensity"], names, {}, par)
        self.assertEqual(top, "S_Img_1")
        self.assertEqual(rule, "child of image 'S_Img_1/FLIM'")
        rule, top = cat.lasx_derived_rule(byp["S_IMG_1/FLIM"], names, {}, par)
        self.assertEqual(top, "S_IMG_1")
        # without the XML tree: exact (case-sensitive) path-prefix fallback
        par2 = cat.xml_image_parents(ims, None)
        self.assertIs(par2[id(byp["S_Img_1/FLIM"])], byp["S_Img_1"])


# --------------------------------------------------------------------------
class TestExclusionAndCache(unittest.TestCase):
    def test_excluded_reasons(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_ex_")
        root = os.path.join(tmp, "data")
        write(os.path.join(root, "em_backup", "a.tex"), b"x")
        write(os.path.join(root, "s1", "_temp", "b.vsi"), b"y")
        write(os.path.join(root, "s1", "c.vsi"), b"z")
        cfg = dict(exclude_reasons={os.path.join(root, "em_backup"): "non-LM FIB-SEM", "_temp": "scratch"},
                   output_root=os.path.join(tmp, "out"))
        ex = []
        df = cat.walk_sources([root], [os.path.join(root, "em_backup")], ["_temp"], excluded=ex)
        self.assertEqual(list(df.name), ["c.vsi"])
        t = cat.excluded_table(ex, cfg).set_index("rule")
        self.assertEqual(t.filter(like="exclude_paths", axis=0).reason.iloc[0], "non-LM FIB-SEM")
        self.assertEqual(t.loc["exclude_dir_names:_temp", "reason"], "scratch")
        self.assertEqual(int(t.loc["exclude_dir_names:_temp", "n_files"]), 1)

    def test_dir_name_case_insensitive_everywhere(self):
        """exclude_dir_names match whole folder names case-insensitively on every platform, as the
        template documents; the reason given for the configured name reaches excluded_paths.csv."""
        tmp = tempfile.mkdtemp(prefix="lmproc_exd_")
        root = os.path.join(tmp, "data")
        write(os.path.join(root, "s1", "_TEMP", "b.vsi"), b"y")
        write(os.path.join(root, "s1", "_temp2", "d.vsi"), b"w")
        write(os.path.join(root, "s1", "c.vsi"), b"z")
        ex = []
        df = cat.walk_sources([root], exclude_dir_names=["_temp"], excluded=ex)
        self.assertEqual(sorted(df.name), ["c.vsi", "d.vsi"])
        self.assertEqual([os.path.basename(e["path"]) for e in ex], ["_TEMP"])
        t = cat.excluded_table(ex, dict(exclude_reasons={"_temp": "scratch"}))
        self.assertEqual(t.reason.tolist(), ["scratch"])

    def test_exclude_files(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_exf_")
        root = os.path.join(tmp, "data")
        keep = os.path.join(root, "lmp", "23_05_2029_sample_a.lif")
        drop = os.path.join(root, "lmp", "23_05_2029_other.lif")
        for p in (keep, drop):
            write(p, b"L" * 10)
        ex = []
        # whole-path match, case-insensitive on Windows only (lmproc.dedupe.norm_parts uses os.path.normcase);
        # on Linux and macOS paths are compared as written
        if os.name == "nt":
            entry = drop.upper()
        else:
            entry = drop
            self.assertEqual(sorted(cat.walk_sources([root], exclude_files=[drop.upper()]).path), sorted([keep, drop]))
        df = cat.walk_sources([root], excluded=ex, exclude_files=[entry])
        self.assertEqual(list(df.path), [keep])
        t = cat.excluded_table(ex, dict(exclude_reasons={drop: "excluded: other study"}))
        self.assertEqual(t.reason.iloc[0], "excluded: other study")
        self.assertEqual((int(t.n_files.iloc[0]), int(t.bytes.iloc[0])), (1, 10))

    def test_missing_pixel_table(self):
        f = pd.DataFrame(dict(path=["a.vsi", "b.vsi"], file_class=["header_only", "raw"], session="s",
                              session_container="", bytes=1, reason="no .ets pixel folder", converted_copy="",
                              duplicate_relation="", canonical_copy=""))
        t = cat.missing_pixel_table(f, dict(missing_pixel_note="pixels not on another drive"))
        self.assertEqual(list(t.path), ["a.vsi"])
        self.assertEqual(t.owner_note.iloc[0], "pixels not on another drive")

    def test_hash_cache_seed(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_hc_")
        p = os.path.join(tmp, "a.bin")
        write(p, b"abc")
        st = os.stat(p)
        man = os.path.join(tmp, "m.csv")
        pd.DataFrame([dict(path=p, size=str(st.st_size), mtime_ns=str(st.st_mtime_ns),
                           sha256="SEEDED")]).to_csv(man, index=False)
        c = dd.HashCache(os.path.join(tmp, "cache.csv"), man)
        self.assertEqual(c.get(p), "SEEDED")                  # seeded value used, file not re-read
        # 10 ms later (NTFS resolution is 100 ns) -> stale seed ignored
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
        self.assertEqual(c.get(p), hashlib.sha256(b"abc").hexdigest())
        c2 = dd.HashCache(os.path.join(tmp, "cache.csv"))      # persisted with integer mtime_ns
        self.assertIn((p, 3, os.stat(p).st_mtime_ns), c2.d)

    def test_copies_are_found_while_the_hash_cache_is_locked(self):
        """Known issue 261: the cache is open in another program. Up to 1.4.1 the log said "cannot hash" the source file, and both copies were
        converted."""
        with tempfile.TemporaryDirectory() as tmp:
            files = [os.path.join(tmp, f) for f in ("a.czi", "b.czi")]
            for p in files:
                write(p, b"the same")
            df = pd.DataFrame(dict(path=files, file_class="raw", payload_bytes=8, root_priority=0))
            said, unhashed = [], []
            with mock.patch.object(dd, "add_hash_row", side_effect=PermissionError(13, "Permission denied")):
                out = dd.find_content_duplicates(df, {"raw"}, {}, os.path.join(tmp, "content_hashes.csv"), log=said.append, unhashed=unhashed)
            self.assertEqual((len(out), unhashed), (1, []), said)
            self.assertEqual(len([x for x in said if "content_hashes.csv cannot be written" in x]), 1, said)

    def test_a_part_of_a_row_in_the_hash_cache(self):
        """A full disk or a power cut can leave one: it is passed over, and the next row gets a line of its own. Up to 1.3.1
        every later `catalog` ended with a ValueError."""
        with tempfile.TemporaryDirectory() as tmp:
            table, files = os.path.join(tmp, "cache.csv"), [os.path.join(tmp, f"{n}, a.bin") for n in "bcd"]
            for p in files:
                write(p, p.encode())
            for p in files[:2]:
                dd.HashCache(table).get(p)
            with open(table, "rb") as fh:
                whole = fh.read()
            last = whole.index(b"\n", whole.index(b"\n") + 1) + 1               # where the second row begins
            for cut in (last + 1, last + 20, len(whole) - 70 - len(os.linesep), len(whole) - 10):
                with open(table, "wb") as fh:
                    fh.write(whole[:cut])
                self.assertEqual([k[0] for k in dd.HashCache(table).d], files[:1])
                for _ in range(2):
                    self.assertEqual(dd.HashCache(table).get(files[2]), hashlib.sha256(files[2].encode()).hexdigest())
                self.assertEqual({k[0] for k in dd.HashCache(table).d} - {files[2]}, set(files[:1]))
            self.assertEqual(dd.hash_rows(os.path.join(tmp, "none.csv"), ("mtime", float)), {})
            for nothing in (b"", b"path,bytes,mtime\r\na,1,2.5\r\n"):
                write(table, nothing)
                self.assertEqual(dd.hash_rows(table, ("mtime", float)), {})
            row = dict(path=files[0], bytes=3, mtime=1751234567.1234567, sha256="a" * 64)
            write(table, b"")
            dd.add_hash_row(table, row)
            self.assertEqual(dd.hash_rows(table, ("mtime", float)), {(files[0], 3, row["mtime"]): "a" * 64})

    def test_a_hash_table_that_was_changed(self):
        """It is not used when a listed row was changed or is gone: a row is taken for the hash of a file that nobody reads again.
        Rows behind the listed ones, whole or in part, are dropped, and the listed ones stay in use."""
        rows = [dict(path=f"{n}, a.lif", bytes=3, mtime=1751234567.1234567, sha256=n * 64) for n in "abc"]
        with tempfile.TemporaryDirectory() as tmp:
            table, said = os.path.join(tmp, "source_hashes.csv"), []

            def run(add=None):
                pv.start_run(None)
                before = pv.snapshot_roots([tmp])
                dd.check_hash_table(table, said.append)
                if add:
                    dd.add_hash_row(table, add)
                self.assertEqual(pv.write_run_manifests([tmp], before, "lmproc", "convert").failed, [])
                return "".join(sha[0] for sha in dd.hash_rows(table, ("mtime", float)).values())
            self.assertEqual(run(), "")                                      # there is none
            dd.add_hash_row(table, rows[0])
            self.assertEqual([run(), run(rows[1]), run(rows[2]), run()], ["a", "ab", "abc", "abc"])
            self.assertEqual(said, [])
            with open(table, "rb") as fh:
                three = fh.read()
            for more in (b"x", three[-90:], b"d, a.lif,3,1751234567.1234567," + b"d" * 64 + b"\n"):
                with self.subTest(more=more):
                    write(table, three + more)
                    self.assertEqual((run(), len(said)), ("abc", 1))
                    self.assertIn("source_hashes.csv: the rows behind those that the last run manifest lists are not used", said.pop())
                    with open(table, "rb") as fh:
                        self.assertEqual(fh.read(), three)
                    self.assertEqual((run(), said), ("abc", []))
            for other in (three.replace(b"b" * 64, b"b" * 63 + b"c"), three.replace(b"b" * 64, b"c" * 64) + b"x", three[:-70], b""):
                with self.subTest(other=other[-20:]):
                    write(table, other)
                    self.assertEqual((run(), len(said), os.path.exists(table)), ("", 1, False))
                    self.assertIn("WARNING: source_hashes.csv is not as the last run manifest lists it", said.pop())
                    self.assertEqual([run(r) for r in rows], ["a", "ab", "abc"])
                    with open(table, "rb") as fh:
                        self.assertEqual(fh.read(), three)


if __name__ == "__main__":
    unittest.main()
