"""The light in the OME metadata of .oir, .lsm and .oib files (lmproc/light_sources.py; known issues 560 and 561). Made-up settings in the form of public files.
Run: python -m unittest tests/lmproc/test_light_sources.py      Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060"""
import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from lmproc import bf, light_sources as ls, spectral  # noqa: E402

CHANNEL = "<channel id='{0}'><name>{0}</name><detection><startWavelength>{1}</startWavelength><endWavelength>{2}</endWavelength></detection><laserDataId>{3}</laserDataId></channel>"
OME = ("<OME xmlns='http://www.openmicroscopy.org/Schemas/OME/2016-06'><Instrument ID='Instrument:0'>{0}</Instrument><Image ID='Image:0'><Pixels ID='Pixels:0' DimensionOrder='XYCZT' "
       "Type='uint8' SizeX='4' SizeY='4' SizeZ='1' SizeC='{2}' SizeT='1'>{1}<MetadataOnly/></Pixels></Image></OME>")


def oir_text(*channels, lines=(405, 488, 561), off=()):
    return ("<imageProperties><imageInfo><phase>" + "".join(CHANNEL.format(*c) for c in channels) + "</phase></imageInfo><lasers>"
            + "".join(f"<laser><wavelength>{x}</wavelength></laser>" for x in lines) + "</lasers>"
            + "".join(f"<mainLaser laserDataId='{c[3]}'><transmissivity>{0.0 if c[0] in off else 1.9}</transmissivity></mainLaser>" for c in channels) + "</imageProperties>")


def source(path, lasers, channels, settings=()):
    """A stand-in for lmproc.bf.Source with real OME metadata. lasers: [(name, nm)]; channels: the attributes and the content of each one."""
    from loci.common.services import ServiceFactory
    from loci.formats.services import OMEXMLService
    xml = OME.format("".join(f"<Laser ID='LightSource:0:{k}'" + (f" Model='{m}'" if m else "") + (f" Wavelength='{w}'" if w else "") + "/>" for k, (m, w) in enumerate(lasers)),
                     "".join(f"<Channel ID='Channel:0:{k}' SamplesPerPixel='1' {a}>{x}</Channel>" for k, (a, x) in enumerate(channels)), len(channels))
    meta = ServiceFactory().getInstance(OMEXMLService).createOMEXMLMetadata(xml)
    return types.SimpleNamespace(path=path, series_count=1, meta=meta, global_metadata=lambda: dict(settings))


