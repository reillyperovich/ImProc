# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/lmproc/qc/test_schema_cli.py -- input-table validator, configuration loader and command line of lmproc.qc.

Covered
    * validate: the synthetic tables pass; each kind of error is reported with the table and column (missing file,
      missing column, repeated item id, unknown reference class, unknown control item, tier code, expected channel
      not in table 03, flim value, item of table 03 not in table 04); --steps limits the columns checked; exit codes;
    * configuration: defaults, merge, unknown key, required key, free mappings, example template parses and holds
      placeholders only for the required values;
    * command line: --list-steps, unknown step (exit 2), configuration error (exit 2), every step answers --help.
How to run (repository root)
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for _p in (str(ROOT), str(HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import qc_synth  # noqa: E402
from lmproc.qc import cli, schema  # noqa: E402
from lmproc.qc.config import DEFAULTS, ConfigError, load_config, require  # noqa: E402

TEMPLATE = ROOT / "config" / "lmproc" / "qc" / "qc.example.yaml"


def quiet(func, *a):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = func(*a)
    return rc, out.getvalue() + err.getvalue()


class TestValidator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.mkdtemp(prefix="lmproc_qc_schema_")
        cls.root, cls.qc0 = qc_synth.make_archive(cls.base)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.base, ignore_errors=True)

    def copy(self):
        d = tempfile.mkdtemp(dir=self.base)
        q = os.path.join(d, "qc"); shutil.copytree(self.qc0, q)
        return q

    def errors(self, qc, steps=None):
        return [(t, m) for lvl, t, m in schema.validate(qc, steps) if lvl == "ERROR"]

    def edit(self, qc, table, fn):
        p = os.path.join(qc, table); df = pd.read_csv(p); df = fn(df); df.to_csv(p, index=False)

    def test_synthetic_tables_pass(self):
        self.assertEqual(self.errors(self.qc0), [])
        rc, out = quiet(schema.main, ["--qc", self.qc0])
        self.assertEqual(rc, 0, out)

    def test_missing_file_and_column(self):
        qc = self.copy(); os.remove(os.path.join(qc, schema.T01))
        self.assertTrue(any(t == schema.T01 and "file missing" in m for t, m in self.errors(qc)))
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: d.drop(columns=["control_items"]))
        e = self.errors(qc)
        self.assertTrue(any(t == schema.T04 and "control_items" in m for t, m in e), e)
        self.assertEqual(self.errors(qc, ["avg-thumbnails"]), [])     # a step that does not read the column

    def test_repeated_id_and_unknown_items(self):
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: pd.concat([d, d.iloc[[0]]]))
        self.assertTrue(any("not unique" in m for _, m in self.errors(qc)))
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: d.assign(control_items=d.control_items.where(d.control_items.isna(), "IT-01;IT-99")))
        self.assertTrue(any("unknown item" in m and "IT-99" in m for _, m in self.errors(qc)))
        qc = self.copy(); self.edit(qc, schema.T03, lambda d: pd.concat([d, d.iloc[[0]].assign(item_id="IT-77")]))
        self.assertTrue(any(t == schema.T03 and "IT-77" in m for t, m in self.errors(qc)))

    def test_vocabulary_tiers_channels_flim(self):
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: d.assign(reference_class=d.reference_class.where(d.reference_class.isna(), "my controls")))
        self.assertTrue(any("my controls" in m for _, m in self.errors(qc)))
        cfg = load_config(None); cfg["vocabulary"]["reference_classes"] = ["my controls"]
        self.assertFalse(any("my controls" in m for lvl, _, m in schema.validate(qc, None, cfg) if lvl == "ERROR"))
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: d.assign(control_tier=d.control_tier.where(d.control_tier.isna(), "Z unknown")))
        self.assertTrue(any("tier code" in m for _, m in self.errors(qc)))
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: d.assign(expected_channels=d.expected_channels.where(d.expected_channels.isna(), "5")))
        self.assertTrue(any("expected_channels" in m for _, m in self.errors(qc)))
        qc = self.copy(); self.edit(qc, schema.T04, lambda d: d.assign(flim="yes"))
        self.assertTrue(any("column flim" in m for _, m in self.errors(qc)))
        rc, out = quiet(schema.main, ["--qc", qc])
        self.assertEqual(rc, 1)

    def test_every_column_is_documented(self):
        doc = (ROOT / "docs" / "lmproc" / "qc" / "INPUT_SCHEMA.md").read_text(encoding="utf-8")
        for name, spec in schema.TABLES.items():
            self.assertIn(name, doc)
            for c, _, _ in spec["columns"]:
                self.assertIn(f"`{c}`", doc, f"{name}: {c}")


class TestConfig(unittest.TestCase):
    def test_defaults_and_merge(self):
        c = load_config(None)
        self.assertEqual(c, DEFAULTS)
        d = tempfile.mkdtemp(); p = os.path.join(d, "c.yaml")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("review: {seed_round1: 5}\nflim: {delta_seed_ns: {800: 7.0}, reference_rules: {t1: {mode: none}}}\n")
        c = load_config(p)
        self.assertEqual(c["review"]["seed_round1"], 5)
        self.assertEqual(c["review"]["round1_n_references"], 30)          # untouched default
        self.assertEqual(c["flim"]["delta_seed_ns"], {920: 7.96, 1100: 7.85, 800: 7.0})
        self.assertEqual(require(c, "review.seed_round1"), 5)
        with self.assertRaises(ConfigError):
            require(c, "review.seed_round2")

    def test_unknown_key_and_bad_file(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "c.yaml")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("review: {seed_rnd1: 5}\n")
        with self.assertRaises(ConfigError) as e:
            load_config(p)
        self.assertIn("review.seed_rnd1", str(e.exception))
        with self.assertRaises(ConfigError):
            load_config(os.path.join(d, "missing.yaml"))

    def test_example_template(self):
        import yaml
        data = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
        c = load_config(str(TEMPLATE))                                   # parses and has no unknown key
        for sec, keys in DEFAULTS.items():
            self.assertIn(sec, data, sec)
            for k in keys:
                self.assertIn(k, data[sec], f"{sec}.{k} not documented in the template")
        for k in ("review.seed_round1", "review.seed_round2", "flim.rng_seed", "averages.seed"):
            with self.assertRaises(ConfigError):                         # placeholders: refused until filled in
                require(c, k)


class TestCommandLine(unittest.TestCase):
    def test_list_and_unknown_step(self):
        rc, out = quiet(cli.main, ["--list-steps"])
        self.assertEqual(rc, 0)
        for s in cli.STEPS:
            self.assertIn(s, out)
        self.assertEqual(quiet(cli.main, ["no-such-step"])[0], 2)
        self.assertEqual(quiet(cli.main, [])[0], 2)

    def test_configuration_error_gives_exit_code_2(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "c.yaml")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("averages: {sed: 1}\n")
        rc, out = quiet(cli.main, ["intensity-flags", "--qc", d, "--config", p])
        self.assertEqual(rc, 2)
        self.assertIn("averages.sed", out)

    def test_every_step_has_help(self):
        for s in cli.STEPS:
            with self.assertRaises(SystemExit) as e:
                quiet(cli.main, [s, "--help"])
            self.assertEqual(e.exception.code, 0, s)


if __name__ == "__main__":
    unittest.main()
