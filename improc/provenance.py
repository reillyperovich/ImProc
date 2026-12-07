# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
improc.provenance -- the disclosed provenance record of ImProc outputs.

What this module does
    Every ImProc run writes a provenance RECORD (one JSON object, schema "improc-provenance/1") that
    names the tool, its version, the arm and step, a random per-run id, a random per-install id,
    the run start time, the SHA-256 of the configuration file, the author, the citation, the
    repository and the licence. The record is written in two places:

    1. improc_manifest.json (PRIMARY): written once per command-line run in each output folder. It
       lists every file the run created or changed there (relative path, size, SHA-256) together
       with the record. It covers every format, CSV and JSON included.
    2. Inside image and document files (SECONDARY, "embedding"), in METADATA only:
           PNG      one iTXt chunk, keyword "improc-provenance", inserted before IEND; every other
                    chunk (IHDR, IDAT, ...) is copied byte for byte, nothing is re-encoded;
           OME-TIFF one OME MapAnnotation (Namespace "improc-provenance/1") added to the OME-XML in
                    ImageDescription, linked from the Image by an AnnotationRef;
           PDF      document information key /ImProcProvenance and an XMP packet, appended as a PDF
                    incremental update (the original bytes stay unchanged at the start of the file).

Guarantees (tested in tests/improc/)
    * Pixel data and table values are never altered: not one byte of an image array, not one number
      of a table. Embedding touches metadata containers only; a format that cannot carry the record
      safely is skipped and the skip is logged (logger "improc.provenance") and listed in the manifest.
    * install_id is a random UUID4 created on first use and stored in the per-user configuration
      folder. It is NEVER derived from host name, user name, MAC address, machine id, file paths or
      any hardware identifier. `python -m improc provenance --reset` replaces it.
    * No network access of any kind. This module imports nothing that opens a connection.
    * The manifest holds paths RELATIVE to its own folder only; no absolute path (which could carry
      a user name) is written.

Switches (environment variables)
    IMPROC_CONFIG_DIR   folder holding the install_id file (overrides the per-user default; tests).
    IMPROC_EMBED        "0", "false", "no" or "off" disables embedding (default on). The manifest
                        is not affected by this switch. Also: set_embedding(False) or `with embedding_disabled():`.
    IMPROC_RUN_ID, IMPROC_RUN_CREATED_UTC, IMPROC_RUN_CONFIG_SHA256
                        set by start_run() so that worker processes started during a run carry the
                        same run_id; a new command-line run always issues a new run_id.

Documentation: docs/PROVENANCE.md
Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import logging
import os
import re
import struct
import sys
import threading
import time
import uuid
import zlib
from pathlib import Path

from improc import __version__

log = logging.getLogger("improc.provenance")

# ---------------------------------------------------------------------------------------------
# constants of the published format (keep stable)
# ---------------------------------------------------------------------------------------------
SCHEMA = "improc-provenance/1"
MANIFEST_SCHEMA = "improc-manifest/1"
MANIFEST_NAME = "improc_manifest.json"
TOOL = "ImProc"
AUTHOR = "Reilly J. Perovich"
ORCID = "0009-0002-2767-9060"
REPOSITORY = "https://github.com/reillyperovich/ImProc"
LICENSE = "Apache-2.0"
CITATION = (f"Perovich, R. J. (2026). ImProc: checked, repeatable processing of light- and "
            f"electron-microscopy image data (Version {__version__}) [Computer software]. {REPOSITORY}")
RECORD_KEYS = ("tool", "version", "arm", "step", "run_id", "install_id", "created_utc", "config_sha256",
               "author", "orcid", "citation", "repository", "license", "schema")

PNG_KEYWORD = "improc-provenance"          # PNG iTXt keyword (1-79 Latin-1 characters)
PDF_INFO_KEY = "/ImProcProvenance"         # PDF document information key
OME_ANNOTATION_ID = "Annotation:ImProcProvenance"
XMP_NS = "https://github.com/reillyperovich/ImProc/ns/provenance/1/"

INSTALL_FILE = "install_id"
ENV_CONFIG_DIR = "IMPROC_CONFIG_DIR"
ENV_EMBED = "IMPROC_EMBED"
ENV_RUN_ID, ENV_RUN_CREATED, ENV_RUN_CONFIG = "IMPROC_RUN_ID", "IMPROC_RUN_CREATED_UTC", "IMPROC_RUN_CONFIG_SHA256"
SKIP_DIRS = ("_superseded", "_staging")    # previous versions moved aside, staging areas: not outputs

