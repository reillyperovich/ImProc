# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""sessions.csv after a spreadsheet program has saved it (KNOWN_ISSUES 184): what a person confirmed is used although the date
has another form or semicolons part the cells; a date that can be two days, two contradicting rows and a table that is not
UTF-8 stop the run with a message that names the rows, before any file is read. And the table of 1.4.0 or earlier with Zeiss
.lsm images, whose day is another one now (KNOWN_ISSUES 164): the confirmed names go with the images. Synthetic values only; no Java.

    python -m unittest discover -s tests/lmproc -p test_sessions_table.py -v      (repository root)
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import json
import os
import struct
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
from lmproc import cli, lsm_names, tables  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import naming as nm  # noqa: E402
from lmproc.lsm_names import Carried  # noqa: E402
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

    def test_images_named_after_the_folder_of_another_day_are_told(self):
        """KNOWN_ISSUES 473: the later day of a time course gets the name of the one folder that is named for this day, as before, and a WARNING names both."""
        def row(session, name, day):
            return series_row(path=f"R/{session}/{name}.lsm", rel=f"{session}/{name}.lsm", session=session, stem=name, ext=".lsm", acquisition_date=f"{day}T20:00:00")
        rows = [row("2021_11_18_growth", "day0", "2021-11-18"), row("2021_11_18_growth", "day2", "2021-11-20"), row("2021_11_18_growth", "day2b", "2021-11-20"),
                row("2021_11_20_treatment", "x", "2021-11-20"), row("2021_11_18_growth", "day9", "2021-11-27"), row("maps", "m", "2021-11-20")]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            s = cat.assign_dates_and_names(pd.DataFrame(rows), self.cfg, all_sessions=sorted({r["session"] for r in rows}))
        told = [line for line in out.getvalue().splitlines() if "filed under the name of another folder" in line]
        self.assertEqual(s.out_folder.tolist(), ["2021_11_18_Xx_growth", "2021_11_20_Xx_treatment", "2021_11_20_Xx_treatment", "2021_11_20_Xx_treatment", "2021_11_27_Xx_growth", "2021_11_20_Xx_maps"])
        self.assertEqual(len(told), 1, out.getvalue())                      # nothing for an image in its own folder, without a folder for its day, or in a folder without a date
        for text in ("WARNING: 2 image(s) in the folder '2021_11_18_growth' were recorded on 2021-11-20", "'2021_11_20_treatment'", ": 2021_11_18_growth/day2.lsm, 2021_11_18_growth/day2b.lsm."):
            self.assertIn(text, told[0])

    def test_latin_letters_with_marks_stay_in_names(self):
        """KNOWN_ISSUES 587: Gr\u00f6\u00dfe became Gr_e, and L\u00e9a became L_a."""
        for name, made in (("Gr\u00f6\u00dfe", "Groesse"), ("Gro\u0308\u00dfe", "Groesse"), ("\u00dcbersicht \u00c4", "Uebersicht_Ae"), ("L\u00e9a caf\u00e9 na\u00efve", "Lea_cafe_naive"),
                           ("\u00c5rhus S\u00f8ren", "Aarhus_Soeren"), ("\u0141\u00f3d\u017a", "Lodz"), ("10 \u00b5M \u0394atg5", "10_M_atg5"), ("\u5bfe\u7167", ""), ("a-b+c_1.2", "a-b+c_1.2")):
            self.assertEqual(nm.safe(name), made, name)
        v = nm.vocabulary({"naming": {"organisms": {"Mm": ["M\u00e4use", "Bl\u00fcte"]}, "description_keep_tokens": ["Bl\u00fcte"]}})
        self.assertEqual(nm.propose_organism("2021_11_18 M\u00e4use Bl\u00fcte", v)[0], "Mm")
        self.assertEqual(nm.propose_description("2021_11_18 M\u00e4use Bl\u00fcte", "Mm", v), "Bluete")
        # two names that are one now still get two output names
        rows = pd.DataFrame([series_row(path=f"R/a/{f}.lsm", rel=f"a/{f}.lsm", stem=f, ext=".lsm", session="a", series=0) for f in ("Gr\u00f6\u00dfe", "Groesse")])
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "work"))
            made = cat.assign_dates_and_names(rows, dict(base_cfg(td), work_dir=os.path.join(td, "work"), undated={"action": "convert"}), all_sessions=["a"])
        self.assertEqual(made.out_base.str.lower().nunique(), 2, made.out_base.tolist())

    def test_names_that_lose_a_sign_are_told(self):
        """KNOWN_ISSUES 581: the control -Auxin got the name of the treatment, Auxin, without a word."""
        self.assertEqual([sorted(nm.lost_signs(x)) for x in ("-Auxin", "GFP-", "10 \u00b5M", "10 \u03bcM", "\u0394atg5", "x \u2212", "\u5bfe\u7167 1", "20 \u00b0C")],
                         [["-"], ["-"], ["\u00b5"], ["\u03bc"], ["\u0394"], ["\u2212"], ["\u5bfe", "\u7167"], ["\u00b0"]])
        for same in ("+Auxin", "day-2 a", "M\u00fcller caf\u00e9", "a (1) [2] #3", "2021_11_18", "a\u2013b", ""):
            self.assertEqual(nm.lost_signs(same), set(), same)
        self.assertEqual([nm.marks(x, "-") for x in ("-Auxin", "WT_-Auxin", "WT (-)", "GFP- 2", "2020-11-04 pH-7", "a - b", "x--y")], [1, 1, 1, 1, 0, 0, 0])
        rows = [dict(rel=f"{d}/Image1{e}", series=0, ext=e, path=f"R/{d}/Image1{e}", name=n, action=a, out_folder="F", out_base="B")
                for d, e, n, a in (("+Auxin", ".lsm", "x", "convert"), ("-Auxin", ".lsm", "x", "convert"), ("a", ".lif", "\u0394 1", "convert"), ("-c", ".czi", "x", "skip:duplicate-series"))]
        said = []
        cat.say_lost_signs(pd.DataFrame(rows), said.append)
        self.assertEqual(len(said), 1)
        self.assertIn("WARNING: 3 image(s) have signs", said[0])
        self.assertIn("R/-Auxin/Image1.lsm -> F/B (without -)", said[0])
        self.assertIn("R/+Auxin/Image1.lsm -> F/B (without +)", said[0])
        kept = dict(rows[0], out_folder="2021_01_01_Ab_x", out_base="+Auxin__Image1")
        long = dict(rows[0], rel="a/" + "b" * 60 + " mock.lsm", out_base="b" * 60)
        lif = dict(rows[2], rel="a/x.lif", name="\u00b2-tub")                                       # how Bio-Formats spells a beta
        for row, lost in ((long, "without its end 'bbbbbbbbbb_mock'"), (lif, "image '\u00b2-tub' -> F/B (without \u00b2)")):
            more = []
            cat.say_lost_signs(pd.DataFrame([row]), more.append)
            self.assertIn(lost, more[0])
        cat.say_lost_signs(pd.DataFrame([kept]), said.append)
        cat.say_lost_signs(pd.DataFrame(), said.append)
        self.assertEqual(len(said), 1)

    def test_an_excluded_folder_in_another_spelling(self):
        """KNOWN_ISSUES 580: with sources on a drive letter, an exclude path with the name of the share excluded nothing."""
        real = lambda p: os.path.normpath(p).replace(os.sep, "/").replace("Z:", "//pc/share")
        with mock.patch.object(dd.os.path, "realpath", real):
            paths, outside = dd.as_in_sources(["//pc/share/raw/old", "Z:/raw/x", "//pc/other", "", None], ["Z:/raw"])
        self.assertEqual([p.replace(os.sep, "/") for p in paths], ["//pc/share/raw/old", "Z:/raw/old", "Z:/raw/x", "//pc/other"])
        self.assertEqual(outside, ["//pc/other"])
        self.assertEqual(dd.as_in_sources(None, ["Z:/raw"]), ([], []))
        link = lambda p: os.path.normpath(p).replace(os.sep, "/").replace("Z:/lab/link", "Z:/archive")
        with mock.patch.object(dd.os.path, "realpath", link):             # a link inside one source, whose target is another source, which stays
            self.assertEqual(dd.as_in_sources(["Z:/lab/link"], ["Z:/lab", "Z:/archive"]), (["Z:/lab/link"], []))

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
        # what a person wrote into a column of their own goes into the row that stays, and remarks below the table stay
        below = [t.assign(**dict.fromkeys(t.columns, "")).assign(notes=x, organism_confirmed=x[:7]) for x in ("checked on Monday", "slide 3: repeat")]
        pd.concat([second.assign(notes="wrong stain"), t.assign(notes="slide 1"), *below]).to_csv(self.path, index=False)
        for _ in range(2):
            now = self.catalogue()[1].fillna("")
            self.assertEqual(now[["session", "notes"]].values.tolist(), [["day1", "slide 1; wrong stain"], ["", "checked on Monday"], ["", "slide 3: repeat"]])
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


