# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_measures.py -- data-bar detector, image-quality measures, PNG writer and the
1-2-5 scale bar, against synthetic ground truth.

Covered
    * data bar: SmartSEM-like zone (light panel, dark frame lines, image rows below, black last
      row; also with near-white or black clipped content directly above it, and with frame lines 2 or 6
      rows thick), Hitachi-like
      translucent overlay (half intensity, white text with a dense text line, tick scale bar; also
      on very dark content and with black columns) and an opaque dark band are found at their exact
      first row and with the expected rule (framed_panel / translucent_overlay / opaque_band) on dark
      and bright content, 8- and 16-bit; no bar is reported for plain content, a single black last
      row, a saturated region with an irregular edge, zero-clipped dark content, a straight
      darkening without text, a darkened stripe that ends before the bottom, or near-white
      clipped content without frame lines; the frame is not modified;
    * quality: noise sigma within 10 % of the true value (sigma 2, 5, 12), saturated / zero counts
      exact, stripe index strictly increasing with stripe amplitude, exact histogram, drift sign;
    * PNG: write_png bytes decode to the same pixels (8 and 16 bit) and are identical when rewritten;
    * scale bar: 1-2-5 choice inside [0.10, 0.25] of the field width, label text, drawn bar length.
    * render_valid: an 8- or 16-bit region keeps its stored grey levels and bit depth (only the scale-bar box
      differs; block means rounded half up); a float region is mapped linearly between the limits given.
How to run (repository root)
    python -m unittest discover -s tests/emproc/sem -t tests/emproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import numpy as np

try:
    from . import _helpers as H
except ImportError:
    import _helpers as H  # type: ignore

from emproc.sem import databar, png, quality  # noqa: E402

synth = H.synth


def decode_png(path):
    """Minimal PNG decoder for the files write_png produces (greyscale, filter 0)."""
    data = Path(path).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, ihdr = 8, b"", None
    while pos < len(data):
        n = struct.unpack(">I", data[pos:pos + 4])[0]
        kind, payload = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            idat += payload
        pos += 12 + n
    w, h, depth = ihdr[0], ihdr[1], ihdr[2]
    raw = zlib.decompress(idat)
    bpp = depth // 8
    rows = [raw[r * (w * bpp + 1) + 1:(r + 1) * (w * bpp + 1)] for r in range(h)]
    dt = np.uint8 if depth == 8 else ">u2"
    return np.frombuffer(b"".join(rows), dtype=dt).reshape(h, w).astype(np.uint8 if depth == 8 else np.uint16)


