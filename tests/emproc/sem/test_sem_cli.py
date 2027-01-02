# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/test_sem_cli.py -- command line and configuration of SEmProc.

Covered
    * `python -m emproc.sem --list-steps` and a full run in a separate interpreter from the
      repository root (exit 0); --version;
    * exit 2 for: no --config, unknown --steps name, empty --steps, missing configuration file,
      unknown top-level key, unknown section key, wrong value, placeholder anywhere, missing
      sources / work_dir, missing source folder, work_dir inside the repository, work_dir inside
      a source, source inside work_dir, unknown option;
    * the template config/emproc/sem/pipeline.example.yaml documents every key, holds only
      placeholders for data-specific values and is refused (exit 2) until they are replaced;
    * steps always run in the fixed order whatever order --steps names them in.
How to run (repository root)
    python -m unittest discover -s tests/emproc/sem -t tests/emproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import tempfile
import unittest
from pathlib import Path

import yaml

try:
    from . import _helpers as H
except ImportError:
    import _helpers as H  # type: ignore

from emproc.sem import __version__  # noqa: E402
from emproc.sem.cli import parse_steps  # noqa: E402
from emproc.sem.config import CHECKS, DEFAULTS, TOP_KEYS, ConfigError, load_config  # noqa: E402
from emproc.sem.steps import STEP_ORDER  # noqa: E402

synth = H.synth
TEMPLATE = H.ROOT / "config" / "emproc" / "sem" / "pipeline.example.yaml"


class TestCli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.src = cls.base / "src"
        synth.write_zeiss(cls.src / "a.tif")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def cfg(self, name="c.yaml", **data):
        d = {"sources": [str(self.src)], "work_dir": str(self.base / "work"), **data}
        p = self.base / name
        p.write_text(yaml.safe_dump(d), encoding="utf-8")
        return p

    def code(self, *args):
        return H.run_cli(list(args))

    def assert_refused(self, path, fragment, steps="catalog"):
        code, _o, err = self.code("--config", str(path), "--steps", steps)
        self.assertEqual(code, 2, err)
        self.assertIn(fragment, err)

    def test_subprocess_list_steps_and_run(self):
        r = H.run_subprocess(["--list-steps"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([ln.split()[0] for ln in r.stdout.strip().splitlines()], STEP_ORDER)
        r = H.run_subprocess(["--config", str(self.cfg("sub.yaml", work_dir=str(self.base / "wsub"))),
                              "--steps", "all"])
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertTrue((self.base / "wsub" / "report" / "summary.md").is_file())
        r = H.run_subprocess(["--version"])
        self.assertEqual((r.returncode, r.stdout.strip()), (0, f"emproc.sem {__version__}"))

    def test_command_line_errors(self):
        self.assertEqual(self.code()[0], 2)
        self.assertEqual(self.code("--bogus")[0], 2)
        self.assert_refused(self.cfg(), "unknown step(s) ['nonsense']", steps="catalog,nonsense")
        self.assert_refused(self.cfg(), "no step named", steps=",")
        self.assert_refused(self.base / "absent.yaml", "configuration file not found")

    def test_configuration_errors(self):
        self.assert_refused(self.cfg(extra_key=1), "unknown top-level key(s) ['extra_key']")
        self.assert_refused(self.cfg(render={"max_pix": 10}), "section 'render' has unknown key(s) ['max_pix']")
        self.assert_refused(self.cfg(databar={"method": "magic"}), "'databar.method' must be one of")
        self.assert_refused(self.cfg(render={"scale_bar_fraction": [0.3, 0.2]}), "render.scale_bar_fraction")
        self.assert_refused(self.cfg(catalog={"sidecar_encodings": ["latin-9"]}), "catalog.sidecar_encodings")
        self.assert_refused(self.cfg(convert={"write_original_metadata": "yes"}), "true or false")
        self.assert_refused(self.cfg(exclude_globs=["<pattern>"]), "placeholder")
        self.assert_refused(self.cfg(sources=["<data-root>"]), "placeholder")
        self.assert_refused(self.cfg(catalog={"on_calibration_mismatch_of": {"<path of a picture>": "pixel_size"}}), "placeholder")
        p = self.base / "nosrc.yaml"
        p.write_text(yaml.safe_dump({"work_dir": str(self.base / "w")}), encoding="utf-8")
        self.assert_refused(p, "missing required key 'sources'")
        self.assert_refused(self.cfg(sources=[str(self.base / "nowhere")]), "source folder not found")

    def test_work_dir_location_refused(self):
        self.assert_refused(self.cfg(work_dir=str(H.ROOT / "out")), "inside the code repository")
        self.assert_refused(self.cfg(work_dir=str(self.src / "out")), "overlap")
        inner = self.base / "work" / "inner"
        inner.mkdir(parents=True, exist_ok=True)
        self.assert_refused(self.cfg(sources=[str(inner)]), "overlap")

    def test_step_order_fixed(self):
        self.assertEqual(parse_steps("report,catalog"), ["catalog", "report"])
        self.assertEqual(parse_steps("all"), STEP_ORDER)
        with self.assertRaises(ValueError):
            parse_steps("catalog,render2")

    def test_template(self):
        data = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), TOP_KEYS)
        for sec, keys in CHECKS.items():
            self.assertEqual(set(data[sec] or {}), set(keys), sec)
            for k, v in (data[sec] or {}).items():
                self.assertEqual(v, DEFAULTS[sec][k], f"{sec}.{k} differs from the default")
        with self.assertRaises(ConfigError) as cm:
            load_config(TEMPLATE)
        self.assertIn("placeholder", str(cm.exception))
        code, _o, err = self.code("--config", str(TEMPLATE), "--steps", "all")
        self.assertEqual(code, 2)
        text = TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("<data-root>", text)
        self.assertIn("<work-dir>", text)


if __name__ == "__main__":
    unittest.main()
