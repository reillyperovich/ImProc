# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Small Leica .lif files for the tests: the header of a confocal image as LAS X writes it, cut to what Bio-Formats, liffile and
LmProc read, and 16-bit pixels. All values are invented; no microscope file is copied.

A .lif is a list of blocks: the first holds the XML header (UTF-16), the others the pixels of one image each, named by the
MemoryBlockID in the header.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import struct

import numpy as np

NAMES = "PMT 1", "HyD 2", "PMT 3", "HyD 4", "HyD 5"      # detector k has Channel="k+1"


def setting(detectors, lines, open_too=()):
    """One ATLConfocalSettingDefinition. detectors: {number: (dye, colour table)} of the active ones; lines: {nm: intensity
    in %}; open_too: numbers of detectors that are listed and not active. Every line of the instrument is listed."""
    bands = "".join(f'<MultiBand Channel="{k}" ChannelName="Channel {k}" LeftWorld="{400 + 50 * k}" RightWorld="{440 + 50 * k}" '
                    f'DyeName="{detectors.get(k, ("", ""))[0]}" />' for k in range(1, 6))
    luts = "".join(f'<LUT Channel="{k}" ChannelName="Channel {k}" LutName="{detectors[k][1]}" />' for k in detectors)
    found = "".join(f'<Detector Name="{NAMES[k - 1]}" Channel="{k}" ChannelName="Channel {k}" IsActive="{int(k in detectors)}" '
                    f'Gain="100" Offset="0" Type="HyD" ScanType="Internal" />' for k in sorted({*detectors, *open_too}))
    laser = "".join(f'<LaserLineSetting LaserLine="{nm}" IntensityDev="{lines.get(nm, 0)}" LineIndex="{i}" Qualifier="{i}" '
                    f'IsLineChecked="{int(nm in lines)}" />' for i, nm in enumerate((405, 488, 561, 633)))
    return (f'<ATLConfocalSettingDefinition UserSettingName="s" ScanMode="xyz" Magnification="63" ObjectiveName="HC PL APO 63x" '
            f'NumericalAperture="1.4" RefractionIndex="1.518" Immersion="OIL"><Spectro>{bands}</Spectro><AotfList><Aotf '
            f'LightSourceName="Visible Light" LightSourceType="2">{laser}</Aotf></AotfList><DetectorList>{found}</DetectorList>'
            f'<LUT_List>{luts}</LUT_List></ATLConfocalSettingDefinition>')


def image(name, luts, opened, sequences=(), bits=16, properties=None, pixels=None, xy=(24, 16), plain=False, twice=False):
    """One image for write_lif. luts: the colour table of each channel; opened: the setting that was open when the image was
    saved; sequences: the settings of the sequential scan; properties: a dict per channel (ChannelProperty of LAS X 4);
    plain: <Image> without an attribute, as some versions write it; twice: the hardware setting is stored twice, as LAS X does
    in an image merged from tiles."""
    x, y = xy
    n = len(luts)
    channels = ""
    for c, lut in enumerate(luts):
        prop = "".join(f"<ChannelProperty><Key>{k}</Key><Value>{v}</Value></ChannelProperty>"
                       for k, v in (properties[c] if properties else {}).items())
        channels += (f'<ChannelDescription DataType="0" ChannelTag="0" Resolution="{bits}" NameOfMeasuredQuantity="" Min="0" '
                     f'Max="{2 ** bits - 1}" Unit="" LUTName="{lut}" IsLUTInverted="0" BytesInc="{c * 2 * x * y}" BitInc="0">'
                     f'{prop}</ChannelDescription>')
    size = "".join(f'<DimensionDescription DimID="{d}" NumberOfElements="{k}" Origin="0" Length="{(k - 1) * 1e-7:g}" Unit="m" '
                   f'BitInc="0" BytesInc="{b}" />' for d, k, b in ((1, x, 2), (2, y, 2 * x)))
    block = (f'<LDM_Block_Sequential><LDM_Block_Sequential_List>{"".join(sequences)}</LDM_Block_Sequential_List>'
             f'</LDM_Block_Sequential>' if sequences else "")
    if pixels is None:
        pixels = np.arange(n * y * x).reshape(n, y, x) % (2 ** bits - 1)
    hardware = (f'<Attachment Name="HardwareSetting" Application="LAS AF" Software="LAS X 3.5.7" SystemTypeName="TCS SP8" '
                f'DataSourceTypeName="Confocal">{opened}{block}</Attachment>') * (2 if twice else 1)
    attribute = "" if plain else ' TextDescription=""'
    xml = (f'<Data><Image{attribute}><ImageDescription><Channels>{channels}</Channels><Dimensions>{size}</Dimensions>'
           f'</ImageDescription>{hardware}</Image></Data>')
    return name, xml, np.asarray(pixels, dtype="<u2").reshape(n, y, x).tobytes()


def write_lif(path, images):
    """Write the images of image() into one .lif."""
    xml, blocks = "", []
    for k, (name, data, pixels) in enumerate(images):
        xml += (f'<Element Name="{name}" Visibility="1" CopyOption="1" UniqueID="00000000-0000-0000-0000-00000000000{k}">{data}'
                f'<Memory Size="{len(pixels)}" MemoryBlockID="MemBlock_{k}" /><Children /></Element>')
        blocks.append((f"MemBlock_{k}", pixels))
    head = (f'<LMSDataContainerHeader Version="2"><Element Name="test.lif" Visibility="1" CopyOption="1" UniqueID="0">'
            f'<Memory Size="0" MemoryBlockID="MemBlock_x" /><Children>{xml}</Children></Element></LMSDataContainerHeader>')
    with open(path, "wb") as fh:
        text = head.encode("utf-16-le")
        fh.write(struct.pack("<IIBI", 0x70, len(text) + 5, 0x2A, len(text) // 2) + text)
        for name, pixels in [("MemBlock_x", b""), *blocks]:
            text = name.encode("utf-16-le")
            fh.write(struct.pack("<IIBQBI", 0x70, len(text) + 14, 0x2A, len(pixels), 0x2A, len(text) // 2) + text + pixels)


def sequential(name="seq", bits=16, properties=None, luts=("Blue", "Green", "Red"), **more):
    """A scan in three sequences (DAPI, ALEXA 488, SiR), saved while the setting of the last one was open. Bio-Formats puts
    the dye of that setting first and drops it at its own place."""
    parts = [({1: ("Leica/DAPI", "Blue")}, {405: 2}), ({2: ("Leica/ALEXA 488", "Green")}, {488: 5}),
             ({5: ("Leica/SiR", "Red")}, {633: 8})]
    return image(name, luts, setting(*parts[-1], open_too=(1, 2)), [setting(d, w, open_too=(1, 2, 5)) for d, w in parts], bits=bits,
                 properties=properties, **more)
