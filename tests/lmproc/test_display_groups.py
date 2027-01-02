# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/test_display_groups.py -- renders of a set of images on one stated display range
(render.display_groups, render.label_display_range; lmproc/render.py; since 1.2.0).

What is tested (offline, no Java: the projections that `convert` would write, meta/<base>.proj.npz, and a
conversion record with status ok are written here from synthetic arrays)
    Two synthetic series: a "sample" with a bright structure in two fluorescence channels and a transmitted-light
    channel, and a "control" whose structure is one fiftieth as bright.
    * no group: the PNGs carry no new text and their pixels are those of the image's own percentiles; a group that
      does not name the series changes nothing;
    * the control in a group with the sample as reference: its brightest GFP pixel is below grey level 20 of 255
      (on its own range it reaches 255); display_ranges.csv names the group, the reference and gives the control's
      own range; the PNG text says so; the reference itself keeps the pixels of its own range;
    * fixed grey values are honoured and recorded, alone and together with a reference;
    * a member with a missing channel, an extra channel, another pixel type, or a time projection that the
      reference lacks is not rendered and is listed with the reason; through `python -m lmproc --steps render`
      the run then ends with exit code 1 (0 when every member can be rendered), and a member the catalogue does
      not have is listed too;
    * render.label_display_range: the label is burned into the display copy and named in the text; off, the
      pixels are those without a label;
    * the configuration check refuses malformed groups (exit code 2 through the command line);
    * the switch --identical-bytes through `python -m lmproc --steps render`: by default every PNG carries the run keys
      of the manifest's run block and run.log says "identical bytes: off"; with --identical-bytes the record holds
      no run key and run.log and the manifest say the switch is on.
How to run (repository root, environment-lmproc.yml)
    python -m unittest discover -s tests/lmproc -p test_display_groups.py -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import csv
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)

import yaml  # noqa: E402
from PIL import Image  # noqa: E402

from improc import provenance as pv  # noqa: E402
from lmproc import cli  # noqa: E402
from lmproc import render as rd  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")
FOLDER = "2030_01_01_Ab_groups"
S, C = f"{FOLDER}/sample", f"{FOLDER}/control"
CHANNELS = [{"index": 0, "name": "GFP", "role": "FL", "colour": "green"},
            {"index": 1, "name": "mCherry", "role": "FL", "colour": "red"},
            {"index": 2, "name": "DIC", "role": "TL", "colour": "grey"}]
# The control without mCherry: channel indices are positions in the projection, so they are renumbered.
NO_MCHERRY = [dict(c, index=i) for i, c in enumerate(CHANNELS[:1] + CHANNELS[2:])]
TODAY_CHANNEL_KEYS = {"channel", "name", "role", "lo", "hi", "percentiles", "saturated_fraction", "colour"}


def template_cfg():
    with open(TEMPLATE, encoding="utf8") as fh:
        return yaml.safe_load(fh)


def render_cfg(**render):
    cfg = template_cfg()
    cfg["render"]["scale_bar"]["enabled"] = False          # pixels compared without the burned-in bar
    # The synthetic series have green, red and transmitted light only: the template's merges that need magenta
    # would be skipped (reason "no channel for magenta"), which has nothing to do with display groups.
    cfg["render"]["merges"] = {k: v for k, v in cfg["render"]["merges"].items() if "magenta" not in v["colours"]}
    cfg["render"].update(render)
    return cfg


def write_series(root, base, bright, channels=CHANNELS, pixel_type="uint16", tmax=False, seed=1):
    """meta/<base>.proj.npz (C x Y x X float32, as lmproc.convert.Projector writes it) and a conversion record with
    status ok; returns the catalogue row. Structure: a rectangle `bright` above a background of 100 +- 5."""
    sess = os.path.join(root, FOLDER)
    for d in ("tif", "meta"):
        os.makedirs(os.path.join(sess, d), exist_ok=True)
    rng = np.random.default_rng(seed)
    n = len(channels)
    t0 = rng.normal(100.0, 5.0, size=(n, 48, 64)).astype(np.float32)
    for c in channels:
        if c["role"] == "FL":
            t0[c["index"], 10:30, 20:40] += bright * (1.0 if c["index"] == 0 else 0.75)
        else:
            t0[c["index"]] += rng.normal(900.0, 150.0, size=(48, 64)).astype(np.float32)
    d = {"t0": t0, "bin": np.int32(1)}
    if tmax:
        d["tmax"] = (t0 * 1.5).astype(np.float32)
    meta = {"channels": channels, "bin": 1, "size_t": 2 if tmax else 1, "size_z": 3,
            "physical_size_x_um": 0.25, "physical_size_y_um": 0.25, "physical_size_x_source": "bioformats"}
    np.savez(os.path.join(sess, "meta", base + ".proj.npz"), **d, meta=np.bytes_(json.dumps(meta)))
    open(os.path.join(sess, "tif", base + ".ome.tif"), "wb").close()      # `render` asks whether it is there, and reads the projection only
    with open(os.path.join(sess, "meta", base + ".conversion.json"), "w", encoding="utf8") as fh:
        json.dump({"status": "ok", "series_info": {"pixel_type": pixel_type}}, fh)
    return dict(series=0, out_base=base, out_folder=FOLDER, path=f"{base}.lif", name=base, action="convert",
                out_tif=os.path.join(sess, "tif", base + ".ome.tif"), out_png_dir=os.path.join(sess, "png"),
                enrich=float("nan"), construct="")