_lock = threading.RLock()
_install_cache: dict[str, str] = {}
_run: dict | None = None
_embed_override: bool | None = None
EMBED_LOG: list[dict] = []                 # path, format, status, detail of every embed call in this process


# ---------------------------------------------------------------------------------------------
# install id: random UUID4, per user, persistent, resettable
# ---------------------------------------------------------------------------------------------
def config_dir() -> Path:
    """Per-user configuration folder of ImProc (not created here).

    IMPROC_CONFIG_DIR if set; else Windows %LOCALAPPDATA%\\ImProc, macOS
    ~/Library/Application Support/ImProc, Linux and other POSIX $XDG_CONFIG_HOME/improc
    (default ~/.config/improc)."""
    env = os.environ.get(ENV_CONFIG_DIR)
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        return Path(base) / "ImProc" if base else Path.home() / "AppData" / "Local" / "ImProc"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ImProc"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "improc"


def install_id_path(directory: str | os.PathLike | None = None) -> Path:
    """Path of the file holding the install id (in `directory`, default config_dir())."""
    return (Path(directory) if directory is not None else config_dir()) / INSTALL_FILE


def _parse_uuid4(text: str) -> str | None:
    """The canonical text of a valid random (version 4) UUID, else None."""
    try:
        u = uuid.UUID(text.strip())
    except (ValueError, AttributeError):
        return None
    return str(u) if u.version == 4 and u.variant == uuid.RFC_4122 else None


def _new_uuid4() -> str:
    """A fresh random UUID4 (uuid.uuid4 draws 122 bits from os.urandom; no machine input)."""
    return str(uuid.uuid4())


def _write_tmp(folder: Path, text: str) -> Path:
    tmp = folder / f".{INSTALL_FILE}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="ascii", newline="\n") as fh:
        fh.write(text + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    return tmp


def _read_valid(path: Path, wait_s: float = 2.0) -> str | None:
    """Read the id; tolerate a file another process is still writing (O_EXCL fallback only)."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            got = _parse_uuid4(path.read_text(encoding="ascii", errors="replace"))
        except FileNotFoundError:
            return None
        except PermissionError:             # Windows: the file is being replaced right now
            got = None
        if got or time.monotonic() > deadline:
            return got
        time.sleep(0.02)


def _create_once(path: Path) -> str:
    """Create the id file if absent, atomically; return the id that is on disk afterwards.

    A complete temporary file is hard-linked to the final name: the link fails if the name exists,
    so of several concurrent creators exactly one wins and all read the winner's id. Where hard
    links are not supported, an exclusive create (O_EXCL) is used and readers wait for content."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _write_tmp(path.parent, _new_uuid4())
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
        except (OSError, NotImplementedError, AttributeError):
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "w", encoding="ascii", newline="\n") as fh:
                    fh.write(tmp.read_text(encoding="ascii"))
                    fh.flush()
                    os.fsync(fh.fileno())
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()
    got = _read_valid(path)
    if got is None:
        raise ValueError(f"{path} does not hold a random (version 4) UUID")
    return got


def install_id(directory: str | os.PathLike | None = None) -> str | None:
    """The persistent install id (random UUID4), created on first use.

    directory: folder of the id file (default config_dir()). Returns None, with a logged warning,
    if the folder cannot be written; a run is never stopped for this. A file that does not hold a
    version-4 UUID is moved aside (never deleted) and a new id is issued."""
    path = install_id_path(directory)
    key = str(path)
    with _lock:
        if key in _install_cache:
            return _install_cache[key]
        try:
            got = None
            if path.exists():
                got = _read_valid(path)          # waits briefly if another process is writing it
                if got is None:
                    bad = path.with_name(f"{INSTALL_FILE}.invalid-"
                                         f"{_dt.datetime.now(_dt.timezone.utc):%Y%m%dT%H%M%SZ}")
                    os.replace(path, bad)
                    log.warning("install id file %s was not a version-4 UUID; kept as %s", path, bad.name)
            if got is None:
                got = _create_once(path)
        except (OSError, ValueError) as err:
            log.warning("install id unavailable (%s); the record carries install_id null", err)
            return None
        _install_cache[key] = got
        return got


def reset_install_id(directory: str | os.PathLike | None = None) -> str:
    """Replace the install id by a new random UUID4 (atomic replace); return the new id."""
    path = install_id_path(directory)
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _write_tmp(path.parent, _new_uuid4())
        os.replace(tmp, path)
        _install_cache.pop(str(path), None)
        return install_id(directory)


