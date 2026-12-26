# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_lifetime_references.py -- lifetime step (lmproc.qc.lifetime) and reference tables (lmproc.qc.references).

Covered
    * phasor of a mono-exponential, two-component unmixing (known fraction, zero residual), Hotelling prediction region,
      exact permutation test, Monte Carlo permutation test refused without flim.rng_seed;
    * single-pulse decay fit recovers a known lifetime (synthetic, Poisson noise); worker processes and the serial
      fall-back give the same values and leave no scratch folder;
    * configure() sets the constants; the synthetic reference table follows the configured rules; select_reference
      applies direct, substitute and none rules; worker constants survive a JSON round trip;
    * flim-flags refuses to run without --qc/--out-dir, and without flim.rng_seed for steps that need it;
    * shipped reference tables: columns, every numeric lifetime has a DOI, rows equal the records in the module, every
      cited DOI has a BibTeX entry; the builder stops offline when the source cache is missing and writes rows flagged
      'unverified' with --allow-unverified.
How to run (repository root)
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from lmproc.qc import lifetime as L  # noqa: E402
from lmproc.qc import references as R  # noqa: E402
from lmproc.qc.config import ConfigError, load_config  # noqa: E402

REFDIR = ROOT / "lmproc" / "qc" / "references"
RULES = {"label-A": {"mode": "direct", "exact": "FP-1", "label": "direct reference"},
         "label-B": {"mode": "substitute", "prefix": "dye-2 (parent", "label": "substitute reference"},
         "label-C": {"mode": "none", "context_prefix": "FP-3 (parent", "context_name": "context only"},
         "label-D": {"mode": "none"}}


def quiet(func, *a):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return func(*a)


class TestLifetimeMaths(unittest.TestCase):
    def setUp(self):
        cfg = load_config(None); cfg["flim"]["rng_seed"] = 3; cfg["flim"]["reference_rules"] = RULES
        L.configure(cfg)

    def test_phasor_and_unmixing(self):
        g, s = L.phasor_of_tau(1.0 / L.OMEGA)
        self.assertAlmostEqual(g, 0.5, places=12); self.assertAlmostEqual(s, 0.5, places=12)
        B = np.array([0.9, 0.2]); Rr = np.array(L.phasor_of_tau(3.0)); P = 0.7 * B + 0.3 * Rr
        u = L.unmix_two_component(P, B, Rr, np.diag([1e-4, 1e-4]), 7)
        self.assertAlmostEqual(u["f"], 0.3, places=12)
        self.assertLess(u["residual"], 1e-12)
        self.assertTrue(u["toward"] and u["residual_small"])

    def test_prediction_region_and_permutation(self):
        rng = np.random.default_rng(5)
        fp = np.mean([L.hotelling_prediction(x[-1], x[:-1])["p"] < L.ALPHA for x in rng.normal(size=(1500, 8, 2))])
        self.assertTrue(0.02 < fp < 0.09, fp)
        a = rng.normal(size=(5, 2)); b = rng.normal(size=(7, 2))
        r = L.permutation_test(a, b + 5.0)
        self.assertEqual(r["kind"], "exact"); self.assertLess(r["p"], 0.01)
        big = L.permutation_test(rng.normal(size=(12, 2)), rng.normal(size=(12, 2)))
        self.assertTrue(big["kind"].startswith("Monte Carlo"))
        L.RNG_SEED = None
        with self.assertRaises(RuntimeError):
            L.permutation_test(rng.normal(size=(12, 2)), rng.normal(size=(12, 2)))

    def test_single_pulse_fit(self):
        rng = np.random.default_rng(1)
        t = (np.arange(127) + 0.5) * L.BIN_NS
        d = rng.poisson(L.model_counts(t, np.array([10.0, 1.5, 7.96, 0.05, math.log(1e6), 2.5]), 1, 0)).astype(float)
        r = L.fit_two_pulse_channel(t, d, dict(fixed_nm=None, tunable_nm=920))
        self.assertEqual(r["p2_status"], "fitted")
        self.assertAlmostEqual(r["pA_tau_int"], 2.5, delta=0.05)

    def test_the_scratch_folder_of_the_fits(self):
        """In the temporary folder of the system. Up to 1.3.1 in the output folder, where a step that was killed left it."""
        t = (np.arange(127) + 0.5) * L.BIN_NS
        d = np.round(L.model_counts(t, np.array([10.0, 1.5, 7.96, 0.05, math.log(1e5), 2.5]), 1, 0))
        seen = []
        real = tempfile.TemporaryDirectory
        with real() as system, mock.patch.object(tempfile, "tempdir", system), mock.patch.object(
                tempfile, "TemporaryDirectory", side_effect=lambda *a, **k: seen.append(real(*a, **k)) or seen[-1]):
            workers = quiet(L.fit_all_decays, {("i", 1): (t, d, dict(fixed_nm=None, tunable_nm=920))})
            with mock.patch("subprocess.Popen", side_effect=OSError("refused")):
                serial = quiet(L.fit_all_decays, {("i", 1): (t, d, dict(fixed_nm=None, tunable_nm=920))})
            self.assertEqual([os.path.dirname(f.name) for f in seen], [system] * 2)
            self.assertEqual(os.listdir(system), [])
        self.assertEqual(json.dumps(workers, sort_keys=True), json.dumps(serial, sort_keys=True))
        self.assertAlmostEqual(serial[0]["pA_tau_int"], 2.5, delta=0.05)

    def test_configured_rules(self):
        self.assertEqual(L.RNG_SEED, 3)
        syn = L.synthetic_reference_table()
        self.assertEqual(list(syn.fluorophore), ["FP-1", "dye-2 (parent; SYNTHETIC TEST ROW)", "FP-3 (parent; SYNTHETIC TEST ROW)",
                                                 "label-D (no reference; SYNTHETIC TEST ROW)"])
        ref = L.load_reference(syn)
        self.assertEqual(L.select_reference("label-A", ref)["mode"], "direct")
        self.assertEqual(len(L.select_reference("label-B", ref)["rows"]), 1)
        c = L.select_reference("label-C", ref)
        self.assertEqual(c["mode"], "none"); self.assertIn("context only", c["context"])
        self.assertIn("no reference rule", L.select_reference("other", ref)["why"])
        k = json.loads(json.dumps(L.fit_constants()))
        L.TAU_BOUNDS = (0.0, 0.0); L.set_fit_constants(k)
        self.assertEqual(L.TAU_BOUNDS, (0.01, L.T_NS / 2.0))
        self.assertEqual(L.DELTA_SEED, {920: 7.96, 1100: 7.85})

    def test_command_line_requirements(self):
        with self.assertRaises(SystemExit):
            quiet(L.main, ["flags"])                                         # --qc and --out-dir missing
        d = tempfile.mkdtemp()
        with self.assertRaises(ConfigError):
            quiet(L.main, ["baseline", "--qc", d, "--out-dir", d])           # flim.rng_seed missing


