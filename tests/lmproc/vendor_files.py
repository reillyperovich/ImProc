# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
Small files of the formats .oir, .oif, .lsm and .czi with known pixels, for tests/lmproc/test_second_decoder_vendors.py.

Each function writes a file as small as Bio-Formats and the second reader of the format accept it (both open them; the
tests with Java show it), so that the tests need no microscope file. What the files hold beside the pixels is the least
that names the planes: they are no model of what a microscope writes. No library beside NumPy and tifffile.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import itertools
import os
import struct
import time

import numpy as np

_COUNT = itertools.count(1)              # own_time
XML = '<?xml version="1.0" encoding="ASCII"?>\n'


def image(shape, dtype="uint16", seed=0):
    """An array without a zero whose planes all differ."""
    top = min(np.iinfo(dtype).max, 60000) if np.dtype(dtype).kind in "ui" else 60000
    return (np.random.default_rng(seed).integers(1, top, size=shape)).astype(dtype)


# --- .oir ----------------------------------------------------------------------------------------------------
def guid(c: int) -> str:
    return f"{c:08d}-0000-4000-8000-000000000000"


def oir_blocks(planes: list, rows: int) -> list:
    """[(name, offset in the plane, bytes)] of planes [(prefix such as "z001t001", channel, array)], in blocks of `rows` rows."""
    out = []
    for prefix, c, a in planes:
        row = a[0].nbytes
        for k, y in enumerate(range(0, a.shape[0], rows)):
            out.append((f"{prefix}_0_1_{guid(c)}_{k}", y * row, a[y: y + rows].astype(a.dtype.newbyteorder("<")).tobytes()))
    return out