class TestLight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bf.start_jvm("2g")

    def waves(self, src):
        return [(ls.nm(src.meta.getChannelExcitationWavelength(0, c)), ls.nm(src.meta.getChannelEmissionWavelength(0, c))) for c in range(int(src.meta.getChannelCount(0)))]

    def test_an_oir_gets_its_lasers_in_place_of_the_edges_of_the_band(self):
        file = [("CH1", 430, 470, "LD405_65792Imaging_main_phase_1"), ("CH3", 570, 620, "LD561_65796Imaging_main_phase_1")]
        given = [("Name='CH1' ExcitationWavelength='430' EmissionWavelength='470'", ""), ("Name='CH3' ExcitationWavelength='570' EmissionWavelength='620'", "")]
        cases = [(file, given, [(405.0, None), (561.0, None)]),
                 (file[:1], given, [(None, None)] * 2),                                    # other channels than the image: nothing is known
                 (file[::-1], given, [(405.0, None), (561.0, None)]),                       # recorded in another order (known issue 702)
                 ([file[0], ("CH4", *file[1][1:])], given, [(None, None)] * 2),
                 ([file[0], ("CH3", 570, 620, "Lamp")], given, [(405.0, None), (None, None)]),
                 ([file[0], ("CH3", 570, 620, "LD999_1x")], given, [(405.0, None), (None, None)]),      # not in the list of lasers
                 (file, [("", ""), ("", "")], [(None, None)] * 2)]
        for stated, ome, want in cases:
            with self.subTest(stated=stated), mock.patch.object(ls, "settings", return_value=oir_text(*stated)):
                src = source("a.oir", [], ome)
                changes = ls.correct_light(src)
                self.assertEqual(self.waves(src), want)
                self.assertEqual(bool(changes), ome[0][0] != "")
        with mock.patch.object(ls, "settings", return_value=oir_text(*file, off=["CH3"])):                 # a laser that the channel names and that was off
            src = source("a.oir", [], given)
            ls.correct_light(src)
            self.assertEqual(self.waves(src), [(405.0, None), (None, None)])
        with mock.patch.object(ls, "settings", side_effect=ValueError("it does not begin as an .oir file")):
            src = source("a.oir", [], given)
            self.assertIn("does not begin", ls.correct_light(src)[0]["Channel[0].ExcitationWavelength(removed)"])
            self.assertEqual(self.waves(src), [(None, None)] * 2)

    def test_the_objective_of_a_vsi_is_no_mirror(self):
        """Bio-Formats took the last part of the light path, the name of a dichroic mirror (known issue 571)."""
        from loci.common.services import ServiceFactory
        from loci.formats.services import OMEXMLService
        names = {"Microscope Objective Name #1": "UPLSAPO S", "Microscope Objective Name #2": "B525/50", "Microscope Objective Name #10": "D405/488", "Microscope Objective Type #1": "1"}
        image = ("<Image ID='Image:{0}'><ObjectiveSettings ID='Objective:0:{1}'/><Pixels ID='Pixels:{0}' DimensionOrder='XYCZT' Type='uint8' SizeX='4' SizeY='4' SizeZ='1' SizeC='1' SizeT='1'>"
                 "<MetadataOnly/></Pixels></Image>")
        for model, metadata, want in (("D405/488", [names, names], "UPLSAPO S"), ("UPLSAPO S", [names, names], "UPLSAPO S"), ("My lens", [names, names], "My lens"),
                                      ("D405/488", [{}, {}], "D405/488"), ("D405/488", [names, {**names, "Microscope Objective Name #1": "PLN"}], "D405/488")):
            with self.subTest(model=model, metadata=metadata):
                xml = ("<OME xmlns='http://www.openmicroscopy.org/Schemas/OME/2016-06'><Instrument ID='Instrument:0'>"
                       f"<Objective ID='Objective:0:0' Model='{model}'/></Instrument>{image.format(0, 0)}{image.format(1, 0)}</OME>")
                src = mock.Mock(path="a.VSI", series_count=2, meta=ServiceFactory().getInstance(OMEXMLService).createOMEXMLMetadata(xml),
                                series_metadata=lambda s: metadata[s], global_metadata=dict)
                changes = ls.correct_light(src)
                self.assertEqual(str(src.meta.getObjectiveModel(0, 0)), want)
                self.assertEqual(sorted(changes), [0, 1] if want != model else [])

        src = mock.Mock(path="a.vsi", series_count=1, meta=ServiceFactory().getInstance(OMEXMLService).createOMEXMLMetadata(
            xml[:xml.index("<ObjectiveSettings")] + xml[xml.index("<Pixels"):xml.index("</Image>")] + "</Image></OME>"), series_metadata=lambda s: names)
        self.assertEqual(ls.correct_light(src), {})                                                    # an image that names no objective

    def test_the_table_of_an_oir_shows_the_laser_also_for_an_ome_tiff_of_an_earlier_version(self):
        st = types.SimpleNamespace(channels=[dict(excitation_nm=430.0, emission_nm=470.0)], planes={})
        with mock.patch.object(ls, "settings", return_value=oir_text(("CH1", 430, 470, "LD405_1"))):
            w = spectral.detection_windows(dict(path="a.oir"), st, [dict(name="CH1", role="FL")], {})
            self.assertEqual([(x["wavelength_nm"], x["laser"]) for x in w["lasers"]], [(405.0, ls.FROM)])
            w = spectral.detection_windows(dict(path="a.oir"), st, [dict(name="CH1", role="FL")] * 2, {})
        self.assertEqual(w["lasers"], [])
        self.assertIn("names 1 channel(s) and the image has 2", str(w["missing"]))

    def test_the_lasers_of_an_lsm_have_the_wavelength_of_their_names(self):
        lasers = [("HeNe633", 405), ("Diode 405-30", 633), ("ArgonRemote", 488), ("DPSS 561-10", 561), ("HeNe594", None)]
        src = source("a.lsm", lasers, [("", "")])
        changes = ls.correct_light(src)[0]
        got = [ls.nm(src.meta.getRoot().getInstrument(0).getLightSource(k).getWavelength()) for k in range(5)]
        self.assertEqual(got, [633.0, 405.0, None, 561.0, None])
        self.assertEqual(changes["Instrument[0].Laser[1].Wavelength(corrected)"], "633 nm -> 405 nm: the name of the laser states it (Diode 405-30)")
        self.assertEqual(len(changes), 3)
        for lasers in ([("Titanium:Sapphire", 780)], [("", 543), ("", 488), ("", 405)]):        # no other laser whose wavelength it could be
            src = source("a.lsm", lasers, [("", "")])
            self.assertEqual(ls.correct_light(src), {}, lasers)
        self.assertEqual([ls.line_in_the_name(x) for x in ("Argon/2", "Diode 405/488", "", "InTune 2000", "Chameleon")], [None] * 5)

    def test_a_laser_that_was_off_is_no_light_of_an_oif(self):
        """The file states 488 nm with a channel, and only the laser of 635 nm was on (known issue 593)."""
        def listed(**on):
            return {f"[Laser {k} Parameters] {key}": v for k, (w, e) in enumerate(on.items()) for key, v in (("LaserWavelength", w[1:]), ("Laser Enable", e))}
        channels = [("ExcitationWavelength='488'", "<LightSourceSettings ID='LightSource:0:0'/>"), ("ExcitationWavelength='635'", "")]
        for settings, want in ((listed(L488="0", L635="1"), [None, 635.0]), (listed(L488="1", L635="1"), [488.0, 635.0]), (listed(L488="0", L635="0"), [488.0, 635.0]),
                               (listed(L488="", L635="1"), [488.0, 635.0]), ({}, [488.0, 635.0])):                      # not stated of every laser: nothing is known
            with self.subTest(settings=settings):
                src = source("a.oif", [("", 635)], channels, settings)
                changes = ls.correct_light(src)
                self.assertEqual([w for w, _ in self.waves(src)], want)
                kept = src.meta.getRoot().getImage(0).getPixels().getChannel(0).getLightSourceSettings() is not None
                self.assertEqual(kept, want[0] is None)
                if want[0] is None:
                    self.assertEqual(changes, {0: {"Channel[0].ExcitationWavelength(removed)": "488 nm: by the file no laser of this wavelength was on, but 635 nm"}})

    def test_an_older_czi_states_the_laser_with_its_track(self):
        """Not with the channel; a track that names the channel, and a laser of its ExcitationWavelength, are both asked for (known issue 475)."""
        import xml.etree.ElementTree as ET
        from lmproc import czi_names
        track = ("<TrackSetup><Attenuators><Attenuator><Wavelength>5.1400000000000008e-007</Wavelength><Transmission>{0}</Transmission></Attenuator></Attenuators>"
                 "<BleachSetup><Attenuators><Attenuator><Wavelength>5.61e-007</Wavelength><Transmission>1</Transmission></Attenuator></Attenuators></BleachSetup>"
                 "<Detectors><Detector><ImageChannelName>ChS1</ImageChannelName></Detector></Detectors></TrackSetup>")
        text = ("<ImageDocument><Metadata><Information><Image><Dimensions><Channels><Channel Name='ChS1'><ExcitationWavelength>{0}</ExcitationWavelength></Channel></Channels></Dimensions>"
                "</Image></Information><Experiment><ExperimentBlocks><AcquisitionBlock><MultiTrackSetup>{1}</MultiTrackSetup></AcquisitionBlock></ExperimentBlocks></Experiment></Metadata></ImageDocument>")
        for given, tracks, want in ((514.00000000000011, track.format(0.04), [514.0]), (353, track.format(0.04), []), (514, track.format(0), []), (514, track.format(0.04) * 2, []), (514, "", [])):
            with self.subTest(given=given, want=want), mock.patch.object(czi_names, "metadata_root", return_value=ET.fromstring(text.format(given, tracks))):
                self.assertEqual(czi_names.light_of_channels("a.czi")[0][0], want)

    def test_an_oir_with_two_phases_lists_its_channels_in_another_order(self):
        """Known issue 702: the lasers of CH2 and CH3 were exchanged; the image has its channels in the order of their names."""
        three = [("CH1", 430, 470, "LD405_1"), ("CH3", 570, 620, "LD561_1"), ("CH2", 500, 540, "LD488_1")]
        text = oir_text(*three).replace("<channel id='CH2'>", "</phase><phase><channel id='CH2'>")
        self.assertEqual(text.count("<phase>"), 2)
        names, right = ["CH1", "CH2", "CH3"], [405.0, 488.0, 561.0]
        with mock.patch.object(ls, "settings", return_value=text):
            self.assertEqual([c["name"] for c in ls.oir_channels("a.oir")], ["CH1", "CH3", "CH2"])
            self.assertEqual(ls.oir_light("a.oir", names), ([([x], ls.FROM) for x in right], ""))
            src = source("a.oir", [], [(f"Name='{c}' ExcitationWavelength='{a}' EmissionWavelength='{b}'", "") for c, a, b, _ in sorted(three)])
            ls.correct_light(src)
            self.assertEqual(self.waves(src), [(x, None) for x in right])
            chans = [dict(name=f"renamed {k}", role="FL") for k in range(3)]                     # the names of the file count, not those that are shown
            w = spectral.detection_windows(dict(path="a.oir"), types.SimpleNamespace(channels=[dict(name=x) for x in names], planes={}), chans, {})
            self.assertEqual([x["wavelength_nm"] for x in w["lasers"]], right)
            for other in (["CH1", "CH2", "CH4"], ["CH1", "CH2", "CH2"], [None] * 3):              # not the same names: no laser, and the reason
                self.assertEqual(ls.oir_light("a.oir", other), ([], ls.NO_MATCH))
        with mock.patch.object(ls, "settings", return_value=oir_text(("CH1", 430, 470, "LD405_1"), ("CH1", 430, 470, "LD405_1"))):    # alike: any order is right
            self.assertEqual(ls.oir_light("a.oir", [None, None])[0], [([405.0], ls.FROM)] * 2)

    def test_every_laser_of_an_oir_channel_that_was_on(self):
        """Only the last laser that a channel names was read."""
        text = oir_text(("CH1", 430, 470, "LD405_1"), ("CH2", 570, 620, "LD561_1"))
        for off, want in ((0.0, [405.0]), (1.9, [405.0, 640.0])):
            both = text.replace("<laserDataId>LD405_1</laserDataId>", "<laserDataId>LD405_1</laserDataId><other><laserDataId>LD640_1</laserDataId></other>").replace(
                "<lasers>", f"<mainLaser laserDataId='LD640_1'><transmissivity>{off}</transmissivity></mainLaser><lasers><laser><wavelength>640</wavelength></laser>")
            with self.subTest(want=want), mock.patch.object(ls, "settings", return_value=both):
                self.assertEqual(ls.oir_light("a.oir", ["CH1", "CH2"])[0], [(want, ls.FROM), ([561.0], ls.FROM)])
                src = source("a.oir", [], [("Name='CH1' ExcitationWavelength='430' EmissionWavelength='470'", ""), ("Name='CH2' ExcitationWavelength='570' EmissionWavelength='620'", "")])
                changes = ls.correct_light(src)[0]
                self.assertEqual(self.waves(src)[0][0], want[0] if len(want) == 1 else None)
                self.assertEqual("several lasers, 405, 640 nm" in str(changes), len(want) == 2)

    def test_lasers_side_by_side_and_one_that_is_switched_off(self):
        """Known issue 615: the last laser that a channel names replaced the others, and one that was switched off kept its percentage."""
        text = oir_text(("CH1", 430, 470, "LD405_1"), ("CH2", 570, 620, "LD561_1")).replace(
            "<laserDataId>LD561_1</laserDataId>", "<laserDataId>LD488_1</laserDataId><laserDataId>LD561_1</laserDataId>").replace(
            "<lasers>", "<mainLaser laserDataId='LD488_1'><transmissivity>59.6</transmissivity></mainLaser><lasers>", 1)
        switch = "<imagingMainLaser enable='{}' id='LD{}_1'><forcedOff>{}</forcedOff></imagingMainLaser>"
        for state, want in ((("true", 561, "false"), [488.0, 561.0]), (("false", 561, "false"), [488.0]), (("false", 488, "false"), [561.0]), (("true", 488, "true"), [561.0])):
            with self.subTest(state), mock.patch.object(ls, "settings", return_value=text.replace("<lasers>", switch.format(*state) + "<lasers>", 1)):
                self.assertEqual(ls.oir_light("a.oir", ["CH1", "CH2"])[0], [([405.0], ls.FROM), (want, ls.FROM)])

    def test_every_band_of_a_wavelength_scan_has_the_laser_of_its_one_channel(self):
        text = oir_text(("CH1", 430, 470, "LD405_1"))
        for axis, want in (("<axis><axis>LAMBDA</axis></axis>", [([405.0], ls.FROM)] * 5), ("<axis enable='false'><axis>LAMBDA</axis></axis>", []), ("", [])):
            with self.subTest(axis), mock.patch.object(ls, "settings", return_value=text.replace("<imageInfo>", "<imageInfo>" + axis)):
                self.assertEqual(ls.oir_light("a.oir", ["CH1", *[None] * 4])[0], want)

    def test_a_channel_of_an_oib_refers_to_no_laser_of_another_wavelength(self):
        src = source("a.oib", [("", 405), ("", 473)], [(f"ExcitationWavelength='{x}'", f"<LightSourceSettings ID='LightSource:0:{k}' Wavelength='{x}'/>") for k, x in enumerate((405, 543))])
        self.assertEqual(ls.correct_light(src), {0: {"Channel[1].LightSourceSettings(removed)": "LightSource:0:1 is a laser of 473 nm, and the channel was excited at 543 nm"}})
        used = [src.meta.getRoot().getImage(0).getPixels().getChannel(c).getLightSourceSettings() for c in range(2)]
        self.assertEqual([x is None for x in used], [False, True])
        self.assertEqual([w for w, _ in self.waves(src)], [405.0, 543.0])


if __name__ == "__main__":
    unittest.main()