class TestReferenceTables(unittest.TestCase):
    def read(self, name):
        return pd.read_csv(REFDIR / name, encoding="utf-8-sig", dtype=str).fillna("")

    def test_columns_and_doi(self):
        for name, cols in (("reference_lifetimes.csv", R.LIFE_COLS), ("autofluorescence_lifetimes.csv", R.LIFE_COLS),
                           ("reference_spectra.csv", R.SPEC_COLS)):
            t = self.read(name)
            self.assertEqual(list(t.columns), cols, name)
            num = pd.to_numeric(t["tau_ns"], errors="coerce") if "tau_ns" in t else pd.Series(np.nan, index=t.index)
            self.assertTrue(t.doi[num.notna()].str.startswith("10.").all(), name)        # every published value has a DOI
            self.assertTrue(t.doi[t.doi != ""].isin(R.SOURCES).all(), name)
            self.assertFalse((t.confidence == "unverified").any(), name)

    def test_rows_equal_records(self):
        fp = self.read("reference_lifetimes.csv"); au = self.read("autofluorescence_lifetimes.csv"); sp = self.read("reference_spectra.csv")
        self.assertEqual(list(fp.fluorophore), [r["fluorophore"] for r in R.LIFETIMES if r["table"] == "fp"])
        self.assertEqual(list(au.fluorophore), [r["fluorophore"] for r in R.LIFETIMES if r["table"] == "auto"])
        self.assertEqual(list(sp.fluorophore), [r["fluorophore"] for r in R.SPECTRA])
        num = pd.to_numeric(fp.tau_ns, errors="coerce")
        self.assertTrue(np.isclose(num.dropna().values, [r["tau"] for r in R.LIFETIMES if r["table"] == "fp" and r["tau"] is not None]).all())

    def test_bibtex_covers_cited_sources(self):
        bib = (REFDIR / "references.bib").read_text(encoding="utf-8").lower()
        for doi, s in R.SOURCES.items():
            if s["register"]:
                self.assertIn("doi={" + doi.lower() + "}", bib, doi)

    def test_offline_without_cache(self):
        d = tempfile.mkdtemp()
        with self.assertRaises(SystemExit) as e:
            quiet(R.main, ["--out", d])
        self.assertIn("anchors missing", str(e.exception))
        self.assertEqual(quiet(R.main, ["--out", d, "--allow-unverified"]), 0)
        t = pd.read_csv(os.path.join(d, "reference_lifetimes.csv"), encoding="utf-8-sig")
        self.assertTrue((t.confidence[t.doi.notna()] == "unverified").all())
        with self.assertRaises(SystemExit):
            quiet(R.main, ["--out", d, "--refresh-open-sources"])           # needs --online


if __name__ == "__main__":
    unittest.main()
