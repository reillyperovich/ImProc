# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""sessions.csv after a spreadsheet program has saved it (KNOWN_ISSUES 184): what a person confirmed is used although the date
has another form or semicolons part the cells; a date that can be two days, two contradicting rows and a table that is not
UTF-8 stop the run with a message that names the rows, before any file is read. Synthetic values only; no Java.

    python -m unittest discover -s tests/lmproc -p test_sessions_table.py -v      (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, REPO)
sys.path.insert(0, HERE)
from lmproc import catalog as cat  # noqa: E402
from lmproc import cli, tables  # noqa: E402
from test_catalog_rules import base_cfg, series_row  # noqa: E402


class TestDateOfACell(unittest.TestCase):
    def test_forms_with_one_reading(self):
        for text in ("2030-01-18", "2030-1-18", "2030/01/18", "2030.01.18", "20300118", "1/18/2030", "18/01/2030", "18.1.2030",
                     "18-01-2030", "18-Jan-2030", "18 January 2030", "2030-01-18 00:00:00", " 2030-01-18 "):
            self.assertEqual(tables.date_of_a_cell(text), ("2030-01-18", ["2030-01-18"]), text)
        self.assertEqual(tables.date_of_a_cell("5/5/2030")[0], "2030-05-05")
        self.assertEqual([tables.date_of_a_cell(x)[0] for x in ("nodate", "NODATE", "")], ["NODATE", "NODATE", ""])

    def test_two_readings_and_none(self):
        self.assertEqual(tables.date_of_a_cell("1/5/2030"), (None, ["2030-01-05", "2030-05-01"]))
        for text in ("1/5/30", "2030-13-01", "45296", "2030", "spring"):
            self.assertEqual(tables.date_of_a_cell(text), (None, []), text)