def file_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def png(path):
    with Image.open(path) as im:
        return np.asarray(im.convert("RGB")), dict(im.text)


def grey_png(rows, base, name, tag=""):
    hit = [r for r in rows if r["base"] == base and r["variant"].endswith(f"_{name}_grey{tag}")]
    assert hit, (base, name)
    return hit[0]


def own_pixels(P, pct):
    lo, hi = rd.display_range(P, pct)
    return (np.clip((P.astype(np.float32) - lo) / (hi - lo), 0, 1) * 255 + 0.5).astype(np.uint8)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="lmproc_groups_")
        self._env = mock.patch.dict(os.environ, {pv.ENV_CONFIG_DIR: os.path.join(self.tmp, "improc_config")})
        self._env.start()
        self.out = os.path.join(self.tmp, "out")

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def series(self, **kw):
        s = write_series(self.out, "sample", 4000.0, seed=1, **kw.pop("sample", {}))
        c = write_series(self.out, "control", 80.0, seed=2, **kw.pop("control", {}))
        return {S: s, C: c}

    def render(self, row, cfg, display=None):
        return rd.render_series(row, cfg, {"lmproc": "test", "git_commit": "x"}, display=display)


class NoGroup(Base):
    def test_pngs_carry_no_new_text_and_the_pixels_of_their_own_range(self):
        rows = self.series()
        cfg = render_cfg()
        cfg["render"].pop("display_groups")
        pngs, skipped = self.render(rows[C], cfg)
        self.assertEqual(skipped, [])
        g = grey_png(pngs, "control", "GFP")
        arr, text = png(g["png"])
        P = np.load(os.path.join(self.out, FOLDER, "meta", "control.proj.npz"))["t0"][0]
        np.testing.assert_array_equal(arr[..., 0], own_pixels(P, cfg["render"]["fl_percentiles"]))
        self.assertEqual(arr.max(), 255)                    # a control on its own range is stretched to full scale
        self.assertNotIn("DisplayRange", text)
        self.assertNotIn("DisplayRange_label", text)
        self.assertEqual(text["Note"], "Display image (auto-scaled, 8-bit). Quantify on the OME-TIFF.")
        self.assertEqual(set(json.loads(text["Channels"])[0]), TODAY_CHANNEL_KEYS)
        self.assertEqual(g["range_source"], rd.RANGE_OWN)
        self.assertEqual((g["own_lo"], g["own_hi"]), (g["lo"], g["hi"]))

    def test_a_merge_of_a_colour_and_transmitted_light(self):
        """[green, TL]: the grey image with the green channel on it. Up to 1.4.0 it was never made, with the reason 'no channel for TL'."""
        rows = self.series(control=dict(channels=CHANNELS[:2]))               # the control has no transmitted light
        merges = {"green_red": {"colours": ["green", "TL"]}, "merge_all": {"colours": ["*", "TL"]}}
        pngs, skipped = self.render(rows[S], render_cfg(merges=merges, single_channels=False))
        self.assertEqual(skipped, [])
        used = {r["variant"]: r["name"] for r in pngs if r["name"] != "GFP"}
        self.assertEqual({r["variant"] for r in pngs}, {"green_red", "merge_all"})
        self.assertEqual(sorted(r["name"] for r in pngs if r["variant"] == "green_red"), ["DIC", "GFP"], used)
        two, all_ = (png(next(r["png"] for r in pngs if r["variant"] == v))[0] for v in ("green_red", "merge_all"))
        np.testing.assert_array_equal(two[..., 1:], all_[..., 1:])            # the red channel is the only difference
        self.assertTrue((two[12:28, 22:38, 0] < all_[12:28, 22:38, 0]).any())
        pngs, skipped = self.render(rows[C], render_cfg(merges=merges, single_channels=False))
        self.assertEqual([(x["variant"], x["reason"]) for x in skipped], [("green_red", "no channel for TL"),
                                                                          ("merge_all", "no transmitted-light channel (would equal merge_noTL)")])

    def test_a_group_that_does_not_name_the_series_changes_nothing(self):
        rows = self.series()
        other = write_series(self.out, "other", 4000.0, seed=3)
        rows[f"{FOLDER}/other"] = other
        plans = rd.plan_display_groups({"g": {"members": [S, f"{FOLDER}/other"], "reference": S}}, rows,
                                       render_cfg()["render"])
        self.assertNotIn(C, plans)
        a, _ = self.render(rows[C], render_cfg(), display=plans.get(C))
        first = {os.path.basename(r["png"]): file_bytes(r["png"]) for r in a}
        shutil.rmtree(os.path.join(self.out, FOLDER, "png"))
        b, _ = self.render(rows[C], render_cfg(display_groups={}))
        second = {os.path.basename(r["png"]): file_bytes(r["png"]) for r in b}
        self.assertEqual(first, second)


