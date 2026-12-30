# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/vem/test_older_sessions.py -- the older containers of Dragonfly, ORSZ and ORSD (read since 1.5).

Purpose
    One made-up session is written in the three containers (synth.container_bytes). Every step has to give the same tables and the
    same exported TIFFs from each. A container whose index and records do not belong together is refused, with the reason.
How to run (repository root)
    python -m unittest tests.emproc.vem.test_older_sessions
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import contextlib
import io
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
import tifffile

ROOT = Path(__file__).resolve().parents[3]
for _p in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import synth  # noqa: E402
from emproc.vem import caifz  # noqa: E402
from emproc.vem.config import Config  # noqa: E402
from emproc.vem.steps import load_step  # noqa: E402
from emproc.vem.steps.versions import read_header  # noqa: E402

OLDER = ("ORSZ", "ORSD")


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def run_step(self, step, path, work):
        rest = synth.config_dict(self.dataset, work, export=True) if hasattr(self, "dataset") else {"work_dir": str(work), "session_read": {}}
        cfg = Config(dict(rest, session={"path": str(path), "tag": "t"}))
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = load_step(step).run(cfg)
        return code, out.getvalue()


class SameSessionInThreeContainers(Case):
    def test_every_step_gives_the_same_tables_and_files(self):
        self.dataset = synth.write_dataset(self.dir / "source")
        results = {}
        for container in ("CAIFZ", *OLDER):
            folder = self.dir / container
            folder.mkdir()
            path = folder / "s.ORSSession"
            synth.write_session(path, container=container)
            self.assertEqual(path.read_bytes()[:4], container[:4].encode())
            tables = {}
            for step in ("session_index", "session_read", "morpho", "mesh", "traced"):
                code, text = self.run_step(step, path, folder / "work")
                self.assertEqual(code, 0, f"{container} {step}\n{text}")
                for f in sorted((folder / "work" / step).rglob("*")):
                    if f.name == "session_tags.csv":                            # the size and the time of the file itself
                        continue
                    if f.suffix == ".csv":
                        tables[f"{step}/{f.name}"] = pd.read_csv(f, dtype=str, keep_default_na=False)
                    elif f.suffix == ".tif":
                        tables[f"{step}/{f.name}"] = tifffile.imread(f)
            results[container] = tables
        first = results["CAIFZ"]
        self.assertGreater(len(first), 8)
        self.assertGreater(sum(isinstance(t, np.ndarray) for t in first.values()), 2)
        for container in OLDER:
            self.assertEqual(set(results[container]), set(first))
            for name, table in first.items():
                with self.subTest(container=container, table=name):
                    other = results[container][name]
                    if isinstance(table, np.ndarray):
                        np.testing.assert_array_equal(other, table)
                        continue
                    if name.startswith("session_read/reader_validation"):       # the first two rows count bytes and name the way
                        table, other = table.iloc[2:], other.iloc[2:]
                    pd.testing.assert_frame_equal(other.drop(columns="seconds", errors="ignore"),
                                                  table.drop(columns="seconds", errors="ignore"))

    def test_names_of_labels_and_the_mark_of_the_file(self):
        for container in OLDER:
            path = self.dir / f"{container}.ORSSession"
            scene = synth.write_session(path, container=container)
            idx, records, objs = caifz.load_session(path)
            self.assertEqual((idx["version"], len(records)), (container, scene["n_records"]))
            labels = next(o for o in objs if o["title"] == "labels 1")
            self.assertEqual(caifz.read_caifz_label_names(path, records, labels), scene["names"])
            self.assertEqual(read_header(str(path))[0], container)


