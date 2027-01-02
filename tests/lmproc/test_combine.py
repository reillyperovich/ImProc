# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Tests for lmproc.combine (combined per-micrograph analysis PDF), on tiny PDFs
generated here with matplotlib (no microscopy data needed).

    conda activate lmproc
    python -m unittest discover -s tests/lmproc -p test_combine.py -v      (repository root)

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except ImportError:                                  # pragma: no cover
    HAVE_PYPDF = False


def _pdf(path, n_pages=1, label="x"):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(path) as pp:
        for i in range(n_pages):
            fig, ax = plt.subplots(figsize=(2, 2))
            ax.plot([0, 1], [0, i + 1])
            ax.set_title(f"{label} p{i + 1}")
            pp.savefig(fig)
            plt.close(fig)


@unittest.skipUnless(HAVE_PYPDF, "pypdf not installed")
class TestCombine(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()                              # a session folder
        self.d = os.path.join(self.root, "analysis")
        os.makedirs(self.d)
        b = "S__s01_img"
        self.base = b
        # item b: 4 figures, one 2-page; deliberately created in non-sorted order
        _pdf(os.path.join(self.d, f"{b}__flim_phasor_ch1.pdf"), 1, "phasor")
        _pdf(os.path.join(self.d, f"{b}__ch01_intensity.pdf"), 2, "int1")
        _pdf(os.path.join(self.d, f"{b}__spectral_windows.pdf"), 1, "spec")
        _pdf(os.path.join(self.d, f"{b}__ch00_intensity.pdf"), 1, "int0")
        # a longer item base sharing the prefix must not be mixed in
        _pdf(os.path.join(self.d, f"{b}__DECON__ch00_intensity.pdf"), 1, "decon")
        for base in (b, f"{b}__DECON"):
            with open(os.path.join(self.d, f"{base}__analysis.json"), "w") as fh:
                fh.write("{}")

    def test_order_pages_bookmarks_idempotent(self):
        from pypdf import PdfReader
        from lmproc import combine as cb
        bases = cb.item_bases(self.d)
        self.assertEqual(bases, [self.base, self.base + "__DECON"])
        ins = cb.item_inputs(self.d, self.base, bases)
        self.assertEqual([r["file"].split("__", 2)[-1] for r in ins],
                         ["ch00_intensity.pdf", "ch01_intensity.pdf", "spectral_windows.pdf", "flim_phasor_ch1.pdf"])
        q = cb.combine_item(self.d, self.base, {"out_folder": "F", "instrument": float("nan")}, bases)
        self.assertEqual(q["status"], "ok", q["detail"])
        self.assertEqual((q["n_inputs"], q["sum_input_pages"], q["combined_pages"]), (4, 5, 6))
        out = q["combined_pdf"]
        # combined PDFs live in their own sibling folder analysis_ALL/
        self.assertEqual(out, os.path.join(self.root, "analysis_ALL", self.base + cb.ALL_SUFFIX))
        self.assertFalse([f for f in os.listdir(self.d) if f.endswith(cb.ALL_SUFFIX)])
        rd = PdfReader(out)
        self.assertEqual(len(rd.pages), 6)
        self.assertEqual(len(rd.outline), 5)                       # cover + one per source figure
        # cover p0; ch00 (1 page) p1; ch01 (2 pages) p2-3; spectral p4; phasor p5
        self.assertEqual([rd.get_destination_page_number(o) for o in rd.outline], [0, 1, 2, 4, 5])
        self.assertIn("p.   2", rd.pages[0].extract_text())           # table of contents
        self.assertIn("0009-0002-2767-9060", rd.pages[0].extract_text())
        self.assertIn("not recorded", rd.pages[0].extract_text())   # NaN instrument is not printed as 'nan'
        self.assertNotIn("nan", rd.pages[0].extract_text().split())
        # verbatim copy: page 2 text = first page of ch00 input
        self.assertIn("int0 p1", rd.pages[1].extract_text())
        # idempotent
        q2 = cb.combine_item(self.d, self.base, {}, bases)
        self.assertEqual(q2["status"], "up-to-date")
        # the combined PDF is never an input; DECON item has its own single input
        self.assertNotIn(cb.ALL_SUFFIX, " ".join(r["file"] for r in cb.item_inputs(self.d, self.base, bases)))
        self.assertEqual(cb.combine_item(self.d, self.base + "__DECON", {}, bases)["combined_pages"], 2)
        # force rebuild keeps the previous combined file in _superseded/
        time.sleep(1.1)
        q3 = cb.combine_item(self.d, self.base, {}, bases, force=True)
        self.assertEqual(q3["status"], "ok")
        sup = os.listdir(os.path.join(self.root, "analysis_ALL", "_superseded"))
        self.assertTrue(any(f.endswith(self.base + cb.ALL_SUFFIX) for f in sup))
        # a changed input makes the combined file stale
        time.sleep(1.1)
        _pdf(os.path.join(self.d, f"{self.base}__z_profile.pdf"), 1, "z")
        q4 = cb.combine_item(self.d, self.base, {}, bases)
        self.assertEqual((q4["status"], q4["combined_pages"]), ("ok", 7))
        # the combined folder holds only combined PDFs (and its own _superseded/)
        files = [f for f in os.listdir(os.path.join(self.root, "analysis_ALL")) if f != "_superseded"]
        self.assertTrue(files and all(f.endswith(cb.ALL_SUFFIX) for f in files), files)
        with self.assertRaises(ValueError):
            cb.combined_dir_of(self.d, "analysis")

    def test_figures_of_several_flim_images(self):
        """A figure of an earlier analysis is left out, as with one FLIM image, and the order of the groups is the same. A file that a person put there is an input,
        whatever its name is: no flim_summary.json says that "mine" is a FLIM image."""
        from lmproc import combine as cb
        kinds = ["A__flim_phasor_ch1", "A__flim_fit_ch1", "A__flim_fastflim_ch1", "A__flim_lasx_meantau_ch1", "B__flim_fit_ch1", "A__notes", "mine__flim_fit_ch1"]
        for kind in kinds:
            _pdf(os.path.join(self.d, f"{self.base}__{kind}.pdf"))
        for image in "AB":
            open(os.path.join(self.d, f"{self.base}__{image}__flim_summary.json"), "w").close()      # `analyse` writes one for each
        listed = [f"{self.base}__{k}.pdf" for k in ("ch00_intensity", "ch01_intensity", "spectral_windows", "flim_phasor_ch1", *kinds[:4])]
        q = cb.combine_item(self.d, self.base, {}, cb.item_bases(self.d), listed=listed)
        self.assertEqual((q["status"], q["detail"]), ("ok", f"not of the last analysis, left out: {self.base}__B__flim_fit_ch1.pdf"))
        self.assertEqual([f.split("__", 2)[2][:-4] for f in q["inputs"].split("; ")],
                         ["ch00_intensity", "ch01_intensity", "spectral_windows", "A__flim_lasx_meantau_ch1", "A__flim_fit_ch1",
                          "mine__flim_fit_ch1", "A__flim_phasor_ch1", "flim_phasor_ch1", "A__flim_fastflim_ch1", "A__notes"])

    def test_a_cover_that_would_say_something_else_is_made_again(self):
        """KNOWN_ISSUES 118: after a construct or an organism was corrected, the PDF stayed `up-to-date` with the earlier one."""
        from pypdf import PdfReader, PdfWriter
        from lmproc import combine as cb
        meta = dict(out_folder="F", source="/a/x.lif", source_series=3, instrument="A", organism="Xx", construct="GeneX1",
                    acquisition_date=float("nan"), pixel_size="0.1 um/px", figures_code="tree 1")

        def combined(**changed):
            q = cb.combine_item(self.d, self.base, {**meta, **changed}, cb.item_bases(self.d), combine_code="c")
            self.assertEqual(q["detail"], "")
            return q["status"], PdfReader(q["combined_pdf"]).pages[0].extract_text()
        self.assertEqual(combined()[0], "ok")
        for same in ({}, dict(source_series="3"), dict(acquisition_date=None), dict(acquisition_date=""),
                     dict(source="/b/x.lif", figures_code="tree 2")):               # the archive was moved; another version
            self.assertEqual(combined(**same)[0], "up-to-date", same)
        for k, v in (("construct", "GeneX2"), ("construct", "GeneX2 \u0394N \u2013 FP1"), ("organism", "Yy"), ("out_folder", "G"),
                     ("instrument", "B"), ("pixel_size", "0.2 um/px"), ("acquisition_date", "2030-01-01")):
            meta[k] = v
            status, cover = combined()
            self.assertEqual((status, v.isascii() and v not in cover), ("ok", False), (k, cover))
            self.assertEqual(combined()[0], "up-to-date", (k, v))
        out = os.path.join(self.root, "analysis_ALL", self.base + cb.ALL_SUFFIX)       # as 1.3.1 or earlier wrote it
        r = PdfReader(out)
        w = PdfWriter()
        for p in r.pages:
            w.add_page(p)
        w.add_metadata({k: v for k, v in r.metadata.items() if k != "/LmprocCover"})
        w.write(out)
        self.assertEqual([combined()[0] for _ in range(3)], ["ok", "up-to-date", "up-to-date"])

    def test_a_construct_window_that_is_a_number(self):
        """With one empty cell in its column 2024 was read as 2024.0: another cover, although nothing about the image changed."""
        import pandas as pd
        from lmproc import combine as cb
        from lmproc.report import read_catalog_csv
        f = os.path.join(self.d, "catalog_series.csv")
        rows = [dict(out_base="x", construct="", construct_window=2024, construct_fp_channel=488),
                dict(out_base="y", construct="", construct_window="", construct_fp_channel="")]
        for n in (2, 1):
            pd.DataFrame(rows[:n]).to_csv(f, index=False)
            self.assertEqual(cb.item_meta(read_catalog_csv(f).iloc[0].to_dict(), {})["construct"], "2024")

    def test_a_pdf_that_another_program_holds_open(self):
        from unittest import mock
        from lmproc import combine as cb
        self.assertEqual(cb.combine_item(self.d, self.base, {}, cb.item_bases(self.d), combine_code="c")["status"], "ok")
        with mock.patch("lmproc.convert.move_aside", side_effect=PermissionError(13, "in use")):
            q = cb.combine_item(self.d, self.base, dict(construct="another"), cb.item_bases(self.d), combine_code="c")
        self.assertEqual(q["status"], "write-failed")
        self.assertIn("is it open in another program?", q["detail"])

    def test_unreadable_input_listed(self):
        from lmproc import combine as cb
        with open(os.path.join(self.d, f"{self.base}__emission_profile.pdf"), "wb") as fh:
            fh.write(b"not a pdf")
        q = cb.combine_item(self.d, self.base, {}, cb.item_bases(self.d))
        self.assertEqual(q["status"], "input-unreadable")
        self.assertIn("emission_profile.pdf", q["detail"])
        self.assertFalse(os.path.exists(os.path.join(self.root, "analysis_ALL", self.base + cb.ALL_SUFFIX)))

    def test_groups(self):
        from lmproc.combine import group_of
        self.assertEqual(group_of("ch03_intensity")[1], "intensity")
        self.assertEqual(group_of("emission_profile")[1], "spectral")
        self.assertEqual(group_of("flim_lasx_meantau_ch1")[1], "LAS X FLIM maps")
        self.assertEqual(group_of("flim_fit_ch2")[1], "own decay-curve fits")
        self.assertEqual(group_of("flim_phasor_ch2")[1], "phasor")
        self.assertEqual(group_of("flim_fastflim_ch2")[1], "fast FLIM")
        self.assertEqual(group_of("something_else")[1], "other")
        order = [group_of(k)[0] for k in ("ch00_intensity", "spectral_windows", "flim_lasx_tauhist_ch1",
                                          "flim_fit_ch1", "flim_phasor_ch1", "flim_fastflim_ch1", "zzz")]
        self.assertEqual(order, sorted(order))


if __name__ == "__main__":
    unittest.main(verbosity=2)
