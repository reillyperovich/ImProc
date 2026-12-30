# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.channels - decide, for every channel, (i) its ROLE and (ii) its display
COLOUR, from vendor metadata only. Nothing here looks at pixel values.

ROLES
    TL         transmitted light (DIC, brightfield, Trans PMT). Grey.
    FL         fluorescence intensity. Pseudocoloured; enters merges.
    FLIM_AUX   FLIM by-products recorded alongside intensity on the Leica
               Stellaris (TauContrast "Lifetime Contrast" gated intensity and
               MeanArrivalTime maps, unit = s). They are NOT intensities of a
               fluorophore and are therefore excluded from colour merges; they
               are preserved bit-exactly in the OME-TIFF.
    RGB        colour-camera image (e.g. BX53 toluidine-blue brightfield).
               Written as-is; channel merges are not applicable.
    UNKNOWN    name not recognised -> excluded from merges, flagged in the
               report for a human decision (never silently guessed).

COLOURS
    green, red, magenta, blue, cyan, yellow, grey. A merge is an additive RGB
    blend of linearly scaled channels (see lmproc.render).

PRECEDENCE (first match wins)
    cellSens .vsi : vendor 'Channel name #k' (k = 1..C) matched against the
                    regex table below. Emission wavelengths are NOT used to
                    index channels because cellSens lists them only for
                    fluorescence channels (TL omitted), so index k of the
                    wavelength list does not correspond to channel k.
    Olympus .oif  : FluoView '[Channel k Parameters]' block (k = 1..C) from the
                    Bio-Formats original metadata (FV1000Reader): LightType
                    'Transmitted Light' or a CH Name 'TDn' (transmitted-light
                    detector) -> TL; otherwise DyeName (set by the user in
                    FluoView, e.g. 'Alexa Fluor 488') against the regex table.
                    No usable dye (empty / 'None', e.g. the non-descanned
                    'RXDn' detectors of 2-photon acquisitions) -> UNKNOWN
                    (rendered grey only; never guessed from the excitation
                    laser). Excitation/emission wavelengths, barrier filter
                    and dichroic are recorded per channel.
    Leica .lif    : ChannelProperty block from the raw LIF XML (via liffile):
                    DetectorName/ChannelType 'Trans PMT'/'PhotonIntegration'
                    -> TL; ChannelType 'MeanArrivalTime' or DigitalGatingMode
                    'Lifetime Contrast' -> FLIM_AUX; otherwise FL, coloured from
                    the dye setting (DyeName) when one is recorded, and from
                    the acquisition LUT (LUTName) only as a fallback.
    other         OME channel name against the same regex table.