class IndexAndRecordsBelongTogether(Case):
    def spoiled(self, container, change):
        path = self.dir / f"{container}.ORSSession"
        synth.write_session(path, container=container)
        data = path.read_bytes()
        start = struct.unpack("<Q", data[4:12])[0]
        path.write_bytes(change(data[:start], data[start:]))
        return path

    def refused(self, path, words):
        with self.assertRaisesRegex(ValueError, words):
            caifz.load_session(path)
        try:
            code, text = self.run_step("session_read", path, self.dir / "work")
        except ValueError:                                              # an index that cannot be found: the command line says it in one line
            return
        self.assertEqual(code, 1, text)
        self.assertRegex(text, words)

    def test_places_that_do_not_fit(self):
        def other_place(body, xml):                                     # the image is said to begin one byte later
            return body + re.sub(rb"<DataOffset>(\d+)<", lambda m: b"<DataOffset>%d<" % (int(m[1]) + 1), xml)

        def unnamed(body, xml):
            return body + re.sub(rb"<DataOffset>\d+</DataOffset>", b"", xml)

        def twice(body, xml):
            first = re.search(rb"<RecordOffsetP>(\d+)<", xml)[1]
            return body + re.sub(rb"<RecordOffsetL>\d+<", b"<RecordOffsetL>%s<" % first, xml, count=1)

        def cut(body, xml):
            return body

        def longer(body, xml):                                          # the first record says that it is longer than the file
            return body[:12] + struct.pack("<Q", 2 ** 40) + body[20:] + xml
        for container in OLDER:
            for change, words in ((other_place, "where no record begins"), (unnamed, "1 of .* records are named nowhere"),
                                  (twice, "that belongs to TreeData already"), (cut, "its index begins at byte"), (longer, "more than the file holds|Zstandard frame|segment")):
                with self.subTest(container=container, change=change.__name__):
                    self.refused(self.spoiled(container, change), words)

    def test_an_empty_region_has_no_record(self):
        mask = np.zeros((3, 8, 9), bool)
        mask[1, 2:5, 3:7] = True
        for container in ("CAIFZ", *OLDER):
            nodes = [synth._roi("full", mask), synth._roi("empty", mask)]
            nodes[1].records = []
            path = self.dir / f"empty_{container}.ORSSession"
            path.write_bytes(synth.container_bytes(synth.Node("XVision_Objects", {"Version": "x"}, children=nodes), container))
            _idx, records, objs = caifz.load_session(path)
            by_title = {o["title"]: o for o in objs}
            self.assertEqual(sum(e - b + 1 for b, e in zip(*caifz.read_caifz_roi_runs(path, records, by_title["full"]))), mask.sum())
            if container == "CAIFZ":                                    # there an object without a record is not in the list at all
                self.assertNotIn("empty", by_title)
            else:
                self.assertEqual(caifz.read_caifz_roi_runs(path, records, by_title["empty"])[0].size, 0)

    def test_names_of_dragonfly_2021(self):
        """Its slot has another name and holds the texts alone, from label 0 on."""
        volume = np.zeros((3, 8, 9), np.uint8)
        volume[1, 2:5, 3:7], volume[2, 2:5, 3:7] = 1, 3
        for container in OLDER:
            for texts, size in ((["", "cell", "", "wall"], 4), (["", "cell", "", "wall"], 5), (["", "", "", ""], 4)):
                node, _tree = synth._multiroi("labels", volume, {}, np.random.default_rng(0))
                node.children = [c for c in node.children if "Scalars" not in c.tag]
                node.children.append(synth.Node("InternalScalarValues_2", children=[synth.Node("size", text=str(size))],
                                                records=[["".join(t + "\0" for t in texts).encode("utf-16-be")]]))
                path = self.dir / f"{container}{size}{texts[1]}.ORSSession"
                root = synth.Node("XVision_Objects", {"Version": "2021"}, children=[node])
                path.write_bytes(synth.container_bytes(root, container))
                _idx, records, objs = caifz.load_session(path)
                with self.subTest(container=container, size=size):
                    if size == 5:
                        with self.assertRaisesRegex(ValueError, "holds 4 texts, the XML says 5"):
                            caifz.read_caifz_label_names(path, records, objs[0])
                    else:
                        self.assertEqual(caifz.read_caifz_label_names(path, records, objs[0]),
                                         {k: t for k, t in enumerate(texts) if t})

    def test_names_that_end_in_the_middle(self):
        whole = struct.pack("<Q", 1) + "cell\0".encode("utf-16-be") + struct.pack("<Q", 2) + "\0".encode("utf-16-be")
        self.assertEqual([e[8:].decode("utf-16-be").rstrip("\0") for e in caifz._name_entries(whole)], ["cell", ""])
        for data in (whole[:12], whole + b"\1\0\0"):
            with self.assertRaisesRegex(ValueError, "in the middle of an entry"):
                list(caifz._name_entries(data))


class MeasuresAreNotNames(Case):
    def test_the_third_measure_of_the_labels_is_not_read_as_their_names(self):
        """LabelScalars and InternalScalars both have an element ScalarValues_2. The names are in InternalScalars, whatever comes last."""
        volume = np.zeros((3, 8, 9), np.uint8)
        volume[1, 2:5, 3:7] = 1
        for container in ("CAIFZ", *OLDER):
            for measures_last in (True, False):
                node, _tree = synth._multiroi("labels", volume, {1: "cell"}, np.random.default_rng(0))
                scalars = next(c for c in node.children if c.tag == "LabelScalars")
                scalars.children = [synth.Node(f"ScalarValues_{k}", records=[[np.arange(2.0).tobytes()]]) for k in range(3)]
                node.children.remove(scalars)
                node.children.insert(len(node.children) if measures_last else 0, scalars)
                path = self.dir / f"{container}{measures_last}.ORSSession"
                root = synth.Node("XVision_Objects", {"Version": "synthetic"}, children=[node])
                path.write_bytes(synth.container_bytes(root, container))
                _idx, records, objs = caifz.load_session(path)
                with self.subTest(container=container, measures_last=measures_last):
                    self.assertEqual(caifz.read_caifz_label_names(path, records, objs[0]), {1: "cell"})


if __name__ == "__main__":
    unittest.main()