class SeveralColourChannels(Base):
    def test_each_colour_channel_has_its_png(self):
        # up to 1.4.0 only the first was drawn, and the others were in no table
        row = write_series(self.out, "two", 4000.0, channels=[dict(index=0, name="RGB", role="RGB", colour=None)])
        path = os.path.join(self.out, FOLDER, "meta", "two.proj.npz")
        d = dict(np.load(path))
        d["t0"] = np.random.default_rng(1).integers(0, 256, (2, 48, 64, 3)).astype(np.float32)
        np.savez(path, **d)
        pngs, skipped = self.render(row, render_cfg())
        self.assertEqual(skipped, [])
        self.assertEqual([(r["variant"], r["channel"]) for r in pngs], [("rgb", 0), ("rgb_c1", 1)])
        for c, r in enumerate(pngs):
            np.testing.assert_array_equal(png(r["png"])[0], d["t0"][c])


class GroupWithReference(Base):
    def setUp(self):
        super().setUp()
        self.rows = self.series()
        self.cfg = render_cfg(display_groups={"g": {"members": [S, C], "reference": S}})
        self.plans = rd.plan_display_groups(self.cfg["render"]["display_groups"], self.rows, self.cfg["render"])

    def test_the_control_stays_dark_and_the_records_name_the_reference(self):
        pngs, skipped = self.render(self.rows[C], self.cfg, self.plans[C])
        self.assertEqual(skipped, [])
        g = grey_png(pngs, "control", "GFP")
        arr, text = png(g["png"])
        self.assertLess(int(arr.max()), 20)                 # stated grey level: below 20 of 255
        ref_P = np.load(os.path.join(self.out, FOLDER, "meta", "sample.proj.npz"))["t0"][0]
        own_P = np.load(os.path.join(self.out, FOLDER, "meta", "control.proj.npz"))["t0"][0]
        pct = self.cfg["render"]["fl_percentiles"]
        self.assertEqual((g["lo"], g["hi"]), rd.display_range(ref_P, pct))
        self.assertEqual((g["own_lo"], g["own_hi"]), rd.display_range(own_P, pct))
        self.assertEqual((g["range_source"], g["range_reference"], g["display_group"]), (rd.RANGE_REFERENCE, S, "g"))
        dr = json.loads(text["DisplayRange"])
        self.assertEqual((dr["group"], dr["reference"]), ("g", S))
        self.assertEqual(dr["channels"][0]["own_lo"], g["own_lo"])
        self.assertIn("not auto-scaled", text["Note"])

    def test_the_reference_keeps_the_pixels_of_its_own_range(self):
        on_group, _ = self.render(self.rows[S], self.cfg, self.plans[S])
        a = {r["variant"]: png(r["png"])[0] for r in on_group}
        shutil.rmtree(os.path.join(self.out, FOLDER, "png"))
        alone, _ = self.render(self.rows[S], render_cfg())
        b = {r["variant"]: png(r["png"])[0] for r in alone}
        self.assertEqual(sorted(a), sorted(b))
        for k in a:
            np.testing.assert_array_equal(a[k], b[k], err_msg=k)

    def test_ranges_of_a_time_projection_come_from_the_reference_time_projection(self):
        rows = {S: write_series(self.out, "sample", 4000.0, seed=1, tmax=True),
                C: write_series(self.out, "control", 80.0, seed=2, tmax=True)}
        plans = rd.plan_display_groups(self.cfg["render"]["display_groups"], rows, self.cfg["render"])
        pngs, skipped = self.render(rows[C], self.cfg, plans[C])
        self.assertEqual(skipped, [])
        g = grey_png(pngs, "control", "GFP", "__Tmax")
        ref_T = np.load(os.path.join(self.out, FOLDER, "meta", "sample.proj.npz"))["tmax"][0]
        self.assertEqual((g["lo"], g["hi"]), rd.display_range(ref_T, self.cfg["render"]["fl_percentiles"]))