"""
from __future__ import annotations

import re

# Ordered (pattern, role, colour). Patterns are matched case-insensitively
# against the full vendor channel name, e.g. 'GFP SD', 'mCh SD', 'DIC SD'.
_AF = r"(?<![a-z])af[ _-]?"         # 'AF488', 'AF 488': the names that ZEN gives to the Alexa Fluor dyes (known issue 286)
NAME_RULES = [
    (r"\b(dic|bf|bright ?field|trans(mitted)?|tl|phase|ph\d?|pmt ?trans|trans ?pmt)\b", "TL", "grey"),
    # 'BF_Mono' (cellSens BX53 monochrome brightfield): '_' is a word character,
    # so the \b-delimited rule above does not see 'bf' in it
    (r"(^|[^a-z0-9])bf(_?mono)?([^a-z0-9]|$)", "TL", "grey"),
    (r"(cfp|ecfp|mturq|cerulean)", "FL", "cyan"),
    (r"(yfp|eyfp|venus|citrine)", "FL", "green"),
    (r"(gfp|egfp|stay ?gold|msg\b|mneon|fitc|alexa ?(fluor ?)?488|a488|sgfp|" + _AF + r"488)", "FL", "green"),
    (r"(mch|mcherry|rfp|tritc|mscarlet|ms3|tdtomato|dsred|cy3|alexa ?(fluor ?)?5(46|55|68|94)|a5(68|94)|texas|txred|" + _AF + r"5(46|55|68|94))", "FL", "red"),
    (r"(cy5|chl|chloroph|far.?red|alexa ?(fluor ?)?6(33|47|60)|a647|drAQ5|cy5\.5|" + _AF + r"6(33|47|60))", "FL", "magenta"),
    (r"(dapi|hoechst|bfp|ebfp|uv|calcofluor|alexa ?(fluor ?)?405|\ba405\b|" + _AF + r"405)", "FL", "blue"),
]

LUT_COLOURS = {
    "gray": "grey", "grey": "grey", "red": "red", "green": "green",
    "blue": "blue", "magenta": "magenta", "cyan": "cyan", "yellow": "yellow",
}


# Names that are transmitted light whatever else they hold. The other words of the first rule ('trans', 'TL', 'phase', 'PH') also stand
# in names of fluorescence channels: 'GFP trans-Golgi', or 'PH-GFP', the PH domain.
TL_FOR_SURE = r"\b(dic|bf|bright ?field|transmitted|pmt ?trans|trans ?pmt)\b"


def classify_name(name: str | None):
    """Return (role, colour, rule) for a vendor channel name. A name that can be both, transmitted light and a fluorophore, is
    UNKNOWN: which of the two it is must not be guessed. 'pH', spelled so, is not phase contrast."""
    if not name:
        return "UNKNOWN", None, "no-name"
    text = re.sub(r"\bpH\b", " ", name)
    hits = [(pat, role, colour) for pat, role, colour in NAME_RULES if re.search(pat, text, flags=re.I)]
    if not hits:
        return "UNKNOWN", None, "no-rule-matched"
    pat, role, colour = hits[0]
    dye = next((p for p, r, _ in hits if r == "FL"), None)
    if role == "TL" and dye and not re.search(TL_FOR_SURE, text, flags=re.I) and pat == NAME_RULES[0][0]:
        return "UNKNOWN", None, f"name~/{pat}/ and /{dye}/;rendered grey only"
    return role, colour, f"name~/{pat}/"


def classified_again(chans: list) -> list:
    """The channels of a conversion record: one that 1.4.0 or earlier took for transmitted light by its name, or that no rule knew
    then, gets the role that classify_name() gives now. So its PNGs come out right without a new conversion."""
    out = []
    for c in chans:
        if c.get("role") == "TL" and str(c.get("rule")).startswith("name~"):
            role, colour, rule = classify_name(c.get("name"))
            if role != "TL":
                c = dict(c, role=role, colour=colour, rule=rule)
        elif c.get("role") == "UNKNOWN" and str(c.get("rule")).startswith("no-rule-matched"):
            role, colour, rule = classify_name(c.get("name"))
            if role == "FL":
                c = dict(c, role=role, colour=colour, rule=rule)
        out.append(c)
    return out


def vsi_channel_names(series_md: dict, n_channels: int):
    """cellSens: 'Channel name #1'..'#C' from the series' original metadata."""
    return [series_md.get(f"Channel name #{k}") for k in range(1, n_channels + 1)]


def classify_vsi(info: dict, series_md: dict):
    """Channel table for one cellSens series."""
    if info["is_rgb"]:
        return [dict(index=0, name="RGB", role="RGB", colour=None, rule="rgb-camera")]
    names = vsi_channel_names(series_md, info["size_c"])
    ome = info.get("ome_channel_names") or []
    out = []
    for c, nm in enumerate(names):
        src = "vendor"
        if not nm and c < len(ome) and ome[c] not in (None, "", "None"):
            nm, src = ome[c], "ome"          # vendor table absent -> OME name
        role, colour, rule = classify_name(nm)
        out.append(dict(index=c, name=nm, role=role, colour=colour, rule=f"{rule};name-from-{src}"))
    return out


def classify_lif(lif_channel_props: list):
    """
    Channel table for one Leica image.
    lif_channel_props: list (one per channel, LIF order) of dicts with keys
    LUTName, Unit and the ChannelProperty key/values (ChannelType,
    DetectorName, DigitalGatingMode, DyeName, ...), from lmproc.catalog.
    """
    out = []
    for c, p in enumerate(lif_channel_props):
        det = (p.get("DetectorName") or "").strip()
        ctype = (p.get("ChannelType") or "").strip()
        gate = (p.get("DigitalGatingMode") or "").strip()
        lut = (p.get("LUTName") or "").strip().lower()
        unit = (p.get("Unit") or "").strip()
        dye = (p.get("DyeName") or "").strip()
        label = det or f"ch{c}"
        if dye:
            label += f" ({dye.split('/')[-1]})"
        if re.search(r"trans", det, re.I):          # 'Trans PMT' = transmitted light
            role, colour, rule = "TL", "grey", "lif:Trans PMT"
        elif ctype == "MeanArrivalTime" or unit == "s":
            role, colour, rule = "FLIM_AUX", None, "lif:MeanArrivalTime"
            label += " MeanArrivalTime"
        elif gate.lower() == "lifetime contrast":
            role, colour, rule = "FLIM_AUX", None, "lif:LifetimeContrast-gated"
            label += " TauContrast"
        else:
            # Colour by fluorophore identity (dye setting) FIRST so that a
            # colour means the same thing in every image of the dataset; the
            # acquisition LUT is only a fallback. (Acquisition LUT choices can
            # vary between sessions, e.g. Cy5 shown red in some images and
            # magenta in others.)
            drole, dcolour, drule = classify_name(dye) if dye else ("UNKNOWN", None, "")
            if drole == "FL":
                role, colour, rule = "FL", dcolour, f"lif:dye={dye}"
                if LUT_COLOURS.get(lut) not in (None, dcolour):
                    rule += f" (acquisition LUT was {lut})"
            else:
                colour = LUT_COLOURS.get(lut)
                why = f"dye not in the table: {dye}" if dye else "no-dye"               # known issue 447
                if colour in (None, "grey"):
                    role, rule, colour = "UNKNOWN", f"lif:LUT={lut or 'none'};{why}", None
                else:
                    role, rule = "FL", f"lif:LUT={lut};{why}"
            label += " Intensity" if gate else ""
        out.append(dict(index=c, name=label, role=role, colour=colour, rule=rule,
                        detector=det, channel_type=ctype, gating=gate, lut=lut, dye=dye))
    return out


