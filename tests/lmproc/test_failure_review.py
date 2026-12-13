# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
LmProc findings of the failure-path review (package 14, changed after 1.1.0, planned as 1.2.0; docs/FAILURE_REVIEW.md
rows D1 and S1).

Purpose
    D1  lmproc.dedupe: a container whose pixel files cannot be hashed was kept (correct: identity not proven) but the
        only trace was a log line. Now catalog_files.csv says in column `reason` that its duplicate check was not done,
        and the log gives the number of such containers.
    S1  lmproc.spectral.lif_windows: in a multi-sequence LAS X acquisition, a channel whose SequentialSettingIndex
        has no sequence definition took detector, band and lasers from the master setting and reported the band as
        read 'exact', with no row in spectral_missing.csv. Now the band is flagged master_setting_only and a missing
        row (field sequence_setting) names the index.
Inputs
    synthetic cellSens-like .vsi/.ets pairs written here; a minimal LAS X image element (no .lif file is read)
How to run
    python -m unittest discover -s tests/lmproc -v
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import sys
import tempfile
import types
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from lmproc import analysis as an  # noqa: E402
from lmproc import catalog as cat  # noqa: E402
from lmproc import dedupe as dd  # noqa: E402
from lmproc import spectral as spx  # noqa: E402

TEMPLATE = os.path.join(REPO, "config", "lmproc", "pipeline.example.yaml")


def template_cfg(tmp):
    import yaml
    with open(TEMPLATE, encoding="utf8") as fh:
        cfg = yaml.safe_load(fh)
    cfg["timezone"] = "Etc/GMT+8"                 # invented test site
    cfg.update(config_dir=tmp, output_root=os.path.splitdrive(tmp)[0] + os.sep + "o",
               work_dir=os.path.join(tmp, "wd"))
    return cfg


def write_vsi(folder, stem, payload):
    os.makedirs(os.path.join(folder, f"_{stem}_", "stack1"), exist_ok=True)
    with open(os.path.join(folder, stem + ".vsi"), "wb") as fh:
        fh.write(b"VSIHEADER" + stem.encode())
    with open(os.path.join(folder, f"_{stem}_", "stack1", "frame_t.ets"), "wb") as fh:
        fh.write(payload)


class TestUnhashedContainers(unittest.TestCase):
    def test_reason_and_count(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_fail_")
        root = os.path.join(tmp, "data")
        write_vsi(os.path.join(root, "a"), "img_01", b"\x01" * 4096)
        write_vsi(os.path.join(root, "b"), "img_01", b"\x01" * 4096)      # same size: both would be hashed
        bad = os.path.join(root, "b", "_img_01_", "stack1", "frame_t.ets")
        real = dd.file_sha256

        def sha(path, *a, **k):
            if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(bad)):
                raise PermissionError(13, "Permission denied", path)
            return real(path, *a, **k)

        lines = []
        with mock.patch.object(dd, "file_sha256", side_effect=sha):
            files = cat.classify_files(cat.walk_sources([root]), template_cfg(tmp),
                                       cache_csv=os.path.join(tmp, "h.csv"), log=lines.append)
        files = files.set_index("path")
        b = files.loc[os.path.join(root, "b", "img_01.vsi")]
        self.assertEqual(b.file_class, "raw")                              # kept: identity not proven
        self.assertIn("content duplicate check not done: a pixel file could not be hashed (PermissionError",
                      b.reason)
        self.assertIn("pixel duplicate check not done", b.reason)
        a = files.loc[os.path.join(root, "a", "img_01.vsi")]
        self.assertNotIn("check not done", str(a.reason))
        self.assertTrue(any("duplicate check NOT done for 1 container(s)" in str(x) for x in lines), lines)

    def test_unchanged_when_everything_is_readable(self):
        tmp = tempfile.mkdtemp(prefix="lmproc_fail_")
        root = os.path.join(tmp, "data")
        write_vsi(os.path.join(root, "a"), "img_01", b"\x01" * 4096)
        write_vsi(os.path.join(root, "b"), "img_01", b"\x01" * 4096)
        lines = []
        files = cat.classify_files(cat.walk_sources([root]), template_cfg(tmp),
                                   cache_csv=os.path.join(tmp, "h.csv"), log=lines.append)
        self.assertEqual(int((files.file_class == "duplicate").sum()), 1)
        self.assertFalse(files.reason.astype(str).str.contains("check not done").any())
        self.assertFalse(any("NOT done" in str(x) for x in lines))


