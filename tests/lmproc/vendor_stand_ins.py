# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Stand-ins for the packages oiffile and czifile, for tests/lmproc/test_second_decoder_vendors.py.

The packages are in the environment lmproc; the code that uses them (lmproc/second_decode.py) is tested without them too. Each stand-in
offers only what that code calls, and reads only the files that vendor_files.py writes. The same tests run with the
packages where these are installed, so that a stand-in that behaves in another way is found.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import os
import struct
import types

import numpy as np


def _module(name, **members):
    m = types.ModuleType(name)
    m.__dict__.update(members, __version__="stand-in")
    return m


# --- oiffile -------------------------------------------------------------------------------------------------
class SettingsFile(dict):
    def __init__(self, fh, name=""):
        section = None
        for line in fh.read().decode("utf-16").splitlines():
            if line.startswith("["):
                section = self.setdefault(line[1:-1], {})
            elif "=" in line:
                k, v = line.split("=", 1)
                section[k] = v.strip("\"'") if v[:1] in "\"'" else float(v) if "." in v else int(v)


class OifFile:
    def __init__(self, path):
        self._folder = os.path.dirname(path)
        inner = os.path.basename(path) + ".files"
        self.filesystem = types.SimpleNamespace(files=lambda: [f"{inner}/{f}" for f in sorted(os.listdir(os.path.join(self._folder, inner)))])
        with open(path, "rb") as fh:
            self.mainfile = SettingsFile(fh)

    def open_file(self, name):
        return open(os.path.join(self._folder, name), "rb")

    def close(self):
        pass


# --- czifile -------------------------------------------------------------------------------------------------
class CziSegmentNotFoundError(Exception):
    pass


class CziSegment:
    def __init__(self, czi, at):
        head = czi.bytes[at: at + 32]
        if len(head) < 32:
            raise CziSegmentNotFoundError(f"failed to read ZISRAW segment header {head!r}")
        self.sid = head[:16].rstrip(b"\0").decode()
        self.allocated_size, self.used_size = struct.unpack("<qq", head[16:])
        self.data_offset, self._czi = at + 32, czi

    def data(self):
        return types.SimpleNamespace(entries=self._czi.entries)


class _Kind(int):
    dtype = property(lambda self: np.dtype({0: "u1", 1: "u2", 2: "f4", 3: "u1", 4: "u2", 9: "u1"}[int(self)]))
    samples = property(lambda self: {3: 3, 4: 3, 9: 4}.get(int(self), 1))


class _Entry:
    def __init__(self, d, at):
        kind, self.file_position, self.file_part, self.compression, self.pyramid_type = struct.unpack_from("<iqiiB", d, at + 2)
        n, = struct.unpack_from("<i", d, at + 28)
        self.offset = at
        self.end, self.pixel_type = at + 32 + 20 * n, _Kind(kind)
        self._raw = {d[k: k + 4].rstrip(b"\0").decode(): struct.unpack_from("<iifi", d, k + 4) for k in range(at + 32, self.end, 20)}
        place = lambda a: self._raw.get(a, (-1,))[0]
        self.scene_index, self.mosaic_index = place("S"), place("M")
        self.dims = tuple(a for a in "VHIRBCTZYX" if a in self._raw) + ("S",)
        named = [self._raw[a] for a in self.dims[:-1]]
        samples = self.pixel_type.samples
        self.start = tuple(v[0] for v in named) + (0,)
        self.shape = tuple(v[1] for v in named) + (samples,)
        self.stored_shape = tuple(v[3] if a in "XY" else v[1] for a, v in zip(self.dims, named)) + (samples,)

    def read_dimension_entries(self, czi):
        return self._raw

    def read_segment_data(self, czi):
        d, at = czi.bytes, self.file_position + 32
        xml, _, size = struct.unpack_from("<iiq", d, at)
        start = at + max(256, 16 + 32 + 20 * len(self._raw)) + xml

        def data(copy=True, raw=False):
            if raw:
                return d[start: start + size]
            if self.compression:
                raise RuntimeError("the stand-in decodes no compressed blocks")
            a = np.frombuffer(d, self.pixel_type.dtype, int(np.prod(self.stored_shape)), start).reshape(self.stored_shape)
            czi.decoded.append(self.file_position)
            return a[..., ::-1]
        return types.SimpleNamespace(data=data, data_offset=start, data_size=size, metadata=lambda: d[start - xml: start].decode())


class CziFile:
    decoded = []                         # positions of the blocks that were decoded, over all files

    def __init__(self, path):
        with open(path, "rb") as fh:
            self.bytes = fh.read()
        self.filesize = len(self.bytes)
        directory, = struct.unpack_from("<q", self.bytes, 32 + 52)
        CziSegment(self, directory)
        self.header = types.SimpleNamespace(file_part=struct.unpack_from("<i", self.bytes, 32 + 48)[0], directory_position=directory,
                                            primary_file_guid=self.bytes[32 + 16: 32 + 32].hex())
        self.entries, at = [], directory + 32 + 128
        for _ in range(struct.unpack_from("<i", self.bytes, directory + 32)[0]):
            self.entries.append(_Entry(self.bytes, at))
            at = self.entries[-1].end
        self.subblock_directory = [e for e in self.entries if e.file_part == 0]

    def metadata(self):
        at = self.bytes.rfind(b"<ImageDocument>")
        return self.bytes[at: self.bytes.find(b"</ImageDocument>", at)].decode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        self.bytes = b""


MODULES = {"oiffile": _module("oiffile", OifFile=OifFile, SettingsFile=SettingsFile),
           "czifile": _module("czifile", CziFile=CziFile, CziSegment=CziSegment, CziSegmentNotFoundError=CziSegmentNotFoundError)}
