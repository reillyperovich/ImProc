# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/test_fixed_numbers.py -- the numbers that SEmProc and vEmProc measure in made data, compared with stored ones in every release.

Purpose
    No change of the program, or of a package below it, changes a measurement of electron microscopy data without a test that fails. Every
    number of the result tables is compared with the one in fixed_numbers.csv in this folder.
What is analysed (offline, no microscope file)
    TestMicrographs  the standard source tree of emproc.sem.synthetic (SmartSEM and Hitachi look-alikes) through all steps: pixel sizes,
                     settings, data bars, grey-value statistics, noise, sharpness, stripes and drift, histograms.
    TestVolume       the data set of tests/emproc/vem/synth.py (an MRC volume with its interpolation file, a session file, a surface) through
                     all steps: voxel sizes, spacing and noise of the slices, volumes and surfaces of the objects, traced slices, mesh.
    The grey values of these data come from the random numbers of numpy with a fixed seed. TestMicrographs and TestVolume therefore also
    hold the sum of the grey values: when that sum differs too, numpy gives other data and not the program another measurement.
How to run (repository root, environment-emproc.yml)
    python -m unittest discover -s tests/emproc -t . -p test_fixed_numbers.py -v
How to renew the stored numbers: tests/fixed_numbers.py
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load(name: str, path: Path):
    """Import a test helper by its file (the folder tests is not put on the path: tests/emproc would hide the package emproc)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        sys.modules[name] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules[name])
    return sys.modules[name]


fixed = load("fixed_numbers", ROOT / "tests" / "fixed_numbers.py")
STORED = ROOT / "tests" / "emproc" / "fixed_numbers.csv"
LEFT_OUT = ("GiB", "tag", "source_session", "bytes", "modified", "serial", "serial_raw", "software_version", "sample_id", "date", "time", "n_vendor_keys", "file", "relpath", "id")
# The p value of the rank correlation is a number of 10^-18, and the surfaces and the noise of a slice are summed in numbers of 32 bits (seven figures).
TOLERANCE = [("vem morpho/morphometrics", "surface", 1e-5, 0.0), ("vem truez/noise_vs_blend", "sigma", 1e-5, 0.0),
             ("vem truez/noise_regimes", "p_value", 1e-6, 0.0)]


def grey_sum(path) -> str:
    import tifffile
    return str(int(tifffile.imread(path).astype("int64").sum()))


def micrographs():
    """All steps of SEmProc on the standard source tree; a row is named by the file in the source folder, not by its id (a part of a SHA-256)."""
    H = load("emproc_promises_sem_helpers", ROOT / "tests" / "emproc" / "sem" / "_helpers.py")
    with tempfile.TemporaryDirectory() as tmp:
        src, wd = Path(tmp).resolve() / "src", Path(tmp).resolve() / "work"
        H.build_tree(src)
        code, out, err = H.run_cli(["--config", str(H.write_config(Path(tmp) / "c.yaml", [src], wd))])
        assert code == 0, out + err
        table = fixed.read_rows(wd / "catalog" / "micrographs.csv")
        file = {r["id"]: r["relpath"].replace("\\", "/") for r in table}
        found = {}
        for name in ("catalog/micrographs", "catalog/databar", "analyse/image_quality"):
            rows = [{**r, "of": file[r["id"]]} for r in fixed.read_rows(wd / f"{name}.csv")]
            found.update(fixed.cells("sem " + name, rows, ["of"], LEFT_OUT))
        rows = []
        for r in table:
            n = [(int(h["value"]), int(h["count"])) for h in fixed.read_rows(wd / "analyse" / "analysis" / f"{r['id']}__hist.csv")]
            rows.append({"of": file[r["id"]], "values": sum(c for _, c in n), "sum": sum(v * c for v, c in n), "squares": sum(v * v * c for v, c in n),
                         "sum in the source": grey_sum(r["file"])})
        found.update(fixed.cells("sem histogram", rows, ["of"]))
        return found


def volume():
    """All steps of vEmProc on the made data set. Two of them end with a failure on purpose of that data set: it holds an MRC file that is
    cut off, and no export to compare with."""
    synth = load("emproc_promises_vem_synth", ROOT / "tests" / "emproc" / "vem" / "synth.py")
    from emproc.vem import cli
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp).resolve()
        data = synth.write_dataset(tmp / "in")
        config = synth.write_config(data, tmp / "w", tmp / "c.yaml")
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            cli.main(["--steps", "all", "--config", str(config)])
        summary = said.getvalue().rpartition("summary: ")[2]
        assert "mrc FAILED, truez ok, session-index ok, session-read ok, export-compare NOT VERIFIED, morpho ok, traced ok, versions ok, mesh ok" in summary, said.getvalue()
        found = {}
        for name, keys in (("mrc/mrc_headers", ["name"]), ("truez/z_interpolation_summary", ["xml"]), ("truez/noise_regimes", ["first_slice"]),
                           ("truez/noise_vs_blend", ["virtual_slice"]), ("session_index/session_index_objects", ["title"]),
                           ("session_read/session_objects_synthetic", ["cls", "title", "label"]), ("morpho/morphometrics", ["source", "class_name", "object_id"]),
                           ("morpho/morphometrics_comparison", ["quantity"]), ("traced/traced_slices", ["object", "evidence_type", "slice"]),
                           ("traced/traced_slices_summary", ["object", "evidence"]), ("traced/traced_slices_detector_validation", ["measure"]),
                           ("mesh/mesh_vs_voxels", ["measure"])):
            rows = fixed.read_rows(tmp / "w" / f"{name}.csv")
            rows = [r for r in rows if r.get("measure") not in ("tag", "source_session")]
            for r in rows:
                if "path" in r:
                    r["name"] = Path(r["path"]).name
            found.update(fixed.cells("vem " + name, rows, keys, LEFT_OUT, may_grow=keys in (["quantity"], ["measure"])))
        import numpy as np
        grey = int(np.fromfile(tmp / "in" / "data" / "volume_trueZ.mrc", np.uint8)[1024:].astype("int64").sum())
        found.update(fixed.cells("vem volume", [{"of": "volume_trueZ.mrc", "sum in the source": grey}], ["of"]))
        return found


def measure():
    """Every number, for the renewal."""
    return {**micrographs(), **volume()}


class Case(unittest.TestCase):
    def same_as_stored(self, found, start):
        want = {k: v for k, v in fixed.read(STORED).items() if k[0].startswith(start)}
        self.assertGreater(len(want), 100)
        lines = fixed.differences(want, found, TOLERANCE)
        self.assertEqual(lines, [], f"\n{len(lines)} of {len(want)} stored numbers differ (tests/fixed_numbers.py says what to do):\n" + "\n".join(lines[:40]))


class TestMicrographs(Case):
    def test_every_number(self):
        self.same_as_stored(micrographs(), "sem ")


class TestVolume(Case):
    def test_every_number(self):
        self.same_as_stored(volume(), "vem ")


if __name__ == "__main__":
    if sys.argv[1:] == ["--renew"]:
        sys.exit(fixed.renew(STORED, measure, TOLERANCE))
    unittest.main()