class TestTheDayOfAnLsmChanged(unittest.TestCase):
    """Up to 1.4.0 the time of a Zeiss .lsm was 5 hours late and taken as UTC, so many images stood in sessions.csv under the day before or after
    (KNOWN_ISSUES 164). What a person confirmed goes with the images, and no image is CONFIRMED with the names of others."""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.cfg = base_cfg(t.name)
        self.path = os.path.join(t.name, "sessions.csv")
        self.last = os.path.join(self.cfg["work_dir"], "catalog_series.csv")

    @staticmethod
    def images(clock, **kw):
        """{session: ["2021-11-18T20:00:00", ...]} -> rows of the catalogue, each time by the clock of the microscope. The files are called 0, 1, 2 ..."""
        return pd.DataFrame([series_row(path=f"R/{s}/{n}.lsm", rel=f"{s}/{n}.lsm", session=s, stem=str(n), ext=".lsm", acquisition_date=t, **kw)
                             for s, times in clock.items() for n, t in enumerate(times)])

    def catalogue(self, rows, version="1.4.1"):
        """The rows with their names. version 1.4.0: as it filed them; it leaves the columns of 1.4.1 in the table as they are."""
        said, run = [], lambda: cat.assign_dates_and_names(rows, self.cfg, all_sessions=sorted(set(rows.session)), log=said.append)
        if version == "1.4.0":
            late = [str(pd.Timestamp(t) + pd.Timedelta(hours=5)).replace(" ", "T") for t in rows.acquisition_date]
            rows = rows.assign(acquisition_date=late, path=rows.path.str.replace(".lsm", ".xyz"), ext=".xyz")
            was = {(r.session, r.date): r.catalog_version for r in self.table().itertuples()} if os.path.exists(self.path) and "catalog_version" in self.table() else None
            with mock.patch.object(cat, "carry_the_names", lambda t, *a: Carried(t, set(), {}, {}, False, None)):
                s = run().assign(path=lambda x: x.path.str.replace(".xyz", ".lsm"))
            t = self.table().drop(columns="catalog_version")
            (t if was is None else t.assign(catalog_version=[was.get(k, "") for k in zip(t.session, t.date)])).to_csv(self.path, index=False)
        else:
            s = run()
        os.makedirs(self.cfg["work_dir"], exist_ok=True)                                  # as build_catalog leaves it
        (pd.DataFrame() if s.empty else s.assign(**({} if version == "1.4.0" else {"catalog_version": version}))).to_csv(self.last, index=False)
        return s, "\n".join(said)

    def table(self):
        return pd.read_csv(self.path, dtype=str, keep_default_na=False)

    def confirm(self, names):
        """names: {(session, date): "Ab leaf"}; every other row stays as it is."""
        t = self.table()
        for (s, d), text in names.items():
            row = (t.session == s) & (t.date == d)
            assert row.sum() == 1, (s, d, t[["session", "date"]].values.tolist())
            t.loc[row, ["organism_confirmed", "description_confirmed"]] = text.split()
        t.to_csv(self.path, index=False)

    def test_the_names_go_with_the_images(self):
        self.cfg["timezone"] = "Asia/Tokyo"                                             # 14 hours later: every image from 10 h on stood under the next day
        rows = self.images({"exp1": ["2021-11-18T15:00:00", "2021-11-18T16:00:00", "2021-11-19T17:00:00"], "exp2": ["2021-11-18T09:00:00"]})
        self.catalogue(rows, "1.4.0")
        self.confirm({("exp1", "2021-11-19"): "Ab leaf", ("exp1", "2021-11-20"): "Cd root", ("exp2", "2021-11-18"): "Ef stem"})
        with open(self.path, "rb") as fh:
            before = fh.read()
        for run in (1, 2):
            s, said = self.catalogue(rows)
            self.assertEqual(s.out_folder.tolist(), ["2021_11_18_Ab_leaf", "2021_11_18_Ab_leaf", "2021_11_19_Cd_root", "2021_11_18_Ef_stem"])
            self.assertEqual(set(s.naming_status), {"CONFIRMED"})
            t = self.table()
            self.assertEqual(list(zip(t.session, t.date)), [("exp1", "2021-11-18"), ("exp1", "2021-11-19"), ("exp2", "2021-11-18")])
            self.assertEqual(t["confirmed_up_to_1.4.0"].tolist(), ["2021-11-19: Ab leaf", "2021-11-20: Cd root", "2021-11-18: Ef stem"])
            self.assertEqual("exp1 on 2021-11-18 (before: 2021-11-19: Ab leaf); exp1 on 2021-11-19 (before: 2021-11-20: Cd root)" in said, run == 1, said)
            self.assertNotIn("WARNING", said)
        copies = sorted(f for f in os.listdir(self.cfg["config_dir"]) if f.startswith("sessions"))
        self.assertEqual(copies, ["sessions.csv", "sessions_up_to_1.4.0.csv"])
        with open(os.path.join(self.cfg["config_dir"], copies[1]), "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_remarks_below_the_table_are_no_images(self):
        """They stood in the list of the images as a row without a day, and the next run could not read this list."""
        rows = self.images({"exp1": ["2021-11-18T15:00:00", "2021-11-18T16:00:00"]})
        self.catalogue(rows, "1.4.0")
        self.confirm({("exp1", d): "Ab leaf" for d in self.table().date})
        t = self.table()
        below = [dict.fromkeys(t.columns, "") | {"organism_confirmed": x} for x in ("Ab is line 1", "Cd is line 2")]
        pd.concat([t, pd.DataFrame(below)]).to_csv(self.path, index=False)
        for n in (1, 2, 2):
            s, said = self.catalogue(rows[:n])
            self.assertEqual((set(s.out_folder), "cannot be read" in said), ({"2021_11_18_Ab_leaf"}, False), said)
            self.assertEqual(self.table().organism_confirmed.tolist(), ["Ab", "Ab is line 1", "Cd is line 2"])

    def test_images_of_one_day_that_had_different_names(self):
        self.cfg["timezone"] = "Asia/Tokyo"
        rows = self.images({"exp1": ["2021-11-18T09:00:00", "2021-11-18T15:00:00", "2021-11-19T09:00:00"]})        # stood under 18, 19 and 19
        for names, text in (({"2021-11-18": "Ab leaf", "2021-11-19": "Cd root"}, "2021-11-18: Ab leaf; 2021-11-19: Cd root"),
                            ({"2021-11-19": "Cd root"}, "2021-11-18: nothing; 2021-11-19: Cd root")):
            with self.subTest(text):
                self.catalogue(rows, "1.4.0")
                self.confirm({("exp1", d): n for d, n in names.items()})
                s, said = self.catalogue(rows)
                self.assertEqual(s.naming_status.tolist()[:2], ["TODO: organism not confirmed by owner"] * 2)
                self.assertEqual(s.out_folder[2], "2021_11_19_Cd_root")
                self.assertIn("WARNING: 1 row(s) of sessions.csv have no confirmed names now", said)
                self.assertIn(f"exp1 on 2021-11-18 (before: {text})", said)
                self.confirm({("exp1", "2021-11-18"): "Gh bud"})                          # what the message asks for
                s, said = self.catalogue(rows)
                self.assertEqual((s.out_folder.tolist(), "WARNING" in said), (["2021_11_18_Gh_bud"] * 2 + ["2021_11_19_Cd_root"], False))
                os.remove(self.path)

    def test_no_image_gets_the_names_of_others(self):
        """Random times, zones, confirmed rows, and new images: CONFIRMED only with the names that the image had, and always when its whole day had one."""
        import random
        rnd = random.Random(141)
        moved = 0
        for zone in ("America/Vancouver", "America/New_York", "Europe/Berlin", "Asia/Tokyo", "Australia/Sydney", "UTC"):
            self.cfg["timezone"] = zone
            for _ in range(3):
                clock = {s: [f"2021-11-{rnd.randint(16, 19)}T{rnd.randint(0, 23):02d}:{rnd.randint(0, 59):02d}:00" for _ in range(rnd.randint(1, 8))]
                         for s in ("exp1", "2021_11_17_exp2", "2021_11_18_exp3")}
                rows = self.images(clock)
                self.catalogue(rows, "1.4.0")
                t = self.table()
                self.confirm({(s, d): rnd.choice(("Ab leaf", "Cd root", "Ef stem")) for s, d in zip(t.session, t.date) if rnd.random() < 0.8})
                old, _ = self.catalogue(rows, "1.4.0")
                for _ in range(2):
                    now, _ = self.catalogue(rows)
                    for (_, _), g in now.assign(had=[(o.naming_status, o.out_folder[11:]) for o in old.itertuples()]).groupby(["name_session", "date_key"]):
                        if len(set(g.had)) == 1 and g.had.iloc[0][0] == "CONFIRMED":
                            self.assertEqual(set(g.naming_status), {"CONFIRMED"})
                        for r in g.itertuples():
                            if r.naming_status == "CONFIRMED":
                                self.assertEqual((r.naming_status, r.out_folder[11:]), r.had)
                moved += (now.date_key != old.date_key).sum()
                os.remove(self.path)
        self.assertGreater(moved, 50)

    def names(self, rows, version="1.4.1"):
        """({file: the names that it is CONFIRMED with, else ""}, what run.log says) of a run."""
        s, said = self.catalogue(rows, version)
        return {r.rel: r.out_folder[11:].replace("_", " ") if r.naming_status == "CONFIRMED" else "" for r in s.itertuples()}, said

    def tokyo(self, *clock, names=()):
        """The rows of exp1 with these times (day and hour of November 2021), run with 1.4.0; names: {day: names} for its rows."""
        self.cfg["timezone"] = "Asia/Tokyo"                                             # from 10:00 on an image stood under the next day
        rows = self.images({"exp1": [f"2021-11-{t.replace(' ', 'T')}:00:00" for t in clock]})
        self.catalogue(rows, "1.4.0")
        self.confirm({("exp1", f"2021-11-{d}"): n for d, n in dict(names).items()})
        return rows

    def test_images_that_are_away_in_the_first_run_and_come_back(self):
        for clock, names, away, first, then in (
                (("18 08", "18 15"), {18: "Ab leaf", 19: "Cd root"}, [1], ["Ab leaf"], ["", ""]),
                (("18 08", "18 15"), {18: "Ab leaf", 19: "Ab leaf"}, [1], ["Ab leaf"], ["Ab leaf"] * 2),
                (("18 08", "18 15"), {18: "Ab leaf"}, [1], ["Ab leaf"], ["", ""]),
                (("18 08", "18 15"), {19: "Cd root"}, [0], ["Cd root"], ["", ""]),
                (("18 15", "19 08", "19 15"), {19: "Cd root", 20: "Ef stem"}, [1], ["Cd root", "Ef stem"], ["Cd root", "", ""]),
                (("18 15", "19 15"), {19: "Cd root", 20: "Ef stem"}, [1], ["Cd root"], ["Cd root", "Ef stem"])):
            with self.subTest(f"{clock} {names} without {away}"):
                rows = self.tokyo(*clock, names=names)
                self.assertEqual(list(self.names(rows.drop(index=away))[0].values()), first)
                for run in (2, 3):
                    now, said = self.names(rows)
                    self.assertEqual(list(now.values()), then)
                    self.assertEqual("have no confirmed names now" in said, run == 2 and "" in then, said)
                if clock == ("18 08", "18 15") and "" in then:                            # what the message asks for holds, also when an image is away again
                    self.confirm({("exp1", "2021-11-18"): "Gh bud"})
                    for there in (rows, rows[:1], rows):
                        now, said = self.names(there)
                        self.assertEqual((set(now.values()), "WARNING" in said), ({"Gh bud"}, False), said)
                self.start_again()

    def start_again(self):
        for d in {self.cfg["config_dir"], self.cfg["work_dir"]}:
            for f in os.listdir(d):
                if f.endswith(".csv"):
                    os.remove(os.path.join(d, f))

    def test_images_that_1_4_0_never_saw(self):
        for clock, names, new, now in ((("19 08", "18 15"), {19: "Cd root"}, [1], ["Cd root", ""]),             # nothing was confirmed for the 18th
                                       (("18 15", "19 08"), {19: "Cd root"}, [1], ["Cd root", ""]),             # what the row of the 19th says was said of an image of the 18th
                                       (("18 15", "18 08"), {19: "Cd root"}, [1], ["", ""]),
                                       (("18 15", "18 16"), {19: "Cd root"}, [1], ["", ""])):
            with self.subTest(f"{clock} {names}"):
                rows = self.tokyo(*[c for i, c in enumerate(clock) if i not in new], names=names)
                rows = self.images({"exp1": [f"2021-11-{t.replace(' ', 'T')}:00:00" for t in clock]})
                for _ in range(2):
                    self.assertEqual(list(self.names(rows)[0].values()), now)
                self.start_again()
        rows = self.tokyo("18 15", names={19: "Cd root"})
        self.names(rows)
        later = self.images({"exp1": ["2021-11-18T15:00:00", "2021-11-18T08:00:00", "2021-11-19T08:00:00"]})         # new after the update: as in every version
        now, said = self.names(later)
        self.assertEqual((list(now.values()), "WARNING" in said), (["Cd root", "Cd root", ""], False), said)

    def test_1_4_0_used_again_after_this_version(self):
        rows = self.tokyo("18 08", "18 15", "19 15", names={18: "Ab leaf", 19: "Cd root", 20: "Ef stem"})
        self.assertEqual(list(self.names(rows)[0].values()), ["", "", "Ef stem"])
        self.catalogue(rows, "1.4.0")
        self.confirm({("exp1", "2021-11-18"): "Ab leaf", ("exp1", "2021-11-19"): "Cd root", ("exp1", "2021-11-20"): "Gh bud"})
        for run in (1, 2):                                                                 # 1.4.0 has used rows of 1.4.1: what stood in which row is not certain
            now, said = self.names(rows)
            self.assertEqual((set(now.values()), "WARNING: 2 row(s) of sessions.csv have no confirmed names now" in said), ({""}, run == 1), said)
        self.confirm({("exp1", "2021-11-18"): "Gh bud", ("exp1", "2021-11-19"): "Ef stem"})
        self.assertEqual(list(self.names(rows)[0].values()), ["Gh bud", "Gh bud", "Ef stem"])

    @contextlib.contextmanager
    def locked(self, how, number=13):
        """What is refused, and with which number. open: sessions.csv, which is open in another program; end: the same, opened after the run had looked; replace: no file can take the place of
        another one (a folder of somebody else, a program that only reads the table); folder: no file can be made beside the table either; rename: one can be made, but not
        renamed (the right "Write" of a Windows share without "Modify")."""
        real_open, real_replace, real_write = open, os.replace, pd.DataFrame.to_csv
        in_folder = lambda name: os.path.dirname(os.fspath(name)) == self.cfg["config_dir"] and os.path.basename(name).startswith(".")        # noqa: E731

        def opened(name, mode="r", *rest, **kw):
            if how == "open" and name == self.path and mode == "rb+" or how == "folder" and mode == "xb" or how == "end" and name == self.path and mode == "wb":
                raise OSError(number, "Permission denied", name)
            return real_open(name, mode, *rest, **kw)

        def replaced(a, b):
            if how in ("replace", "folder") and in_folder(a) and os.path.exists(b) or how == "rename" and in_folder(a) or how == "end" and b == self.path:
                raise OSError(number, "Permission denied", a, None, b)
            return real_replace(a, b)

        def written(table, name=None, **kw):
            if how == "folder" and name and in_folder(name):
                raise OSError(number, "Permission denied", name)
            return real_write(table, name, **kw)
        with mock.patch.object(cat, "open", opened, create=True), mock.patch.object(os, "replace", replaced), mock.patch.object(pd.DataFrame, "to_csv", written):
            yield

    def test_1_4_0_used_again_and_the_table_was_open(self):
        """The first run after that cannot write sessions.csv: the list must not say already that the images were compared."""
        rows = self.tokyo("17 15", "18 15", names={19: "Cd root"})
        self.assertEqual(list(self.names(rows)[0].values()), ["", "Cd root"])
        now = self.names(rows, "1.4.0")[0]
        self.assertEqual(list(now.values()), ["Cd root", ""])                              # 1.4.0 finds the row of the 18th, which is of the second image now
        with self.locked("end"), self.assertRaises(PermissionError):
            self.catalogue(rows)
        self.assertEqual(sorted(f for f in os.listdir(self.cfg["config_dir"]) if f.startswith("lsm") or f.startswith(".")), ["lsm_names_up_to_1.4.0.csv"])
        for run in (1, 2):
            now, said = self.names(rows)
            self.assertEqual((list(now.values()), "have no confirmed names now" in said), (["", ""], run == 1), said)

    def test_two_configurations_with_one_table(self):
        """config_dir is the same, work_dir is not: the second catalogue of 1.4.0 comes when the table has rows of 1.4.1 already."""
        def with_work(name, rows, version="1.4.1"):
            self.cfg["work_dir"] = os.path.join(self.cfg["config_dir"], f"{name} {other}")
            self.last = os.path.join(self.cfg["work_dir"], "catalog_series.csv")
            return self.names(rows, version)
        self.cfg["timezone"] = "Asia/Tokyo"
        for other, then in (("exp1", ""), ("exp2", "Ab leaf")):                            # a folder of the same name, or of another one
            with self.subTest(other):
                a = self.images({"exp1": ["2021-11-17T15:00:00", "2021-11-18T15:00:00"]})
                b = self.images({other: ["2021-11-18T08:00:00"]}).assign(path="Q/b.lsm", rel=f"{other}/b.lsm", root="Q")
                with_work("b", b, "1.4.0")
                with_work("a", a, "1.4.0")
                self.confirm({("exp1", "2021-11-18"): "Ab leaf", (other, "2021-11-18"): "Ab leaf", ("exp1", "2021-11-19"): "Cd root"})
                self.assertEqual(list(with_work("a", a)[0].values()), ["Ab leaf", "Cd root"])      # the row of the 18th has its names now
                for run in (1, 2):
                    now, said = with_work("b", b)
                    self.assertEqual((list(now.values()), "have no confirmed names now" in said), ([then], run == 1 and not then), said)
                self.assertEqual(list(with_work("a", a)[0].values()), ["Ab leaf", "Cd root" if then else ""])
                self.start_again()

    def test_the_folders_were_others_when_1_4_0_ran(self):
        """The row of an image also depends on the names of the session folders: it is taken from the catalogue that 1.4.0 left."""
        self.cfg["timezone"] = "Asia/Tokyo"
        before = self.images({"2021_11_17_leaves": ["2021-11-17T08:00:00", "2021-11-17T15:00:00"]})
        self.catalogue(before, "1.4.0")
        self.confirm({("2021_11_17_leaves", "2021-11-17"): "Ab leaf", ("2021_11_17_leaves", "2021-11-18"): "Cd root"})
        rows = pd.concat([before, self.images({"2021_11_18_roots": ["2021-11-18T08:00:00"]})], ignore_index=True)       # the second image would have been filed there
        now, said = self.names(rows)
        self.assertEqual((set(now.values()), "2021-11-17: Ab leaf; 2021-11-18: Cd root" in said), ({""}, True), said)

    def opened_once(self, rows, days, n=1):
        """This run opens the rows of these days and says so; the names that a person writes then hold."""
        now, said = self.names(rows)
        self.assertEqual(({r for r, x in now.items() if not x} != set(), f"WARNING: {n} row(s) of sessions.csv have no confirmed names now" in said), (True, True), said)
        self.confirm({("exp1", f"2021-11-{d}"): "Gh bud" for d in days})
        for _ in range(2):
            now, said = self.names(rows)
            self.assertEqual((set(now.values()) >= {"Gh bud"}, "" in now.values(), "have no confirmed names now" in said), (True, False, False), said)

    def test_a_table_whose_dates_a_person_has_changed(self):
        """A day that a person changed, or a row that is gone: which names an image had is not certain any more."""
        def days(t, change):
            t.assign(date=[f"2021-11-{int(d[8:]) + change.get(int(d[8:]), 0)}" for d in t.date]).to_csv(self.path, index=False)
        names = {17: "Ab leaf", 18: "Cd root", 19: "Ef stem"}
        for change in ({17: -1, 18: -1, 19: -1}, {17: -1}, {19: 1}):
            with self.subTest(change):
                rows = self.tokyo("16 15", "17 15", "18 15", names=names)
                days(self.table(), change)
                self.opened_once(rows, (16, 17, 18), 3)
                self.start_again()
        rows = self.tokyo("16 15", "17 15", "18 15", names=names)
        self.table().iloc[1:].to_csv(self.path, index=False)                                # a row is not there any more
        self.opened_once(rows, (16, 17, 18), 3)
        self.start_again()
        rows = self.tokyo("16 15", "17 15", "18 15", names=names)
        self.names(rows)
        days(self.table().drop(columns=["catalog_version", "confirmed_up_to_1.4.0"]), {})    # the table does not show that it was done
        self.opened_once(rows, (16, 17, 18), 3)

    def test_a_folder_that_a_spreadsheet_program_renamed(self):
        self.cfg["timezone"] = "Asia/Tokyo"
        rows = self.images({"007": ["2021-11-18T15:00:00"]})
        self.catalogue(rows, "1.4.0")
        self.confirm({("007", "2021-11-19"): "Ab leaf"})
        self.table().assign(session="7").to_csv(self.path, index=False)
        now, said = self.names(rows)
        self.assertEqual((now, "write the name of the folder there" in said), ({"007/0.lsm": ""}, True), said)
        self.table().assign(session="007").to_csv(self.path, index=False)                   # what the message asks for
        now, said = self.names(rows)
        self.assertEqual((now, "007 on 2021-11-18 (before: 2021-11-19: not known; 2021-11-19: Ab leaf)" in said), ({"007/0.lsm": ""}, True), said)

    def test_what_a_person_wrote_into_other_columns_stays(self):
        rows = self.tokyo("18 08", "18 15", "19 08", "19 15", names={18: "Ab leaf"})
        self.table().assign(note=["bleached", "stage drifted", ""], seen_by=["x", "x", ""]).to_csv(self.path, index=False)
        said = self.names(rows)[1]
        t = self.table()
        self.assertEqual((t.date.str[8:].tolist(), t.note.tolist(), t.seen_by.tolist()), (["18", "19"], ["bleached; stage drifted", "stage drifted"], ["x", "x"]))
        self.assertIn("sessions_up_to_1.4.0.csv is the table as it was", said)

    def test_what_a_person_wrote_does_not_grow(self):
        """The earlier row waits for an image that is away. Its text goes into the row of today once."""
        rows = self.tokyo("18 08", "18 15", "18 16", names={18: "Ab leaf", 19: "Ab leaf"})
        self.table().assign(note=["bleached", "stage drifted"]).to_csv(self.path, index=False)
        for run in (1, 2, 3, 4):
            said = self.names(rows[:2])[1]
            t = self.table()
            self.assertEqual((t.note.tolist(), "sessions_up_to" in said), (["bleached; stage drifted", "stage drifted"], run == 1), said)
        self.assertEqual(sum("sessions_up_to" in f for f in os.listdir(self.cfg["config_dir"])), 1)

    def test_a_table_that_cannot_be_written(self):
        rows = self.tokyo("18 15", names={19: "Cd root"})
        said = []
        for how, copies in (("open", []), ("open", []), ("end", ["sessions_up_to_1.4.0.csv"]), ("end", ["sessions_up_to_1.4.0.csv"])):
            with self.locked(how), self.assertRaises(PermissionError):
                cat.assign_dates_and_names(rows, self.cfg, all_sessions=["exp1"], log=said.append)
            self.assertEqual((sorted(x for x in os.listdir(self.cfg["config_dir"]) if x.endswith(".csv") or "tmp" in x), said), (["sessions.csv", *copies], []))
        self.confirm({("exp1", "2021-11-19"): "Ef stem"})                                   # the table was open because a person wrote into it
        self.assertEqual(self.names(rows)[0], {"exp1/0.lsm": "Ef stem"})

    def test_a_full_disk_leaves_the_table_as_it_was(self):
        """What a person wrote is in no other file: neither the table nor a copy of it is ever cut short."""
        rows = self.tokyo("18 15", names={19: "Cd root"})
        write, copy = pd.DataFrame.to_csv, cat.shutil.copyfile

        def full(t, file, **kw):
            write(t, file, **kw)
            if "status" in t:                                                               # the list before it was written whole
                with open(file, "rb+") as fh:
                    fh.truncate(os.path.getsize(file) // 2)
                raise OSError(28, "No space left on device", file)

        def full_copy(a, b):
            with open(b, "w") as fh:
                fh.write("session,date\nex")
            raise OSError(28, "No space left on device", b)
        with open(self.path, "rb") as fh:
            before = fh.read()
        for name, patch in (("copy", mock.patch.object(cat.shutil, "copyfile", full_copy)), ("table", mock.patch.object(pd.DataFrame, "to_csv", full))):
            with self.subTest(name), patch, self.assertRaises(OSError):
                self.catalogue(rows)
            for f in os.listdir(self.cfg["config_dir"]):
                if f.endswith(".csv"):
                    with open(os.path.join(self.cfg["config_dir"], f), "rb") as fh:
                        self.assertEqual(fh.read(), before, f)
        self.assertIs(copy, cat.shutil.copyfile)
        self.assertEqual(self.names(rows)[0], {"exp1/0.lsm": "Cd root"})

    @unittest.skipIf(os.name == "nt", "links and modes of Linux and macOS")
    def test_a_table_that_is_a_link_or_that_a_group_writes(self):
        rows = self.tokyo("18 15", names={19: "Cd root"})
        os.makedirs(os.path.join(self.cfg["config_dir"], "shared"))
        real = os.path.join(self.cfg["config_dir"], "shared", "table.csv")
        os.rename(self.path, real)
        os.chmod(real, 0o664)
        os.symlink(real, self.path)
        self.assertEqual(self.names(rows)[0], {"exp1/0.lsm": "Cd root"})
        self.assertEqual((os.path.islink(self.path), os.stat(real).st_mode & 0o777), (True, 0o664))
        with open(real) as fh:
            self.assertIn("2021-11-18", fh.read())

    @unittest.skipIf(os.name == "nt", "owners and modes of Linux and macOS")
    def test_a_table_that_a_group_shares(self):
        """The list and the copy can be written by whoever can write sessions.csv. A network disk that refuses owners and modes (EPERM) stops no run."""
        def refused(*a, **kw):
            raise PermissionError(1, "Operation not permitted")
        for disk in (False, True):
            with self.subTest(disk=disk):
                rows = self.tokyo("18 15", "19 15", names={19: "Cd root", 20: "Ef stem"})
                os.chmod(self.path, 0o664)
                before = os.umask(0o077)
                try:
                    with mock.patch.object(os, "chmod", refused) if disk else contextlib.nullcontext(), mock.patch.object(os, "chown", refused) if disk else contextlib.nullcontext():
                        self.assertEqual(self.names(rows)[0], {"exp1/0.lsm": "Cd root", "exp1/1.lsm": "Ef stem"})
                finally:
                    os.umask(before)
                files = ["lsm_names_up_to_1.4.0.csv", "sessions.csv", "sessions_up_to_1.4.0.csv"]
                self.assertEqual(sorted(f for f in os.listdir(self.cfg["config_dir"]) if f.endswith((".csv", ".tmp"))), files)
                self.assertEqual({os.stat(os.path.join(self.cfg["config_dir"], f)).st_mode & 0o777 for f in files}, {0o600 if disk else 0o664})
                self.start_again()

    @unittest.skipUnless(hasattr(os, "setxattr"), "access control lists of Linux")
    def test_a_table_that_is_shared_with_an_access_control_list(self):
        """setfacl -m u:<number>:rw: the new table, the list and the copy have the same list, and in it the person whose file the table was and who does not own the new one
        (only root can give the file away for the test; for others the table is their own, and nothing is added)."""
        def acl(entries):
            return struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *e) for e in entries)
        nobody, me = 0xFFFFFFFF, os.getuid()
        rows = self.tokyo("18 15", names={19: "Cd root"})
        try:
            os.setxattr(self.path, "system.posix_acl_access", acl([(1, 6, nobody), (2, 6, me + 2002), (4, 4, nobody), (16, 6, nobody), (32, 4, nobody)]))
        except OSError as e:
            self.skipTest(f"no such list on this disk: {e}")
        with contextlib.suppress(PermissionError):
            os.chown(self.path, me + 2001, -1)
        owner = [(2, 6, me + 2001)] if os.stat(self.path).st_uid != me else []
        with mock.patch.object(os, "chown", side_effect=PermissionError(1, "Operation not permitted")):
            self.assertEqual(self.names(rows)[0], {"exp1/0.lsm": "Cd root"})
        for f in ("lsm_names_up_to_1.4.0.csv", "sessions.csv", "sessions_up_to_1.4.0.csv"):
            self.assertEqual(os.getxattr(os.path.join(self.cfg["config_dir"], f), "system.posix_acl_access"),
                             acl([(1, 6, nobody), *owner, (2, 6, me + 2002), (4, 4, nobody), (16, 6, nobody), (32, 4, nobody)]), f)
        # a table without a list, in a folder that got one for its new files (setfacl -d -m g::rx): the group could write no more after the run
        self.start_again()
        rows = self.tokyo("18 15", names={19: "Cd root"})
        os.setxattr(self.cfg["config_dir"], "system.posix_acl_default", acl([(1, 7, nobody), (2, 7, me + 2002), (4, 5, nobody), (16, 7, nobody), (32, 5, nobody)]))
        os.chmod(self.path, 0o664)
        self.assertEqual(self.names(rows)[0], {"exp1/0.lsm": "Cd root"})
        for f in ("lsm_names_up_to_1.4.0.csv", "sessions.csv", "sessions_up_to_1.4.0.csv"):
            path = os.path.join(self.cfg["config_dir"], f)
            self.assertEqual((os.stat(path).st_mode & 0o777, "system.posix_acl_access" in os.listxattr(path)), (0o664, False), f)

    def test_a_folder_in_which_a_person_can_only_write_the_table(self):
        """As up to 1.4.0 it is written in its place. The run that has to write the list of the .lsm images beside it stops before it changes anything."""
        czi = self.images({"exp2": ["2021-11-18T08:00:00"]}).assign(ext=".czi", path="R/exp2/0.czi", rel="exp2/0.czi")
        self.catalogue(czi)
        self.confirm({("exp2", "2021-11-18"): "Gh bud"})
        for how, number in (("folder", 13), ("replace", 13), ("folder", 30), ("replace", 16)):      # a disk that is only read (EROFS); a table that a container mounts (EBUSY)
            name = f"{how}{number}"
            with self.locked(how, number):
                more = czi.assign(session=name, path=f"R/{name}/0.czi", rel=f"{name}/0.czi")
                self.assertEqual(self.names(pd.concat([czi, more], ignore_index=True))[0], {"exp2/0.czi": "Gh bud", f"{name}/0.czi": ""})
            self.assertIn(name, set(self.table().session))
        self.start_again()
        rows = self.tokyo("18 15", "18 08", names={19: "Cd root"})
        with open(self.path, "rb") as fh:
            before = fh.read()
        for there, said in ((rows, "you may make no file in that folder"), (rows[:0], "no image series was found")):
            for number in (13, 30):
                with self.locked("folder", number), self.assertRaisesRegex(tables.SessionsTableError, said):
                    self.catalogue(there)
                with open(self.path, "rb") as fh:
                    self.assertEqual((fh.read(), sorted(f for f in os.listdir(self.cfg["config_dir"]) if f.endswith((".csv", ".tmp")))), (before, ["sessions.csv"]))
        with self.locked("rename"):
            self.assertEqual(self.names(rows[:1])[0], {"exp1/0.lsm": "Cd root"})
        with open(os.path.join(self.cfg["config_dir"], "sessions_up_to_1.4.0.csv"), "rb") as fh:
            self.assertEqual(fh.read(), before)
        with self.locked("replace"):                                                        # the list belongs to the person who made the first run
            now, said = self.names(rows)
        self.assertEqual((set(now.values()), "have no confirmed names now" in said), ({""}, True), said)
        self.confirm({("exp1", "2021-11-18"): "Gh bud"})
        now, said = self.names(rows)
        self.assertEqual((set(now.values()), "WARNING" in said), ({"Gh bud"}, False), said)

    def test_a_file_that_is_cut_while_it_is_written_in_its_place(self):
        """No other file can take its place. A full disk leaves what was there; a run that is killed leaves a file without its first line, which the next run does not take
        for the whole one: before, an image of the lines that were lost was CONFIRMED with the names of another one."""
        rows = self.tokyo("18 08", "18 15", "19 15", names={18: "Ab leaf", 19: "Cd root", 20: "Ef stem"})
        self.names(rows[:1])
        path, seen = os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv"), []
        table, first = pd.read_csv(path, dtype=str, keep_default_na=False), self.table()
        for file, content in ((path, table), (self.path, first)):
            with open(file, "rb") as fh:
                before = fh.read()

            def killed(number):
                with open(file, "rb") as fh:                                                # what a run that is killed at this moment leaves
                    seen.append(fh.read())
                raise OSError(28, "No space left on device", file)
            with mock.patch.object(cat.os, "fsync", killed), self.assertRaises(OSError):
                cat.in_its_place(content, file)
            with open(file, "rb") as fh:
                self.assertEqual(fh.read(), before)
            cat.in_its_place(content, file)
            with open(file, "rb") as fh:
                self.assertEqual(fh.read(), before)
        for length in range(0, len(seen[1]) + 1, 7):
            with open(self.path, "wb") as fh:
                fh.write(seen[1][:length])
            with self.assertRaises(tables.SessionsTableError):
                tables.read_sessions(self.path)
        cat.in_its_place(first, self.path)
        with open(path, "wb") as fh:
            fh.write(seen[0][:-20])
        now, said = self.names(rows)
        self.assertEqual((list(now.values()), "lsm_names_up_to_1.4.0.csv cannot be read" in said), (["", "", ""], True), said)

    def test_a_copy_is_there_while_the_image_is_away(self):
        """The copy does not take the place of the image in the list: the names that a person has written for the image stay when it comes back."""
        rows = self.tokyo("18 15", names={})
        copy = rows.assign(session="exp2", rel="exp2/0.lsm", path="R/exp2/0.lsm")
        both = pd.concat([rows, copy], ignore_index=True)
        self.names(both)
        self.confirm({("exp1", "2021-11-18"): "Ab leaf", ("exp2", "2021-11-18"): "Cd root"})
        for there in (copy, both, both):
            now, said = self.names(there)
            self.assertEqual((now, "have no confirmed names now" in said), ({"exp1/0.lsm": "Ab leaf", "exp2/0.lsm": "Cd root"} if len(there) > 1 else {"exp2/0.lsm": "Cd root"}, False), said)

    def test_the_first_of_two_configurations_was_stopped(self):
        """It had written sessions.csv, and the list had no name yet. The other configuration has no .lsm in this session: its image does not get the names of the .lsm."""
        a = self.images({"exp1": ["2021-11-18T15:00:00"]})
        b = self.images({"exp1": ["2021-11-18T03:00:00"]}).assign(path="Q/exp1/b.czi", rel="exp1/b.czi", ext=".czi", stem="b", root="Q")
        self.cfg["timezone"] = "Asia/Tokyo"

        def with_work(name, rows, version="1.4.1"):
            self.cfg["work_dir"] = os.path.join(self.cfg["config_dir"], name)
            self.last = os.path.join(self.cfg["work_dir"], "catalog_series.csv")
            return self.names(rows, version)
        c = a.assign(path="R/exp1/c.czi", rel="exp1/c.czi", ext=".czi", stem="c", acquisition_date="2021-11-18T03:00:00")
        with_work("b", b, "1.4.0")
        with_work("a", pd.concat([a, c], ignore_index=True), "1.4.0")
        self.confirm({("exp1", "2021-11-18"): "Ab leaf", ("exp1", "2021-11-19"): "Cd root"})
        self.assertEqual(with_work("a", a)[0], {"exp1/0.lsm": "Cd root"})
        os.remove(os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv"))
        for run in (1, 2):
            now, said = with_work("b", b)
            self.assertEqual((now, "have no confirmed names now" in said), ({"exp1/b.czi": ""}, run == 1), said)

    def test_a_source_folder_with_another_path(self):
        """An external disk has another letter today: the images are the same ones, in the first run and when they come back."""
        rows = self.tokyo("18 15", "19 15", names={19: "Cd root", 20: "Ef stem"})
        disk = rows.assign(path="Q/" + rows.rel, root="Q")
        self.assertEqual(list(self.names(disk[:1])[0].values()), ["Cd root"])
        self.assertEqual(list(self.names(rows)[0].values()), ["Cd root", "Ef stem"])

    def test_the_list_of_the_images_and_when_it_cannot_be_read(self):
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        self.names(rows[:1])
        path = os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv")
        t = pd.read_csv(path, dtype=str, keep_default_na=False)
        self.assertEqual(t.drop(columns=["path", "catalogue_of"]).values.tolist(),
                         [["exp1/0.lsm", "0", "2021-11-18T08:00:00+00:00", "exp1", "2021-11-18", "Ab", "leaf", "exp1", "2021-11-18"],
                          ["exp1/1.lsm", "0", "2021-11-18T15:00:00+00:00", "exp1", "2021-11-19", "Cd", "root", "", ""]])
        with open(path, "w") as fh:
            fh.write("a;b\n1;2\n")
        now, said = self.names(rows)
        self.assertIn("lsm_names_up_to_1.4.0.csv cannot be read", said)
        self.assertEqual((list(now.values()), open(path).read()), (["", ""], "a;b\n1;2\n"))     # the row of the 19th, which is still there, says enough

    def test_images_that_come_back_when_the_list_is_gone_or_changed(self):
        path = os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv")

        def saved_by_a_spreadsheet_program():
            t = pd.read_csv(path, dtype=str, keep_default_na=False)
            t.assign(date_before=[f"11/{d[8:]}/2021" for d in t.date_before]).to_csv(path, index=False)
        for change, first in ((lambda: None, "Ab leaf"), (lambda: os.remove(path), ""), (saved_by_a_spreadsheet_program, "")):
            with self.subTest(first=first):
                rows = self.tokyo("17 15", "18 15", "18 08", names={18: "Ab leaf", 19: "Cd root"})
                self.assertEqual(list(self.names(rows[1:2])[0].values()), ["Cd root"])           # it takes the place of "Ab leaf" in the row of the 18th
                change()
                now, said = self.names(rows)
                self.assertEqual((list(now.values()), "exp1 on 2021-11-18 (before: 2021-11-19: Cd root; " in said), ([first, "", ""], True), said)
                self.confirm({("exp1", "2021-11-17"): "Gh bud", ("exp1", "2021-11-18"): "Gh bud"})
                now, said = self.names(rows)
                self.assertEqual((set(now.values()), "no confirmed names now" in said), ({"Gh bud"}, False), said)
                self.start_again()

    def test_an_image_that_a_person_puts_into_another_folder(self):
        """Its names of before are named, and do not go with it: another folder can mean another sample."""
        rows = self.tokyo("18 15", "19 15", names={19: "Cd root", 20: "Ef stem"})
        moved = rows.assign(session="exp2", rel=rows.rel.str.replace("exp1", "exp2"), path=rows.path.str.replace("exp1", "exp2"))
        now, said = self.names(moved)
        self.assertEqual((set(now.values()), "exp2 on 2021-11-18 (before: exp1 on 2021-11-19: Cd root)" in said), ({""}, True), said)
        self.start_again()
        rows = self.tokyo("18 15", "19 15", names={19: "Cd root", 20: "Ef stem"})                   # into a folder whose row a person has confirmed for others
        with_others = pd.concat([rows[:1], self.images({"exp2": ["2021-11-18T08:00:00"]})], ignore_index=True)
        self.names(with_others)
        self.confirm({("exp2", "2021-11-18"): "Gh bud"})
        self.names(with_others)
        now, said = self.names(pd.concat([with_others, moved[1:]], ignore_index=True))
        self.assertEqual((now["exp2/0.lsm"], now["exp2/1.lsm"], "exp2 on 2021-11-19 (before: exp1 on 2021-11-20: Ef stem)" in said), ("Gh bud", "", True), said)

    def test_a_copy_of_an_image_in_another_folder(self):
        """The copy was there in the first run. The image itself comes back later into a row that was confirmed for another one: it had no names."""
        rows = self.tokyo("18 15", "18 08", names={18: "Cd root"})
        copy = rows[:1].assign(session="exp2", rel="exp2/0.lsm", path="R/exp2/0.lsm")
        self.assertEqual(list(self.names(pd.concat([rows[1:], copy], ignore_index=True))[0].values()), ["Cd root", ""])
        for run in (1, 2):
            now, said = self.names(rows)
            self.assertEqual((set(now.values()), "(before: 2021-11-18: Cd root; 2021-11-19: nothing)" in said), ({""}, run == 1), said)

    def test_a_run_in_which_no_image_is_there(self):
        """The disk is not connected in the first run, or in a later one: the catalogue of 1.4.0 is replaced by a table without rows, and the list knows the images."""
        for first, then in ((), ["Ab leaf", "Cd root"]), ([0], ["Ab leaf", "Cd root"]), ([1], ["", ""]):
            with self.subTest(f"first {first}"):
                clock, names = (("18 08", "19 15"), {18: "Ab leaf", 20: "Cd root"}) if then[0] else (("18 08", "18 15"), {18: "Ab leaf", 19: "Cd root"})
                rows = self.tokyo(*clock, names=names)
                with open(self.path, "rb") as fh:
                    before = fh.read()
                for _ in range(2):
                    self.assertEqual(self.names(rows[:0]), ({}, ""))
                    with open(self.path, "rb") as fh:
                        self.assertEqual(fh.read(), before)
                if first:
                    now, said = self.names(rows.drop(index=first))
                    self.assertEqual((list(now.values()), "have no confirmed names now" in said), ([["Cd root"], ["Ab leaf"]][first[0]], False), said)
                    self.assertEqual(self.names(rows[:0]), ({}, ""))
                for run in (1, 2):
                    now, said = self.names(rows)
                    self.assertEqual((list(now.values()), "have no confirmed names now" in said), (then, run == 1 and "" in then), said)
                self.start_again()

    def test_an_image_that_is_new_after_the_first_run(self):
        """It gets the names of its row, but not when 1.4.0 would have put it into a row with other names and the row does not say so, and not in a row that waits."""
        rows = self.tokyo("18 15", "19 08", names={19: "Cd root"})
        n = self.images({"exp1": ["2021-11-19T08:30:00"]}).assign(path="R/exp1/n.lsm", rel="exp1/n.lsm", stem="n")
        self.assertEqual(self.names(rows[:1])[0], {"exp1/0.lsm": "Cd root"})
        now, said = self.names(pd.concat([rows[:1], n], ignore_index=True))                  # the row of the 19th waits for 1.lsm
        self.assertEqual((now, "exp1 on 2021-11-19 (before: " in said), ({"exp1/0.lsm": "Cd root", "exp1/n.lsm": ""}, True), said)
        self.start_again()
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        n = self.images({"exp1": ["2021-11-18T16:00:00"]}).assign(path="R/exp1/n.lsm", rel="exp1/n.lsm", stem="n")
        self.names(rows)
        self.confirm({("exp1", "2021-11-18"): "Gh bud"})
        now, said = self.names(pd.concat([rows, n], ignore_index=True))                      # the row says already that images of it had "Cd root"
        self.assertEqual((set(now.values()), "WARNING" in said), ({"Gh bud"}, False), said)

    def test_a_session_without_an_lsm_until_now(self):
        """Neither the catalogue of 1.4.0 nor the runs since then have an .lsm: nothing is compared, and the rows stay rows of 1.4.0 until the first one comes."""
        self.cfg["timezone"] = "Asia/Tokyo"
        czi = pd.concat([self.images({"exp1": [f"2021-11-{d}T03:00:00"]}).assign(path=f"R/exp1/{d}.czi", rel=f"exp1/{d}.czi", ext=".czi", stem=str(d)) for d in (18, 19, 20)],
                        ignore_index=True)
        n = self.images({"exp1": ["2021-11-18T15:00:00"]})                                  # stood under the 19th
        for lsm_before in (True, False):
            with self.subTest(lsm_before=lsm_before):
                self.catalogue(pd.concat([czi[:2], n], ignore_index=True) if lsm_before else czi[:2], "1.4.0")
                self.confirm({("exp1", "2021-11-18"): "Ab leaf", ("exp1", "2021-11-19"): "Cd root"})
                self.catalogue(czi[:2], "1.4.0")                                            # its disk was away in the last run of 1.4.0
                self.assertEqual(self.names(czi[:2]), ({"exp1/18.czi": "Ab leaf", "exp1/19.czi": "Cd root"}, ""))
                self.names(czi)
                self.assertEqual(self.table().catalog_version.tolist(), ["", "", cat.__version__])
                self.confirm({("exp1", "2021-11-20"): "Ef stem"})
                self.assertFalse(os.path.exists(os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv")))
                for run in (1, 2):
                    now, said = self.names(pd.concat([czi, n], ignore_index=True))
                    self.assertEqual(list(now.values()), ["", "", "Ef stem", ""], said)
                    self.assertEqual(("exp1 on 2021-11-18 (before: " in said, "exp1 on 2021-11-19 (before: " in said), (run == 1, run == 1), said)
                self.confirm({("exp1", "2021-11-18"): "Ab leaf", ("exp1", "2021-11-19"): "Cd root"})
                now, said = self.names(pd.concat([czi, n], ignore_index=True))
                self.assertEqual((list(now.values()), "WARNING" in said), (["Ab leaf", "Cd root", "Ef stem", "Ab leaf"], False), said)
                self.start_again()

    def test_what_a_person_wrote_stays_when_nothing_has_changed(self):
        """After the first run: also when an image was put into the folder before it, or when a copy of an image, or another one of the same name and time, is added."""
        self.cfg["timezone"] = "Asia/Tokyo"
        rows = self.images({"exp1": ["2021-11-19T08:00:00"], "exp2": ["2021-11-18T15:00:00"]})
        rows.loc[1, ["rel", "path", "stem"]] = "exp2/b.lsm", "R/exp2/b.lsm", "b"
        self.catalogue(rows, "1.4.0")
        self.confirm({("exp1", "2021-11-19"): "Ab leaf", ("exp2", "2021-11-19"): "Cd root"})
        moved = rows.assign(session="exp1", rel=["exp1/0.lsm", "exp1/b.lsm"], path=["R/exp1/0.lsm", "R/exp1/b.lsm"])
        now, said = self.names(moved)
        self.assertEqual((now, "exp1 on 2021-11-18 (before: " in said), ({"exp1/0.lsm": "Ab leaf", "exp1/b.lsm": ""}, True), said)
        self.confirm({("exp1", "2021-11-18"): "Cd root"})
        for _ in range(2):
            now, said = self.names(moved)
            self.assertEqual((now, "have no confirmed names now" in said), ({"exp1/0.lsm": "Ab leaf", "exp1/b.lsm": "Cd root"}, False), said)
        for other in ("exp0", "exp2"):                                                      # the folder of the copy comes before or after that of the image
            self.start_again()
            rows = self.images({"exp1": ["2021-11-18T15:00:00"], other: ["2021-11-18T08:00:00"]})
            rows.loc[1, ["rel", "path", "stem"]] = f"{other}/b.lsm", f"R/{other}/b.lsm", "b"
            self.catalogue(rows, "1.4.0")
            self.names(rows)
            self.confirm({("exp1", "2021-11-18"): "Ab leaf", (other, "2021-11-18"): "Gh bud"})
            more = pd.concat([rows, rows[:1].assign(session=other, rel=f"{other}/0.lsm", path=f"R/{other}/0.lsm")], ignore_index=True).sort_values("rel", ignore_index=True)
            for _ in range(3):
                now, said = self.names(more)
                self.assertEqual((now["exp1/0.lsm"], "exp1 on" in said), ("Ab leaf", False), said)

    def test_an_image_without_a_time_at_the_place_of_another_one(self):
        """Two folders were given each other's name before the first run. An image that has no time is not the one that had a time and stood at its place."""
        self.cfg.update(timezone="Asia/Tokyo", undated={"action": "convert"})
        for ext, day in ((".lsm", "2021-11-19"), (".czi", "2021-11-18")):
            with self.subTest(ext):
                a, b = (self.images({s: ["2021-11-18T03:00:00" if ext == ".czi" else "2021-11-18T15:00:00"]}).assign(ext=ext, rel=f"{s}/0{ext}", path=f"R/{s}/0{ext}")
                        for s in ("exp1", "exp2"))
                other = self.images({"exp1": ["2021-11-20T08:00:00"]}).assign(stem="l", rel="exp1/l.lsm", path="R/exp1/l.lsm")
                b["acquisition_date"] = ""
                t = pd.concat([a, b, other], ignore_index=True).assign(name_session=["exp1", "exp2", "exp1"], date_key=[day, "NODATE", "2021-11-20"], raw_parent="",
                                                                       action="convert", acquisition_date=[f"{day}T03:00:00", "", "2021-11-20T13:00:00"])      # as 1.4.0 left it
                os.makedirs(self.cfg["work_dir"], exist_ok=True)
                t.to_csv(self.last, index=False)
                pd.DataFrame([dict(session=s, date=d, organism_confirmed=o, description_confirmed=x, status="CONFIRMED", n_series=1, in_current_catalogue="True")
                              for s, d, o, x in (("exp1", day, "Ab", "leaf"), ("exp2", "NODATE", "Cd", "root"), ("exp1", "2021-11-20", "Ef", "stem"))]).to_csv(self.path, index=False)
                rows = pd.concat([x.assign(session=n, rel=f"{n}/0{ext}", path=f"R/{n}/0{ext}") for x, n in ((b, "exp1"), (a, "exp2"))] + [other], ignore_index=True)
                for _ in range(2):
                    folders = self.catalogue(rows)[0].out_folder.tolist()
                    self.assertEqual((folders[0], folders[2]), ("NODATE_Xx_exp1", "2021_11_20_Ef_stem"))
                self.start_again()

    def test_another_image_of_another_day_that_has_no_time(self):
        """Bio-Formats gives no time for an .oib or .oif, or for some .vsi: ImProc takes its day from the metadata, and the image is known by its place alone. FluoView counts from Image0001 in
        every folder, so another recording can lie there now. The same day: the same image, as far as anything says it."""
        self.cfg["timezone"] = "Asia/Tokyo"
        def rows(ext, day, lsm):
            kind = "acquisition_utc" if ext == ".vsi" else "acquisition_local"
            other = self.images({"exp1": [""]}).assign(rel="exp1/Image0001" + ext, path="R/exp1/Image0001" + ext, ext=ext, stem="Image0001", enrich=json.dumps({kind: day}))
            return pd.concat([other, self.images({"exp1": [lsm]})], ignore_index=True)
        for ext, day, name in ((".oib", "2022-04-05 11:30:10", ""), (".oib", "2020-02-10 13:07:52", "Ab leaf"),
                               (".vsi", "2022-04-05T01:30:10Z", ""), (".vsi", "2020-02-10T04:07:52Z", "Ab leaf")):        # a .vsi that holds its pixels itself has a time, elsewhere
            with self.subTest(ext=ext, day=day):
                was = rows(ext, "2020-02-10 13:07:52" if ext == ".oib" else "2020-02-10T04:07:52Z", "2021-11-18T13:00:00")          # as 1.4.0 left it
                was["acq_utc"] = ["2020-02-10T04:07:52Z" if ext == ".vsi" else "", ""]
                os.makedirs(self.cfg["work_dir"], exist_ok=True)
                was.assign(name_session="exp1", date_key=["2020-02-10", "2021-11-18"], raw_parent="", action="convert").to_csv(self.last, index=False)
                pd.DataFrame([dict(session="exp1", date=d, organism_confirmed=o, description_confirmed=x, status="CONFIRMED", n_series=1, in_current_catalogue="True")
                              for d, o, x in (("2020-02-10", "Ab", "leaf"), ("2021-11-18", "Cd", "root"))]).to_csv(self.path, index=False)
                now, said = self.names(rows(ext, day, "2021-11-18T08:00:00"))
                self.assertEqual(now, {"exp1/Image0001" + ext: name, "exp1/0.lsm": "Cd root"}, said)
                row = self.table().set_index("date").loc["2020-02-10"]                                     # what was confirmed stays in the table
                self.assertEqual((row.organism_confirmed, row.description_confirmed), ("Ab", "leaf"))
                self.start_again()

    def test_an_undated_image_of_a_lif_that_has_another_day_now(self):
        """It has the day of its file, which can change when the file is saved again with one more image."""
        self.cfg.update(timezone="Asia/Tokyo", undated={"action": "convert"})
        lif = self.images({"exp1": ["2021-11-18T03:00:00", "", "2021-11-22T03:00:00"]}).assign(rel="exp1/p.lif", path="R/exp1/p.lif", ext=".lif", stem="p", series=range(3))
        lsm = self.images({"exp1": ["2021-11-25T08:00:00"]})
        os.makedirs(self.cfg["work_dir"], exist_ok=True)
        pd.concat([lif[:2], lsm]).assign(name_session="exp1", date_key=["2021-11-18"] * 2 + ["2021-11-25"], raw_parent="", action="convert").to_csv(self.last, index=False)
        pd.DataFrame([dict(session="exp1", date=d, organism_confirmed="Ab", description_confirmed="leaf", status="CONFIRMED", n_series=1, in_current_catalogue="True")
                      for d in ("2021-11-18", "2021-11-25")]).to_csv(self.path, index=False)
        s, said = self.catalogue(pd.concat([lif, lsm], ignore_index=True))
        self.assertEqual([(r.series, r.out_folder, r.naming_status) for r in s[s.ext == ".lif"].itertuples()],
                         [(0, "2021_11_18_Ab_leaf", "CONFIRMED"), (1, "NODATE_Ab_leaf", "CONFIRMED"), (2, "2021_11_22_Xx_exp1", "TODO: organism not confirmed by owner")], said)

    def test_undated_images_of_a_lif_that_come_to_a_day_of_other_images(self):
        """None of its images had a time, and one with a time is recorded into it later: the others come to the row of that day, whose names were confirmed for another image."""
        self.cfg.update(timezone="Asia/Tokyo", undated={"action": "convert"})
        lif = self.images({"exp1": ["", "", "2021-11-18T09:00:00"]}).assign(rel="exp1/p.lif", path="R/exp1/p.lif", ext=".lif", stem="p", series=range(3))
        czi = self.images({"exp1": ["2021-11-18T05:00:00"]}).assign(rel="exp1/c.czi", path="R/exp1/c.czi", ext=".czi", stem="c")
        before, others = (pd.concat([czi, self.images({"exp1": [t]})]) for t in ("2021-11-25T13:00:00", "2021-11-25T08:00:00"))     # 1.4.0 had a later time for an .lsm
        days = {"NODATE": ("Ab", "leaf"), "2021-11-18": ("Ef", "stem"), "2021-11-25": ("Ab", "leaf")}
        os.makedirs(self.cfg["work_dir"], exist_ok=True)
        pd.concat([lif[:2], before]).assign(name_session="exp1", date_key=["NODATE", *days], raw_parent="", action="convert").to_csv(self.last, index=False)
        pd.DataFrame([dict(session="exp1", date=d, organism_confirmed=o, description_confirmed=x, status="CONFIRMED", n_series=1, in_current_catalogue="True")
                      for d, (o, x) in days.items()]).to_csv(self.path, index=False)
        now, said = self.names(pd.concat([lif[:2], others], ignore_index=True))
        self.assertEqual((now["exp1/c.czi"], now["exp1/0.lsm"]), ("Ef stem", "Ab leaf"), said)
        s, said = self.catalogue(pd.concat([lif, others], ignore_index=True))
        self.assertEqual(set(s[s.date_key == "2021-11-18"].naming_status), {"TODO: organism not confirmed by owner"}, said)
        self.assertEqual(s.date_key.tolist(), ["2021-11-18"] * 4 + ["2021-11-25"])
        self.assertIn("exp1 on 2021-11-18 (before: 2021-11-18: Ef stem; NODATE: Ab leaf)", said)

    def test_a_deconvolved_lsm_whose_raw_image_is_away(self):
        """It has no time of its own then. It is still the image at its place, and does not get the names of the images without a date."""
        self.cfg.update(timezone="Asia/Tokyo", undated={"action": "convert"})
        rows = self.images({"exp1": ["2021-11-18T15:00:00", "", ""]})
        rows[["stem", "file_class"]] = [["a", "raw"], ["a_decon", "deconvolved"], ["b", "raw"]]
        rows["rel"] = "exp1/" + rows.stem + ".lsm"
        rows["path"] = "R/" + rows.rel
        os.makedirs(self.cfg["work_dir"], exist_ok=True)
        rows.assign(name_session="exp1", date_key=["2021-11-19", "2021-11-19", "NODATE"], raw_parent=["", "R/exp1/a.lsm", ""],
                    acquisition_date=["2021-11-18T20:00:00", "", ""]).to_csv(self.last, index=False)      # as 1.4.0 left it
        pd.DataFrame([dict(session="exp1", date=d, organism_confirmed=o, description_confirmed=x, status="CONFIRMED", n_series=n, in_current_catalogue="True")
                      for d, o, x, n in (("2021-11-19", "Ab", "leaf", 2), ("NODATE", "Cd", "root", 1))]).to_csv(self.path, index=False)
        self.assertEqual(self.catalogue(rows)[0].out_folder.tolist(), ["2021_11_18_Ab_leaf"] * 2 + ["NODATE_Cd_root"])
        now, said = self.catalogue(rows[1:])
        self.assertEqual((set(now.naming_status), "exp1 on NODATE (before: NODATE: Cd root; 2021-11-19: Ab leaf)" in said), ({"TODO: organism not confirmed by owner"}, True), said)

    def test_a_project_that_1_4_0_never_saw(self):
        """It gets neither the list nor the column with the names of before."""
        rows = self.images({"exp1": ["2021-11-18T08:00:00", "2021-11-19T08:00:00"]})
        for n in (1, 2, 2):
            self.names(rows[:n])
            self.assertNotIn("confirmed_up_to_1.4.0", self.table())
        self.confirm({("exp1", "2021-11-18"): "Ab leaf"})
        now, said = self.names(rows)
        self.assertEqual((now, said, "confirmed_up_to_1.4.0" in self.table()), ({"exp1/0.lsm": "Ab leaf", "exp1/1.lsm": ""}, "", False))
        self.assertEqual([f for f in os.listdir(self.cfg["config_dir"]) if f.endswith(".csv")], ["sessions.csv"])

    def test_an_image_without_names_that_comes_back(self):
        """Nothing was confirmed in its session up to 1.4.0. The row was confirmed since then, for the other image."""
        rows = self.tokyo("18 15", "18 08")
        self.names(rows[1:])
        self.confirm({("exp1", "2021-11-18"): "Cd root"})
        for run in (1, 2):
            now, said = self.names(rows)
            self.assertEqual((set(now.values()), "(before: 2021-11-19: nothing; this row: Cd root)" in said), ({""}, run == 1), said)

    def test_a_copy_that_has_no_time_without_its_raw_image(self):
        """A deconvolved file has the time of its raw image. When that is away and images without a time are converted, it comes into the row NODATE."""
        self.cfg.update(timezone="Asia/Tokyo", undated={"action": "convert"})
        rows = pd.concat([self.images({"exp1": ["2021-11-18T15:00:00"]}), pd.DataFrame([
            series_row(path="R/exp1/0_decon.vsi", rel="exp1/0_decon.vsi", session="exp1", stem="0_decon", file_class="deconvolved", acquisition_date=""),
            series_row(path="R/exp1/u.tif", rel="exp1/u.tif", session="exp1", stem="u", acquisition_date="")])], ignore_index=True)
        t = rows.assign(name_session="exp1", date_key=["2021-11-19", "2021-11-19", "NODATE"], raw_parent=["", "R/exp1/0.lsm", ""], action="convert",
                        acquisition_date=["2021-11-18T20:00:00", "", ""])                  # as 1.4.0 left it
        os.makedirs(self.cfg["work_dir"], exist_ok=True)
        t.to_csv(self.last, index=False)
        pd.DataFrame([dict(session="exp1", date=d, organism_confirmed=o, description_confirmed=x, status="CONFIRMED", n_series=n, in_current_catalogue="True")
                      for d, o, x, n in (("2021-11-19", "Ab", "leaf", 2), ("NODATE", "Cd", "root", 1))]).to_csv(self.path, index=False)
        self.assertEqual(self.catalogue(rows)[0].out_folder.tolist(), ["2021_11_18_Ab_leaf", "2021_11_18_Ab_leaf", "NODATE_Cd_root"])
        for run in (1, 2):
            now, said = self.names(rows[1:])
            self.assertEqual((set(now.values()), "exp1 on NODATE (before: NODATE: Cd root; 2021-11-19: Ab leaf)" in said), ({""}, run == 1), said)

    def test_a_copy_whose_raw_image_was_away_in_the_last_run_of_1_4_0(self):
        """It had no time then and stood in the row NODATE. Now it has the time of its raw image: what it had there is known all the same."""
        self.cfg.update(timezone="Asia/Tokyo", undated={"action": "convert"})
        for ext in (".vsi", ".lsm"):
            with self.subTest(ext):
                copy = pd.DataFrame([series_row(path=f"R/exp1/0_decon{ext}", rel=f"exp1/0_decon{ext}", session="exp1", stem="0_decon", ext=ext, file_class="deconvolved",
                                                acquisition_date="")])
                rows = pd.concat([self.images({"exp1": ["2021-11-18T15:00:00", "2021-11-18T08:00:00"]}), copy], ignore_index=True)
                os.makedirs(self.cfg["work_dir"], exist_ok=True)
                rows[1:].assign(name_session="exp1", date_key=["2021-11-18", "NODATE"], raw_parent="", action="convert",
                                acquisition_date=["2021-11-18T13:00:00", ""]).to_csv(self.last, index=False)                      # as 1.4.0 left it
                pd.DataFrame([dict(session="exp1", date=d, organism_confirmed=o, description_confirmed=x, status="CONFIRMED", n_series=1, in_current_catalogue="True")
                              for d, o, x in (("2021-11-18", "Ab", "leaf"), ("NODATE", "Cd", "root"))]).to_csv(self.path, index=False)
                self.assertEqual(self.names(rows[1:2])[0], {"exp1/1.lsm": "Ab leaf"})
                for run in (1, 2):
                    now, said = self.names(rows)
                    self.assertEqual((set(now.values()), "NODATE: Cd root" in said), ({""}, run == 1), said)
                self.start_again()

    def test_1_4_0_used_again_while_an_image_was_away(self):
        """A person confirmed the row of 1.4.0 for the image that stood there. The other one, which stands in it since 1.4.1, does not get these names when it comes back."""
        rows = self.tokyo("18 15", "19 15")
        self.assertEqual(set(self.names(rows)[0].values()), {""})
        self.names(rows[:1], "1.4.0")
        self.confirm({("exp1", "2021-11-19"): "Ab leaf"})
        self.names(rows[:1], "1.4.0")
        self.names(rows[:1])
        for run in (1, 2):
            now, said = self.names(rows)
            self.assertEqual((now["exp1/1.lsm"], "exp1 on 2021-11-19 (before:" in said), ("", run == 1), said)

    def test_a_folder_whose_name_begins_with_a_space(self):
        self.cfg["timezone"] = "Asia/Tokyo"
        rows = self.images({" exp1": ["2021-11-18T15:00:00"]})
        self.catalogue(rows, "1.4.0")
        self.confirm({(" exp1", "2021-11-19"): "Ab leaf"})
        moved = rows.assign(session="exp2", rel="exp2/0.lsm", path="R/exp2/0.lsm")
        self.assertIn("(before:  exp1 on 2021-11-19: Ab leaf)".replace("  ", " "), self.names(moved)[1])
        self.confirm({("exp2", "2021-11-18"): "Gh bud"})
        for _ in range(2):
            now, said = self.names(moved)
            self.assertEqual((now, "WARNING" in said), ({"exp2/0.lsm": "Gh bud"}, False), said)

    def test_a_list_that_was_cut(self):
        """The disk was full while the program wrote it, or a person shortened it."""
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        self.names(rows[:1])
        path = os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv")
        with open(path) as fh:
            text = fh.read()
        for cut in range(len(text.splitlines()[0]) + 2, len(text.splitlines()[0]) + 40, 7):
            with open(path, "w") as fh:
                fh.write(text[:cut])
            with self.subTest(cut):
                self.assertIsNone(lsm_names.read_images(path, lambda text: None))

        class Full(Exception):
            pass
        def full(t, file=None, **kw):
            with open(file, "w") as fh:
                fh.write("path,rel\nR/ex")
            raise Full
        with mock.patch.object(pd.DataFrame, "to_csv", full), self.assertRaises(Full):
            with open(path, "w") as fh:
                fh.write(text)
            self.catalogue(rows)
        with open(path) as fh:
            self.assertEqual(fh.read(), text)

    def test_what_is_said_of_a_day_is_not_said_of_an_image(self):
        """The person had read the names of a day for a new image. An image that had these names itself comes back later: it is named, once."""
        rows = self.tokyo("18 15", "18 16", names={19: "Ab leaf"})
        new = self.images({"exp1": ["2021-11-18T15:00:00", "2021-11-18T16:00:00", "2021-11-18T17:00:00"]})
        self.names(new[2:])
        self.confirm({("exp1", "2021-11-18"): "Cd root"})
        self.assertEqual(self.names(new[2:])[0], {"exp1/2.lsm": "Cd root"})
        now, said = self.names(pd.concat([rows[:1], new[2:]], ignore_index=True))
        self.assertEqual((set(now.values()), "(before: row of 2021-11-19: Ab leaf; 2021-11-19: Ab leaf; this row: Cd root)" in said), ({""}, True), said)
        self.confirm({("exp1", "2021-11-18"): "Cd root"})
        self.assertEqual(set(self.names(new)[0].values()), {"Cd root"})

    def test_without_the_catalogue_of_1_4_0(self):
        """The work folder was deleted: nothing shows which image stood in which row."""
        rows = self.tokyo("18 15", "19 15", names={19: "Cd root", 20: "Ef stem"})
        os.remove(self.last)
        self.opened_once(rows, (18, 19), 2)
        self.assertEqual(self.table()["confirmed_up_to_1.4.0"].tolist()[:2], ["row of 2021-11-19: Cd root", "row of 2021-11-20: Ef stem; 2021-11-19: Cd root"])

    def test_another_image_at_the_same_place(self):
        """The file was replaced, or another disk has a file with the same path in its source folder: another time of acquisition is another image."""
        rows = self.tokyo("18 15", "17 15", names={19: "Cd root", 18: "Ab leaf"})
        other = self.images({"exp1": ["2021-11-18T16:00:00", "2021-11-17T15:00:00"]})
        self.assertEqual(self.names(other)[0], {"exp1/0.lsm": "", "exp1/1.lsm": "Ab leaf"})
        self.start_again()
        rows = self.tokyo("17 08", "18 15", names={17: "Ab leaf", 19: "Cd root"})
        self.names(rows[:1])                                                                # the second one is away, and another one is there when it could come back
        other = self.images({"exp1": ["2021-11-17T08:00:00", "2021-11-20T08:00:00"]})
        self.assertEqual(self.names(other)[0], {"exp1/0.lsm": "Ab leaf", "exp1/1.lsm": ""})

    def test_columns_that_a_person_deleted_before_the_first_run(self):
        for columns in (["status"], ["in_current_catalogue"], ["status", "n_series", "organism_proposed", "organism_evidence", "description_proposed", "in_current_catalogue"]):
            for empty in (False, True):
                with self.subTest(f"{columns} {empty}"):
                    rows = self.tokyo("18 08", "18 15", "19 15", names={18: "Ab leaf", 19: "Cd root", 20: "Ef stem"})
                    t = self.table()
                    (t.assign(**dict.fromkeys(columns, "")) if empty else t.drop(columns=columns)).to_csv(self.path, index=False)
                    self.assertEqual(list(self.names(rows)[0].values()), ["", "", "Ef stem"])
                    self.start_again()

    def test_a_row_stays_while_one_of_its_images_is_away(self):
        rows = self.tokyo("18 15", "18 16", "19 15", names={19: "Cd root", 20: "Ef stem"})
        self.assertEqual(list(self.names(rows[:1])[0].values()), ["Cd root"])
        self.assertEqual(self.table().date.str[8:].tolist(), ["18", "19", "20"])
        self.confirm({("exp1", "2021-11-20"): "Gh bud"})                                    # a waiting row is put right
        self.assertEqual(list(self.names(rows)[0].values()), ["Cd root", "Cd root", ""])     # Ef stem, or Gh bud?
        self.confirm({("exp1", "2021-11-19"): "Gh bud"})
        for there in (rows, rows[:2], rows):
            self.assertEqual(list(self.names(there)[0].values()), ["Cd root", "Cd root", "Gh bud"][:len(there)])
        self.assertEqual(self.table().date.str[8:].tolist(), ["18", "19"])

    def test_a_run_that_stopped_before_its_catalogue(self):
        """The table of 1.4.1 is there, and the catalogue is still that of 1.4.0: what the first run did, and what a person confirmed since, holds."""
        rows = self.tokyo("18 08", "18 15", "19 15", names={18: "Ab leaf", 19: "Cd root", 20: "Ef stem"})
        for _ in range(2):
            cat.assign_dates_and_names(rows, self.cfg, all_sessions=["exp1"], log=lambda text: None)
        self.confirm({("exp1", "2021-11-18"): "Gh bud"})
        for _ in range(2):
            now, said = self.names(rows)
            self.assertEqual((list(now.values()), "WARNING" in said), (["Gh bud", "Gh bud", "Ef stem"], False), said)

    def test_names_do_not_go_into_the_empty_row_of_another_configuration(self):
        """exp1 of the other one has no .lsm, and its image was away in the first run: nothing says that a row without names is of an image that had none."""
        self.cfg["timezone"] = "Asia/Tokyo"
        x = self.images({"exp1": ["2021-11-18T15:00:00"]})
        self.catalogue(self.images({"exp1": ["2021-11-18T09:00:00"]}).assign(path="Q/exp1/c.czi", rel="exp1/c.czi", ext=".czi", root="Q"), "1.4.0")
        self.catalogue(x, "1.4.0")                                                          # the row of the 18th is there, without names and without its image
        self.confirm({("exp1", "2021-11-19"): "Ab leaf"})
        for run in (1, 2):
            now, said = self.names(x)
            self.assertEqual((now, "have no confirmed names now" in said), ({"exp1/0.lsm": ""}, run == 1), said)

    def test_the_list_is_written_after_a_run_that_stopped_before_it_was(self):
        rows = self.tokyo("18 15", names={19: "Ab leaf"})
        path = os.path.join(self.cfg["config_dir"], "lsm_names_up_to_1.4.0.csv")
        cat.assign_dates_and_names(rows, self.cfg, all_sessions=["exp1"], log=lambda text: None)
        os.remove(path)                                                                     # stopped after sessions.csv: neither the list nor the catalogue is there
        self.names(rows)
        self.assertTrue(os.path.exists(path))
        self.confirm({("exp1", "2021-11-18"): "Ab leaf"})
        later = pd.concat([rows, self.images({"exp2": ["2022-02-10T08:00:00", "2022-02-10T09:00:00"]})], ignore_index=True)
        self.names(later[:2])
        self.confirm({("exp2", "2022-02-10"): "Cd root"})
        now, said = self.names(later)
        self.assertEqual((list(now.values()), "WARNING" in said), (["Ab leaf", "Cd root", "Cd root"], False), said)

    def test_a_first_run_that_stopped_while_images_were_away(self):
        """The names that a person writes after it are of the images that were there."""
        for names, days in (({}, None), ({19: "Cd root"}, None), ({19: "Cd root"}, "2021-12-24")):
            with self.subTest(f"{names} {days}"):
                rows = self.tokyo("18 08", "18 15", "19 08", names=names)
                cat.assign_dates_and_names(rows[1:], self.cfg, all_sessions=["exp1"], log=lambda text: None)
                self.confirm({("exp1", "2021-11-18"): "Gh bud"})
                if days:                                                                    # the catalogue of 1.4.0 was copied since: it has another time
                    at = pd.Timestamp(days).timestamp()
                    os.utime(self.last, (at, at))
                for run in (1, 2, 3):
                    now, said = self.names(rows)
                    self.assertEqual((now["exp1/0.lsm"], "have no confirmed names now" in said), ("", run == 1), said)
                self.start_again()

    def test_images_that_1_4_0_held_because_of_a_long_path(self):
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        t = pd.read_csv(self.last, dtype=str, keep_default_na=False)
        t.assign(action="hold:PATH_TOO_LONG").to_csv(self.last, index=False)
        now, said = self.names(rows)
        self.assertEqual((list(now.values()), "(before: 2021-11-18: Ab leaf; 2021-11-19: Cd root)" in said), (["", ""], True), said)

    def test_a_row_that_a_person_adds(self):
        """After the first run it counts as it is, except for an image that had other names."""
        rows = self.tokyo("17 15", "18 15", names={18: "Ab leaf"})
        self.names(rows)
        t = self.table()
        t.loc[1, ["organism_confirmed", "description_confirmed"]] = ["Ab", "leaf"]
        mine = pd.DataFrame([dict(session="exp1", date=f"2021-11-{d}", organism_confirmed="Gh", description_confirmed="bud") for d in (17, 21)])
        pd.concat([t[1:], mine]).to_csv(self.path, index=False)
        later = self.images({"exp1": ["2021-11-17T15:00:00", "2021-11-18T15:00:00", "2021-11-21T08:00:00"]})
        for run in (1, 2, 3):
            now, said = self.names(later)
            self.assertEqual((list(now.values()), "exp1 on 2021-11-17 (before: 2021-11-18: Ab leaf; this row: Gh bud)" in said), (["", "Ab leaf", "Gh bud"], run == 1), said)

    def test_a_table_that_is_filled_anew(self):
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        self.names(rows)
        os.remove(self.path)
        self.names(rows)
        self.confirm({("exp1", "2021-11-18"): "Gh bud"})
        for there in (rows, rows[:1], rows):
            now, said = self.names(there)
            self.assertEqual((set(now.values()), "WARNING" in said), ({"Gh bud"}, False), said)

    def test_names_with_the_sign_between_the_names(self):
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        t = self.table()
        t.loc[1, "description_confirmed"] = "root; tip"
        t.to_csv(self.path, index=False)
        self.opened_once(rows, (18,))
        self.assertEqual(self.table()["confirmed_up_to_1.4.0"][0], "2021-11-18: Ab leaf; 2021-11-19: Cd root, tip")

    def test_an_older_copy_of_the_table_is_put_back(self):
        """Of 1.4.0, or of 1.4.1 from before an image came back."""
        rows = self.tokyo("18 08", "18 15", names={18: "Ab leaf", 19: "Cd root"})
        with open(self.path, "rb") as fh:
            copies = [fh.read()]
        self.names(rows[:1])
        with open(self.path, "rb") as fh:
            copies.append(fh.read())
        self.names(rows)
        for copy in copies:
            with open(self.path, "wb") as fh:
                fh.write(copy)
            self.opened_once(rows, (18,))

    def test_a_table_that_a_person_wrote_and_images_that_are_not_there(self):
        self.cfg["timezone"] = "Asia/Tokyo"
        rows = self.images({"exp1": ["2021-11-18T15:00:00"], "exp2": ["2021-11-18T15:00:00"]})
        pd.DataFrame([dict(session="exp1", date="2021-11-18", organism_confirmed="Ab", description_confirmed="leaf")]).to_csv(self.path, index=False)
        self.assertIn("exp1 on 2021-11-18 (before: 2021-11-18: Ab leaf; new images: nothing)", self.catalogue(rows)[1])      # or of 1.4.0, with its columns deleted?
        self.confirm({("exp1", "2021-11-18"): "Ab leaf"})
        for _ in range(2):
            s, said = self.catalogue(rows)
            self.assertEqual((s.out_folder[0], "WARNING" in said), ("2021_11_18_Ab_leaf", False), said)
        self.start_again()
        self.catalogue(rows, "1.4.0")
        self.confirm({("exp1", "2021-11-19"): "Ab leaf", ("exp2", "2021-11-19"): "Cd root"})
        s, said = self.catalogue(rows[:1])                                                   # exp2 cannot be read today: its row waits
        self.assertIn("exp2 on 2021-11-19", said)
        s, said = self.catalogue(rows)
        self.assertEqual(s.out_folder.tolist(), ["2021_11_18_Ab_leaf", "2021_11_18_Cd_root"])
        self.assertNotIn("WARNING", said)

    def test_what_was_made_of_an_lsm_goes_with_it(self):
        self.cfg["timezone"] = "Asia/Tokyo"
        a = self.images({"exp1": ["2021-11-18T15:00:00"]}).iloc[0].to_dict()
        rows = pd.DataFrame([a, series_row(path="R/exp1/0_decon.vsi", rel="exp1/0_decon.vsi", session="exp1", stem="0_decon", file_class="deconvolved",
                                           acquisition_date="2021-12-01T00:00:00")])
        s = cat.assign_dates_and_names(rows, self.cfg, all_sessions=["exp1"])
        self.assertEqual((s.raw_parent[1], [str(d) for d in s.acq_local_date]), ("R/exp1/0.lsm", ["2021-11-18"] * 2))
        days, lsm = cat.days_up_to_1_4_0(s, "Asia/Tokyo")
        self.assertEqual(([str(d) for d in days], lsm), (["2021-11-19"] * 2, [True] * 2))


if __name__ == "__main__":
    unittest.main()