def two_sequence_xml(index_of_third_channel: int):
    """LAS X-like image element with two sequence definitions; channel 2 names `index_of_third_channel`."""
    x = f"""<Element Name="img"><Data><Image>
      <ImageDescription><Channels>
        <ChannelDescription><ChannelProperty><Key>DetectorName</Key><Value>HyD S 2</Value></ChannelProperty>
           <ChannelProperty><Key>SequentialSettingIndex</Key><Value>0</Value></ChannelProperty></ChannelDescription>
        <ChannelDescription><ChannelProperty><Key>DetectorName</Key><Value>HyD S 2</Value></ChannelProperty>
           <ChannelProperty><Key>SequentialSettingIndex</Key><Value>1</Value></ChannelProperty></ChannelDescription>
        <ChannelDescription><ChannelProperty><Key>DetectorName</Key><Value>HyD S 2</Value></ChannelProperty>
           <ChannelProperty><Key>SequentialSettingIndex</Key><Value>{index_of_third_channel}</Value></ChannelProperty>
           </ChannelDescription>
      </Channels></ImageDescription>
      <Attachment Name="HardwareSetting">
        <ATLConfocalSettingDefinition>
          <Spectro><MultiBand Channel="2" LeftWorld="499" RightWorld="530"/></Spectro>
          <AotfList><Aotf><LaserLineSetting LaserLine="488" IntensityDev="6"/></Aotf></AotfList>
          <DetectorList><Detector Name="HyD S 2" Channel="2" ScanType="Internal" Type="HyD"/></DetectorList>
        </ATLConfocalSettingDefinition>
        <LDM_Block_Sequential><LDM_Block_Sequential_List>
          <ATLConfocalSettingDefinition><AotfList><Aotf><LaserLineSetting LaserLine="488" IntensityDev="6"/></Aotf></AotfList>
            <DetectorList><Detector Name="HyD S 2" Channel="2" ScanType="Internal"/></DetectorList>
          </ATLConfocalSettingDefinition>
          <ATLConfocalSettingDefinition><AotfList><Aotf><LaserLineSetting LaserLine="561" IntensityDev="4"/></Aotf></AotfList>
            <DetectorList><Detector Name="HyD S 2" Channel="2" ScanType="Internal"/></DetectorList>
          </ATLConfocalSettingDefinition>
        </LDM_Block_Sequential_List></LDM_Block_Sequential>
      </Attachment></Image></Data></Element>"""
    return ET.fromstring(x)


class FakeLif:
    def __init__(self, xe):
        self.images = [types.SimpleNamespace(path="img", xml_element=xe, parent_image=None)]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TestSequenceWithoutDefinition(unittest.TestCase):
    def windows(self, index):
        import liffile
        tmp = tempfile.mkdtemp(prefix="lmproc_fail_")
        acfg = an.settings(template_cfg(tmp), REPO)
        chans = [dict(index=k, name=f"ch{k}", role="FL", colour="green") for k in range(3)]
        with mock.patch.object(liffile, "LifFile", lambda p: FakeLif(two_sequence_xml(index))):
            return spx.lif_windows("fake.lif", "img", 0, chans, acfg)

    def test_index_beyond_the_definitions_is_flagged(self):
        w = self.windows(2)                                   # two definitions: indices 0 and 1 only
        c = {r["channel"]: r for r in w["channels"]}
        self.assertEqual(c[2]["band_confidence"], "master_setting_only")
        self.assertIn("no definition for sequence 2", c[2]["band_source"])
        rows = [m for m in w["missing"] if m["field"] == "sequence_setting"]
        self.assertEqual(len(rows), 1, w["missing"])
        self.assertEqual(rows[0]["channel"], 2)
        self.assertIn("SequentialSettingIndex 2 but only 2 sequence definitions", rows[0]["reason"])

    def test_defined_indices_are_unchanged(self):
        w = self.windows(1)
        self.assertFalse([m for m in w["missing"] if m["field"] == "sequence_setting"])
        c = {r["channel"]: r for r in w["channels"]}
        self.assertEqual(c[2]["band_confidence"], "master_setting_only")     # Spectro only in the master (1.1.0)
        self.assertIn("561", c[2]["excitation"])                             # lasers of its own sequence


if __name__ == "__main__":
    unittest.main()