def classify_generic(info: dict):
    if info["is_rgb"]:
        return [dict(index=0, name="RGB", role="RGB", colour=None, rule="rgb")]
    out = []
    for c, nm in enumerate(info.get("ome_channel_names") or [None] * info["size_c"]):
        role, colour, rule = classify_name(nm)
        out.append(dict(index=c, name=nm, role=role, colour=colour, rule=rule))
    return out


# ---------------------------------------------------------------------------
# Olympus FluoView (.oif / .oib, Bio-Formats FV1000Reader)
# ---------------------------------------------------------------------------
OIF_KEYS = {"ch_name": "CH Name", "dye": "DyeName", "light_type": "LightType",
            "ex_nm": "ExcitationWavelength", "em_nm": "EmissionWavelength",
            "barrier_filter": "BF Name", "emission_dm": "EmissionDM Name",
            "excitation_dm": "ExcitationDM Name", "confocal": "Confocal"}
_EMPTY = {"", "none", "(null)", "null", "0"}


def oif_channel_params(gmd: dict, n_channels: int) -> list:
    """Per-channel FluoView parameters '[Channel k Parameters] <key>' (k = 1..C).
    Values are stripped strings; missing keys -> ''."""
    out = []
    for k in range(1, n_channels + 1):
        pre = f"[Channel {k} Parameters] "
        out.append({f: str(gmd.get(pre + key, "") or "").strip() for f, key in OIF_KEYS.items()})
    return out


def _num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None             # FluoView writes 0 for 'not recorded'


def classify_oif(info: dict, gmd: dict) -> list:
    """Channel table for one FluoView image (module doc, 'Olympus .oif')."""
    if info.get("is_rgb"):
        return [dict(index=0, name="RGB", role="RGB", colour=None, rule="rgb")]
    params = oif_channel_params(gmd, info["size_c"])
    ome = info.get("ome_channel_names") or []
    out = []
    for c, p in enumerate(params):
        det = p["ch_name"] or (ome[c] if c < len(ome) and ome[c] not in (None, "None") else "") or f"ch{c}"
        dye = "" if p["dye"].lower() in _EMPTY else p["dye"]
        label = det + (f" ({dye})" if dye else "")
        if p["light_type"].lower().startswith("transmitted") or re.fullmatch(r"(?i)td\d*", det):
            role, colour, rule = "TL", "grey", "oif:LightType=Transmitted Light" \
                if p["light_type"].lower().startswith("transmitted") else "oif:CH Name TDn"
        elif dye:
            role, colour, rule = classify_name(dye)
            rule = f"oif:dye={dye};{rule}"
            if role != "FL":                # a dye name the table does not know
                role, colour = "UNKNOWN", None
        else:
            role, colour = "UNKNOWN", None
            rule = (f"oif:no-dye;detector {det}" + (" (non-descanned, 2-photon)" if det.upper().startswith("RXD") else "")
                    + ";rendered grey only")
        out.append(dict(index=c, name=label, role=role, colour=colour, rule=rule, detector=det, dye=dye,
                        light_type=p["light_type"], ex_nm=_num(p["ex_nm"]), em_nm=_num(p["em_nm"]),
                        barrier_filter="" if p["barrier_filter"].lower() in _EMPTY else p["barrier_filter"],
                        emission_dm="" if p["emission_dm"].lower() in _EMPTY else p["emission_dm"],
                        confocal=p["confocal"]))
    return out