class TwoChannelsOfOneName(Base):
    """Known issue 30: two channels with the same name and role (unnamed channels, one dye on two detectors) have two
    ranges in a display group, taken from the channel of the same place in the reference."""
    TWICE = [{"index": 0, "name": "GFP", "role": "FL", "colour": "green"},
             {"index": 1, "name": "GFP", "role": "FL", "colour": "red"},
             {"index": 2, "name": "GFP", "role": "TL", "colour": "grey"}]

    def setUp(self):
        super().setUp()
        self.spec = {"g": {"members": [S, C], "reference": S}}
        self.cfg = render_cfg(display_groups=self.spec)

    def test_each_channel_has_the_range_of_its_own_channel_of_the_reference(self):
        rows = self.series(sample={"channels": self.TWICE}, control={"channels": self.TWICE})
        plans = rd.plan_display_groups(self.spec, rows, self.cfg["render"])
        ref = np.load(os.path.join(self.out, FOLDER, "meta", "sample.proj.npz"))["t0"]
        pct = self.cfg["render"]["fl_percentiles"]
        want = [rd.display_range(ref[c], pct) for c in (0, 1)]
        self.assertNotEqual(want[0], want[1])                      # the reference: 4000 and 3000 above background
        for m in (S, C):
            pngs, skipped = self.render(rows[m], self.cfg, plans[m])
            self.assertEqual(skipped, [])
            got = {g["channel"]: (g["lo"], g["hi"]) for g in pngs if g["variant"].endswith("_GFP_grey")}
            self.assertEqual([got[0], got[1]], want, m)

    def test_a_member_with_one_of_the_two_is_not_rendered(self):
        rows = self.series(sample={"channels": self.TWICE},
                           control={"channels": [self.TWICE[0], dict(self.TWICE[2], index=1)]})
        plans = rd.plan_display_groups(self.spec, rows, self.cfg["render"])
        pngs, skipped = self.render(rows[C], self.cfg, plans[C])
        self.assertEqual(pngs, [])
        self.assertIn("lacks channel(s) GFP (FL) no. 2 of the reference", skipped[0]["reason"])


class FixedValues(Base):
    def test_fixed_grey_values_are_honoured_and_recorded(self):
        rows = self.series()
        fixed = {"GFP": [0, 1000], "mCherry": [50, 800], "DIC": [0, 2000]}
        cfg = render_cfg(display_groups={"f": {"members": [S, C], "fixed": fixed}})
        plans = rd.plan_display_groups(cfg["render"]["display_groups"], rows, cfg["render"])
        pngs, skipped = self.render(rows[C], cfg, plans[C])
        self.assertEqual(skipped, [])
        P = np.load(os.path.join(self.out, FOLDER, "meta", "control.proj.npz"))["t0"]
        for i, name in enumerate(("GFP", "mCherry", "DIC")):
            g = grey_png(pngs, "control", name)
            lo, hi = fixed[name]
            self.assertEqual((g["lo"], g["hi"], g["range_source"], g["range_reference"]), (lo, hi, rd.RANGE_FIXED, ""))
            want = (np.clip((P[i] - lo) / (hi - lo), 0, 1) * 255 + 0.5).astype(np.uint8)
            np.testing.assert_array_equal(png(g["png"])[0][..., 0], want)

    def test_fixed_values_with_a_reference(self):
        rows = self.series()
        cfg = render_cfg(display_groups={"m": {"members": [S, C], "reference": S, "fixed": {"DIC": [0, 2000]}}})
        plans = rd.plan_display_groups(cfg["render"]["display_groups"], rows, cfg["render"])
        pngs, _ = self.render(rows[C], cfg, plans[C])
        self.assertEqual(grey_png(pngs, "control", "DIC")["range_source"], rd.RANGE_FIXED)
        self.assertEqual(grey_png(pngs, "control", "GFP")["range_source"], rd.RANGE_REFERENCE)


