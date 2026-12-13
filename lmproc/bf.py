# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.bf - thin, explicit bridge to Bio-Formats (Java) through JPype.

WHY BIO-FORMATS
    Bio-Formats (OME; Linkert et al. 2010, J Cell Biol 189:777) is the
    reference open reader for Olympus/Evident cellSens .vsi/.ets and Leica .lif
    files, and its OME-TIFF writer is the reference implementation of the
    OME-TIFF specification. Running it in-process (JPype) instead of the
    `bfconvert` shell wrapper lets the pipeline (i) hash every plane exactly as
    it is decoded, (ii) fill vendor fields that the OME model leaves empty and
    (iii) stream tiles so that RAM use stays bounded on large planes.

WHAT IS GUARANTEED
    * The reader is opened with original-metadata population ON, so every
      vendor key/value Bio-Formats parses is carried into the OME-XML as
      OriginalMetadata annotations (nothing parsed is dropped).
    * Pixel planes are returned as numpy arrays in native byte order with the
      exact dtype of the source; no scaling, no type conversion.

VERSION
    The Bio-Formats version actually used is returned by `bf_version()` and is
    written into every conversion report and the run manifest.
"""
from __future__ import annotations

import glob
import os
import sys

import numpy as np

_JVM_STARTED = False

# Bio-Formats FormatTools pixel-type codes -> numpy dtypes.
_PIXEL_TYPES = {
    0: np.int8, 1: np.uint8, 2: np.int16, 3: np.uint16,
    4: np.int32, 5: np.uint32, 6: np.float32, 7: np.float64,
}


def _candidate_prefixes():
    """Conda prefixes to search for the bioformats jar and the JVM."""
    out = []
    for p in (os.environ.get("CONDA_PREFIX"), sys.prefix, sys.base_prefix,
              os.path.dirname(os.path.dirname(sys.executable)),
              os.path.dirname(sys.executable)):
        if p and p not in out:
            out.append(p)
    return out


def find_bioformats_jar() -> str:
    """Locate bioformats_package.jar (env var LMPROC_BF_JAR wins)."""
    env = os.environ.get("LMPROC_BF_JAR")
    if env and os.path.isfile(env):
        return env
    for pre in _candidate_prefixes():
        for pat in ("bin/bioformats_package.jar", "Library/bin/bioformats_package.jar",
                    "share/bftools*/bioformats_package.jar", "**/bioformats_package.jar"):
            hits = glob.glob(os.path.join(pre, pat), recursive=True)
            if hits:
                return hits[0]
    raise FileNotFoundError(
        "bioformats_package.jar not found. Install bftools (conda env file "
        "environment-lmproc.yml) or set LMPROC_BF_JAR to the jar path.")


def find_jvm() -> str:
    """Locate the JVM shared library (conda openjdk first, then JPype default)."""
    env = os.environ.get("LMPROC_JVM")
    if env and os.path.isfile(env):
        return env
    pats = ["Library/lib/jvm/bin/server/jvm.dll", "lib/jvm/lib/server/libjvm.so",
            "lib/jvm/lib/server/libjvm.dylib", "lib/server/libjvm.so"]
    for pre in _candidate_prefixes():
        for pat in pats:
            p = os.path.join(pre, pat)
            if os.path.isfile(p):
                return p
    import jpype
    return jpype.getDefaultJVMPath()


def start_jvm(max_heap: str = "1g") -> None:
    """Start the JVM once per process with Bio-Formats on the classpath."""
    global _JVM_STARTED
    import jpype
    import jpype.imports  # noqa: F401  (enables `from loci... import ...`)
    if jpype.isJVMStarted():
        _JVM_STARTED = True
        return
    jpype.startJVM(find_jvm(), f"-Xmx{max_heap}", "-Djava.awt.headless=true",
                   classpath=[find_bioformats_jar()])
    from loci.common import DebugTools
    DebugTools.setRootLevel("ERROR")      # Bio-Formats log noise off
    _JVM_STARTED = True


def bf_version() -> dict:
    start_jvm()
    from loci.formats import FormatTools
    return {"bioformats": str(FormatTools.VERSION),
            "bioformats_revision": str(FormatTools.VCS_REVISION),
            "bioformats_jar": find_bioformats_jar()}


def jstr(x):
    """Java -> Python string (None stays None)."""
    return None if x is None else str(x)


def length_um(length):
    """ome.units Length -> float in micrometres. None if absent, and None (uncalibrated) when the unit cannot be
    converted to a length (pixel or reference-frame units, for which value(MICROMETER) returns null): the raw
    number is never taken as micrometres."""
    if length is None:
        return None
    from ome.units import UNITS
    try:
        v = length.value(UNITS.MICROMETER)
    except Exception:
        return None
    return None if v is None else float(v.doubleValue())


class Source:
    """
    One vendor file opened read-only with Bio-Formats.

    Usage:
        with Source(path) as src:
            for s in range(src.series_count): info = src.series_info(s)
            plane = src.read_plane(s, i)            # whole plane
            tile  = src.read_plane(s, i, x, y, w, h)
    """

    def __init__(self, path: str):
        start_jvm()
        from loci.formats import ImageReader, MetadataTools
        self.path = path
        self.reader = ImageReader()
        self.meta = MetadataTools.createOMEXMLMetadata()
        self.reader.setOriginalMetadataPopulated(True)   # keep ALL vendor keys
        self.reader.setMetadataStore(self.meta)
        self.reader.setFlattenedResolutions(False)       # pyramids -> 1 series
        self.reader.setId(path)
        self.series_count = int(self.reader.getSeriesCount())

    # --- context manager -------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self.reader.close()
        except Exception:
            pass

    # --- metadata ----------------------------------------------------------
    def format_name(self) -> str:
        return str(self.reader.getFormat())

    def used_files(self) -> list:
        """Every file on disk the reader needed (e.g. .vsi + all .ets)."""
        return sorted(str(f) for f in self.reader.getUsedFiles(False))

    def global_metadata(self) -> dict:
        return {str(k): str(v) for k, v in dict(self.reader.getGlobalMetadata()).items()}

    def series_metadata(self, s: int) -> dict:
        self.reader.setSeries(s)
        return {str(k): str(v) for k, v in dict(self.reader.getSeriesMetadata()).items()}

    def series_info(self, s: int) -> dict:
        r, m = self.reader, self.meta
        r.setSeries(s)
        r.setResolution(0)
        from loci.formats import FormatTools
        nC = int(m.getChannelCount(s)) if m.getImageCount() > s else int(r.getSizeC())
        acq = m.getImageAcquisitionDate(s)
        return {
            "series": s,
            "name": jstr(m.getImageName(s)),
            "size_x": int(r.getSizeX()), "size_y": int(r.getSizeY()),
            "size_z": int(r.getSizeZ()), "size_c": int(r.getSizeC()),
            "size_t": int(r.getSizeT()),
            "image_count": int(r.getImageCount()),
            "rgb_channel_count": int(r.getRGBChannelCount()),
            "is_rgb": bool(r.isRGB()), "interleaved": bool(r.isInterleaved()),
            "little_endian": bool(r.isLittleEndian()),
            "dimension_order": str(r.getDimensionOrder()),
            "pixel_type": str(FormatTools.getPixelTypeString(r.getPixelType())),
            "bits_per_pixel": int(r.getBitsPerPixel()),
            "resolution_count": int(r.getResolutionCount()),
            "physical_size_x_um": length_um(m.getPixelsPhysicalSizeX(s)),
            "physical_size_y_um": length_um(m.getPixelsPhysicalSizeY(s)),
            "physical_size_z_um": length_um(m.getPixelsPhysicalSizeZ(s)),
            "ome_channel_names": [jstr(m.getChannelName(s, c)) for c in range(nC)],
            "acquisition_date": jstr(acq.getValue()) if acq is not None else None,
        }

    def pixel_facts(self, s: int) -> dict:
        """Facts of the OME Pixels element of series `s` beyond sizes and names (compared by the read-backs since
        after 1.1.0; lmproc.verify): dimension_order and significant_bits as the metadata hold them;
        time_increment_s, the time increment in seconds (None if absent or in a unit without a length in seconds);
        units, the unit symbol of each physical size ("x", "y", "z") and of the time increment ("t"), None where
        there is no value. Values come from the metadata, so for a written OME-TIFF they are what its OME-XML
        says."""
        m = self.meta
        from ome.units import UNITS

        def _sym(q):
            return None if q is None else jstr(q.unit().getSymbol())

        sb = m.getPixelsSignificantBits(s)
        ti = m.getPixelsTimeIncrement(s)
        t_s = None
        if ti is not None:
            try:
                v = ti.value(UNITS.SECOND)
                t_s = None if v is None else float(v.doubleValue())
            except Exception:
                t_s = None
        do = m.getPixelsDimensionOrder(s)
        return {"dimension_order": None if do is None else str(do.getValue()),
                "significant_bits": None if sb is None else int(sb.getValue()),
                "time_increment_s": t_s,
                "units": {"x": _sym(m.getPixelsPhysicalSizeX(s)), "y": _sym(m.getPixelsPhysicalSizeY(s)),
                          "z": _sym(m.getPixelsPhysicalSizeZ(s)), "t": _sym(ti)}}

    def zct(self, s: int, i: int):
        """Plane index -> (z, c, t) for the current series."""
        self.reader.setSeries(s)
        z, c, t = self.reader.getZCTCoords(i)
        return int(z), int(c), int(t)

    def plane_index(self, s: int, z: int, c: int, t: int) -> int:
        self.reader.setSeries(s)
        return int(self.reader.getIndex(z, c, t))

    # --- pixels --------------------------------------------------------------
    def read_plane(self, s: int, i: int, x: int = 0, y: int = 0,
                   w: int | None = None, h: int | None = None) -> np.ndarray:
        """
        Return plane/tile `i` of series `s` as a numpy array, native byte
        order, shape (h, w) or (h, w, samples) for RGB. The raw bytes from
        Bio-Formats are reinterpreted, never rescaled.
        """
        r = self.reader
        r.setSeries(s)
        r.setResolution(0)
        w = int(r.getSizeX()) if w is None else w
        h = int(r.getSizeY()) if h is None else h
        buf = bytes(r.openBytes(i, x, y, w, h))
        dt = np.dtype(_PIXEL_TYPES[int(r.getPixelType())])
        dt = dt.newbyteorder("<" if r.isLittleEndian() else ">")
        a = np.frombuffer(buf, dtype=dt)
        spp = int(r.getRGBChannelCount())
        if spp > 1:
            a = a.reshape((h, w, spp)) if r.isInterleaved() else \
                a.reshape((spp, h, w)).transpose(1, 2, 0)
        else:
            a = a.reshape((h, w))
        return a.astype(a.dtype.newbyteorder("="), copy=False)

    def raw_bytes(self, s: int, i: int, x=0, y=0, w=None, h=None) -> bytes:
        """Undecoded byte buffer exactly as Bio-Formats returns it (for writing)."""
        r = self.reader
        r.setSeries(s)
        r.setResolution(0)
        w = int(r.getSizeX()) if w is None else w
        h = int(r.getSizeY()) if h is None else h
        return r.openBytes(i, x, y, w, h)
