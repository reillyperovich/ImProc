# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_cli.py -- the command line end to end on synthetic inputs, and the
configuration loader.

Covered
    * `python -m emproc.vem --config ... --steps <all ten steps>` in a separate process: every step
      ok except mrc, which fails on the deliberately truncated volume (exit code 1), every expected
      table written under work_dir, the input folder left untouched;
    * the same in this process with --steps all;
    * under --steps all a step whose configuration section is absent is SKIPPED (exit code 0,
      message, no folder);
    * a failing step gives exit code 1 while the other steps still run;
    * --session / --tag overrides; --list-steps;
    * configuration errors (missing file, missing key, unknown key or section, template
      placeholder, work_dir inside the repository, missing session) give exit code 2 and a
      message that names the key;
    * the template config/emproc/vem/pipeline.example.yaml parses, documents every known key and is refused
      until its placeholders are replaced.

How to run (repository root)
    python -m unittest discover -s tests/emproc/vem -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc import __version__
from emproc.vem import cli  # noqa: E402
from emproc.vem.config import STEP_KEYS, SESSION_KEYS, Config, ConfigError, load_config, tag_from_path  # noqa: E402
from emproc.vem.steps import STEP_ORDER  # noqa: E402

TEMPLATE = ROOT / "config" / "emproc" / "vem" / "pipeline.example.yaml"
ALL_STEPS_CLI = "inventory,mrc,truez,session-index,session-read,export-compare,morpho,traced,versions,mesh"
EXPECTED_OUTPUTS = {
    "inventory": ["inventory.csv", "inventory_errors.csv", "inventory_summary.csv"],
    "mrc": ["mrc_headers.csv"],
    "truez": ["z_interpolation_summary.csv", "noise_vs_blend.csv", "noise_regimes.csv"],
    "session_index": ["session_index_classes.csv", "session_index_objects.csv"],
    "session_read": ["session_objects_synthetic.csv", "reader_validation_synthetic.csv"],
    "export_compare": ["reader_vs_export_dragonfly_export.csv"],
    "morpho": ["morphometrics.csv", "morphometrics_comparison.csv"],
    "traced": ["traced_slices.csv", "traced_slices_summary.csv", "traced_slices_detector_validation.csv"],
    "versions": ["session_history.csv"],
    "mesh": ["mesh_vs_voxels.csv"],
}