class MembersThatCannotBeRendered(Base):
    def plan_for(self, rows, spec=None):
        spec = spec or {"g": {"members": [S, C], "reference": S}}
        return rd.plan_display_groups(spec, rows, render_cfg()["render"])

    def skipped(self, rows, spec=None):
        plans = self.plan_for(rows, spec)
        pngs, skipped = self.render(rows[C], render_cfg(), plans[C])
        self.assertEqual(pngs, [])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(skipped[0]["variant"], rd.GROUP_SKIP_VARIANT)
        self.assertFalse(os.path.exists(os.path.join(self.out, FOLDER, "png", "control__ch00_GFP_grey.png")))
        return skipped[0]["reason"]

    def test_a_missing_channel(self):
        rows = self.series(control={"channels": NO_MCHERRY})
        self.assertIn("lacks channel(s) mCherry (FL)", self.skipped(rows))

    def test_an_extra_channel(self):
        extra = CHANNELS + [{"index": 3, "name": "DAPI", "role": "FL", "colour": "blue"}]
        rows = self.series(control={"channels": extra})
        self.assertIn("DAPI (FL) not in the reference", self.skipped(rows))

    def test_another_pixel_type(self):
        rows = self.series(control={"pixel_type": "uint8"})
        self.assertIn("pixel type uint8 differs from uint16", self.skipped(rows))

    def test_a_time_projection_the_reference_lacks(self):
        rows = self.series(control={"tmax": True})
        self.assertIn("no maximum-over-time projection", self.skipped(rows))

    def test_without_a_reference_every_channel_needs_fixed_values(self):
        rows = self.series()
        spec = {"f": {"members": [S, C], "fixed": {"GFP": [0, 1000], "mCherry": [0, 1000]}}}
        self.assertIn("DIC have no fixed grey values", self.skipped(rows, spec))