# ---------------------------------------------------------------------------------------------
# run context and record
# ---------------------------------------------------------------------------------------------
def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def config_sha256(config) -> str | None:
    """SHA-256 of a configuration: file path -> its bytes; bytes -> as is; mapping -> canonical
    JSON (sorted keys); anything else -> None."""
    if config is None:
        return None
    if isinstance(config, (bytes, bytearray)):
        return hashlib.sha256(bytes(config)).hexdigest()
    if isinstance(config, (str, os.PathLike)) and os.path.isfile(config):
        return file_sha256(config)
    if isinstance(config, dict):
        return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return None


def start_run(config=None) -> dict:
    """Begin a new run: new random run_id, start time, configuration hash. Called once per
    command-line run; exported to the environment so worker processes share the run."""
    global _run
    with _lock:
        _run = {"run_id": str(uuid.uuid4()), "created_utc": _utc_now(), "config_sha256": config_sha256(config)}
        os.environ[ENV_RUN_ID] = _run["run_id"]
        os.environ[ENV_RUN_CREATED] = _run["created_utc"]
        os.environ[ENV_RUN_CONFIG] = _run["config_sha256"] or ""
        return dict(_run)


def current_run() -> dict:
    """The run of this process: the one started by start_run(), else one inherited from the
    parent process (environment), else a new one created now and kept for the process."""
    global _run
    with _lock:
        if _run is None:
            rid = os.environ.get(ENV_RUN_ID)
            if rid and _parse_uuid4(rid):
                _run = {"run_id": rid, "created_utc": os.environ.get(ENV_RUN_CREATED) or _utc_now(),
                        "config_sha256": os.environ.get(ENV_RUN_CONFIG) or None}
            else:
                _run = {"run_id": str(uuid.uuid4()), "created_utc": _utc_now(), "config_sha256": None}
        return dict(_run)


def record(arm: str, step: str, config=None) -> dict:
    """The provenance record (keys in RECORD_KEYS order). config: path, bytes or mapping whose
    SHA-256 is recorded; default: the configuration of the current run (or null)."""
    run = current_run()
    cfg_hash = config_sha256(config) if config is not None else run["config_sha256"]
    rec = {"tool": TOOL, "version": __version__, "arm": str(arm), "step": str(step),
           "run_id": run["run_id"], "install_id": install_id(), "created_utc": run["created_utc"],
           "config_sha256": cfg_hash, "author": AUTHOR, "orcid": ORCID, "citation": CITATION,
           "repository": REPOSITORY, "license": LICENSE, "schema": SCHEMA}
    return {k: rec[k] for k in RECORD_KEYS}