def run_cli(args) -> tuple[int, str]:
    """Run the command line in this process; return (exit code, captured console text)."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = cli.main([str(a) for a in args])
    return code, buf.getvalue()


def snapshot(folder: Path) -> dict:
    """Relative path -> (size, modification time) of every file under a folder."""
    return {str(p.relative_to(folder)): (p.stat().st_size, p.stat().st_mtime_ns) for p in sorted(folder.rglob("*")) if p.is_file()}


class CliTestCase(unittest.TestCase):
    """Shared synthetic data folder and a helper that writes configurations for it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name)
        cls.dataset = synth.write_dataset(cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def config(self, name: str, mutate=None, drop=(), export=False) -> tuple[Path, Path]:
        """Write a configuration for the synthetic data; return (config path, work_dir)."""
        work = self.base / f"work_{name}"
        cfg = synth.config_dict(self.dataset, work, export=export)
        for section in drop:
            cfg.pop(section)
        if mutate:
            mutate(cfg)
        path = self.base / f"config_{name}.yaml"
        path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
        return path, work


class EndToEndTests(CliTestCase):
    """The command line run as a user runs it, on the synthetic data folder."""

    def test_all_steps_in_a_separate_process(self):
        """`python -m emproc.vem` exactly as a user runs it, with the full step list."""
        config, work = self.config("subprocess", export=True)
        before = snapshot(self.dataset["data"])
        before_base = {p.name for p in self.base.iterdir()}
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        done = subprocess.run([sys.executable, "-m", "emproc.vem", "--config", str(config), "--steps", ALL_STEPS_CLI],
                              capture_output=True, text=True, cwd=str(ROOT), env=env)
        console = done.stdout + done.stderr
        # the data folder holds truncated.mrc on purpose, so mrc fails and the run's exit code is 1
        self.assertEqual(done.returncode, 1, console[-3000:])
        # and the export folder holds files of the reader itself, which verify nothing
        end = {"mrc": "FAILED", "export-compare": "NOT VERIFIED"}
        self.assertIn("summary: " + ", ".join(f"{s} {end.get(s, 'ok')}" for s in ALL_STEPS_CLI.split(",")), console)
        for step, files in EXPECTED_OUTPUTS.items():
            for name in files:
                self.assertTrue((work / step / name).is_file(), f"{step}/{name} missing")
        self.assertEqual(sorted(p.name for p in work.iterdir()), sorted(EXPECTED_OUTPUTS))    # one folder per step, no more
        self.assertEqual(sorted(p.name for p in self.base.iterdir() if p.name not in before_base), [work.name])   # nothing written elsewhere
        self.assertTrue((work / "session_read" / "export_synthetic" / "export_manifest.csv").is_file())
        self.assertEqual(snapshot(self.dataset["data"]), before)                              # inputs untouched
        checks = pd.read_csv(work / "session_read" / "reader_validation_synthetic.csv")
        self.assertTrue(checks[checks.kind == "hard"].passed.all())
        compared = pd.read_csv(work / "export_compare" / "reader_vs_export_dragonfly_export.csv")
        self.assertEqual(set(compared.result), {"written by this reader (not compared)", "not in the export (not compared)"})

    def test_all_steps_in_this_process(self):
        config, work = self.config("inprocess")
        code, console = run_cli(["--config", config, "--steps", "all"])
        # without an export folder the comparison step compared nothing: NOT VERIFIED, exit code 1;
        # mrc fails on the deliberately truncated volume of the data folder
        self.assertEqual(code, 1, console[-3000:])
        self.assertEqual(console.count("--- step"), len(STEP_ORDER))
        self.assertEqual(console.count("--- step mrc: FAILED"), 1)
        self.assertEqual(console.count("FAILED;"), 1)           # no other step failed
        self.assertIn("NOTHING COMPARED", console)
        self.assertIn("export-compare NOT VERIFIED", console)
        expected = ", ".join(f"{s} {'FAILED' if s == 'mrc' else 'ok'}" for s in ALL_STEPS_CLI.split(",")[:5])
        self.assertIn("summary: " + expected, console)
        self.assertFalse((work / "export_compare").exists())
        for step in set(EXPECTED_OUTPUTS) - {"export_compare"}:
            for name in EXPECTED_OUTPUTS[step]:
                self.assertTrue((work / step / name).is_file(), f"{step}/{name} missing")

    def test_older_session_format_is_one_line_not_a_traceback(self):
        """A file that is no session, or a damaged one of the older format ORSZ, gives one clear line and a failed step, not a Python
        traceback. (Whole ORSZ and ORSD files are read since 1.5: test_older_sessions.py.)"""
        config, work = self.config("orsz")
        orsz = self.dataset["data"] / "session_other_format.ORSSession"
        other = work.parent / "other.ORSSession"
        other.write_bytes(b"ABCD" + b"\0" * 40)
        for file, words in ((orsz, "error: " + str(orsz) + ": the header of this ORSZ container"), (other, "error: not a CAIFZ container")):
            with self.subTest(file=file.name):
                code, console = run_cli(["--config", config, "--steps", "session-index", "--session", file, "--tag", file.stem])
                self.assertEqual(code, 1, console)
                self.assertNotIn("Traceback", console)
                self.assertIn(words, console)
                self.assertIn("summary: session-index FAILED", console)

    def test_step_with_missing_section_is_skipped(self):
        # export_compare is dropped too: with it present but no export to compare, the step is
        # NOT VERIFIED and the run's exit code is 1 (test_all_steps_in_this_process covers that)
        # mrc is dropped as well: it fails on the deliberately truncated volume of the data folder
        config, work = self.config("skip", drop=("traced", "mesh", "truez", "export_compare", "mrc"))
        code, console = run_cli(["--config", config, "--steps", "all"])
        self.assertEqual(code, 0, console[-3000:])
        for step in ("traced", "mesh", "truez", "mrc"):
            self.assertIn(f"step {step}: SKIPPED (the configuration has no '{step}' section)", console)
            self.assertFalse((work / step).exists())
        self.assertIn("step export-compare: SKIPPED (the configuration has no 'export_compare' section)", console)
        self.assertNotIn("NOT VERIFIED", console)
        self.assertIn("traced skipped", console)
        self.assertIn("morpho ok", console)
        self.assertTrue((work / "morpho" / "morphometrics.csv").is_file())

    def test_only_requested_steps_run_in_the_given_order(self):
        config, work = self.config("subset")
        code, console = run_cli(["--config", config, "--steps", "versions, session_index"])    # underscores accepted
        self.assertEqual(code, 0, console)
        self.assertEqual(sorted(p.name for p in work.iterdir()), ["session_index", "versions"])
        self.assertLess(console.index("=== step versions"), console.index("=== step session-index"))

    def test_failing_step_gives_exit_code_1_and_the_rest_still_runs(self):
        bad = synth.write_session(self.base / "overlap.ORSSession", corrupt="overlap")
        config, work = self.config("failing")
        code, console = run_cli(["--config", config, "--steps", "session-read,session-index", "--session", bad["path"]])
        self.assertEqual(code, 1, console)
        self.assertIn("session-read FAILED, session-index ok", console)
        self.assertTrue((work / "session_read" / "reader_validation_overlap.csv").is_file())  # tag from the file name
        self.assertTrue((work / "session_index" / "session_index_classes_overlap.csv").is_file())       # since 1.4.1 with the tag

    def test_exception_in_a_step_is_reported_as_failure(self):
        config, _work = self.config("exception", mutate=lambda c: c["mesh"].update(label_name="absent"))
        code, console = run_cli(["--config", config, "--steps", "mesh,versions"])
        self.assertEqual(code, 1)
        self.assertIn("no label named 'absent'", console)
        self.assertIn("mesh FAILED, versions ok", console)

    def test_session_and_tag_overrides(self):
        other = self.base / "another name.ORSSession"
        other.write_bytes(Path(self.dataset["session"]["path"]).read_bytes())
        config, work = self.config("override")
        code, console = run_cli(["--config", config, "--steps", "session-read", "--session", other, "--tag", "second"])
        self.assertEqual(code, 0, console)
        self.assertTrue((work / "session_read" / "session_objects_second.csv").is_file())
        code, console = run_cli(["--config", config, "--steps", "session-read", "--session", other])
        self.assertEqual(code, 0, console)
        self.assertTrue((work / "session_read" / "session_objects_another_name.csv").is_file())

    def test_list_steps(self):
        code, console = run_cli(["--list-steps"])
        self.assertEqual(code, 0)
        listed = [line.split()[0] for line in console.strip().splitlines()]
        self.assertEqual(listed, ALL_STEPS_CLI.split(","))
        self.assertTrue(all(len(line.split(None, 1)) == 2 for line in console.strip().splitlines()))   # each has a description


class CommandLineErrorTests(CliTestCase):
    """Wrong command lines and configurations: exit code 2 and a message naming the problem."""

    def assert_config_error(self, args, *fragments):
        code, console = run_cli(args)
        self.assertEqual(code, 2, console)
        for fragment in fragments:
            self.assertIn(fragment, console)

    def test_no_config(self):
        self.assert_config_error([], "--config is required")

    def test_missing_config_file(self):
        self.assert_config_error(["--config", self.base / "absent.yaml"], "configuration file not found")

    def test_unknown_step(self):
        config, _ = self.config("unknown_step")
        self.assert_config_error(["--config", config, "--steps", "inventory,polish"], "unknown step(s) ['polish']", "session-index")

    def test_missing_required_key_names_section_and_key(self):
        config, work = self.config("missing_key", mutate=lambda c: c["morpho"].pop("max_objects"))
        self.assert_config_error(["--config", config, "--steps", "inventory,morpho"],
                                 "section 'morpho' is missing the required key 'max_objects'")
        self.assertFalse(work.exists())                     # nothing ran: problems are reported before the first step

    def test_wrong_type(self):
        config, _ = self.config("wrong_type", mutate=lambda c: c["inventory"].update(roots="one folder"))
        self.assert_config_error(["--config", config, "--steps", "inventory"], "'inventory.roots' must be a list with at least one folder")
        config, _ = self.config("empty_roots", mutate=lambda c: c["versions"].update(roots=[]))
        self.assert_config_error(["--config", config, "--steps", "versions"], "'versions.roots' must be a list with at least one folder")
        config, _ = self.config("yaml_tag", mutate=lambda c: c["session"].update(tag="5/12"))
        self.assert_config_error(["--config", config, "--steps", "session-read"], "'session.tag' '5/12' cannot be a part of a file name")
        config, _ = self.config("yaml_tag2", mutate=lambda c: c["export_compare"].update(tag="a:b"))
        self.assert_config_error(["--config", config, "--steps", "export-compare"], "'export_compare.tag' 'a:b' cannot be a part")
        config, _ = self.config("long_tag")
        self.assert_config_error(["--config", config, "--steps", "session-read", "--tag", "x" * 101], "--tag is longer than 100 characters")
        config, _ = self.config("wrong_type2", mutate=lambda c: c["traced"].update(rim_yes="high"))
        self.assert_config_error(["--config", config, "--steps", "traced"], "'traced.rim_yes' must be a number")

    def test_unknown_key_and_unknown_section(self):
        config, _ = self.config("unknown_key", mutate=lambda c: c["traced"].update(rim_maybe=0.3))
        self.assert_config_error(["--config", config], "section 'traced' has unknown key(s) ['rim_maybe']")
        config, _ = self.config("unknown_section", mutate=lambda c: c.update(sesion_read={}))
        self.assert_config_error(["--config", config], "unknown top-level key(s) ['sesion_read']")

    def test_placeholder_value_is_refused(self):
        config, _ = self.config("placeholder", mutate=lambda c: c["mesh"].update(stl="<path to a binary .stl exported from Dragonfly>"))
        self.assert_config_error(["--config", config, "--steps", "mesh"], "'mesh.stl' still holds a template placeholder")
        config, _ = self.config("placeholder_name", mutate=lambda c: c["morpho"].update(compare_roi_to_label={"<title of an ROI>": "class_b"}))
        self.assert_config_error(["--config", config, "--steps", "morpho"], "'morpho.compare_roi_to_label' still holds a template placeholder")

    def test_missing_session_section(self):
        config, _ = self.config("no_session", drop=("session",))
        self.assert_config_error(["--config", config, "--steps", "session-index"], "needs the section 'session'", "--session")
        # with --session on the command line the same configuration is complete
        code, console = run_cli(["--config", config, "--steps", "session-index", "--session", self.dataset["session"]["path"]])
        self.assertEqual(code, 0, console)

    def test_work_dir_inside_the_repository_is_refused(self):
        config, _ = self.config("inside", mutate=lambda c: c.update(work_dir=str(ROOT / "results")))
        self.assert_config_error(["--config", config], "inside the code repository")
        self.assertFalse((ROOT / "results").exists())

    def test_empty_and_malformed_files(self):
        empty = self.base / "empty.yaml"
        empty.write_text("", encoding="utf-8")
        self.assert_config_error(["--config", empty], "is empty")
        broken = self.base / "broken.yaml"
        broken.write_text("work_dir: [unclosed\n", encoding="utf-8")
        self.assert_config_error(["--config", broken], "not valid YAML")
        listing = self.base / "list.yaml"
        listing.write_text("- a\n- b\n", encoding="utf-8")
        self.assert_config_error(["--config", listing], "must hold a YAML mapping")


class TemplateAndConfigTests(unittest.TestCase):
    """The configuration template and the Config accessors."""

    def test_template_parses_and_names_every_section(self):
        data = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"work_dir", "session", *STEP_ORDER})
        self.assertEqual(set(STEP_KEYS), set(STEP_ORDER))

    def test_template_documents_every_key(self):
        text = TEMPLATE.read_text(encoding="utf-8")
        for section, keys in [("session", SESSION_KEYS), *STEP_KEYS.items()]:
            for key in {**keys["required"], **keys["optional"]}:
                self.assertRegex(text, rf"(?m)^\s*(# )?{key}:", f"{section}.{key} is not in the template")
        data = yaml.safe_load(text)
        for section, keys in STEP_KEYS.items():
            for key in keys["required"]:
                self.assertIn(key, data[section], f"{section}.{key} must be an active key of the template")

    def test_template_is_refused_until_filled_in(self):
        with self.assertRaisesRegex(ConfigError, "'work_dir' must be a folder path"):
            load_config(TEMPLATE)
        with tempfile.TemporaryDirectory() as tmp:
            data = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
            data["work_dir"] = str(Path(tmp) / "work")
            cfg = Config(data)                                  # layout is valid ...
            for step in STEP_ORDER:
                if STEP_KEYS[step]["required"] or STEP_KEYS[step]["session"]:
                    with self.assertRaisesRegex(ConfigError, "placeholder"):   # ... but every step refuses to start
                        cfg.check_step(step)

    def test_accessors(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config({"work_dir": str(Path(tmp) / "w"), "session": {"path": "a/b/My session-1.ORSSession"},
                          "mrc": None, "truez": {"mrc": "m", "interpolation_xml": "x"}})
            self.assertTrue(cfg.has("mrc"))
            self.assertEqual(cfg.section("mrc"), {})            # `mrc:` with nothing after it is an empty section
            self.assertFalse(cfg.has("mesh"))
            self.assertEqual(cfg.get("truez", "margin_px", 40), 40)
            self.assertEqual(cfg.require("truez", "mrc"), "m")
            with self.assertRaisesRegex(ConfigError, "missing the required key 'stl'"):
                Config({"work_dir": str(Path(tmp) / "w"), "mesh": {}}).require("mesh", "stl")
            with self.assertRaisesRegex(ConfigError, "missing section 'mesh'"):
                cfg.section("mesh")
            self.assertEqual(cfg.session_tag, "My_session_1")   # derived from the file name
            out = cfg.out_dir("mrc")
            self.assertEqual(out, Path(tmp) / "w" / "mrc")
            self.assertTrue(out.is_dir())
            over = Config(dict(cfg.data, session={"path": "p", "tag": "configured"}), session="q/other.ORSSession")
            self.assertEqual((over.session_path, over.session_tag), ("q/other.ORSSession", "other"))
            self.assertEqual(Config(dict(cfg.data, session={"path": "p", "tag": "configured"})).session_tag, "configured")

    def test_tag_from_path(self):
        self.assertEqual(tag_from_path("x/a b&c.ORSSession"), "a_b_c")
        long = "a" * 30 + "-" + "b" * 30
        tag = tag_from_path(long + ".ORSSession")
        self.assertEqual(len(tag), 22 + 2 + 24)
        self.assertTrue(tag.startswith("a" * 22 + "__"))

    def test_version(self):
        # Checked as a shape, not a literal, so a release bump does not need a test edit.
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+")


if __name__ == "__main__":
    unittest.main()