class CommandLine(Base):
    """`python -m lmproc --steps render` on a prepared catalogue: exit code 1 when a member is not rendered."""

    def run_render(self, rows, groups, label=False, extra=()):
        from test_cli_strict import filled
        run = os.path.join(self.tmp, "run")
        os.makedirs(run, exist_ok=True)
        cfg = filled(run)
        cfg.update(output_root=self.out, work_dir=os.path.join(self.out, "_pipeline"))
        cfg["render"].update(display_groups=groups, label_display_range=label)
        os.makedirs(cfg["work_dir"], exist_ok=True)
        import pandas as pd
        pd.DataFrame([dict(row, catalog_version="1.4.1") for row in rows.values()]).to_csv(os.path.join(cfg["work_dir"], "catalog_series.csv"), index=False)
        p = os.path.join(run, "pipeline.yaml")
        with open(p, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        err = io.StringIO()
        with mock.patch("lmproc.bf.start_jvm"), \
                mock.patch.object(cli, "collect_versions", return_value={"lmproc": "test", "git_commit": "x"}), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            pv._install_cache.clear()
            code = cli.main(["--config", p, "--steps", "render", *extra])
        pv._install_cache.clear()
        skipped = []                                    # a refused configuration (exit 2) renders nothing
        listing = os.path.join(cfg["work_dir"], "png_skipped.csv")
        if os.path.exists(listing) and os.path.getsize(listing) > 2:
            with open(listing, newline="", encoding="utf8") as fh:
                skipped = list(csv.DictReader(fh))
        return code, skipped, cfg

    def test_a_merge_with_other_channels_than_before_is_named(self):
        """Known issue 361: a rule that knows more names (286) put more channels into a merge under the same file name, without a word."""
        def chans(*known):
            return [dict(index=i, name=n, role="FL" if n in known else "UNKNOWN", colour=c if n in known else None, rule="set for the test")
                    for i, (n, c) in enumerate((("GFP", "green"), ("mCherry", "red"), ("odd", "blue")))]

        def lines(*known):
            code, _, cfg = self.run_render({"a": write_series(self.out, "a", 4000.0, channels=chans(*known))}, {})
            self.assertEqual(code, 0)
            with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
                return [x for x in fh if "show other channels or colours" in x]
        self.assertEqual(lines("GFP", "mCherry"), [])
        self.assertEqual(lines("GFP", "mCherry"), [])
        said = lines("GFP", "mCherry", "odd")
        self.assertEqual(len(said), 1)
        self.assertIn("merged pictures of 1 image(s)", said[0])
        self.assertIn("/a (merge_noTL: GFP (green), mCherry (red); now GFP (green), mCherry (red), odd (blue))", said[0])
        self.assertEqual(len(lines("GFP", "mCherry", "odd")), 1)              # said once, not again

    def test_every_member_rendered_exit_code_0(self):
        code, skipped, cfg = self.run_render(self.series(), {"g": {"members": [S, C], "reference": S}})
        self.assertEqual(code, 0)
        self.assertEqual([r for r in skipped if r["variant"] == rd.GROUP_SKIP_VARIANT], [])
        with open(os.path.join(cfg["work_dir"], "display_ranges.csv"), newline="", encoding="utf8") as fh:
            rows = [r for r in csv.DictReader(fh) if r["base"] == "control"]
        self.assertTrue(rows and all(r["range_reference"] == S for r in rows))

    def test_a_member_not_rendered_exit_code_1(self):
        rows = self.series(control={"channels": NO_MCHERRY})
        code, skipped, cfg = self.run_render(rows, {"g": {"members": [S, C], "reference": S}})
        self.assertEqual(code, 1)
        hit = [r for r in skipped if r["variant"] == rd.GROUP_SKIP_VARIANT]
        self.assertEqual([r["base"] for r in hit], ["control"])
        with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
            self.assertIn("member(s) of display groups NOT rendered", fh.read())

    def test_a_member_the_catalogue_does_not_have_exit_code_1(self):
        gone = f"{FOLDER}/renamed"
        code, skipped, _ = self.run_render(self.series(), {"g": {"members": [S, C, gone], "reference": S}})
        self.assertEqual(code, 1)
        self.assertIn(gone, [r["base"] for r in skipped if r["variant"] == rd.GROUP_SKIP_VARIANT])

    def test_a_member_whose_folder_has_another_name_now(self):
        """After a change of the date the group was lost, and nothing said that its images were drawn on their own ranges (known issue 570)."""
        old = "2029_12_31_Ab_groups/"
        code, _, cfg = self.run_render(self.series(), {"g": {"members": [old + "sample", old + "control", old + "gone"], "reference": old + "sample"}})
        said = [x for x in self.log_of(cfg).splitlines() if "is in another folder now" in x]
        self.assertEqual((code, len(said)), (1, 2))
        self.assertIn(f"{old}control of a display group is not in the catalogue. An image of this name is in another folder now: {C}. Its pictures are not those of the group", said[0])
        self.assertEqual(rd.members_of_another_folder({"g": {"members": [S, old + "sample"]}}, self.series()), {})      # the image is in the group already
        self.assertEqual(rd.members_of_another_folder({}, self.series()), {})

    def log_of(self, cfg):
        with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
            return fh.read()

    def test_members_left_on_another_range_are_named_exit_code_1(self):
        # only the sample is rendered again after the change; up to 1.4.0 the control stayed on the earlier range, without a word
        ref = {"g": {"members": [S, C], "reference": S}}
        fixed = {"g": {"members": [S, C], "reference": S, "fixed": {"GFP": [100, 4000]}}}
        for before, after in ((fixed, {"g": dict(fixed["g"], fixed={"GFP": [100, 2000]})}), ({}, ref), (ref, fixed)):
            with self.subTest(before=before, after=after):
                shutil.rmtree(self.out, ignore_errors=True)
                shutil.rmtree(os.path.join(self.tmp, "run"), ignore_errors=True)
                rows = self.series()
                self.assertEqual(self.run_render(rows, before)[0], 0)
                code, _, cfg = self.run_render(rows, after, extra=("--match-base", "sample"))
                self.assertEqual(code, 1)
                hit = [x for x in self.log_of(cfg).splitlines() if "WARNING render: display group g" in x]
                self.assertEqual(len(hit), 1)
                self.assertIn(f"{C}: GFP (FL)", hit[0])
                self.assertEqual(self.run_render(rows, after)[0], 0)               # every member again: one range
                self.assertEqual(self.run_render(rows, after, extra=("--match-base", "sample"))[0], 0)     # nothing changed
                self.assertEqual(self.log_of(cfg).count("WARNING render"), 1)

    def test_a_member_whose_earlier_pngs_are_gone_is_not_named(self):
        rows = self.series()
        self.assertEqual(self.run_render(rows, {})[0], 0)
        for f in os.listdir(os.path.join(self.out, FOLDER, "png")):
            if f.startswith("control__"):
                os.remove(os.path.join(self.out, FOLDER, "png", f))
        code, _, cfg = self.run_render(rows, {"g": {"members": [S, C], "reference": S}}, extra=("--match-base", "sample"))
        self.assertEqual(code, 0)
        self.assertNotIn("WARNING render", self.log_of(cfg))

    def test_a_series_that_fails_after_some_pngs_leaves_none_and_is_listed(self):
        # up to 1.4.0 the PNGs made before the error stayed in png/ without a row in display_ranges.csv, and png_skipped.csv was empty
        whole, calls = rd.save_png, []

        def full_disk(path, arr, text):
            calls.append("sample__" in path)
            if calls[-1] and sum(calls) == 3:
                raise OSError(28, "No space left on device")
            whole(path, arr, text)

        def table(name):
            with open(os.path.join(self.out, "_pipeline", name), newline="", encoding="utf8") as fh:
                return list(csv.DictReader(fh))
        for earlier in (False, True):                    # without PNGs of an earlier run, and with them
            with self.subTest(earlier=earlier):
                shutil.rmtree(self.out, ignore_errors=True)
                rows = self.series()
                if earlier:
                    self.assertEqual(self.run_render(rows, {})[0], 0)
                del calls[:]
                with mock.patch.object(rd, "save_png", side_effect=full_disk):
                    code, skipped, cfg = self.run_render(rows, {})
                self.assertEqual(code, 1)
                self.assertEqual([(r["out_folder"], r["base"]) for r in skipped if r["variant"] == "all"], [(FOLDER, "sample")])
                self.assertIn("No space left", [r["reason"] for r in skipped if r["variant"] == "all"][0])
                there = {f for f in os.listdir(os.path.join(self.out, FOLDER, "png")) if f.endswith(".png")}
                self.assertTrue(there and all(f.startswith("control__") for f in there), there)
                for name in ("display_ranges.csv", "scale_bars.csv"):
                    self.assertEqual({os.path.basename(r["png"]) for r in table(name)}, there, name)
                aside = os.listdir(os.path.join(self.out, FOLDER, "png", "_superseded"))
                self.assertGreaterEqual(sum("__sample__" in f for f in aside), 2)

    def test_the_identical_bytes_switch_of_the_main_command_line(self):
        # the switch --identical-bytes, through `python -m lmproc`: by default every PNG carries the run keys of its
        # run and run.log says the switch is off; with --identical-bytes the record holds no run key, and run.log and
        # the manifest say the switch is on
        for extra, on in (((), False), (("--identical-bytes",), True)):
            with self.subTest(extra=extra):
                shutil.rmtree(self.out, ignore_errors=True)
                os.environ.pop(pv.ENV_IDENTICAL_BYTES, None)          # restored by the patch of setUp
                code, _, cfg = self.run_render(self.series(), {"g": {"members": [S, C], "reference": S}}, extra=extra)
                self.assertEqual(code, 0)
                with open(os.path.join(self.out, pv.MANIFEST_NAME), encoding="utf8") as fh:
                    man = json.load(fh)
                self.assertIs(man["run"]["identical_bytes"], on)
                pngs = [e["path"] for e in man["files"] if e["path"].endswith(".png")]
                self.assertTrue(pngs)
                for rel in pngs:
                    rec = pv.read_png(os.path.join(self.out, rel))
                    if on:
                        self.assertEqual(tuple(rec), pv.RECORD_KEYS, rel)
                    else:
                        self.assertEqual({k: rec[k] for k in pv.RUN_KEYS},
                                         {k: man["run"][k] for k in pv.RUN_KEYS}, rel)
                with open(os.path.join(cfg["work_dir"], "run.log"), encoding="utf8") as fh:
                    self.assertIn(f"identical bytes: {'on' if on else 'off'}", fh.read())

    def test_a_malformed_group_is_refused_exit_code_2(self):
        code, _, cfg = self.run_render(self.series(), {"g": {"members": [S, C], "reference": f"{FOLDER}/x"}})
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(self.out, FOLDER, "png")))