class TestSessionsTable(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.cfg = base_cfg(t.name)
        self.path = os.path.join(t.name, "sessions.csv")
        self.rows = pd.DataFrame([series_row(path="R/day1/a.lsm", rel="day1/a.lsm", session="day1", stem="a", ext=".lsm",
                                             acquisition_date="2021-11-18T20:00:00")])

    def catalogue(self):
        folder = cat.assign_dates_and_names(self.rows, self.cfg, all_sessions=["day1"]).out_folder[0]
        return folder, pd.read_csv(self.path, dtype=str, keep_default_na=False)

    def confirmed(self, date, **how):
        self.catalogue()
        t = pd.read_csv(self.path, dtype=str, keep_default_na=False)
        t["date"], t["organism_confirmed"], t["description_confirmed"] = date, "Ab", "root_tips"
        t.to_csv(self.path, index=False, **how)
        return t

    def test_the_confirmed_row_is_used(self):
        for date, how in (("2021-11-18", {}), ("11/18/2021", {}), ("18.11.2021", {"sep": ";"}), ("11/18/2021", {"sep": "\t"}),
                          ("2021/11/18", {"encoding": "utf-8-sig"})):
            with self.subTest(date=date, **how):
                self.confirmed(date, **how)
                for _ in range(2):
                    folder, t = self.catalogue()
                    self.assertEqual(folder, "2021_11_18_Ab_root_tips")
                    self.assertEqual((t.date.tolist(), t.status.tolist()), (["2021-11-18"], ["CONFIRMED"]))
                os.remove(self.path)

    def test_a_confirmed_row_that_fits_no_session_is_named(self):
        """Up to 1.4.0 it stayed in the table, and nothing said that the images do not get its names."""
        t = self.confirmed("2021-11-18")
        pd.concat([t.assign(session="815"), t.assign(session="old", organism_confirmed="", description_confirmed="")]).to_csv(self.path, index=False)
        for _ in range(2):                              # in every run, not only in the first one
            said = []
            folder = cat.assign_dates_and_names(self.rows, self.cfg, all_sessions=["day1"], log=lambda *x: said.append(" ".join(map(str, x)))).out_folder[0]
            self.assertNotIn("root_tips", folder)
            named = [x for x in said if "confirmed row(s) of sessions.csv are not used" in x]
            self.assertEqual((len(named), named[0][:19], "815 on 2021-11-18" in named[0], "old on" in named[0]), (1, "WARNING: 1 confirme", True, False))

    def test_the_time_of_an_lsm_is_the_clock_of_its_computer(self):
        """Not UTC: at every hour of the day, in every time zone, an image lies in the folder of the day that its microscope showed."""
        for zone in ("America/Vancouver", "America/New_York", "Europe/Berlin", "Asia/Tokyo", "UTC"):
            for hour in ("00:10:00", "04:30:00.250", "12:00:00", "23:50:00"):
                with self.subTest(zone=zone, hour=hour):
                    self.cfg["timezone"] = zone
                    s = cat.assign_dates_and_names(self.rows.assign(acquisition_date="2021-11-18T" + hour), self.cfg, all_sessions=["day1"])
                    self.assertEqual((str(s.acq_local_date[0]), s.out_folder[0][:10], s.acq_utc[0]), ("2021-11-18", "2021_11_18", ""))
                    self.assertEqual(s.date_source[0], "metadata(Zeiss Sample0Time, local)")
        self.cfg["timezone"] = "America/Vancouver"                                      # the other formats: UTC, as before
        s = cat.assign_dates_and_names(self.rows.assign(acquisition_date="2021-11-18T04:30:00", path="R/day1/a.lif", ext=".lif"), self.cfg,
                                       all_sessions=["day1"])
        self.assertEqual((str(s.acq_local_date[0]), s.date_source[0]), ("2021-11-17", "metadata"))

    def test_a_confirmed_row_for_the_day_after_or_before_is_explained(self):
        """The date of a Zeiss .lsm was 5 hours late and taken as UTC up to 1.4.0: what was confirmed for the wrong day is not lost without a word."""
        for date, said in (("2021-11-19", True), ("2021-11-17", True), ("2021-11-20", False), ("2021-11-16", False)):
            with self.subTest(date):
                self.catalogue()
                self.confirmed(date)
                said_ = []
                cat.assign_dates_and_names(self.rows, self.cfg, all_sessions=["day1"], log=said_.append)
                text = "".join(said_)
                self.assertIn("confirmed row(s) of sessions.csv are not used", text)
                self.assertEqual(f"day1: confirmed for {date}, now 2021-11-18" in text, said, text)
                self.assertEqual("copy organism_confirmed and description_confirmed into the row of the new date" in text, said, text)
                os.remove(self.path)

    def test_the_second_row_that_an_earlier_version_added_gives_way(self):
        t = self.confirmed("11/18/2021")
        t["in_current_catalogue"] = "False"
        second = t.assign(date="2021-11-18", organism_confirmed="", description_confirmed="", status="TODO: organism not confirmed by owner")
        for both in ([second, t], [t, second]):
            pd.concat(both).to_csv(self.path, index=False)
            folder, now = self.catalogue()
            self.assertEqual((folder, len(now), now.organism_confirmed[0]), ("2021_11_18_Ab_root_tips", 1, "Ab"))
        pd.concat([second.assign(organism_confirmed="Cd"), t]).to_csv(self.path, index=False)
        with self.assertRaisesRegex(tables.SessionsTableError, r"2 different confirmed rows for the session day1 on 2021-11-18 \(lines 2, 3\)"):
            tables.read_sessions(self.path)

    def test_a_date_that_was_put_right_by_hand_beside_the_second_row(self):
        t = self.confirmed("2021-11-18")
        second = t.assign(organism_confirmed="", description_confirmed="", status="TODO: organism not confirmed by owner")
        for both in ([second, t], [t, second], [t, t]):
            pd.concat(both).to_csv(self.path, index=False)
            folder, now = self.catalogue()
            self.assertEqual((folder, len(now), now.organism_confirmed[0]), ("2021_11_18_Ab_root_tips", 1, "Ab"))
        pd.concat([t, second.assign(organism_confirmed="Cd")]).to_csv(self.path, index=False)
        with self.assertRaisesRegex(tables.SessionsTableError, r"2 different confirmed rows .*\(lines 2, 3\)"):
            tables.read_sessions(self.path)

    def test_a_folder_that_is_named_as_a_date(self):
        said = []
        self.rows = pd.concat([self.rows.assign(session=x, path=f"R/{x}/a.lsm", rel=f"{x}/a.lsm") for x in ("2021-11-18", "2021_11_18", "007")],
                              ignore_index=True)

        def folders():
            said.clear()
            s = cat.assign_dates_and_names(self.rows, self.cfg, all_sessions=["2021-11-18", "2021_11_18", "007"], log=said.append)
            return dict(zip(s.session, s.out_folder))
        before = folders()
        self.assertEqual(said, [])
        t = pd.read_csv(self.path, dtype=str, keep_default_na=False)
        one = t[t.session == "2021-11-18"].assign(organism_confirmed="Ab", description_confirmed="leaf")
        others = t[t.session != "2021-11-18"]
        for cell, second in (("11/18/2021", []), ("18/11/2021", [t[t.session == "2021-11-18"]])):
            pd.concat([one.assign(session=cell, date=cell), others, *second]).to_csv(self.path, index=False)
            self.assertEqual(folders(), {**before, "2021-11-18": "2021_11_18_Ab_leaf"})
            self.assertIn(f"{cell} is 2021-11-18", "".join(said))
            self.assertEqual(sorted(pd.read_csv(self.path, dtype=str).session), sorted(before))
        # without a / it can be a folder that is not there today: named, not guessed
        for cell, name in (("18.11.2021", "2021-11-18"), ("7", "007")):
            pd.concat([one.assign(session=cell), others]).to_csv(self.path, index=False)
            self.assertEqual(folders(), before)
            self.assertIn("WARNING: sessions.csv has confirmed rows that belong to no folder", "".join(said))
            self.assertIn(f"{cell} on 2021-11-18 (the folder {name}?)", "".join(said))

    def test_what_cannot_be_read_is_named(self):
        self.confirmed("1/5/2030")
        with self.assertRaisesRegex(tables.SessionsTableError, r"line 2 \(session day1\): '1/5/2030' can be 2030-01-05 or 2030-05-01"):
            tables.read_sessions(self.path)
        with open(self.path, "wb") as fh:
            fh.write("session,date,description_confirmed\nday1,2021-11-18,caf\u00e9\n".encode("cp1252"))
        with self.assertRaisesRegex(tables.SessionsTableError, "CSV UTF-8"):
            tables.read_sessions(self.path)
        for text in ("", "session,day\nday1,2021-11-18\n"):
            with open(self.path, "w", encoding="utf8") as fh:
                fh.write(text)
            with self.assertRaisesRegex(tables.SessionsTableError, "columns session and date"):
                tables.read_sessions(self.path)

    def run_main(self):
        cfg = dict(self.cfg, sources=[os.path.join(self.cfg["config_dir"], "src")], output_root=os.path.join(self.cfg["config_dir"], "out"))
        config = os.path.join(self.cfg["config_dir"], "pipeline.yaml")
        with open(config, "w", encoding="utf8") as fh:
            yaml.safe_dump(cfg, fh)
        out = io.StringIO()
        with mock.patch("lmproc.bf.start_jvm"), mock.patch.object(cli, "collect_versions", return_value={"lmproc": "x"}), \
                mock.patch("lmproc.catalog.build_catalog", side_effect=RuntimeError("catalog began")) as began, contextlib.redirect_stdout(out):
            try:
                code = cli.main(["--config", config, "--steps", "catalog,convert"])
            except RuntimeError:
                code = None
        return code, began.called, out.getvalue()

    def test_the_run_stops_before_a_file_is_read(self):
        self.confirmed("1/5/2030")
        code, began, said = self.run_main()
        self.assertEqual((code, began), (1, False))
        self.assertIn("STOPPED: ", said)
        self.assertIn("'1/5/2030' can be 2030-01-05 or 2030-05-01", said)
        self.assertNotIn("Traceback", said)

    def test_the_run_says_what_it_read(self):
        self.confirmed("11/18/2021")
        code, began, said = self.run_main()
        self.assertTrue(began)
        self.assertIn("11/18/2021 is 2021-11-18 (day1)", said)


if __name__ == "__main__":
    unittest.main()
