# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.naming -- output folder names  YYYY_MM_DD_<Org>_<description>.

Purpose
    Propose, for every (session folder, acquisition date), the organism code and the short
    description used in the output folder name. The proposals are written to sessions.csv by
    `lmproc catalog`; a person confirms or edits them there (columns organism_confirmed,
    description_confirmed) and the edits are kept on every re-run.

DATE  (the acquisition day, in the lab's local time zone)
    1. Acquisition timestamp from the file's metadata
         cellSens .vsi : 'Creation time (UTC)' of the image series
                         (falls back to the OME AcquisitionDate)
         Leica .lif    : OME AcquisitionDate of the image (UTC)
       converted from UTC to the configured zone (config `timezone`). The
       conversion matters: an image taken at 20:52 PST is stamped 04:52 UTC on
       the next day and would otherwise be filed under the wrong day.
         Zeiss .lsm, Olympus .oif, .oib : the clock of the microscope's
                         computer, used as it is (lmproc.catalog)
    2. Deconvolved derivatives (e.g. *_5ADVMLE.vsi) carry the time the
       deconvolution was RUN, not when the sample was imaged. They inherit
       the date of their raw parent (same stem without the suffix) when that
       parent is in the catalogue; otherwise their own timestamp is used and
       the row is flagged.
    3. Dates written in file/folder names are parsed only to CROSS-CHECK;
       a disagreement is reported (e.g. a folder named for one day whose
       images were acquired on another), never silently 'corrected'.

ORGANISM  short code (two letters by convention), proposed from path tokens
    using the vocabulary of config section `naming` (below), then confirmed by
    a person in sessions.csv. 'Mx' = tokens of more than one code were found,
    'Xx' = no token of any code was found. The vocabulary is empty by default,
    so every proposal is 'Xx' until a vocabulary is configured.

DESCRIPTION  the session-folder name with its date tokens and the organism
    tokens removed (the user's own words, not invented ones).

CONFIGURATION (config section `naming`; every key optional)
    organisms:                {code: [token, ...]}  tokens (case-insensitive, whole
                              path tokens split at non-alphanumeric characters) that
                              identify the organism of that code. A token that ENDS
                              with the code after a lower-case prefix ('dipAb') also
                              counts for the code.
    description_keep_tokens:  [token, ...]  tokens that count as organism evidence
                              but are kept in the description (for example a tissue
                              word that is specific to one organism in a data set).
    organism_names:           {code: display text}  used on the cover page of the
                              combined PDF (lmproc.combine); absent -> the code.
    Example with invented names:
        naming:
          organisms:
            Ab: [ab, alphaplant, leaf]
            Cd: [cd, betaplant]
          description_keep_tokens: [leaf]
          organism_names: {Ab: 'Ab (Alphaplant example)', Cd: 'Cd (Betaplant example)'}
    gives
        propose_organism('2030_01_05_SD_Leaf_Assay/x.vsi')   -> ('Ab', 'tokens:leaf')
        propose_organism('5_01_2030_dipAb/x.vsi')             -> ('Ab', 'tokens:suffix')
        propose_organism('300105_screen_Ab_Cd')               -> ('Mx', 'conflict:Ab,Cd')
        propose_description('2030_01_05_SD_Leaf_Assay', 'Ab') -> 'SD_Leaf_Assay'
        propose_description('2030_02_17_SD_Ab_5X', 'Ab')      -> 'SD_5X'

IMAGE NAMES OF A LEICA .lif  (name_key, images_named, resolve_image; used by lmproc.catalog, lmproc.spectral, lmproc.analysis)
    Bio-Formats names the series of a .lif by the LAS X image path ('Series001', 'Project/Series001'). LAS X keeps
    leading and trailing spaces in an image name ('R1 '); Bio-Formats reports the name without them. Names are
    therefore compared with every '/'-separated component stripped of leading and trailing white space. A letter beyond
    Latin-1 becomes other characters there (as_bioformats_spells), so the names in the file are spelled in the same way first.
    A .lif may hold several images with one name; the k-th Bio-Formats series of a name belongs to the k-th
    image of that name, counted in file order. A LAS X tile scan is ONE image with a tile dimension ('M' in
    liffile) that Bio-Formats lists as one series per tile, all with the image's name: given the number of tiles
    of each image (`spans`), the k-th series is tile t of image j. The tile counts are used only when they add up
    to the number of Bio-Formats series of that name (`n_series`); otherwise each image counts as one series, as
    before. An occurrence that does not exist is reported as not found (None), never replaced by another image
    of the same name.

Not a command-line script; imported by lmproc.catalog, lmproc.combine and the tests.
Requires: Python standard library only (zoneinfo needs the tzdata package on Windows).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import datetime as dt
import hashlib
import math
import re
import unicodedata
from zoneinfo import ZoneInfo

# Neutral default: no organism vocabulary (every proposal is 'Xx').
DEFAULT_VOCABULARY = {"organisms": {}, "description_keep_tokens": [], "organism_names": {}}


def vocabulary(cfg: dict | None) -> dict:
    """Normalised vocabulary of config section `naming`:
    {'organisms': {code: set of lower-case tokens}, 'keep': set of lower-case tokens,
     'names': {code: display text}}. Missing keys take DEFAULT_VOCABULARY."""
    nc = dict(DEFAULT_VOCABULARY, **((cfg or {}).get("naming") or {}))
    orgs = {str(code): {latin_in_ascii(t).lower() for t in (toks or [])} for code, toks in (nc.get("organisms") or {}).items()}
    return {"organisms": orgs,
            "keep": {latin_in_ascii(t).lower() for t in (nc.get("description_keep_tokens") or [])},
            "names": {str(k): str(v) for k, v in (nc.get("organism_names") or {}).items()}}


DATE_PATTERNS = [
    # (regex, order) ; order tells how to read the groups
    (re.compile(r"(?<!\d)(20\d{2})(\d{2})(\d{2})(?!\d)"), "YMD"),          # 20300105
    (re.compile(r"(?<!\d)(\d{1,2})[_.-](\d{1,2})[_.-](20\d{2})(?!\d)"), "DMY"),  # 05_01_2030
    (re.compile(r"(?<!\d)(20\d{2})[_.-](\d{1,2})[_.-](\d{1,2})(?!\d)"), "YMD"),  # 2030_01_05
]


def common_year(d: dt.datetime) -> dt.datetime:
    """A year of the Buddhist calendar, which a computer with the region Thailand can write (2569), as that of the common one (2026)."""
    try:
        return d.replace(year=d.year - 543) if 2400 < d.year < 2700 else d
    except ValueError:                       # no such day in the common year
        return d


def parse_utc(ts: str | None) -> dt.datetime | None:
    """ISO-8601 string (assumed UTC when naive) -> aware UTC datetime; None for no date, also for a day in the year 1 or 9999."""
    if not isinstance(ts, str) or not ts.strip() or ts.strip().lower() in ("nan", "none"):
        return None
    s = ts.strip().replace("Z", "+00:00")
    if re.match(r"2[4-6]\d\d-02-29", s):       # 29 February of a year of the Buddhist calendar, which is no leap year of the common one
        s = f"{int(s[:4]) - 543}{s[4:]}"
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.year in (1, 9999):                  # a placeholder: the first or the last day that a program can count
        return None
    d = common_year(d)
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc)
    return d.astimezone(dt.timezone.utc)


def parse_local_date(ts: str | None) -> dt.date | None:
    """Date of a vendor LOCAL wall-clock stamp ('2030-01-05 13:40:59',
    Olympus FluoView ImageCaputreDate). No zone conversion: the stamp is
    already local. None when unparseable; a stamp carrying an explicit
    offset is rejected (it is not a local stamp)."""
    if not isinstance(ts, str) or not ts.strip():
        return None
    s = ts.strip().strip("'\"")
    try:
        d = dt.datetime.fromisoformat(s.replace("T", " "))
    except ValueError:
        return None
    if d.tzinfo is not None or d.year in (1, 9999):
        return None
    return common_year(d).date()


def local_date(ts_utc: dt.datetime | None, tz: str) -> dt.date | None:
    return None if ts_utc is None else ts_utc.astimezone(ZoneInfo(tz)).date()


def dates_in_text(text: str) -> list[dt.date]:
    """All unambiguous calendar dates written in a path string."""
    found = []
    for rx, order in DATE_PATTERNS:
        for m in rx.finditer(text):
            g = [int(x) for x in m.groups()]
            y, mo, d = (g[0], g[1], g[2]) if order == "YMD" else (g[2], g[1], g[0])
            try:
                found.append(dt.date(y, mo, d))
            except ValueError:
                pass
    return sorted(set(found))


def tokens(text: str) -> list[str]:
    return [t for t in re.split(r"[^A-Za-z0-9]+", latin_in_ascii(text)) if t]


def propose_organism(path_text: str, vocab: dict | None = None) -> tuple[str, str]:
    """(code, evidence) from path tokens and the vocabulary (see vocabulary());
    'Mx' if tokens of several codes are present, 'Xx' if none."""
    org_tokens = (vocab or vocabulary(None))["organisms"]
    toks = {t.lower() for t in tokens(path_text)}
    hits = {code for code, words in org_tokens.items() if toks & words}
    # tokens such as 'dipAb' carry the code as a suffix
    for t in tokens(path_text):
        for code in org_tokens:
            if t.endswith(code) and len(t) > len(code) and t[:-len(code)].islower():
                hits.add(code)
    if len(hits) == 1:
        code = hits.pop()
        ev = sorted(toks & org_tokens[code]) or ["suffix"]
        return code, "tokens:" + ",".join(ev)
    if len(hits) > 1:
        return "Mx", "conflict:" + ",".join(sorted(hits))
    return "Xx", "no-organism-token"


def without_dates(name: str) -> str:
    """A folder name without its dates: those of DATE_PATTERNS, and six digits alone that are one (YYMMDD or DDMMYY). Up to 1.4.2 any six digits
    were taken out, so `Patient 204531` and `Patient 204532` shared one output folder (known issue 607)."""
    def drop(m):
        a, b, c = (int(m[0][i:i + 2]) for i in (0, 2, 4))
        for y, d in ((a, c), (c, a)):
            try:
                dt.date(2000 + y, b, d)
                return ""
            except ValueError:
                pass
        return m[0]
    s = str(name)
    for rx, _ in DATE_PATTERNS:
        s = rx.sub("", s)
    return re.sub(r"(?<![A-Za-z0-9])\d{6}(?![A-Za-z0-9])", drop, s)


NO_WORDS = "images"                   # the description of a session folder whose name says nothing about its images


def propose_description(session_name: str, organism: str, vocab: dict | None = None) -> str:
    """Strip date tokens and the organism tokens from a session folder name.
    Tokens in the vocabulary's `description_keep_tokens` are kept."""
    v = vocab or vocabulary(None)
    org_tokens = v["organisms"]
    s = without_dates(session_name)
    toks = tokens(s)
    org_words = org_tokens.get(organism, set()) - v["keep"]
    n = len(organism)
    keep = []
    for t in toks:
        if t.lower() in org_words:
            continue
        if organism in org_tokens and t.endswith(organism) and len(t) > n and t[:-n].islower():
            t = t[:-n]                      # 'dipAb' -> 'dip'
        keep.append(t)
    return safe("_".join(keep)) or NO_WORDS


def number_description(session_name: str, dated: bool) -> str:
    """The description of a session folder whose name holds no word besides dates, organism and numbers
    (propose_description gave NO_WORDS): its numbers, so that several such folders do not share one output folder. ''
    when it has none, or when the images are dated and the number is a date (the output folder begins with a date)."""
    if dated and dates_in_text(session_name):
        return ""
    return safe("_".join(re.findall(r"\d+", str(session_name))))


# Latin letters that are no plain letter with a mark, or that are written with two letters when the mark cannot be (German, Danish, Icelandic ...)
LATIN_IN_ASCII = {ord(k): v for k, v in {"\u00e4": "ae", "\u00f6": "oe", "\u00fc": "ue", "\u00c4": "Ae", "\u00d6": "Oe", "\u00dc": "Ue", "\u00df": "ss", "\u1e9e": "SS",
                                         "\u00e6": "ae", "\u00c6": "Ae", "\u0153": "oe", "\u0152": "Oe", "\u00f8": "oe", "\u00d8": "Oe", "\u00e5": "aa", "\u00c5": "Aa",
                                         "\u00f0": "d", "\u00d0": "D", "\u0111": "d", "\u0110": "D", "\u00fe": "th", "\u00de": "Th", "\u0142": "l", "\u0141": "L",
                                         "\u0131": "i", "\u0127": "h", "\u0126": "H"}.items()}


def latin_in_ascii(text: str) -> str:
    """The text with its Latin letters as letters from a to z: Gr\u00f6\u00dfe is Groesse, L\u00e9a is Lea (since 1.5, UPGRADING 407). The same for a letter that is stored
    as one sign (Windows) and as a letter and a mark (macOS). Every other sign stays as it is: a Greek letter or a micro sign is not guessed."""
    t = unicodedata.normalize("NFC", str(text)).translate(LATIN_IN_ASCII)
    return "".join(unicodedata.normalize("NFD", x)[0] if ord(x) > 127 and unicodedata.normalize("NFD", x)[0].isascii() and unicodedata.category(x)[0] == "L" else x for x in t)


def safe(text: str, maxlen: int = 80) -> str:
    """Filesystem- and Drive-safe component (Windows reserved chars removed)."""
    s = re.sub(r"[^A-Za-z0-9._+-]+", "_", latin_in_ascii(text)).strip("._-")
    s = re.sub(r"_+", "_", s)
    return s[:maxlen]


def lost_signs(text: str) -> set:
    """The signs and letters of one folder or file name that safe() leaves out and that can carry the condition of an experiment: a minus at
    the beginning or the end, letters that are not Latin (Greek, Cyrillic, Chinese ...) and signs that are not ASCII (micro, degree,
    plus-minus). Not accents, spaces and brackets, without which a name says the same."""
    t = unicodedata.normalize("NFC", str(text)).strip()
    lost = {"-"} if t[:1] == "-" or t[-1:] == "-" else set()
    for x in t:
        if ord(x) > 127 and (unicodedata.category(x)[0] == "S" or x == "\u00b5" or unicodedata.category(x)[0] == "L" and "LATIN" not in unicodedata.name(x, "")
                             or x in "\u2010\u2011\u2012\u2013\u2212" and (t[0] == x or t[-1] == x)):
            lost.add(x)
    return lost


def marks(text: str, sign: str) -> int:
    """How often `sign` ("+" or "-") stands in a name as a sign that says something: every +, and a minus that is written to one word only
    (-Auxin, GFP-) or alone in brackets. Not the minus of 2020-11-04 or pH-7, and not one between spaces."""
    if sign == "+":
        return str(text).count("+")
    return len(re.findall(r"(?<![^\W_])(?<!-)-(?=[^\W_])|(?<=[^\W_])-(?![^\W_])(?!-)|\(-\)", str(text)))


# what a table gives back as a missing value (pandas.read_csv): no image is found again under such a name
READ_AS_MISSING = frozenset(("", "NA", "NULL", "NaN", "None", "nan", "null"))


# names that Windows keeps for devices, also with an ending behind them: nul.ome.tif cannot be made there (known issue 666)
DEVICES = frozenset(("con", "prn", "aux", "nul", "conin$", "conout$", *(f"{d}{k}" for d in ("com", "lpt") for k in range(10))))


def no_name(base: str) -> bool:
    """Whether an image cannot have this output name (stand_in)."""
    return base in READ_AS_MISSING or str(base).split(".")[0].lower() in DEVICES


def stand_in(stem: str) -> str:
    """The output base name of an image when safe() keeps nothing of its file name (one in Greek or Chinese letters, for
    example), or a text of READ_AS_MISSING or DEVICES: `image_` and the first 8 hex digits of the SHA-1 of the file name without its
    ending, or that text. It depends on the file name only."""
    return "image_" + (safe(stem) or hashlib.sha1(unicodedata.normalize("NFC", stem).encode("utf8", "surrogatepass")).hexdigest()[:8])


def folder_name(date: dt.date | None, organism: str, description: str) -> str:
    """YYYY_MM_DD_<Org>_<description>; an undated image gets the explicit
    prefix NODATE (lmproc never invents a date; by default such series are
    held, not converted - config `undated.action`)."""
    if date is None or (isinstance(date, float) and date != date):
        return f"NODATE_{organism}_{safe(description)}"
    return f"{date:%Y_%m_%d}_{organism}_{safe(description)}"


# characters of an output path: Windows refuses 260 or more (MAX_PATH) unless long paths are enabled. The names that are
# longer than the output that they belong to (a temporary file, a file in _superseded/) are opened with lp()
MAX_OUTPUT_PATH = 250


class OutputPathTooLong(ValueError):
    """The catalogue would give every series to convert an output path longer than MAX_OUTPUT_PATH characters: the
    output_root itself is too long. The message says how long the longest one is, which folder to shorten by how
    many characters, and which series; the command line ends the run with it and exit code 1, without a traceback. When
    only some series are concerned, they are held and the others are converted (catalog.PATH_TOO_LONG)."""


def how_to_shorten(folders) -> str:
    """What to do about output paths that are too long. folders: (key of the configuration, folder, characters of the longest
    path below it); one whose paths are short enough is not named."""
    long = [(key, str(folder), n) for key, folder, n in folders if n > MAX_OUTPUT_PATH]
    if not long:                                  # the configuration was changed after the catalogue was made
        return "with the folders of this configuration their paths are short enough: run the catalog step again"
    return ("the longest is " + " and ".join(f"{n} characters, with an {key} of {len(folder)} characters" for key, folder, n in long)
            + ". Shorten " + " and ".join(f"{key} by at least {n - MAX_OUTPUT_PATH} characters" for key, _, n in long)
            + ", or shorten the descriptions of these sessions in sessions.csv (description_confirmed), and run the catalog "
            "step again. A short link to the whole folder works, too, as the value of the same key")


def lp(path: str) -> str:
    """Windows long-path form (\\\\?\\) for Python file I/O beyond MAX_PATH (improc.provenance.long_path)."""
    from improc.provenance import long_path
    return long_path(path)


def owner_of(name: str, bases) -> str | None:
    """The output base name that a file `<base>__<rest>` belongs to: the longest of `bases` that fits, so that a file of
    the series X__DECON is never taken for one of the series X. None when none fits."""
    hits = [b for b in bases if name.startswith(str(b) + "__")]
    return max(hits, key=len) if hits else None


def _as_number(text):
    """A cell as a table reader takes it when it looks for numbers ("001" and "1" are both 1.0); any other text as it is,
    also what only Python takes for a number ("1_2")."""
    if not re.fullmatch(r"\s*[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?\s*", text, re.ASCII):
        return text
    v = float(text)
    return v if math.isfinite(v) else text


class SeriesOfRows:
    """Which series a row of a table of an earlier run is of. A series is its output folder and its base name, because two
    folders can hold the same name. Up to 1.3.1 some tables had no column out_folder, and a second run wrote a name of
    digits as the number that it reads as (001 became 1). known: the (output folder, base name) of the catalogue."""

    def __init__(self, known):
        self._by_name = {}
        for k in sorted({(str(f), str(b)) for f, b in known}):
            self._by_name.setdefault(_as_number(k[1]), []).append(k)

    def __call__(self, name, folder="", path="") -> set:
        """The series that a row with these cells can be of: one, where its folder, its file (path) or a name that only one
        folder holds tells; several, where nothing does. The row's own cells when the catalogue has no such name, or when
        its file is in the folder, or has the name, of a series that the catalogue does not have any more."""
        name, folder = str(name), folder if isinstance(folder, str) else ""
        hits = [k for k in self._by_name.get(_as_number(name), ())
                if not folder or _as_number(k[0]) == _as_number(folder)]
        if isinstance(path, str) and path:                  # <output_root>/<output folder>/<png or analysis>/<base>__...
            where, _, file = ("/" + path.replace("\\", "/")).rpartition("/")
            hits = [k for k in hits if file.startswith(k[1] + "__")]
            ends = {k: (where + "/").rfind("/" + k[0].replace("\\", "/") + "/") + len(k[0])
                    for k in hits if "/" + k[0].replace("\\", "/") + "/" in where + "/"}
            last = max(((end, len(k[0])) for k, end in ends.items()), default=None)
            hits = [k for k, end in ends.items() if (end, len(k[0])) == last]
        return set([k for k in hits if k[1] == name] or hits) or {(folder, name)}


def files_by_base(folder: str, bases, ext: str) -> dict:
    """{base: [names]} of the files `<base>__*<ext>` directly in `folder` (owner_of), names sorted; {} without it."""
    import os
    out: dict = {}
    if not os.path.isdir(lp(folder)):
        return out
    bases = set(map(str, bases))
    for f in sorted(os.listdir(lp(folder))):
        if f.lower().endswith(ext):
            b = owner_of(f, bases)
            if b is not None:
                out.setdefault(b, []).append(f)
    return out


# ---------------------------------------------------------------------------------------------------------------
# One resolver for the image names of a Leica .lif (module doc, IMAGE NAMES OF A LEICA .lif)
# ---------------------------------------------------------------------------------------------------------------
class NotFound(LookupError):
    """The image named by a Bio-Formats series, or its k-th occurrence, does not exist in the .lif."""


def name_key(name) -> str:
    """Comparison key of a LAS X image path: each '/'-separated component without leading and trailing white
    space ('R1 /FLIM' and 'R1/FLIM' give the same key). None gives ''."""
    return "/".join(part.strip() for part in str("" if name is None else name).split("/"))


def as_bioformats_spells(name) -> str:
    """A LAS X image path as Bio-Formats (8.0.0 and 9.0.0) gives it as a series name. It reads the two bytes of each character
    of the header as two characters and drops the zeros, so a name with a character above U+00FF is another text there
    ("\u03b2 1" gives "\u00b2  1"). A tab or a line break in a name (in the header "&#9;", "&#10;") is not a space there: such a
    name is spelled as no series name is, so that its image is never taken for another one."""
    text = re.sub(r"[\t\n\r]", "&#;", str("" if name is None else name))
    text = text.encode("utf-16-le", "surrogatepass").decode("latin-1").replace("\0", "")
    return "".join(" " if ord(c) < 32 or 127 <= ord(c) < 160 else c for c in text)


def images_named(paths, name) -> list:
    """The indices of the LAS X image paths to which a Bio-Formats series named `name` can belong: those that Bio-Formats spells so (as_bioformats_spells), which
    for a name without a letter beyond Latin-1 is the name itself; else those with just that name (known issue 439)."""
    key = name_key(name)
    return ([i for i, p in enumerate(paths) if name_key(as_bioformats_spells(p)) == key]
            or [i for i, p in enumerate(paths) if name_key(p) == key])


def resolve_image(paths, name, occurrence: int = 0, spans=None, n_series: int | None = None):
    """(index into `paths`, tile number) of the image to which the `occurrence`-th Bio-Formats series named
    `name` belongs, or None when that image does not exist.

    paths       LAS X image paths of one .lif in file order (liffile `LifImage.path`).
    name        the Bio-Formats series name; compared by images_named.
    occurrence  0 for the first series of that name, 1 for the second, ...
    spans       optional, one entry per path: the number of Bio-Formats series of that image (the tile count of a
                tile scan, else 1). Used only when the counts of the images of that name add up to `n_series`
                (or when `n_series` is None); otherwise every image counts as one series.
    n_series    the number of Bio-Formats series named `name` in the file, when known.
    The tile number is 0 for the first (or only) series of an image."""
    idx = images_named(paths, name)
    try:
        k = int(occurrence)
    except (TypeError, ValueError):
        return None
    if not idx or k < 0:
        return None
    sizes = [1] * len(idx)
    if spans is not None:
        given = [max(1, int(spans[i] or 1)) for i in idx]
        if n_series is None or int(n_series) == sum(given):
            sizes = given
    for i, n in zip(idx, sizes):
        if k < n:
            return i, k
        k -= n
    return None


def not_found_reason(name, occurrence: int, n_images: int, where: str = "") -> str:
    """Text of the row written for an occurrence that does not exist (analysis_skipped.csv). Below 0: `catalog` could not tell which one it is."""
    if int(occurrence) < 0:
        return (f"the file{(' ' + where) if where else ''} holds several images of the name '{name}', and liffile finds only {n_images} of them (leading "
                "and trailing spaces ignored): it is not known which one belongs to this image, so none was used")
    return (f"LIF image '{name}' occurrence {int(occurrence) + 1} not found{(' in ' + where) if where else ''}: "
            f"the file holds {n_images} image(s) of that name (leading and trailing spaces ignored)")
