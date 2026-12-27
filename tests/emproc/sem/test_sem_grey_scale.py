# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_grey_scale.py -- images whose stored values do not rise with the brightness shown.

Purpose
    The stored values are converted as they are. An image stored as WhiteIsZero, or with a colour table that falls,
    would therefore come out as its negative: the catalogue refuses it with a reason (exit code 1). A grey table that
    rises, as SmartSEM writes it, is converted as before; so are a tinted one, one with some entries kept for coloured
    annotation and a rainbow, with a line in reader_notes.csv.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import tempfile
import unittest
from pathlib import Path

import numpy as np
import tifffile

try:
    from . import _helpers as H
except ImportError:  # run as a script from this folder
    import _helpers as H  # type: ignore

from emproc.sem import synthetic as synth  # noqa: E402
from emproc.sem.tables import read_csv  # noqa: E402

RAMP = np.arange(256, dtype=np.uint16) * 257


class TestGreyScale(unittest.TestCase):
    def test_a_negative_is_refused_and_a_rising_table_is_not(self):
        tag = synth.czsem_bytes()
        annotated = np.tile(RAMP, (3, 1))                                # a grey ramp whose last entries are kept for colours
        annotated[:, 250:] = np.array([[65535, 0, 0], [0, 40000, 0], [0, 0, 65535]] * 2, dtype=np.uint16).T
        kinds = {"whiteiszero": ("miniswhite", None), "falling": ("palette", np.tile(RAMP[::-1], (3, 1))),
                 "rainbow": ("palette", np.stack([RAMP, RAMP // 2, np.roll(RAMP, 60)])), "annotated": ("palette", annotated),
                 "grey": ("palette", np.tile(RAMP, (3, 1))), "constant_end": ("palette", np.tile(np.minimum(RAMP, 50000), (3, 1))),
                 "tinted": ("palette", np.stack([RAMP, RAMP // 2, RAMP // 4])), "plain": ("minisblack", None)}
        with tempfile.TemporaryDirectory() as d:
            src, w = Path(d) / "src", Path(d) / "w"
            src.mkdir()
            for n, (name, (photometric, table)) in enumerate(kinds.items()):
                frame = synth.content(seed=n)
                frame[0, :256] = np.arange(256)                          # every grey value occurs
                tifffile.imwrite(src / f"{name}.tif", frame, photometric=photometric, colormap=table,
                                 extratags=[(34118, 2, len(tag), tag, True)], metadata=None)
            pair = synth.write_hitachi(src, "hitachi")
            tifffile.imwrite(pair["image"], synth.content(seed=20), photometric="miniswhite", metadata=None)
            cfg = H.write_config(Path(d) / "c.yaml", [src], w)
            self.assertEqual(H.run_cli(["--config", str(cfg), "--steps", "catalog,convert"])[0], 1)
            micro = {Path(m["file"]).stem: m for m in read_csv(w / "catalog" / "micrographs.csv")}
            refused = {n for n, m in micro.items() if m["status"] != "ok"}
            self.assertEqual(refused, {"whiteiszero", "falling", "hitachi"})
            self.assertIn("WhiteIsZero", micro["hitachi"]["message"])
            self.assertIn("colour table", micro["falling"]["message"])
            self.assertEqual(len(read_csv(w / "catalog" / "errors.csv")), 3)
            conv = read_csv(w / "convert" / "conversion.csv")
            self.assertEqual([c["status"] for c in conv], ["ok"] * 6)
            notes = [(Path(n["file"]).stem, n["note"]) for n in read_csv(w / "catalog" / "reader_notes.csv")
                     if "colour table" in n["note"]]
            self.assertEqual({n for n, _t in notes}, {"annotated", "rainbow", "tinted"})


if __name__ == "__main__":
    unittest.main()
