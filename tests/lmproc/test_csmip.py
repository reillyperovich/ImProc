# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests for lmproc.csmip (cellSens projection channel-name rule).
Synthetic arrays only (no JVM): the decision, the parent-MIP reader on a real
tifffile OME-like file, the full inherit_names path with a fake parent
conversion, and the ordering helper.
Run: python -m unittest discover -s tests/lmproc -p test_csmip.py -v   (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import json
import os
import tempfile
import unittest

import numpy as np
import pandas as pd
import tifffile

from lmproc import csmip


def _stack(nc=3, nz=4, y=16, x=20, seed=0):
    rng = np.random.default_rng(seed)
    return rng.integers(0, 4000, size=(nz, nc, y, x), dtype=np.uint16)   # [z, c, y, x]


class TestDecide(unittest.TestCase):
    def setUp(self):
        self.st = _stack()
        self.mip = self.st.max(axis=0)
        self.names = ["Cy5 SD", "mCh SD", "GFP SD"]

    def test_identical_inherits(self):
        d = csmip.decide(self.mip.copy(), self.mip, self.names)
        self.assertTrue(d["inherit"], d["reason"])
        self.assertEqual(np.diag(d["equal_fraction"]).tolist(), [1.0, 1.0, 1.0])

    def test_permuted_refused(self):
        d = csmip.decide(self.mip[[1, 0, 2]], self.mip, self.names)
        self.assertFalse(d["inherit"])

    def test_channel_count_mismatch_refused(self):
        d = csmip.decide(self.mip[:2], self.mip, self.names)
        self.assertFalse(d["inherit"])
        self.assertIn("channel count", d["reason"])

    def test_xy_mismatch_refused(self):
        d = csmip.decide(self.mip[:, :8], self.mip, self.names)
        self.assertFalse(d["inherit"])
        self.assertIn("XY size", d["reason"])

    def test_missing_parent_name_refused(self):
        d = csmip.decide(self.mip, self.mip, ["Cy5 SD", None, "GFP SD"])
        self.assertFalse(d["inherit"])

    def test_not_identical_refused(self):
        other = self.mip.copy()
        other[1] = other[1] // 2 + 1           # same order, different pixels (not this parent's MIP)
        d = csmip.decide(other, self.mip, self.names)
        self.assertFalse(d["inherit"])

    def test_identical_channels_ambiguous_refused(self):
        m = self.mip.copy()
        m[1] = m[0]                             # two parent channels identical -> order unprovable
        d = csmip.decide(m.copy(), m, self.names)
        self.assertFalse(d["inherit"])
        self.assertIn("ambiguous", d["reason"])


class TestInheritNames(unittest.TestCase):
    def _fake_parent(self, d, st):
        nz, nc = st.shape[:2]
        tif = os.path.join(d, "tif", "parent.ome.tif")
        os.makedirs(os.path.dirname(tif))
        os.makedirs(os.path.join(d, "meta"))
        zct = []
        with tifffile.TiffWriter(tif) as tw:
            for z in range(nz):                 # Bio-Formats XYCZT order: c fastest
                for c in range(nc):
                    tw.write(st[z, c], photometric="minisblack")
                    zct.append([z, c, 0])
        info = dict(size_x=st.shape[3], size_y=st.shape[2], size_z=nz, size_c=nc, size_t=1, rgb_channel_count=1)
        names = ["Cy5 SD", "mCh SD", "GFP SD"][:nc]
        with open(os.path.join(d, "meta", "parent.conversion.json"), "w") as fh:
            json.dump(dict(status="ok", output=tif, series_info=info, plane_zct=zct,
                           channels=[dict(index=c, name=names[c], role="FL", colour="red") for c in range(nc)]), fh)
        return tif, names

    def _row(self, tif):
        return dict(file_class="cs_projection", raw_parent="src/parent.vsi", out_base="p_Maximum_Z__CSMIP",
                    _csmip_parents=json.dumps([dict(path="src/parent.vsi", series=0, out_base="parent", out_tif=tif)]))

    def test_inherits_names_only(self):
        st = _stack()
        with tempfile.TemporaryDirectory() as d:
            tif, names = self._fake_parent(d, st)
            mip = st.max(axis=0)
            info = dict(size_x=20, size_y=16, size_z=1, size_c=3, size_t=1, rgb_channel_count=1)
            chans = [dict(index=c, name=None, role="UNKNOWN", colour=None, rule="no-name") for c in range(3)]
            new, rec = csmip.inherit_names(self._row(tif), info, lambda c: mip[c], chans, {})
            self.assertEqual(rec["status"], "inherited", rec["reason"])
            self.assertEqual([c["name"] for c in new], names)
            self.assertTrue(all(c["role"] == "UNKNOWN" and c["colour"] is None for c in new))   # PNGs stay grey
            self.assertTrue(all(c["name_source"].startswith("inherited from parent") for c in new))

    def test_the_parent_file_is_read_where_it_is_now(self):
        # the record names the place where it was written: another folder, or a path of Windows
        st = _stack()
        with tempfile.TemporaryDirectory() as d:
            tif, names = self._fake_parent(d, st)
            rp = os.path.join(d, "meta", "parent.conversion.json")
            with open(rp) as fh:
                rec = json.load(fh)
            for was in ("D:\\archive\\out\\tif\\parent.ome.tif", "/old/disk/out/tif/parent.ome.tif"):
                with open(rp, "w") as fh:
                    json.dump(dict(rec, output=was), fh)
                info = dict(size_x=20, size_y=16, size_z=1, size_c=3, size_t=1, rgb_channel_count=1)
                chans = [dict(index=c, name=None, role="UNKNOWN", colour=None, rule="no-name") for c in range(3)]
                new, got = csmip.inherit_names(self._row(tif), info, lambda c: st.max(axis=0)[c], chans, {})
                self.assertEqual(got["status"], "inherited", got["reason"])
                self.assertEqual([c["name"] for c in new], names)

    def test_parent_not_converted(self):
        with tempfile.TemporaryDirectory() as d:
            tif = os.path.join(d, "tif", "parent.ome.tif")
            info = dict(size_x=20, size_y=16, size_z=1, size_c=3, size_t=1, rgb_channel_count=1)
            chans = [dict(index=c, name=None, role="UNKNOWN", colour=None) for c in range(3)]
            new, rec = csmip.inherit_names(self._row(tif), info, lambda c: None, chans, {})
            self.assertEqual(rec["status"], "not-inherited")
            self.assertIn("not converted", rec["reason"])
            self.assertTrue(all(c["name"] is None for c in new))

    def test_wrong_order_keeps_unnamed(self):
        st = _stack()
        with tempfile.TemporaryDirectory() as d:
            tif, _ = self._fake_parent(d, st)
            mip = st.max(axis=0)[[2, 1, 0]]
            info = dict(size_x=20, size_y=16, size_z=1, size_c=3, size_t=1, rgb_channel_count=1)
            chans = [dict(index=c, name=None, role="UNKNOWN", colour=None) for c in range(3)]
            new, rec = csmip.inherit_names(self._row(tif), info, lambda c: mip[c], chans, {})
            self.assertEqual(rec["status"], "not-inherited")
            self.assertTrue(all(c["name"] is None for c in new))

    def test_no_raw_parent_empty_parents_text(self):
        # regression: raw_parent '' and _csmip_parents '' (CSV text) crashed with
        # JSONDecodeError before the raw_parent check
        chans = [dict(index=c, name=None, role="UNKNOWN", colour=None) for c in range(2)]
        for rp in ("", float("nan"), None):
            new, rec = csmip.inherit_names(dict(file_class="cs_projection", raw_parent=rp, _csmip_parents=""),
                                           dict(size_c=2), None, chans, {})
            self.assertEqual(rec["status"], "not-inherited")
            self.assertIn("raw_parent empty", rec["reason"])
            self.assertTrue(all(c["name"] is None for c in new))

    def test_disabled_and_non_csmip(self):
        chans = [dict(index=0, name=None)]
        self.assertIsNone(csmip.inherit_names(dict(file_class="raw"), {}, None, chans, {})[1])
        _, rec = csmip.inherit_names(dict(file_class="cs_projection"), {}, None, chans,
                                     {"cs_projection": {"inherit_channel_names": False}})
        self.assertIn("disabled", rec["reason"])


class TestAttachParents(unittest.TestCase):
    def test_order_and_parents(self):
        s = pd.DataFrame([
            dict(path="a_Maximum_Z.vsi", series=1, action="convert", file_class="cs_projection", raw_parent="a.vsi",
                 out_base="a_Maximum_Z__CSMIP", out_tif="o/tif/a_Maximum_Z__CSMIP.ome.tif"),
            dict(path="a.vsi", series=0, action="convert", file_class="raw", raw_parent="",
                 out_base="a", out_tif="o/tif/a.ome.tif"),
            dict(path="a.vsi", series=1, action="skip:thumbnail", file_class="raw", raw_parent="",
                 out_base="a_s1", out_tif="o/tif/a_s1.ome.tif")])
        todo = csmip.attach_parents(s[s.action == "convert"], s)
        self.assertEqual(todo.file_class.tolist(), ["raw", "cs_projection"])
        par = json.loads(todo.iloc[1]["_csmip_parents"])
        self.assertEqual([p["out_base"] for p in par], ["a"])      # thumbnails are not parents


if __name__ == "__main__":
    unittest.main()