def own_time(path) -> None:
    """Give a file that was just written a time of change that no other one has. LmProc knows a file again by its path, size and time (lru_cache), and the
    clock of Windows can stand still between two files that a test writes to one path."""
    os.utime(path, ns=(time.time_ns(), time.time_ns() // 10 ** 9 * 10 ** 9 + next(_COUNT) * 10 ** 4))


def write_oir(path, blocks, shape, channels=(0,), axes=(), dtype="uint16", name="recording", part=False, in_frame=None, closed=True, texts=0):
    """blocks: see oir_blocks; shape: (rows, columns); channels: their numbers, in the order of the file; axes: the
    settings [("ZSTACK" | "TIMELAPSE" | "LAMBDA", number of planes)]. part: a further file without settings. in_frame: the
    channels that the settings of the frame name, those of `channels` when None. closed: False for a recording that broke off, without an
    index, whose head was not completed. texts: the settings of the frame stand again before every `texts` blocks, as in real files."""
    depth = np.dtype(dtype).itemsize
    frame = (XML + '<lsmframe:frameProperties xmlns:lsmframe="a" xmlns:commonframe="b" xmlns:base="c"><commonframe:general>'
             f'<base:name>{name}</base:name></commonframe:general><commonframe:imageDefinition><base:width>{shape[1]}</base:width>'
             f'<base:height>{shape[0]}</base:height><base:depth>{depth}</base:depth><base:bitCounts>{8 * depth}</base:bitCounts>'
             '</commonframe:imageDefinition>'
             + "".join(f'<commonframe:channelImageDefinition channelId="{guid(c)}"/>' for c in (channels if in_frame is None else in_frame))
             + '</lsmframe:frameProperties>')
    settings = (XML + '<lsmimage:imageProperties xmlns:lsmimage="a" xmlns:commonimage="b" xmlns:commonphase="c" xmlns:commonparam="d" '
                f'xmlns:lsmparam="e"><commonimage:imageInfo><commonimage:width>{shape[1]}</commonimage:width>'
                f'<commonimage:height>{shape[0]}</commonimage:height><commonimage:phase>'
                + "".join(f'<commonphase:channel id="{guid(c)}" order="{k + 1}"><commonphase:name>CH{c}</commonphase:name>'
                          f'</commonphase:channel>' for k, c in enumerate(channels))
                + '</commonimage:phase></commonimage:imageInfo><lsmimage:acquisition><lsmimage:imagingParam>'
                + "".join(f'<commonparam:axis enable="true" paramEnable="true"><commonparam:axis>{a}</commonparam:axis>'
                          f'<commonparam:maxSize>{n}</commonparam:maxSize><commonparam:startPosition>0</commonparam:startPosition>'
                          f'<commonparam:endPosition>{n}</commonparam:endPosition><commonparam:step>1</commonparam:step>'
                          '</commonparam:axis>' for a, n in axes)
                + '</lsmimage:imagingParam></lsmimage:acquisition></lsmimage:imageProperties>')

    def text(xml, kind):
        xml = xml.encode("ascii")
        body = struct.pack("<9I", 1, 2, 1, 4, 3400, 1, 1, 1, 1) + struct.pack("<I", len(xml)) + xml
        return struct.pack("<II", len(body), kind) + body
    parts = [] if part else [text(frame, 1)]
    for k, (uid, offset, data) in enumerate(blocks):
        parts += [text(frame, 1)] if texts and k and k % texts == 0 else []
        uid = uid.encode("ascii")
        parts += [struct.pack("<IIIII", len(uid) + 12, 3, offset, len(data), len(uid)) + uid,
                  struct.pack("<II", len(data), 4) + data]
    parts += [] if part else [text(settings, 0)]
    at, places = 96, []
    for p in parts:
        places.append(at)
        at += len(p)
    index = b"\xff" * 4 + struct.pack(f"<{len(places)}Q", *places)
    head = (b"OLYMPUSRAWFORMAT" + struct.pack("<4I", 12, 0, 1, 2) + struct.pack("<QQQ", at + len(index), at, len(places))
            + struct.pack("<QQ", 1, 0) + b"FLUOVIEW" + struct.pack("<II", 3, 2) + b"\xff" * 8)
    if not closed:
        head, index = head[:32] + b"\xff" * 24 + head[56:], b""
    with open(path, "wb") as fh:
        fh.write(head + b"".join(parts) + index)
    own_time(path)


# --- .oif ----------------------------------------------------------------------------------------------------
OIF_AXES = "XYCZTALPQ"


def write_oif(path, planes: dict, sizes: dict, order: str, references=(), compression=None, rowsperstrip=None, listed=None, refs_listed=False):
    """planes: {"C001Z002": array} (the numbers in the file names; a plane set to None is named in no way and not written);
    sizes: {axis letter: MaxSize}; order: AxisOrder; references: arrays; listed: the names in the main file, all when None;
    refs_listed: the reference images stand in the list of the planes too."""
    import tifffile
    stem = os.path.basename(path)[:-4]
    folder = path + ".files"
    os.makedirs(folder)

    def ini(sections):
        return b"\xff\xfe" + "".join(f"[{s}]\r\n" + "".join(f"{k}={v}\r\n" for k, v in kv.items())
                                     for s, kv in sections).encode("utf-16-le")

    def plane(name, a, at):
        tifffile.imwrite(os.path.join(folder, name + ".tif"), a, photometric="minisblack", metadata=None, byteorder="<",
                         compression=compression, rowsperstrip=rowsperstrip)
        pty = [("Acquisition Parameters Common", {"ImageCaputreDate": "'2030-01-01 10:00:00'"}), ("File Info", {"DataName": f'"{name}.tif"'})]
        pty += [(f"Axis {k} Parameters", {"AbsPositionUnitName": '"um"', "AbsPositionValue": 0.0, "Number": at.get(c, 1)}) for k, c in enumerate(OIF_AXES)]
        with open(os.path.join(folder, name + ".pty"), "wb") as fh:
            fh.write(ini(pty))
    names = []
    for key, a in planes.items():
        names.append(f"s_{key}")
        if a is not None:
            plane(names[-1], a, {key[i]: int(key[i + 1: i + 4]) for i in range(0, len(key), 4)})
    refs = [f"s_C{k + 1:03d}-R001" for k in range(len(references))]
    for name, a in zip(refs, references):
        plane(name, a, {})
    where = stem + ".oif.files\\"
    saved = {"FrameCount": len(names) + len(refs), "Name": '"COFAImages"', "ReferenceFrameCount": len(refs), "Version": '"2.0.0.0"',
             "PtyFileNameThumbnail0": f'"{where}s_Thumb.pty"', "PtyFileNameS": f'"{where}{names[0]}.pty"', "PtyFileNameE": f'"{where}{names[-1]}.pty"'}
    letters = next(iter(planes))[::4]
    saved["PtyFileNameT2"] = f'"{where}s_{"".join(c + "%03d" for c in letters)}.pty"'
    saved.update({f"PtyFileNameReference{k}": f'"{where}{n}.pty"' for k, n in enumerate(refs)})
    if listed is not None:
        saved.update({f"IniFileName{k}": f'"{where}s_{n}.pty"' for k, n in enumerate(listed)})
    if refs_listed:
        saved.update({f"IniFileName{k + len(listed or ())}": f'"{where}{n}.pty"' for k, n in enumerate(refs)})
    y, x = next(a for a in planes.values() if a is not None).shape
    kind = next(a for a in planes.values() if a is not None).dtype.itemsize
    main = [("Acquisition Parameters Common", {"ImageCaputreDate": "'2030-01-01 10:00:00'"}),
            ("Axis Parameter Common", {"AxisCount": len(order), "AxisOrder": f'"{order}"'})]
    main += [(f"Axis {k} Parameters Common", {"AxisCode": f'"{c}"', "AxisName": f'"{c}"', "MaxSize": sizes.get(c, 0), "PixUnit": '"um"',
                                              "StartPosition": 0, "EndPosition": 1}) for k, c in enumerate(OIF_AXES)]
    main += [("ProfileSaveInfo", saved), ("Reference Image Parameter", {"ImageDepth": kind, "ImageHeight": y, "ImageWidth": x,
                                                                        "ValidBitCounts": 12, "PixConvertVersion": 1}),
             ("Version Info", {"SystemName": '"FLUOVIEW FV1000"', "FileVersion": '"1.2.6.0"', "SystemVersion": '"4.2.1.0"'})]
    with open(path, "wb") as fh:
        fh.write(ini(main))
    own_time(path)
    return folder


# --- .lsm ----------------------------------------------------------------------------------------------------
def write_lsm(path, planes, z=1, t=1, m=1, p=1, scan=0, bits=None, compress=None, code=1, planar=2, no_position=(), thumbnails=True,
              reverse=False, photometric=None, sample_format=None, last=None, twice=()):
    """planes: array (images, channels, Y, X) in the order of the file (Z first, then T, P, M); bits: per channel, else those of
    the array; compress: bytes -> bytes, of the TIFF compression `code`; no_position: images whose strips have the position 0;
    reverse: the last channel of an image stands first in the file; sample_format: the TIFF tag 339; last: one more directory at the
    end, an "image", an "empty" one without a position or one of "other" size; twice: images whose strips are those of the first."""
    planes = np.asarray(planes)
    n, c, y, x = planes.shape
    bits = bits or [8 * planes.dtype.itemsize] * c
    info = bytearray(512)
    struct.pack_into("<Ii8i", info, 0, 0x0400494C, 464, x, y, z, c, t, 1 if len(set(bits)) == 1 else 0, 4, 4)
    struct.pack_into("<3d", info, 40, 1e-7, 1e-7, 1e-6)
    struct.pack_into("<HH", info, 88, scan, 0)
    struct.pack_into("<5i", info, 264, p, m, 1, 1, 0)
    out = bytearray(b"II*\0" + struct.pack("<I", 8))
    heads, first = [], []                                    # positions of the pointers to the next directory; strips of the first image

    def put(data: bytes) -> int:
        out.extend(b"\0" * (len(out) % 2))
        at = len(out)
        out.extend(data)
        return at

    def entry(tag, kind, values):
        data = struct.pack(f"<{len(values)}{'H' if kind == 3 else 'I'}", *values)
        return tag, kind, len(values), (data.ljust(4, b"\0") if len(data) <= 4 else struct.pack("<I", put(data)))

    def directory(small, h, w, depth, samples, strips, lengths, layout, comp):
        e = [entry(254, 4, [int(small)]), entry(256, 4, [w]), entry(257, 4, [h]), entry(258, 3, depth), entry(259, 3, [comp]),
             entry(262, 3, [(2 if samples > 1 else 1) if photometric is None else photometric]), entry(273, 4, strips), entry(277, 3, [samples]), entry(279, 4, lengths),
             entry(284, 3, [layout])] + ([entry(339, 3, [sample_format] * samples)] if sample_format and not small else [])
        if not heads:
            e.append((34412, 1, 464, struct.pack("<I", put(bytes(info)))))
        at = put(struct.pack("<H", len(e)) + b"".join(struct.pack("<HHI", *v[:3]) + v[3] for v in e) + b"\0" * 4)
        struct.pack_into("<I", out, heads[-1] if heads else 4, at)
        heads.append(at + 2 + 12 * len(e))
    for k in range(n):
        chans = [planes[k, i].astype(f"<u{bits[i] // 8}") if bits[i] != 8 * planes.dtype.itemsize or planes.dtype.kind == "u"
                 else planes[k, i] for i in range(c)]
        blocks = [a.tobytes() for a in chans] if planar == 2 else [np.stack(chans, -1).tobytes()]
        strips = [put(compress(b) if compress else b) for b in (blocks[::-1] if reverse else blocks)]
        strips = strips[::-1] if reverse else strips
        first = strips if k == 0 else first
        directory(False, y, x, bits + ([8] if c == 2 else []), c, [0] * len(strips) if k in no_position else first if k in twice else strips,
                  [len(b) for b in blocks], planar, code)
        if thumbnails:
            directory(True, 4, 4, [8] * 3, 3, [put(bytes([k % 250 + 1]) * 16) for _ in range(3)], [16] * 3, 2, 1)
    if last == "other":
        directory(False, 4, 4, [8], 1, [put(b"\1" * 16)], [16], 1, 1)
    elif last:
        strips = [put(b) for b in blocks]
        directory(False, y, x, bits + ([8] if c == 2 else []), c, strips if last == "image" else [0] * len(strips), [len(b) for b in blocks],
                  planar, 1)
    with open(path, "wb") as fh:
        fh.write(out)
    own_time(path)


# --- .czi ----------------------------------------------------------------------------------------------------
CZI_TYPES = {"GRAY8": (0, "<u1", 1), "GRAY16": (1, "<u2", 1), "GRAY32FLOAT": (2, "<f4", 1), "BGR24": (3, "<u1", 3), "BGR48": (4, "<u2", 3),
             "BGRA32": (9, "<u1", 4)}


def czi_segment(name: str, body: bytes) -> bytes:
    room = -(-len(body) // 32) * 32
    return name.encode().ljust(16, b"\0") + struct.pack("<qq", room, len(body)) + body.ljust(room, b"\0")


def czi_block(data, kind="GRAY16", compression=0, level=0, listed=True, stored=None, deleted=False, xml=b"", part=0, **at):
    """One block: data: array (..., Y, X[, 3 or 4]) or the compressed bytes; at: axis = start or (start, size), X and Y the place of
    the upper left corner; stored: (rows, columns) as stored when it differs from the place in the image; part: not 0 for a
    block that is in another file of the recording and only listed here."""
    if isinstance(data, np.ndarray):
        colour = CZI_TYPES[kind][2] > 1
        h, w = data.shape[-3:-1] if colour else data.shape[-2:]
        data = np.ascontiguousarray(data[..., ::-1] if colour else data, CZI_TYPES[kind][1]).tobytes()      # stored blue first
    else:
        h, w = at.pop("size")
    size = {"Y": h, "X": w}
    axes = {a: v if isinstance(v, tuple) else (v, size.get(a, 1)) for a, v in {"X": 0, "Y": 0, **at}.items()}
    kept = {"Y": (stored or (h, w))[0], "X": (stored or (h, w))[1]}
    return dict(data=data, kind=CZI_TYPES[kind][0], compression=compression, level=level, listed=listed, axes=axes, kept=kept,
                deleted=deleted, xml=xml, part=part)


def write_czi(path, blocks, stated=(), behind=b"", part=0):
    """stated: the sizes that the metadata give, {"SizeT": 5}; behind: bytes behind the last segment; part: the number of the
    file in a recording of several."""
    out, entries = bytearray(32 + 512), []
    for b in blocks:
        entry = b"DV" + struct.pack("<iqii", b["kind"], len(out), b["part"], b["compression"]) + bytes([b["level"], 0]) + b"\0" * 4
        entry += struct.pack("<i", len(b["axes"]))
        for a, (start, size) in b["axes"].items():
            entry += a.encode().ljust(4, b"\0") + struct.pack("<iifi", start, size, 0.0, b["kept"].get(a, 0))
        body = (struct.pack("<iiq", len(b["xml"]), 0, len(b["data"])) + entry).ljust(256, b"\0") + b["xml"] + b["data"]
        out += b"" if b["part"] else czi_segment("DELETED" if b["deleted"] else "ZISRAWSUBBLOCK", body)
        entries += [entry] if b["listed"] else []
    directory = len(out)
    out += czi_segment("ZISRAWDIRECTORY", struct.pack("<i", len(entries)).ljust(128, b"\0") + b"".join(entries))
    xml = "".join(f"<{k}>{n}</{k}>" for k, n in dict(stated).items())
    xml = f"<ImageDocument><Metadata><Information><Image>{xml}</Image></Information></Metadata></ImageDocument>".encode()
    metadata = len(out)
    out += czi_segment("ZISRAWMETADATA", struct.pack("<ii", len(xml), 0).ljust(256, b"\0") + xml)
    head = struct.pack("<iiii", 1, 0, 0, 0) + b"\1" * 32 + struct.pack("<iqqiq", part, directory, metadata, 0, 0)
    out[: 32 + 512] = czi_segment("ZISRAWFILE", head.ljust(512, b"\0"))
    out += behind
    with open(path, "wb") as fh:
        fh.write(out)
    own_time(path)