class Label(Base):
    def test_label_on_is_burned_in_and_named_label_off_is_not(self):
        rows = self.series()
        groups = {"g": {"members": [S, C], "reference": S}}
        cfg_off = render_cfg(display_groups=groups)
        plans = rd.plan_display_groups(groups, rows, cfg_off["render"])
        off, _ = self.render(rows[C], cfg_off, plans[C])
        a_off, t_off = png(grey_png(off, "control", "GFP")["png"])
        self.assertNotIn("DisplayRange_label", t_off)
        shutil.rmtree(os.path.join(self.out, FOLDER, "png"))
        on, _ = self.render(rows[C], render_cfg(display_groups=groups, label_display_range=True), plans[C])
        a_on, t_on = png(grey_png(on, "control", "GFP")["png"])
        self.assertEqual(t_on["DisplayRange_label"], f"display range of {S}")
        changed = np.argwhere((a_on != a_off).any(axis=2))
        self.assertTrue(len(changed))                                   # burned in ...
        self.assertLess(changed[:, 0].max(), a_on.shape[0] // 2)          # ... at the top
        self.assertLess(changed[:, 1].min(), a_on.shape[1] // 4)          # ... from the left

    def test_label_of_a_series_in_no_group(self):
        rows = self.series()
        on, _ = self.render(rows[C], render_cfg(label_display_range=True))
        self.assertEqual(png(grey_png(on, "control", "GFP")["png"])[1]["DisplayRange_label"], "own display range")

    def test_a_long_label_is_not_cut_at_the_edge(self):
        """Known issue 205: the end of the line was missing in a small picture, and nothing in the picture showed it."""
        text = "display range of 2030-01-05_Ab_control-plate-7_line-31_40x_zoom4_s0002"
        for h, w in ((1024, 1024), (512, 512), (300, 300), (128, 128), (64, 64), (40, 600), (600, 40), (12, 12)):
            with self.subTest(h=h, w=w):
                a = np.full((h, w, 3), 90, np.uint8)
                changed = np.argwhere((rd.burn_label(a, text, {}) != a).any(axis=2))
                if w > 20:
                    self.assertTrue(len(changed))
                    self.assertLess(changed[:, 1].max(), w - 1)              # nothing touches the right edge
        short, a = "own display range", np.full((512, 512, 3), 90, np.uint8)
        wide = np.argwhere((rd.burn_label(a, short, {}) != a).any(axis=2))
        self.assertGreater(np.ptp(wide[:, 0]), 14)                         # a text that fits keeps the size of its letters


class ConfigurationCheck(unittest.TestCase):
    def test_problems_are_named(self):
        bad = {"a": {"members": ["x/1"]},
               "b": {"members": ["x/1", "x/2"], "reference": "x/9"},
               "c": {"members": ["x/3", "x/4"], "fixed": {"GFP": [10, 5]}},
               "d": {"members": ["x/5", "x/6"]},
               "e": {"members": ["x/7", "x/8"], "reference": "x/7", "colour": "red"},
               "f": {"members": ["x/2", "x/10"], "reference": "x/2"}}
        text = " | ".join(rd.check_display_groups(bad))
        for want in ("'render.display_groups.a.members' must list two or more series",
                     "'render.display_groups.b.reference' ('x/9') is not one of its members",
                     "'render.display_groups.c.fixed.GFP' must be [lo, hi] with lo < hi",
                     "'render.display_groups.d' needs a 'reference' member or 'fixed' grey values",
                     "'render.display_groups.e.colour' is not a known key",
                     "series 'x/2' is a member of the groups 'b' and 'f'"):
            self.assertIn(want, text)
        self.assertEqual(rd.check_display_groups({}), [])
        self.assertEqual(rd.check_display_groups(None), [])

    def test_percentiles_in_the_wrong_order_are_refused(self):
        # up to 1.4.0 they were taken: a range one grey value wide, so every PNG was black or had two levels
        from test_cli_strict import filled
        with tempfile.TemporaryDirectory() as tmp:
            for key in ("fl_percentiles", "tl_percentiles"):
                for value, right in (([1.0, 99.99], True), ([0, 100], True), ([99.99, 1.0], False), ([50, 50], False), ([-1, 99], False),
                                     ([1, 101], False), ([99], False), (99, False), (["1", "99"], False), ([True, 99], False), (None, False)):
                    cfg = filled(tmp)
                    cfg["render"][key] = value
                    with self.subTest(key=key, value=value):
                        if right:
                            cli.check_config(cfg, REPO)
                        else:
                            with self.assertRaisesRegex(cli.ConfigError, f"render.{key}"):
                                cli.check_config(cfg, REPO)

    def test_group_names_are_not_unknown_keys(self):
        cfg = template_cfg()
        cfg["render"]["display_groups"] = {"any_name": {"members": ["a/1", "a/2"], "reference": "a/1"}}
        self.assertEqual(cli.unknown_keys(cfg, cli.allowed_keys(REPO)), [])


if __name__ == "__main__":
    unittest.main()
