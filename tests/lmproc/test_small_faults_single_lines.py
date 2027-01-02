"""Purpose : tests for single lines outside lmproc/qc in which a small fault changed no result of the tests before. Each test was seen to
            pass on the code as it is and to fail with the fault that its comment names.
Inputs  : none; every file is made up here.
Outputs : none outside a temporary folder.
Run     : cd tests/lmproc && PYTHONPATH=../..:.:qc python -m unittest test_small_faults_single_lines
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
import test_drawn_bars as bars  # noqa: E402
from lmproc import analysis, complete, flim  # noqa: E402


class PhasesOfCzi(unittest.TestCase):
    """analysis.phases_of_czi, for a row of the catalogue that states no number of time points."""

    def phases(self, row, stated):
        """The answer when the .czi is not there and the saved metadata state `stated`."""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "one.original_metadata.json"), "w", encoding="utf8") as fh:
                json.dump({"global": stated}, fh)
            with mock.patch.object(analysis, "meta_dir_of", return_value=d), \
                    mock.patch("lmproc.czi_names.phases_and_times", side_effect=OSError("not there")) as read:
                out = analysis.phases_of_czi({"path": os.path.join(d, "one.czi"), "out_base": "one", **row})
        return out, read.call_args.args[1]

    def test_a_row_without_a_number_of_time_points_has_one(self):
        # fault: int(_num(row.get("size_t")) or 1) -> ... or 2
        stated = {"Information|Image|SizeH": "3", "Information|Image|SizeT": "1"}
        # one time point in the row (none stated: 1) and one in the metadata: the 3 phases are those that a calculated image was made of
        self.assertEqual(self.phases({}, stated), ("", 1))
        self.assertEqual(self.phases({"size_t": ""}, stated), ("", 1))
        # 3 time points in the row and one in the metadata: Bio-Formats counted the 3 phases as time points
        self.assertEqual(self.phases({"size_t": 3}, stated), ("the 3 phases (axis H)", 3))


class CziHeader(unittest.TestCase):
    """complete.check_czi reads the 32 bytes of the head of the first segment and the 80 bytes of the file header: 112 bytes."""

    def test_a_file_of_exactly_the_header(self):
        # fault: _read(f, 0, 32 + 80, ...) -> 32 + 81
        data = b"ZISRAWFILE".ljust(32, b"\0") + bytes(80)        # the header names no subblock directory (position 0)
        self.assertEqual(len(data), 112)
        with self.assertRaises(complete.Unknown) as raised:
            complete.check_czi(io.BytesIO(data), len(data))
        self.assertNotIsInstance(raised.exception, complete.Incomplete)
        self.assertIn("the file header names no subblock directory", str(raised.exception))
        with self.assertRaises(complete.Incomplete) as raised:   # one byte fewer: the header is not whole
            complete.check_czi(io.BytesIO(data[:-1]), len(data) - 1)
        self.assertIn("the file header should stand at byte 0, the file has 111 bytes", str(raised.exception))
        # the directory is read from bytes 84 to 91 of the file: here it is named at byte 112, where the file ends
        named = data[:84] + struct.pack("<q", 112) + data[92:]
        with self.assertRaises(complete.Incomplete) as raised:
            complete.check_czi(io.BytesIO(named), len(named))
        self.assertIn("the subblock directory should stand at byte 112, the file has 112 bytes", str(raised.exception))


class HeightOfAFlimPixel(bars.InAFolder):
    """flim.analyse_lif_flim without a pixel size of the converted image: the sizes that LAS X states for the acquisition count."""

    def test_the_height_that_las_x_states(self):
        # fault: (ra.get("VoxelSizeY") or 0) * 1e6 -> * 1010000.0
        path = os.path.join(self.d, "tall.lif")
        bars.write_flim_lif(path, series=(240, 300), maps=(240, 300), series_um=0.2, map_um=0.2)
        with open(path, "rb") as fh:
            data = fh.read()
        was, now = ("<VoxelSizeY>" + size for size in ("2e-07", "4e-07"))         # metres; X stays 2e-07: a pixel twice as high as wide
        self.assertEqual(data.count(was.encode("utf-16-le")), 1)
        with open(path, "wb") as fh:
            fh.write(data.replace(was.encode("utf-16-le"), now.encode("utf-16-le")))
        r = bars.row_of(self.d, "tall", path, 240, 300)
        r["name"] = "scan"
        bars.write_ome(r["out_tif"], bars.ruler_image(240, 300, 6)[0][None], "CYX", 0.2)
        real, real_bar, ratios = flim.analyse_lif_flim, flim._barred, []

        def without_size(lif_path, image_path, out_dir, base, cfg, um_per_px, *more, **named):
            return real(lif_path, image_path, out_dir, base, cfg, None)

        def barred(rgb, um_per_px, b, render_cfg, no_size="", y_by_x=1.0):
            ratios.append((um_per_px, y_by_x))
            return real_bar(rgb, um_per_px, b, render_cfg, no_size, y_by_x)
        with mock.patch.object(flim, "analyse_lif_flim", without_size), mock.patch.object(flim, "_barred", barred):
            self.analysed(r)
        self.assertGreaterEqual(len(ratios), 1)
        for um, y_by_x in ratios:
            self.assertAlmostEqual(um, 0.2, places=9)          # 2e-07 m
            self.assertAlmostEqual(y_by_x, 2.0, places=9)      # 4e-07 m / 2e-07 m


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (PhasesOfCzi, CziHeader, HeightOfAFlimPixel))


if __name__ == "__main__":
    unittest.main()