def record_json(rec: dict) -> str:
    """Compact, key-ordered JSON text of a record (the form embedded in PNG and PDF)."""
    return json.dumps(rec, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------------------------
# embedding switch
# ---------------------------------------------------------------------------------------------
def embedding_enabled() -> bool:
    """True unless switched off by set_embedding(False) or IMPROC_EMBED=0/false/no/off."""
    if _embed_override is not None:
        return _embed_override
    return os.environ.get(ENV_EMBED, "1").strip().lower() not in ("0", "false", "no", "off")


def set_embedding(on: bool | None) -> None:
    """Switch embedding on/off for this process (None: follow IMPROC_EMBED again)."""
    global _embed_override
    _embed_override = on


@contextlib.contextmanager
def embedding_disabled():
    """Context manager: no embedding inside the block (byte-identity checks)."""
    global _embed_override
    before = _embed_override
    _embed_override = False
    try:
        yield
    finally:
        _embed_override = before


def _note(path, fmt: str, status: str, detail: str = "") -> str:
    where = str(path) if str(path).startswith("<") else os.path.abspath(str(path))
    EMBED_LOG.append({"path": where, "format": fmt, "status": status, "detail": detail})
    (log.info if status in ("embedded", "disabled") else log.warning)(
        "provenance %s %s: %s %s", fmt, status, os.path.basename(str(path)), detail)
    return status


def _resolve(rec, arm, step) -> dict:
    return rec if rec is not None else record(arm or "unknown", step or "unknown")


# ---------------------------------------------------------------------------------------------
# PNG: one iTXt chunk before IEND, every other chunk copied byte for byte
# ---------------------------------------------------------------------------------------------
_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _png_chunks(data: bytes):
    """(type, payload, start, end) of every chunk up to and including IEND; ValueError if malformed."""
    if not data.startswith(_PNG_SIG):
        raise ValueError("not a PNG file")
    pos = len(_PNG_SIG)
    while pos < len(data):
        if pos + 8 > len(data):
            raise ValueError("truncated PNG chunk header")
        n, typ = struct.unpack(">I4s", data[pos:pos + 8])
        end = pos + 12 + n
        if end > len(data):
            raise ValueError("truncated PNG chunk")
        yield typ, data[pos + 8:pos + 8 + n], pos, end
        pos = end
        if typ == b"IEND":
            return
    raise ValueError("PNG without IEND")


def _itxt_keyword(payload: bytes) -> bytes:
    return payload.split(b"\0", 1)[0]


def embed_png(path, arm: str | None = None, step: str | None = None, rec: dict | None = None) -> str:
    """Add the record to a PNG as an uncompressed iTXt chunk (keyword "improc-provenance") placed
    before IEND. IHDR, PLTE, IDAT and every other chunk are copied unchanged, so the decoded image
    is identical by construction. Atomic replace. Returns the status that was logged
    ("embedded", "disabled" or "skipped")."""
    if not embedding_enabled():
        return _note(path, "png", "disabled")
    try:
        data = Path(path).read_bytes()
        chunks = list(_png_chunks(data))
        if any(t == b"iTXt" and _itxt_keyword(p) == PNG_KEYWORD.encode("latin-1") for t, p, _a, _b in chunks):
            return _note(path, "png", "skipped", "record already present")
        text = record_json(_resolve(rec, arm, step)).encode("utf-8")
        # keyword NUL, compression flag 0, method 0, empty language tag NUL, empty translation NUL, text
        payload = PNG_KEYWORD.encode("latin-1") + b"\0" + b"\0\0" + b"\0" + b"\0" + text
        chunk = (struct.pack(">I", len(payload)) + b"iTXt" + payload
                 + struct.pack(">I", zlib.crc32(b"iTXt" + payload) & 0xFFFFFFFF))
        iend_start = chunks[-1][2]
        _atomic_write(path, data[:iend_start] + chunk + data[iend_start:])
        return _note(path, "png", "embedded", "iTXt")
    except Exception as err:                         # never stop a run; the manifest still covers the file
        return _note(path, "png", "skipped", f"{type(err).__name__}: {err}")


def read_png(path) -> dict | None:
    """The record embedded in a PNG, or None."""
    for typ, payload, _a, _b in _png_chunks(Path(path).read_bytes()):
        if typ == b"iTXt" and _itxt_keyword(payload) == PNG_KEYWORD.encode("latin-1"):
            rest = payload.split(b"\0", 1)[1]
            comp = rest[0]
            lang_end = rest.index(b"\0", 2)
            trans_end = rest.index(b"\0", lang_end + 1)
            text = rest[trans_end + 1:]
            return json.loads(zlib.decompress(text) if comp else text)
    return None


# ---------------------------------------------------------------------------------------------
# OME-XML: one MapAnnotation in StructuredAnnotations + AnnotationRef in the first Image
# ---------------------------------------------------------------------------------------------
def _xml_attr(s: str) -> str:
    return '"' + (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                  .replace('"', "&quot;")) + '"'


def _xml_text(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def ome_annotation_xml(rec: dict) -> str:
    """The MapAnnotation element (unprefixed: it takes the OME default namespace). null values are
    written as empty strings."""
    pairs = "".join(f"<M K={_xml_attr(k)}>{_xml_text('' if rec[k] is None else rec[k])}</M>" for k in RECORD_KEYS)
    return (f'<MapAnnotation ID="{OME_ANNOTATION_ID}" Namespace="{SCHEMA}">'
            f"<Description>ImProc provenance record; see docs/PROVENANCE.md</Description>"
            f"<Value>{pairs}</Value></MapAnnotation>")


def _insert_ome_annotation(text: str, rec: dict) -> str:
    if OME_ANNOTATION_ID in text:
        raise ValueError("record already present")
    if re.search(r"<\w+:OME[\s>]", text):
        raise ValueError("prefixed OME namespace; not handled")
    m = re.search(r"</Image>", text)
    if m is None:
        raise ValueError("no Image element with content")
    # AnnotationRef is the last child type of Image in the OME 2016-06 schema
    text = text[:m.start()] + f'<AnnotationRef ID="{OME_ANNOTATION_ID}"/>' + text[m.start():]
    ann = ome_annotation_xml(rec)
    if "<StructuredAnnotations/>" in text:
        return text.replace("<StructuredAnnotations/>", f"<StructuredAnnotations>{ann}</StructuredAnnotations>", 1)
    m = re.search(r"</StructuredAnnotations>", text)
    if m is not None:                    # annotation types form an unordered choice: append at the end
        return text[:m.start()] + ann + text[m.start():]
    # OME root order: ... Image*, StructuredAnnotations?, ROI*, BinaryOnly?
    m = re.search(r"<ROI[\s>]|<BinaryOnly[\s/>]|</OME>", text)
    if m is None:
        raise ValueError("no </OME>")
    return text[:m.start()] + f"<StructuredAnnotations>{ann}</StructuredAnnotations>" + text[m.start():]


def embed_ome_xml(xml, rec: dict, validate=None):
    """Return the OME-XML (str or UTF-8 bytes, same type as given) with the record added as a
    MapAnnotation referenced from the first Image.

    The result must parse, have the OME root element and, if `validate` is given (a callable taking
    the new XML, same type as given, and returning True/False, e.g. Bio-Formats' validateOMEXML),
    validate. Otherwise the input is returned UNCHANGED and the skip is logged."""
    as_bytes = isinstance(xml, (bytes, bytearray))
    if not embedding_enabled():
        _note("<ome-xml>", "ome-xml", "disabled")
        return xml
    try:
        text = bytes(xml).decode("utf-8") if as_bytes else str(xml)
        new = _insert_ome_annotation(text, rec)
        import xml.etree.ElementTree as ET
        root = ET.fromstring(new.encode("utf-8"))
        if not root.tag.endswith("}OME"):
            raise ValueError("root element is not OME")
        out = new.encode("utf-8") if as_bytes else new
        if validate is not None and not validate(out):
            raise ValueError("validator refused the XML with the record")
    except Exception as err:
        _note("<ome-xml>", "ome-xml", "skipped", f"{type(err).__name__}: {err}")
        return xml
    _note("<ome-xml>", "ome-xml", "embedded", "MapAnnotation")
    return out


def read_ome_xml(xml) -> dict | None:
    """The record held in an OME-XML text (MapAnnotation of Namespace improc-provenance/1), or None.
    Empty values of install_id and config_sha256 are returned as None."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml if isinstance(xml, (bytes, bytearray)) else str(xml).encode("utf-8"))
    for el in root.iter():
        if el.tag.endswith("}MapAnnotation") and el.get("Namespace") == SCHEMA:
            out = {m.get("K"): (m.text or "") for m in el.iter() if m.tag.endswith("}M")}
            return {k: (None if v == "" and k in ("config_sha256", "install_id") else v) for k, v in out.items()}
    return None


# ---------------------------------------------------------------------------------------------
# TIFF: OME-TIFF ImageDescription only; any other TIFF is skipped
# ---------------------------------------------------------------------------------------------
def embed_tiff(path, arm: str | None = None, step: str | None = None, rec: dict | None = None,
               validate=None) -> str:
    """Add the record to the OME-XML in ImageDescription of an existing OME-TIFF.

    The tag value is rewritten in place by tifffile.tiffcomment (a longer value is written at the end
    of the file and the tag offset updated; the old value is zeroed); image strips and tiles are not
    read or rewritten. A TIFF whose first ImageDescription is absent or not OME-XML is skipped:
    adding or replacing another tool's description could change how that tool reads the file.
    Writers that build OME-XML themselves call embed_ome_xml() before writing instead."""
    if not embedding_enabled():
        return _note(path, "tiff", "disabled")
    try:
        import tifffile
        with tifffile.TiffFile(path) as tif:
            tag = tif.pages.first.tags.get(270)
            if tag is None:
                return _note(path, "tiff", "skipped", "no ImageDescription; not OME-TIFF")
            raw = tag.value if isinstance(tag.value, bytes) else str(tag.value).encode("utf-8")
        raw = raw.rstrip(b"\0")
        if b"<OME" not in raw[:4000]:
            return _note(path, "tiff", "skipped", "ImageDescription is not OME-XML")
        if OME_ANNOTATION_ID.encode() in raw:
            return _note(path, "tiff", "skipped", "record already present")
        before = len(EMBED_LOG)
        new = embed_ome_xml(raw, _resolve(rec, arm, step), validate=validate)
        if EMBED_LOG[before]["status"] != "embedded":
            return _note(path, "tiff", "skipped", "OME-XML insertion refused: " + EMBED_LOG[before]["detail"])
        tifffile.tiffcomment(path, comment=new)
        return _note(path, "tiff", "embedded", "OME MapAnnotation")
    except Exception as err:
        return _note(path, "tiff", "skipped", f"{type(err).__name__}: {err}")


def read_tiff(path) -> dict | None:
    """The record held in the OME-XML of a TIFF, or None."""
    import tifffile
    with tifffile.TiffFile(path) as tif:
        tag = tif.pages.first.tags.get(270)
        if tag is None:
            return None
        raw = tag.value if isinstance(tag.value, bytes) else str(tag.value).encode("utf-8")
    try:
        return read_ome_xml(raw.rstrip(b"\0"))
    except Exception:
        return None


# ---------------------------------------------------------------------------------------------
# PDF: incremental update (document information + XMP); the original bytes are kept as a prefix
# ---------------------------------------------------------------------------------------------
def xmp_packet(rec: dict) -> bytes:
    """An XMP packet with dc:creator, xmp:CreatorTool and every record field in the ImProc namespace."""
    props = "".join(f"<improc:{k}>{_xml_text('' if rec[k] is None else rec[k])}</improc:{k}>" for k in RECORD_KEYS)
    body = ('<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>'
            '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:xmp="http://ns.adobe.com/xap/1.0/" '
            f'xmlns:improc="{XMP_NS}">'
            f'<dc:creator><rdf:Seq><rdf:li>{_xml_text(rec["author"])}</rdf:li></rdf:Seq></dc:creator>'
            f'<xmp:CreatorTool>{_xml_text(rec["tool"] + " " + rec["version"])}</xmp:CreatorTool>'
            f"{props}</rdf:Description></rdf:RDF></x:xmpmeta>"
            '<?xpacket end="w"?>')
    return body.encode("utf-8")


def embed_pdf(path, arm: str | None = None, step: str | None = None, rec: dict | None = None) -> str:
    """Append the record to a PDF as an incremental update: /ImProcProvenance in the document
    information dictionary (existing keys kept) and an XMP metadata stream (only if the PDF has no
    XMP yet; existing XMP is never replaced). Page content is not touched; the file is replaced
    only if the new bytes start with the complete original bytes. Needs pypdf with incremental
    writing (>= 5); without it the PDF is skipped and the skip logged."""
    if not embedding_enabled():
        return _note(path, "pdf", "disabled")
    try:
        import io
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject, TextStringObject
    except ImportError:
        return _note(path, "pdf", "skipped", "pypdf not installed")
    try:
        r = _resolve(rec, arm, step)
        original = Path(path).read_bytes()
        w = PdfWriter(io.BytesIO(original), incremental=True)
        if PDF_INFO_KEY in dict(w.metadata or {}):
            return _note(path, "pdf", "skipped", "record already present")
        w.add_metadata({PDF_INFO_KEY: TextStringObject(record_json(r))})
        root = w._root_object
        how = "info only (PDF already has XMP)"
        if "/Metadata" not in root:
            stream = DecodedStreamObject()
            stream.set_data(xmp_packet(r))
            stream.update({NameObject("/Type"): NameObject("/Metadata"), NameObject("/Subtype"): NameObject("/XML")})
            root[NameObject("/Metadata")] = w._add_object(stream)
            how = "info + XMP"
        buf = io.BytesIO()
        w.write(buf)
        new = buf.getvalue()
        if len(new) <= len(original) or not new.startswith(original):
            return _note(path, "pdf", "skipped", "incremental update would rewrite existing bytes")
        _atomic_write(path, new)
        return _note(path, "pdf", "embedded", how)
    except Exception as err:
        return _note(path, "pdf", "skipped", f"{type(err).__name__}: {err}")


def read_pdf(path) -> dict | None:
    """The record in the document information of a PDF (/ImProcProvenance), or None."""
    from pypdf import PdfReader
    md = PdfReader(str(path)).metadata or {}
    v = md.get(PDF_INFO_KEY)
    return json.loads(str(v)) if v else None


def read_pdf_xmp(path) -> dict | None:
    """The record fields in the XMP packet of a PDF (ImProc namespace), or None."""
    from pypdf import PdfReader
    root = PdfReader(str(path)).trailer["/Root"]
    if "/Metadata" not in root:
        return None
    import xml.etree.ElementTree as ET
    tree = ET.fromstring(root["/Metadata"].get_object().get_data())
    out = {el.tag.split("}", 1)[1]: (el.text or "") for el in tree.iter() if el.tag.startswith("{" + XMP_NS)}
    return out or None


# ---------------------------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------------------------
def file_sha256(path, chunk: int = 16 << 20) -> str:
    """SHA-256 of a file's bytes (hex)."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def _atomic_write(path, data: bytes) -> None:
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _skipped(rel_parts) -> bool:
    name = rel_parts[-1]
    return (any(p in SKIP_DIRS for p in rel_parts[:-1]) or name == MANIFEST_NAME
            or (name.startswith(".") and name.endswith(".tmp")))


def snapshot(folder) -> dict:
    """relative posix path -> (size, mtime_ns) of every file below folder (empty if absent);
    _superseded/ and _staging/ folders and the manifest itself are not included."""
    folder = Path(folder)
    out = {}
    if not folder.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            p = Path(dirpath) / f
            rel = p.relative_to(folder)
            if _skipped(rel.parts):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            out[rel.as_posix()] = (st.st_size, st.st_mtime_ns)
    return out


def changed_files(folder, before: dict) -> list[Path]:
    """Files below folder that are new or changed (size or mtime) since the snapshot `before`."""
    after = snapshot(folder)
    return [Path(folder) / k for k in sorted(after) if before.get(k) != after[k]]


def _embed_status_by_path() -> dict:
    out = {}
    for e in EMBED_LOG:
        if e["format"] in ("png", "tiff", "pdf"):
            out[os.path.normcase(e["path"])] = f'{e["format"]}: {e["status"]}' + (f' ({e["detail"]})' if e["detail"] else "")
    return out


def write_manifest(output_dir, files, rec: dict) -> Path:
    """Write <output_dir>/improc_manifest.json: the record and, for every file, its path relative to
    output_dir (posix separators), size in bytes and SHA-256 of the bytes on disk now, plus the
    embedding outcome when the file was written in this process.

    Files outside output_dir are refused (ValueError): an absolute path could carry a user name. A
    previous manifest is moved to <output_dir>/_superseded/<UTC>_<random>__improc_manifest.json
    (never deleted). Written atomically; the manifest does not list itself."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    base = os.path.normcase(os.path.abspath(out))
    status = _embed_status_by_path()
    entries, seen = [], set()
    for f in files:
        p = os.path.abspath(str(f))
        if os.path.commonpath([os.path.normcase(p), base]) != base:
            raise ValueError(f"{f} is not inside {output_dir}")
        rel = Path(os.path.relpath(p, out)).as_posix()
        if rel in seen or Path(rel).name == MANIFEST_NAME:
            continue
        seen.add(rel)
        entries.append({"path": rel, "size": os.path.getsize(p), "sha256": file_sha256(p),
                        "embedded": status.get(os.path.normcase(p))})
    entries.sort(key=lambda e: e["path"])
    doc = {"manifest_schema": MANIFEST_SCHEMA, "record": {k: rec.get(k) for k in RECORD_KEYS},
           "hash_algorithm": "sha256", "n_files": len(entries), "files": entries,
           "embedding_enabled": embedding_enabled(),
           "statement": ("Provenance is written to metadata and to this manifest only. Pixel data and "
                         "table values are never modified. Nothing is sent over a network.")}
    target = out / MANIFEST_NAME
    if target.exists():
        sup = out / "_superseded"
        sup.mkdir(exist_ok=True)
        os.replace(target, sup / (_dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                                  + f"_{uuid.uuid4().hex[:6]}__{MANIFEST_NAME}"))
    _atomic_write(target, (json.dumps(doc, indent=1, ensure_ascii=False) + "\n").encode("utf-8"))
    return target


def manifest_base(path) -> Path:
    """The folder that the paths of a manifest are relative to.

    A manifest lists paths relative to the output folder it was written in. When a later run replaces it, the
    earlier manifest is moved into a `_superseded` folder of that output folder (as
    `_superseded/<UTC>_<random>__improc_manifest.json`, or by a pipeline's own housekeeping as
    `_superseded/<UTC>/improc_manifest.json`). For such a file the base is the folder that holds `_superseded`,
    not the folder the file now lies in."""
    path = Path(path)
    for parent in (path.parent, path.parent.parent):
        if parent.name == "_superseded":
            return parent.parent
    return path.parent


def verify_manifest(path, base=None) -> list[str]:
    """Problems found when re-hashing the files listed in a manifest ([] = every file matches).

    base: the folder the listed paths are relative to; None = manifest_base(path), which also resolves a
    manifest that has been moved to `_superseded` (before 1.1.0 every file of such a manifest was reported as missing).
    A file that a later run has replaced is reported as changed: it is no longer the file that this run wrote.
    Exception: a manifest archived as `_superseded/<UTC>/improc_manifest.json` lies beside copies of the tables
    of its run (lmproc copies them there before rewriting them); a listed file that has such a copy is checked
    against the copy, which is the file the earlier run wrote."""
    path = Path(path)
    root = Path(base) if base is not None else manifest_base(path)
    archived = path.parent if base is None and path.parent.parent.name == "_superseded" else None
    doc = json.loads(path.read_text(encoding="utf-8"))
    problems = []
    for e in doc["files"]:
        p = root / e["path"]
        if archived is not None and (archived / e["path"]).is_file():
            p = archived / e["path"]
        if not p.is_file():
            problems.append(f"{e['path']}: missing")
        elif p.stat().st_size != e["size"] or file_sha256(p) != e["sha256"]:
            problems.append(f"{e['path']}: changed")
    return problems


def snapshot_roots(roots) -> dict:
    """{normalised absolute root: snapshot(root)} for write_run_manifests()."""
    return {os.path.normcase(os.path.abspath(str(r))): snapshot(r) for r in roots if r}


def write_run_manifests(roots, before: dict, arm: str, step: str) -> list[Path]:
    """Write one manifest per output root, listing the files the run created or changed there.

    roots: folders; before: snapshot_roots(roots) taken when the run started. A root that does not
    exist or holds no new or changed file gets no manifest. Nested roots: a file is listed only in
    the innermost root that contains it. Problems are reported on stderr and logged, never raised
    (the run's own exit code stands)."""
    rec = record(arm, step)
    norm = {os.path.normcase(os.path.abspath(str(r))): Path(r) for r in roots if r}
    keys = sorted(norm, key=len, reverse=True)
    written = []
    for k in keys:
        root = norm[k]
        try:
            inner = [o for o in keys if o != k and o.startswith(k.rstrip(os.sep) + os.sep)]
            files = [f for f in changed_files(root, before.get(k, {}))
                     if not any(os.path.normcase(os.path.abspath(f)).startswith(o + os.sep) for o in inner)]
            if files:
                written.append(write_manifest(root, files, rec))
        except Exception as err:
            log.warning("manifest for %s not written: %s: %s", root, type(err).__name__, err)
            print(f"improc: manifest for {root} not written: {type(err).__name__}: {err}", file=sys.stderr)
    return written


# ---------------------------------------------------------------------------------------------
# what is recorded (python -m improc provenance --explain; docs/PROVENANCE.md)
# ---------------------------------------------------------------------------------------------
EXPLAIN = f"""ImProc provenance record (schema {SCHEMA})

Recorded, in every record:
  tool           "{TOOL}"
  version        ImProc version ({__version__})
  arm            lmproc, vem or sem
  step           the pipeline step that wrote the file (manifest: the requested steps)
  run_id         random UUID4, new for every command-line run
  install_id     random UUID4 created on first use, stored in the file "{INSTALL_FILE}" in the
                 per-user configuration folder; reset with: python -m improc provenance --reset
  created_utc    start time of the run, ISO 8601, UTC
  config_sha256  SHA-256 of the configuration file bytes (null if none)
  author         "{AUTHOR}"
  orcid          "{ORCID}"
  citation       how to cite ImProc
  repository     "{REPOSITORY}"
  license        "{LICENSE}"
  schema         "{SCHEMA}"

Where it is written:
  {MANIFEST_NAME} in each output folder of a run: the record plus path (relative), size and
  SHA-256 of every file the run created or changed there (all formats, CSV and JSON included).
  PNG: iTXt chunk "{PNG_KEYWORD}". OME-TIFF: OME-XML MapAnnotation, Namespace "{SCHEMA}".
  PDF: document information key {PDF_INFO_KEY} and XMP (incremental update).

NOT recorded, ever:
  host name, user name, MAC address, machine id, hardware identifiers, IP address, absolute file
  paths (the manifest holds paths relative to its own folder only), file contents, data values.

Never done:
  pixel data and table values are not modified; the record is never sent over a network (no telemetry,
  no check-in, no update check). Embedding can be switched off with IMPROC_EMBED=0; the manifest
  is written regardless. If a manifest cannot be written (for example a read-only folder), the reason
  is printed and the run's own exit code is unchanged. Details: docs/PROVENANCE.md
"""