class TestDatabar(unittest.TestCase):
    def test_smartsem_zone_dark_and_bright(self):
        for bright in (False, True):
            for first, height in ((200, 40), (180, 60), (210, 30)):
                f = synth.add_smartsem_zone(synth.content(bright=bright, seed=first), first, height)
                before = f.copy()
                r = databar.detect(f)
                self.assertTrue(r["present"], (bright, first, r["reason"]))
                self.assertEqual(r["first_row"], first)
                self.assertEqual(r["band_last_row"], first + height - 1)
                self.assertEqual(r["valid_rows"], first)
                self.assertEqual(r["rows"], f.shape[0] - first)
                self.assertEqual(r["band_value"], 243)
                self.assertEqual(r["kind"], "framed_panel")
                self.assertTrue(np.array_equal(f, before))

    def test_hitachi_band_dark_and_bright(self):
        for bright in (False, True):
            for height in (12, 30, 60):
                f = synth.add_hitachi_band(synth.content(bright=bright, seed=height), height)
                r = databar.detect(f)
                self.assertTrue(r["present"], (bright, height, r["reason"]))
                self.assertEqual(r["first_row"], f.shape[0] - height)
                # an opaque dark band is the zero-transparency limit of the overlay rule, tried first
                self.assertIn(r["kind"], ("translucent_overlay", "opaque_band"))

    def test_float_picture_from_0_to_1(self):
        """Known issue 253: no bar was found, or one from its lower edge on, because all values between 0 and 1 counted as 0."""
        for name, f in (("panel", synth.add_smartsem_zone(synth.content(seed=1), 200, 40)),
                        ("band", synth.add_hitachi_band(synth.content(seed=2), 30))):
            whole = databar.detect(f)
            for what, g, value in (("0 to 1", f.astype(np.float32) / 255, lambda v: v / 255),
                                   ("shifted", f.astype(np.float64) * 0.01 - 0.7, lambda v: v * 0.01 - 0.7),
                                   ("whole numbers in float", f.astype(np.float32), lambda v: v)):
                with self.subTest(name=name, what=what):
                    r = databar.detect(g)
                    keys = ("present", "kind", "first_row", "band_last_row", "rows", "valid_rows")
                    self.assertEqual([r[k] for k in keys], [whole[k] for k in keys], r["reason"])
                    if whole["band_value"] is not None:
                        self.assertAlmostEqual(r["band_value"], value(whole["band_value"]), 4)
        self.assertFalse(databar.detect(synth.content(seed=3).astype(np.float32) / 255)["present"])
        self.assertFalse(databar.detect(np.full((256, 320), 0.5, np.float32))["present"])

    def test_smartsem_zone_with_clipped_content_directly_above(self):
        # regression (0.1.0 missed these): near-white content clipped to the panel value, or black
        # content clipped to the frame-line value, directly above the zone; 2 image rows below it
        for clip in ("light", "dark"):
            for bright in (False, True):
                for first, height in ((214, 38), (200, 50)):
                    f = synth.add_smartsem_zone(synth.content(bright=bright, seed=first), first, height,
                                                below=2, clip_above=clip)
                    r = databar.detect(f)
                    self.assertEqual((r["kind"], r["first_row"], r["band_last_row"]),
                                     ("framed_panel", first, first + height - 1), (clip, bright, r["reason"]))

    def test_smartsem_zone_with_thick_frame_lines(self):
        # regression (fix 1 reported the LAST row of a 6-row upper frame line, leaving 5 dark rows in the
        # valid region of 6144 x 4608 frames): the zone starts at the first row of the upper line and ends
        # at the last row of the lower line
        # line thickness is 1 row per 1024 columns, so each case uses a frame of n x 1024 columns; a line
        # thicker than that bound is not walked (black clipped content above the zone stays image)
        for n in (2, 6):
            for bright in (False, True):
                first, height = 200, 50
                f = synth.add_smartsem_zone(synth.content(cols=1024 * n, bright=bright, seed=n), first, height,
                                            below=2, line_rows=n)
                r = databar.detect(f)
                self.assertEqual((r["kind"], r["first_row"], r["band_last_row"]),
                                 ("framed_panel", first, first + height - 1), (n, bright, r["reason"]))

    def test_hitachi_translucent_overlay(self):
        # regression (0.1.0 missed every SU8700 frame): bottom rows darkened to half, texture
        # showing through, white text incl. a dense text line, tick scale bar
        for bright in (False, True):
            for height in (16, 30):
                for dtype in (np.uint8, np.uint16):
                    f = synth.add_hitachi_overlay(synth.content(bright=bright, seed=height, dtype=dtype), height)
                    before = f.copy()
                    r = databar.detect(f)
                    self.assertEqual((r["kind"], r["first_row"]), ("translucent_overlay", f.shape[0] - height),
                                     (bright, height, dtype, r["reason"]))
                    self.assertEqual(r["valid_rows"], f.shape[0] - height)
                    self.assertTrue(np.array_equal(f, before))
        big = synth.add_hitachi_overlay(synth.content(rows=512, cols=640, seed=2), 32)
        self.assertEqual(databar.detect(big)["first_row"], 480)

    def test_hitachi_overlay_on_very_dark_content_and_black_columns(self):
        dark = np.clip(synth.content(seed=3).astype(np.float64) * 0.08, 0, 255).astype(np.uint8)
        self.assertLess(int(np.median(dark)), 8)
        r = databar.detect(synth.add_hitachi_overlay(dark, 16))
        self.assertEqual((r["kind"], r["first_row"]), ("translucent_overlay", 240), r["reason"])
        blk = synth.content(seed=5)
        blk[:, :40] = 0                                   # columns black above the edge
        r = databar.detect(synth.add_hitachi_overlay(blk, 16))
        self.assertEqual((r["kind"], r["first_row"]), ("translucent_overlay", 240), r["reason"])

    def test_overlay_controls_without_bar(self):
        f = synth.content(seed=11)
        f[240:] = f[240:] // 2                            # straight darkening without text
        self.assertFalse(databar.detect(f)["present"])
        g = synth.add_hitachi_overlay(synth.content(seed=12), 40, dense_text=False)
        g[236:] = synth.content(seed=12)[236:]            # darkened stripe that ends before the bottom
        # (an end hidden inside a text line that fills > 75 % of most blocks is not seen -- a
        #  documented limit; the dense text line is exercised by the positive overlay cases)
        self.assertFalse(databar.detect(g)["present"])
        for seed in range(3):                             # near-white clipped content, irregular edge,
            c = synth.content(bright=True, seed=13 + seed)  # no frame lines (plain images)
            y, x = np.mgrid[0:c.shape[0], 0:c.shape[1]]
            m = (y > 185 + 10 * np.sin(x / 13.0 + seed)) & (np.random.default_rng(seed).random(c.shape) < 0.9)
            c[m] = 243
            self.assertFalse(databar.detect(c)["present"], seed)

    def test_sixteen_bit(self):
        f = synth.add_smartsem_zone(synth.content(dtype=np.uint16), 190, 50)
        self.assertEqual(databar.detect(f)["first_row"], 190)
        g = synth.add_hitachi_band(synth.content(dtype=np.uint16, bright=True), 25)
        self.assertEqual(databar.detect(g)["first_row"], g.shape[0] - 25)

    def test_no_bar(self):
        for bright in (False, True):
            self.assertFalse(databar.detect(synth.content(bright=bright))["present"])
        f = synth.content()
        f[-1] = 0                                          # black last scan line only
        self.assertFalse(databar.detect(f)["present"])

    def test_saturated_region_with_irregular_edge_is_not_a_bar(self):
        f = synth.content(bright=True, seed=11).astype(np.int32)
        y, x = np.mgrid[0:f.shape[0], 0:f.shape[1]]
        edge = 200 + 12 * np.sin(x / 9.0)                  # wavy boundary
        f[y > edge] = 255
        f[(y > edge) & ((x // 7 + y // 5) % 11 == 0)] = 90  # dark features inside the region
        self.assertFalse(databar.detect(f.astype(np.uint8))["present"])

    def test_zero_clipped_dark_content_is_not_a_bar(self):
        f = synth.content(seed=12).astype(np.float64)
        f[200:] -= np.linspace(0, 120, f.shape[0] - 200)[:, None]
        f = np.clip(f, 0, 255).astype(np.uint8)
        self.assertFalse(databar.detect(f)["present"])


class TestQuality(unittest.TestCase):
    def test_noise_sigma_within_ten_percent(self):
        for sigma in (2.0, 5.0, 12.0):
            est = quality.noise_sigma(synth.flat_noise(sigma))
            self.assertLess(abs(est - sigma) / sigma, 0.10, (sigma, est))

    def test_saturation_and_zero_counts_exact(self):
        f = synth.content(seed=3)
        f[:5, :7] = 255
        f[10:12, :3] = 0
        m = quality.measures(f)
        self.assertEqual(m["saturated_count"], int(np.count_nonzero(f == 255)))
        self.assertEqual(m["zero_count"], int(np.count_nonzero(f == 0)))
        self.assertEqual(m["saturated_fraction"], np.count_nonzero(f == 255) / f.size)
        g = np.full((20, 30), 65535, np.uint16)
        self.assertEqual(quality.measures(g)["saturated_fraction"], 1.0)

    def test_clipping_at_another_value_than_255(self):
        """Known issue 378: Zeiss clips white at 254 and draws its lines and text with 255. The fraction of saturated pixels was then nearly 0,
        and the equal pixels of the clipped areas made the noise value too low."""
        ramp = np.linspace(60, 300, 1024)[None, :] + np.random.default_rng(1).normal(0, 8, (700, 1024))
        for low, high in ((0, 255), (0, 254), (70, 254)):
            with self.subTest(low=low, high=high):
                f = np.clip(np.rint(ramp), low, high).astype(np.uint8)
                f[5:9, 100:200] = 255                                       # a line of the scale bar
                m = quality.measures(f)
                self.assertEqual((m["white_level"], m["black_level"]), (high, low or None))
                self.assertEqual(m["white_count"], int(np.count_nonzero(f >= high)))
                self.assertEqual(m["black_count"], int(np.count_nonzero(f <= low)) if low else 0)
                self.assertGreater(m["white_fraction"], 0.15)
                self.assertLess(abs(m["noise_sigma"] - 8) / 8, 0.05)
        sixteen = quality.measures(np.clip(np.rint(ramp * 16), 0, 4095).astype(np.uint16))      # 12 bits of a camera in 16
        self.assertEqual((sixteen["white_level"], sixteen["saturated_count"]), (4095, 0))

    def test_no_clipping_level_without_clipped_pixels(self):
        noise = np.random.default_rng(2).normal(120, 12, (500, 600))
        for f in (np.rint(noise).astype(np.uint8), np.rint(noise * 200).astype(np.uint16), np.full((40, 50), 254, np.uint8),
                  np.repeat(np.arange(256, dtype=np.uint8), 100).reshape(160, 160)):
            m = quality.measures(f)
            self.assertEqual((m["white_level"], m["white_count"], m["black_level"], m["black_count"]), (None, 0, None, 0))
        self.assertEqual(quality.clipping_levels(noise), (None, None))

    def test_stripe_index_monotonic(self):
        vals = [quality.stripe(synth.striped(a))["stripe_index"] for a in (0.0, 1.0, 2.0, 4.0, 8.0)]
        self.assertTrue(all(b > a for a, b in zip(vals, vals[1:])), vals)
        hf = [quality.stripe(synth.striped(a))["stripe_hf_std"] for a in (0.0, 2.0, 8.0)]
        self.assertTrue(hf[0] < hf[1] < hf[2], hf)

    def test_no_stripes_in_a_constant_picture_or_an_even_slope(self):
        """Known issue 407: rounding in the fit of the line gave up to 0.27 for a picture of one grey value."""
        for v in range(1, 255):
            s = quality.stripe(np.full((64, 128), v, np.uint8))
            self.assertEqual((s["stripe_index"], s["stripe_hf_std"], s["stripe_peak_period_rows"]), (0.0, 0.0, None), v)
        slope = np.repeat(np.arange(3000, dtype=np.uint16)[:, None], 40, axis=1) * 21 + 7
        self.assertEqual(quality.stripe(slope)["stripe_index"], 0.0)
        one = np.full((4096, 8192), 65535, np.uint16)       # the smallest difference of rows that a large picture can hold is still seen
        one[2000, 5] = 65534
        self.assertGreater(quality.stripe(one)["stripe_index"], 0.5)

    def test_what_the_documents_say_about_noise(self):
        """The numbers that WORKFLOW.md gives, so that the text stays true."""
        rng = np.random.default_rng(1)
        def noise(mean, sd):
            return np.clip(np.rint(rng.normal(mean, sd, (600, 600))), 0, 255).astype(np.uint8)
        self.assertAlmostEqual(np.mean([quality.stripe(noise(120, 8))["stripe_index"] for _ in range(8)]), 0.8, delta=0.03)
        self.assertAlmostEqual(quality.sharpness(noise(120, 10))[0] / 100, 20, delta=0.5)
        for mean, low in ((120, 0), (19, -0.06), (10, -0.21), (4.5, -0.34)):
            self.assertAlmostEqual(quality.noise_sigma(noise(mean, 10)) / 10 - 1, low, delta=0.03)

    def test_histogram_exact(self):
        f = synth.content()
        h = quality.histogram(f)
        self.assertEqual(len(h), 256)
        self.assertEqual(sum(n for _v, n in h), f.size)
        self.assertGreaterEqual(dict(h)[int(f[0, 0])], 1)
        g = synth.content(dtype=np.uint16)
        hg = quality.histogram(g)
        self.assertEqual(sum(n for _v, n in hg), g.size)
        self.assertEqual(len(hg), len(np.unique(g)))

    def test_float_values_are_not_cut_to_whole_numbers(self):
        f = np.random.default_rng(3).normal(0.5, 0.1, (60, 80)).astype(np.float32)
        h = quality.histogram(f)
        self.assertEqual([v for v, _n in h], [float(v) for v in np.unique(f)])
        self.assertEqual(sum(n for _v, n in h), f.size)
        m = quality.measures(f)
        self.assertEqual((m["min"], m["max"]), (float(f.min()), float(f.max())))
        whole = quality.measures(synth.content())
        self.assertIsInstance(whole["min"], int)                            # integer images: whole numbers as before
        f[3, 4] = np.nan
        with self.assertRaisesRegex(ValueError, "not a number"):
            quality.histogram(f)

    def test_drift_sign(self):
        y = np.arange(100, dtype=np.float64)[:, None]
        f = np.round(np.repeat(50 + 0.5 * y, 80, axis=1)).astype(np.uint8)
        m = quality.measures(f)
        self.assertGreater(m["drift_slope_per_row"], 0.45)
        self.assertGreater(m["drift_top_bottom_rel"], 0)

    def test_sharpness_rises_with_detail(self):
        smooth = synth.content(sigma=0.0)
        rough = synth.content(sigma=10.0)
        self.assertGreater(quality.sharpness(rough)[0], quality.sharpness(smooth)[0])


class TestPngAndScaleBar(unittest.TestCase):
    def test_png_round_trip_and_determinism(self):
        with tempfile.TemporaryDirectory() as d:
            for arr in (synth.content(), synth.content(dtype=np.uint16)):
                p1, p2 = Path(d) / "a.png", Path(d) / "b.png"
                png.write_png(p1, arr)
                png.write_png(p2, arr)
                self.assertTrue(np.array_equal(decode_png(p1), arr))
                self.assertEqual(p1.read_bytes(), p2.read_bytes())

    def test_choose_bar(self):
        cases = {4000.0: 1000.0, 10000.0: 2000.0, 3000.0: 500.0, 1.2e6: 2e5, 7.5: 1.0}
        for width, expect in cases.items():
            L, ok = png.choose_bar(width)
            self.assertEqual(L, expect, width)
            self.assertTrue(ok)
            self.assertTrue(0.10 * width <= L <= 0.25 * width)

    def test_labels(self):
        self.assertEqual(png.bar_label(200.0), "200 nm")
        self.assertEqual(png.bar_label(5000.0), "5 \u00b5m")
        self.assertEqual(png.bar_label(2e6), "2 mm")
        self.assertEqual(png.bar_label(0.5), "0.5 nm")

    def test_render_valid_draws_bar_of_computed_length(self):
        f = synth.content()
        img, facts = png.render_valid(f, 0, 255, 12.5, 2048)
        self.assertTrue(facts["drawn"])
        self.assertEqual(facts["bar_px"], 80)                          # 1000 nm / 12.5 nm
        self.assertEqual(facts["bar_label"], "1 \u00b5m")
        def longest_white_run(row):
            edges = np.flatnonzero(np.diff(np.r_[0, (row == 255).astype(np.int8), 0]))
            return int(np.max(edges[1::2] - edges[0::2])) if edges.size else 0
        bottom = img[img.shape[0] // 2:]
        self.assertEqual(max(longest_white_run(r) for r in bottom), 80)     # the bar, exactly 80 px
        img2, facts2 = png.render_valid(f, 0, 255, None, 2048)
        self.assertFalse(facts2["drawn"])
        self.assertIn("no pixel size", facts2["reason"])
        img3, facts3 = png.render_valid(f, 0, 255, 12.5, 100)
        self.assertEqual(facts3["downsample"], 4)
        self.assertEqual(img3.shape, (64, 80))
        self.assertEqual(facts3["display_pixel_size_nm"], 50.0)

    def test_bar_of_a_very_upright_and_of_a_wide_low_picture(self):
        """Known issue 317: the bar was 25 rows thick and 20 pixels long; the label of 2048 x 590 pixels was 7 rows high."""
        def drawn(rows, cols):                             # (rows of the bar, columns of the bar, rows of the label)
            img, facts = png.render_valid(np.full((rows, cols), 100, np.uint8), None, None, 10.0, 2048)
            self.assertTrue(facts["drawn"], facts["reason"])
            ys, xs = np.nonzero(img == 255)
            whole = [y for y in np.unique(ys) if (img[y] == 255).sum() == facts["bar_px"] and np.ptp(xs[ys == y]) + 1 == facts["bar_px"]]
            thick = next(n for n in range(1, len(whole) + 1) if whole[-1] - n not in whole)
            return thick, facts["bar_px"], int(whole[-1] - thick - ys.min() + 1)
        thick, long, _label = drawn(2048, 80)
        self.assertLess(thick, long)
        self.assertEqual(thick, 2)
        self.assertGreaterEqual(drawn(590, 2048)[2], 14)
        self.assertEqual(drawn(700, 1280)[0], 8)           # an ordinary picture: as before

    def test_render_valid_keeps_stored_grey_levels(self):
        # 8- and 16-bit regions keep their values and bit depth: no display stretch (since 1.2.0)
        for dtype in (np.uint8, np.uint16):
            f = synth.content(dtype=dtype)
            img, facts = png.render_valid(f, None, None, 12.5, 2048)
            self.assertEqual(facts["mapping"], png.MAPPING_STORED)
            self.assertEqual(img.dtype, f.dtype)
            self.assertEqual(img.shape, f.shape)
            self.assertTrue(facts["drawn"])
            changed = img != f                                           # only the scale-bar box differs
            rows, cols = np.nonzero(changed)
            self.assertGreaterEqual(rows.min(), f.shape[0] // 2)
            self.assertGreaterEqual(cols.min(), f.shape[1] // 2)
            self.assertEqual(int(img.max()), int(np.iinfo(dtype).max))   # bar and label at the dtype maximum
            # the limits given are not used for a stored dtype
            img_b, _ = png.render_valid(f, 10, 20, 12.5, 2048)
            self.assertTrue(np.array_equal(img_b, img))
        # block-mean reduction: means rounded half up, in the stored dtype
        f = synth.content()
        img, facts = png.render_valid(f, None, None, None, 100)
        self.assertEqual(facts["downsample"], 4)
        self.assertEqual(img.dtype, np.uint8)
        self.assertTrue(np.array_equal(img, np.floor(png.block_reduce(f, 4) + 0.5).astype(np.uint8)))

    def test_render_valid_maps_other_dtypes_linearly(self):
        f = synth.content().astype(np.float32)
        with self.assertRaises(ValueError):
            png.render_valid(f, None, None, 12.5, 2048)
        img, facts = png.render_valid(f, 0.0, 127.5, None, 2048)
        self.assertEqual(facts["mapping"], png.MAPPING_LINEAR)
        self.assertEqual(img.dtype, np.uint8)
        self.assertTrue(np.array_equal(img, png.to_uint8(f, 0.0, 127.5)))


if __name__ == "__main__":
    unittest.main()
