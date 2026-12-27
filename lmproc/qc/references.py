# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.qc.references -- tables of published fluorescence lifetimes and spectra (step references).

Purpose
    1. Holds the curated evidence records (one per published value) for fluorescent proteins, stains and plant
       autofluorescence. Every record names a DOI, the exact location in the retrieved document, a short
       paraphrase (not a quotation), and ``anchor`` regular expressions.
    2. Verifies every anchor against a locally cached text of the retrieved document (``<out>/_source_cache``,
       one file per source; article text is not redistributed and is therefore not part of this repository).
       A record whose anchor is not found is NOT written as verified: the run stops with an error
       (--allow-unverified writes it flagged 'unverified' instead).
    3. With --online only: verifies every DOI through the Crossref REST API (resolves; first-author family name and
       title match the retrieved document) and downloads BibTeX for every cited DOI from Crossref (transform
       endpoint). With --refresh-open-sources (needs --online): re-downloads the Europe PMC open-access full texts
       and the Crossref abstracts into the cache. Without --online nothing contacts the network (default).
    4. Reads the exact package versions from the running Python environment.
    5. Writes: reference_lifetimes.csv, reference_spectra.csv, autofluorescence_lifetimes.csv, references.bib,
       register_additions.json, doi_verification.csv (online), retrieval_log.csv, anchor_verification.csv,
       lifetime_summary.json, one <csv>.meta.json per CSV, and REFERENCES_NOTES.md.
    The tables written by the last verified run are shipped in lmproc/qc/references/ (no cache needed to use them).
Inputs
    <out>/_source_cache/<file named in SOURCES>   text of each retrieved document (--snapshot-from copies it in)
    <out>/references.bib, <out>/doi_verification.csv   reused offline (BibTeX keys, Crossref results)
Outputs
    see 5 above, all in --out
Exit code
    0 written; 1 an evidence anchor was not found (without --allow-unverified); 2 wrong command line or --out inside
    the code repository (the shipped tables in lmproc/qc/references/ are regenerated in a folder outside the
    repository and copied in).
Parameters
    --out DIR (required); --online; --snapshot-from DIR (copy retrieved-document text into the cache first: DIR holds
    articles_txt/*.txt and articles/EPMC_*.xml); --refresh-open-sources (with --online); --allow-unverified;
    --offline (accepted for compatibility; offline is the default)
How to run
    python -m lmproc.qc references --out <folder with _source_cache>            (offline, default)
    python -m lmproc.qc references --out <folder> --online [--refresh-open-sources]
No project data is read or sent anywhere. Online requests go to api.crossref.org (DOI metadata, abstracts, BibTeX)
and, with --refresh-open-sources, to www.ebi.ac.uk (Europe PMC open-access full-text XML); they contain DOIs and PMC
ids only. Every numeric value below was read from the cached document named in the same record; the anchor check
re-proves that on every run.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import html
import importlib.metadata as _im
import json
import os
import platform
import re
import shutil
import sys
import time

from improc import provenance as _prov

CREDIT = "Reilly Perovich, ORCID 0009-0002-2767-9060 (https://orcid.org/0009-0002-2767-9060)"
NOT_FOUND = "not found"

# --------------------------------------------------------------------------------------
# 1. SOURCES: every document that was retrieved and is cited or was consulted.
#    cache    = file name inside <out>/_source_cache (whitespace-normalised text is searched)
#    route    = how the document was obtained in the retrieval session
#    version  = which version of the work the cached text is
#    register = True -> goes into references.bib / register_additions.json
# --------------------------------------------------------------------------------------
SOURCES = {
    # ---- fluorescent proteins -------------------------------------------------------
    "10.1038/s41592-023-02085-6": dict(
        author="Ando", title="StayGold variants for molecular fusion and membrane-targeting applications",
        cache="10.1038_s41592-023-02085-6.txt", route="full text by DOI via Unpaywall -> publisher PDF (nature.com)",
        version="published version of record (open access)", register=True,
        purpose="mStayGold / mStayGold2 fluorescence lifetime in HeLa cells; absorbance and emission maxima of StayGold variants, EGFP and mNeonGreen measured side by side"),
    "10.1038/s41592-025-02962-2": dict(
        author="Ding", title="A highly photostable monomeric red fluorescent protein for dual-color 3D STED and time-lapse 3D SIM imaging",
        cache="10.1038_s41592-025-02962-2_published.txt", route="direct download of the open-access publisher PDF (www.nature.com)",
        version="published version of record (open access); the Research Square preprint was also retrieved and is not used", register=True,
        purpose="mScarlet3-S2 excitation / emission maxima and quantum yield (Table 1); mScarlet3 maxima measured in the same table; statement that no fluorescence lifetime is reported"),
    "10.1038/s41592-023-01809-y": dict(
        author="Gadella", title="mScarlet3: a brilliant and fast-maturing red fluorescent protein",
        cache="10.1038_s41592-023-01809-y_HAL.txt", route="direct download of the author-deposited copy hal.science/hal-04162894 (open-access location listed by OpenAlex)",
        version="author accepted manuscript (HAL); abstract value also confirmed on the publisher landing page", register=True,
        purpose="mScarlet3 (parent of mScarlet3-S2) fluorescence lifetime, mono-exponential decay, measurement conditions"),
    "10.1038/nmeth.2413": dict(
        author="Shaner", title="A bright monomeric green fluorescent protein derived from Branchiostoma lanceolatum",
        cache="10.1038_nmeth.2413.txt", route="full text by DOI via Unpaywall -> institutional repository PDF",
        version="author manuscript (PMC / repository copy)", register=True,
        purpose="mNeonGreen excitation / emission maxima; two-component decay statement; EYFP and mEGFP maxima as compiled in its Table 1"),
    "10.1002/pld3.189": dict(
        author="Denay", title="Over the rainbow: A practical guide for fluorescent protein selection in plant FRET experiments",
        cache="10.1002_pld3.189.txt", route="PubMed Central full text",
        version="published version of record (open access)", register=True,
        purpose="IN PLANTA (leaf cells) donor lifetimes of eGFP, mNeonGreen and Venus with the number of exponentials fitted"),
    "10.1371/journal.pone.0219886": dict(
        author="McCullock", title="Comparing the performance of mScarlet-I, mRuby3, and mCherry as FRET acceptors for mNeonGreen",
        cache="EPMC_PMC7001971.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="mNeonGreen lifetime under two-photon (950 nm) excitation, TCSPC, single-exponential fit"),
    "10.1021/acs.jpcb.2c04627": dict(
        author="Heesink", title="Quantification of Dark Protein Populations in Fluorescent Proteins by Two-Color Coincidence Detection and Nanophotonic Manipulation",
        cache="EPMC_PMC9574928.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="EGFP and SYFP2 lifetimes of purified protein, single-exponential fits"),
    "10.1002/2211-5463.13782": dict(
        author="Melle", title="FLIM-FRET-based analysis of S100A11/annexin interactions in living cells",
        cache="EPMC_PMC10988696.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="EGFP lifetime in living U2OS cells (second in-cellulo value)"),
    "10.1038/ncomms1738": dict(
        author="Goedhart", title="Structure-guided evolution of cyan fluorescent proteins towards a quantum yield of 93%",
        cache="10.1038_ncomms1738.txt", route="full text by DOI via Unpaywall -> publisher PDF (nature.com)",
        version="published version of record (open access)", register=True,
        purpose="ECFP phase and modulation lifetimes (Table 1, values carried over from the authors' earlier report)"),
    "10.1371/journal.pone.0049149": dict(
        author="Fredj", title="The Single T65S Mutation Generates Brighter Cyan Fluorescent Proteins with Increased Photostability and pH Insensitivity",
        cache="10.1371_journal.pone.0049149.txt", route="full text by DOI via Unpaywall -> publisher PDF (PLOS)",
        version="published version of record (open access)", register=True,
        purpose="ECFP average lifetime of purified protein (TCSPC, pH 7.4), multi-exponential decay, absorption and emission maxima"),
    "10.1371/journal.pone.0042634": dict(
        author="Angénieux", title="Lysosomal-Associated Transmembrane Protein 5 (LAPTM5) Is a Molecular Partner of CD1e",
        cache="EPMC_PMC3411835.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="EYFP (fusion) lifetime in living cells, frequency-domain FLIM"),
    "10.1091/mbc.e23-11-0442": dict(
        author="Huang", title="Detecting protein-protein interaction during liquid-liquid phase separation using fluorogenic protein sensors",
        cache="EPMC_PMC10916855.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="eYFP (fusion) lifetime in living cells; shows compartment dependence (nucleus vs nucleolus)"),
    "10.1021/acs.jpclett.5c00262": dict(
        author="Ji", title="Probing the Formation and Liquid-to-Solid Transition of FUS Condensates via the Lifetimes of Fluorescent Proteins",
        cache="EPMC_PMC11998925.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="mCherry lifetime in living HEK293T cells (fusion protein, before light-induced clustering)"),
    "10.1529/biophysj.107.123596": dict(
        author="Hendrix", title="Dark States in Monomeric Red Fluorescent Proteins Studied by Fluorescence Correlation and Single Molecule Spectroscopy",
        cache="10.1529_biophysj.107.123596.txt", route="PubMed Central (abstract only; full text is a scanned PDF that could not be retrieved)",
        version="abstract", register=True,
        purpose="mCherry decay is multi-exponential (abstract statement)"),
    "10.3389/fbioe.2025.1613582": dict(
        author="Hoffmann", title="Different mCherry isoforms show distinct photophysical properties in FRET tandem constructs",
        cache="EPMC_PMC12708940.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="mCherry absorption, excitation and emission maxima (measured)"),
    "10.1038/nmeth.1596": dict(
        author="Drobizhev", title="Two-photon absorption properties of fluorescent proteins",
        cache="10.1038_nmeth.1596.txt", route="PubMed Central full text",
        version="author manuscript (PMC)", register=True,
        purpose="two-photon absorption maxima of ECFP, EGFP, Citrine and mCherry"),
    "10.1021/acs.jpclett.7b00960": dict(
        author="Molina", title="Blue-Shifted Green Fluorescent Protein Homologues Are Brighter than Enhanced Green Fluorescent Protein under Two-Photon Excitation",
        cache="10.1021_acs.jpclett.7b00960.txt", route="PubMed Central full text",
        version="published version of record (open access via PMC)", register=True,
        purpose="one- and two-photon maxima of EGFP and mNeonGreen measured side by side"),
    # ---- stains ---------------------------------------------------------------------
    "10.1007/s10895-014-1368-1": dict(
        author="Kristoffersen", title="Testing Fluorescence Lifetime Standards using Two-Photon Excitation and Time-Domain Instrumentation: Rhodamine B, Coumarin 6 and Lucifer Yellow",
        cache="10.1007_s10895-014-1368-1.txt", route="full text by DOI via Unpaywall -> publisher PDF (Springer)",
        version="published version of record (open access)", register=True,
        purpose="rhodamine B lifetimes in water, ethanol and methanol under two-photon excitation (substitute for the uncharacterised hexyl ester); absorption / emission maxima"),
    "10.1021/ac062160k": dict(
        author="Boens", title="Fluorescence Lifetime Standards for Time and Frequency Domain Fluorescence Spectroscopy",
        cache="10.1021_ac062160k.txt", route="PubMed Central (abstract only; tables not retrievable)",
        version="abstract", register=True,
        purpose="rhodamine B is a single-exponential lifetime standard (abstract statement; the tabulated values were not retrievable)"),
    "10.3390/pharmaceutics15092272": dict(
        author="Darvin", title="Optical Methods for Non-Invasive Determination of Skin Penetration: Current Trends, Advances, Possibilities, Prospects, and Translation into In Vivo Human Studies",
        cache="EPMC_PMC10538180.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access); REVIEW used as pointer", register=True,
        purpose="only retrieved statement of an emission maximum for rhodamine B hexyl ester (two-photon excitation); secondary source"),
    "10.1083/jcb.128.5.779": dict(
        author="Vida", title="A new vital stain for visualizing vacuolar membrane dynamics and endocytosis in yeast",
        cache="10.1083_jcb.128.5.779.txt", route="PubMed Central full text (OCR)",
        version="published version of record (PMC scan with OCR text)", register=True,
        purpose="FM4-64 fluorimetry wavelengths (excitation 515 nm, emission 640 nm) for membrane-bound dye in yeast"),
    # ---- autofluorescence -----------------------------------------------------------
    "10.1007/s11120-009-9431-5": dict(
        author="Broess", title="Applying two-photon excitation fluorescence lifetime imaging microscopy to study photosynthesis in plant leaves",
        cache="10.1007_s11120-009-9431-5.txt", route="full text by DOI via Unpaywall -> publisher PDF (Springer)",
        version="published version of record (open access)", register=True,
        purpose="chlorophyll a lifetime in chloroplasts of intact leaves under two-photon excitation, open and closed photosystem II"),
    "10.3390/molecules25102393": dict(
        author="Donaldson", title="Autofluorescence in Plants",
        cache="10.3390_molecules25102393.txt", route="PubMed Central full text",
        version="published version of record (open access); REVIEW", register=True,
        purpose="chlorophyll emission maxima; lignin excitation lines and lifetime order of magnitude; short-lifetime cell-wall phenolics; lifetime of secretory-cavity metabolites (citing Heskes 2012)"),
    "10.1111/jmi.12059": dict(
        author="Donaldson", title="Fluorescence lifetime imaging of lignin autofluorescence in normal and compression wood",
        cache="10.1111_jmi.12059_crossref_abstract.txt", route="Crossref REST API abstract (full text behind paywall; not retrieved)",
        version="abstract", register=True,
        purpose="lignin autofluorescence mean lifetime in lignified wood (TCSPC FLIM), three-exponential decay"),
    "10.1186/1754-6834-6-43": dict(
        author="Coletta", title="Mapping the lignin distribution in pretreated sugarcane bagasse by confocal and fluorescence lifetime imaging microscopy",
        cache="EPMC_PMC3626924.txt", route="Europe PMC REST fullTextXML (open access)",
        version="published version of record (open access)", register=True,
        purpose="lignin decay components in untreated bagasse and their dependence on lignin packing (disagrees with the wood values)"),
    "10.3390/plants7010010": dict(
        author="Donaldson", title="Imaging and Spectroscopy of Natural Fluorophores in Pine Needles",
        cache="10.3390_plants7010010.txt", route="PubMed Central full text",
        version="published version of record (open access)", register=True,
        purpose="chlorophyll emission peak in tissue sections"),
    "10.1111/j.1365-2818.2011.03593.x": dict(
        author="Heskes", title="Multiphoton fluorescence lifetime imaging shows spatial segregation of secondary metabolites in Eucalyptus secretory cavities",
        cache="10.1111_j.1365-2818.2011.03593.x_crossref_abstract.txt", route="Crossref REST API abstract (full text behind paywall; not retrieved)",
        version="abstract", register=True,
        purpose="multiphoton FLIM of intact plant secretory cavities (abstract confirms the system; the lifetime value is quoted from the Donaldson 2020 review)"),
    "10.1111/tpj.13297": dict(
        author="Chanoca", title="Using fluorescence lifetime microscopy to study the subcellular localization of anthocyanins",
        cache="10.1111_tpj.13297_crossref_abstract.txt", route="Crossref REST API abstract (full text behind paywall; not retrieved)",
        version="abstract", register=True,
        purpose="flavonoid (anthocyanin) autofluorescence lifetime is compartment- and pH-dependent (qualitative; no numeric value retrievable)"),
    "10.3390/molecules20035024": dict(
        author="Talamond", title="Secondary Metabolite Localization by Autofluorescence in Living Plant Cells",
        cache="10.3390_molecules20035024.txt", route="PubMed Central full text",
        version="published version of record (open access)", register=True,
        purpose="emission peaks of phenolic secondary metabolites (chlorogenic acid, mangiferin) under multiphoton excitation in living cells"),
    "10.1371/journal.pone.0152484": dict(
        author="Kodama", title="Time Gating of Chloroplast Autofluorescence Allows Clearer Fluorescence Imaging In Planta",
        cache="10.1371_journal.pone.0152484.txt", route="full text by DOI via Unpaywall -> publisher PDF (PLOS)",
        version="published version of record (open access)", register=True,
        purpose="in planta: chloroplast autofluorescence in the green-yellow window is removed by a 0.3 ns time gate (supports a sub-nanosecond decay; not a lifetime measurement)"),
}

# --------------------------------------------------------------------------------------
# 2. EVIDENCE: lifetimes. One record per published value.
#    table: 'fp' -> reference_lifetimes.csv ; 'auto' -> autofluorescence_lifetimes.csv
#    tau / sd in ns (None = no numeric value); span=True -> value enters tau_low/high
#    anchors: regexes that must ALL be found in the whitespace-normalised cached text
# --------------------------------------------------------------------------------------
def L(table, fluor, tau, sd, tau_type, cond, mono, doi, loc, para, conf, anchors, span=True):
    return dict(table=table, fluorophore=fluor, tau=tau, sd=sd, tau_type=tau_type, conditions=cond,
                mono=mono, doi=doi, loc=loc, paraphrase=para, confidence=conf, anchors=anchors, span=span)

RHB = "rhodamine B (parent dye; substitute for rhodamine B hexyl ester, which is not characterised)"
CHL_OPEN = "chlorophyll a in vivo, open photosystem II (low light, F0-like)"
CHL_CLOSED = "chlorophyll a in vivo, closed photosystem II (DCMU or Fm)"
LIGNIN = "lignin (lignified tissue)"

LIFETIMES = [
    # ------------------------------ eGFP ------------------------------
    L("fp", "eGFP", 2.61, 0.07, "mean of single-exponential fits (donor only)",
      "IN PLANTA: leaf cells, transient expression of receptor fusions at plasma membrane / ER; one-photon pulsed diode excitation (440 or 485 nm depending on the donor, 32 MHz), TCSPC FLIM, 1 exponential",
      "yes (fitted with 1 exponential)", "10.1002/pld3.189", "Table 2 (row eGFP, donor only); Methods 2.5-2.6",
      "Donor-only eGFP lifetime is tabulated as 2.61 +/- 0.07 ns (relative SD 3 %), fitted with one exponential.", "high",
      [r"eGFP mCherry PM/ ER 2\.61 ± 0\.07 3% 1", r"440 nm \(LDH", r"485 nm \(LDH"]),
    L("fp", "eGFP", 2.7, None, "single-exponential fit",
      "IN VITRO: purified recombinant protein (stored in 10 mM Tris-HCl pH 7.4, 50 mM NaCl); one-photon TCSPC; excitation line and measurement medium of the decay in Fig. 1c not restated in the text read (485 nm is the green / yellow excitation line used elsewhere in the paper)",
      "yes (single-exponential fit)", "10.1021/acs.jpcb.2c04627", "Results, first paragraph; Figure 1c",
      "Fitting the decays of purified proteins gives 2.7 ns for EGFP (and 3.3 ns for SYFP2); all decays fitted by one exponential.", "medium",
      [r"fluorescence lifetime of EGFP to be 2\.7 ns, of SYFP2 to be 3\.3 ns", r"fitted to a single exponential", r"10 mM Tris"]),
    L("fp", "eGFP", 2.44, None, "lifetime of EGFP expressed alone (fit model not restated)",
      "IN CELLULO: living U2OS cells, EGFP alone as FLIM-FRET donor control; one-photon; excitation wavelength not extracted",
      "not stated", "10.1002/2211-5463.13782", "Results, section 'Validation of FLIM-FRET for protein-protein interaction analysis in living cells'",
      "EGFP alone has a lifetime of 2.44 ns, shortened to 1.84 ns in an mCherry-EGFP fusion in U2OS cells.", "medium",
      [r"EGFP alone, which has a lifetime of 2\.44 ns", r"U2OS"]),
    # ------------------------------ mStayGold ------------------------------
    L("fp", "mStayGold", 2.79, 0.01, "mean +/- SD, n = 6 (fit model not stated)",
      "IN CELLULO: transfected HeLa cells in HBSS; one-photon excitation 488 nm (white-light laser, 80 MHz), emission 510-600 nm, Leica HyD SMD, LAS X FLIM/FCS",
      "not stated", "10.1038/s41592-023-02085-6", "Results p. 4 (text before Fig. 2); Methods 'Fluorescence lifetime measurements'",
      "mStayGold and mStayGold2 show lifetimes of 2.79 +/- 0.01 ns and 2.83 +/- 0.02 ns (mean +/- SD, n = 6).", "high",
      [r"fluorescence lifetimes of 2\.79 ± 0\.01 ns and 2\.83 ± 0\.02 ns", r"excited at 488 nm by a white light laser", r"HeLa cells were transfected"]),
    L("fp", "mStayGold2 (distinct variant: QC2-6(PT); mStayGold is QC2-6 FIQ)", 2.83, 0.02, "mean +/- SD, n = 6 (fit model not stated)",
      "IN CELLULO: transfected HeLa cells in HBSS; one-photon excitation 488 nm (white-light laser, 80 MHz), emission 510-600 nm, Leica HyD SMD, LAS X FLIM/FCS",
      "not stated", "10.1038/s41592-023-02085-6", "Results p. 4 (text before Fig. 2); Table 1 for the variant names",
      "mStayGold2 is the reserve monomer QC2-6(PT); its lifetime is 2.83 +/- 0.02 ns.", "high",
      [r"fluorescence lifetimes of 2\.79 ± 0\.01 ns and 2\.83 ± 0\.02 ns", r"QC2-6\(PT\) \(mStayGold2\)"]),
    # ------------------------------ mScarlet3-S2 / mScarlet3 ------------------------------
    L("fp", "mScarlet3-S2", None, None, "",
      "no fluorescence lifetime is reported in the describing paper (published version of record incl. Extended Data legends; the word 'lifetime' does not occur in its text; its Supplementary Information file was not retrieved); no other source found",
      NOT_FOUND, "10.1038/s41592-025-02962-2", "whole article text (published PDF) searched; Table 1 lists maxima, EC, QY, pKa, photostability, maturation only",
      "The paper characterises spectra, brightness, pKa and photostability of mScarlet3-S2 but gives no lifetime.", NOT_FOUND,
      [r"mScarlet3-S2 550 587 83 0\.18", r"ABSENT:lifetime"], span=False),
    L("fp", "mScarlet3 (parent of mScarlet3-S2; NOT a proxy for the S2 lifetime)", 4.0, None, "single-exponential fit (3.96 ns in Fig. 1c, quoted as 4.0 ns)",
      "IN VITRO: purified protein diluted in PBS (50 mM phosphate, 137 mM NaCl, 2.7 mM KCl, pH 7.4); one-photon TCSPC (PicoHarp 300) on a confocal microscope",
      "yes (mono-exponential, chi-square 1.18)", "10.1038/s41592-023-01809-y", "Abstract; main text (spectroscopic evaluation); Fig. 1c legend; Methods 'Fluorescence lifetime'",
      "Purified mScarlet3 decays mono-exponentially with a lifetime of 4.0 ns (single-exponential fit 3.96 ns).", "high",
      [r"monoexponential fluorescence (\d+ )?lifetime of 4\.0 ns", r"single exponential (\d+ )?lifetime of 3\.96 ns", r"purified RFPs diluted in PBS"]),
    # ------------------------------ mNeonGreen ------------------------------
    L("fp", "mNeonGreen", 2.88, 0.07, "mean of single-exponential fits (donor only)",
      "IN PLANTA: leaf cells, transient expression of receptor fusions at plasma membrane / ER; one-photon pulsed diode excitation, TCSPC FLIM, 1 exponential",
      "yes in this study (1 exponential); see the two-component statement of Shaner 2013", "10.1002/pld3.189", "Table 2 (row mNeonGreen, donor only)",
      "Donor-only mNeonGreen lifetime is tabulated as 2.88 +/- 0.07 ns (relative SD 2 %), fitted with one exponential.", "high",
      [r"mNeonGreen mRuby2 PM/ ER 2\.88 ± 0\.07 2% 1"]),
    L("fp", "mNeonGreen", 3.05, 0.02, "mean +/- SD of single-exponential tail fits (donor only)",
      "IN CELLULO: HEK293A cells; TWO-PHOTON excitation 950 nm, TCSPC FLIM, tail fit",
      "yes in this study (almost all decays single-exponential)", "10.1371/journal.pone.0219886",
      "Results, sections 'mNeonGreen is a suitable donor for two-photon FLIM' and 'FLIM-FRET measurements ...'; Methods 'Fluorescent lifetime imaging microscopy (FLIM)'",
      "Under 950 nm two-photon excitation the donor-only construct gives a stable lifetime of 3.05 +/- 0.02 ns.", "high",
      [r"donor only lifetime of 3\.05 ± 0\.02 ns", r"HEK293A", r"Using 950 nm light", r"well described by a single exponential fit"]),
    L("fp", "mNeonGreen", None, None, "",
      "statement on decay shape only (frequency-domain FLIM in mammalian cells; value in Supplementary Table 3, not retrieved)",
      "no (two-component decay reported)", "10.1038/nmeth.2413", "main text, FRET paragraph (p. 4 of the author manuscript)",
      "The authors contrast the single-exponential mTurquoise with the two-component decay of Clover and mNeonGreen.", "medium",
      [r"two-component fluorescence decay of Clover \(and mNeonGreen\)"], span=False),
    # ------------------------------ ECFP ------------------------------
    L("fp", "ECFP (CFP)", 2.52, 0.04, "average lifetime of a multi-component lifetime distribution",
      "IN VITRO: purified His-tagged protein, pH 7.4 buffer, room temperature; one-photon excitation 420 nm, TCSPC, maximum-entropy analysis",
      "no (lifetime distribution; several components)", "10.1371/journal.pone.0049149", "Table 1 (row ECFP, 'Average lifetime (ns)', +/- 0.04 ns); Methods",
      "ECFP average lifetime is 2.52 ns; its decay is a distribution dominated by a long component plus shorter ones.", "high",
      [r"ECFP 29\.0 0\.40e 2\.52", r"excitation wavelength was 420 nm", r"average fluores- ?cence lifetimes"]),
    L("fp", "ECFP (CFP)", 2.3, None, "phase lifetime (frequency-domain FLIM)",
      "frequency-domain FLIM; value marked 'previously reported' by the authors (their earlier lifetime-screening report, not retrievable); the two lifetime columns of Table 1 are read as phase and modulation lifetimes because the mTurquoise2 row (3.8 / 4.0) equals the phase / modulation values quoted for mTurquoise2 elsewhere",
      "no (phase lifetime differs from modulation lifetime)", "10.1038/ncomms1738", "Table 1 (row ECFP, lifetime columns)",
      "Table 1 lists ECFP lifetimes of 2.3 and 3.0 ns (phase and modulation), carried over from the earlier report.", "medium",
      [r"ECFP 30¶ 0\.36¶ 40¶ 40¶ 13 ± 2 2\.3¶ 3\.0¶", r"mTurquoise2 30 \(434\) 0\.93 ± 0\.02 \(474\) 110 118 3 ± 1 3\.8 4\.0"]),
    L("fp", "ECFP (CFP)", 3.0, None, "modulation lifetime (frequency-domain FLIM)",
      "as the row above (same table entry, second lifetime column)",
      "no (phase lifetime differs from modulation lifetime)", "10.1038/ncomms1738", "Table 1 (row ECFP, lifetime columns)",
      "Table 1 lists ECFP lifetimes of 2.3 and 3.0 ns (phase and modulation), carried over from the earlier report.", "medium",
      [r"ECFP 30¶ 0\.36¶ 40¶ 40¶ 13 ± 2 2\.3¶ 3\.0¶"]),
    # ------------------------------ EYFP and YFP variants ------------------------------
    L("fp", "EYFP (YFP)", 3.23, 0.10, "average lifetime, N = 141 cells (frequency-domain FLIM)",
      "IN CELLULO: EYFP-LAPTM5 fusion expressed alone in living M10 cells with bafilomycin, culture medium, 37 C; one-photon frequency-domain FLIM (LI-FLIM)",
      "not stated", "10.1371/journal.pone.0042634", "Results, section on CD1e / LAPTM5 interaction (text to Fig. 7C); Methods 'FRET/FLIM experiments in living cells'",
      "Cells expressing only EYFP-LAPTM5 show an average lifetime of 3.23 +/- 0.10 ns (N = 141).", "medium",
      [r"EYFP-LAPTM5 was 3\.23±0\.10 ns", r"M10 cells"]),
    L("fp", "EYFP (YFP)", 2.9, None, "approximate value read from FLIM quantification",
      "IN CELLULO: TDP-43-eYFP fusion expressed alone in living cells; one-photon FLIM. The same paper reports about 2.8 ns in the nucleus and about 2.5 ns in nucleoli (condensate environment), i.e. the value is compartment-dependent",
      "not stated", "10.1091/mbc.e23-11-0442", "Results, section 'FUS and TDP-43 interact during LLPS in live cells' (Supplemental Fig. S5)",
      "eYFP lifetime is about 2.9 ns when the eYFP fusion is expressed alone, about 2.8 ns in the nucleus and about 2.5 ns in nucleoli.", "medium",
      [r"lifetime of eYFP was also measured to be ∼ ?2\.9 ns", r"eYFP lifetime as ∼ ?2\.8 ns"]),
    L("fp", "Venus (YFP variant, not EYFP)", 2.86, 0.06, "mean of single-exponential fits (donor only)",
      "IN PLANTA: leaf cells, transient expression of receptor fusions at plasma membrane / ER; one-photon pulsed diode excitation, TCSPC FLIM, 1 exponential",
      "yes (fitted with 1 exponential)", "10.1002/pld3.189", "Table 2 (row Venus, donor only)",
      "Donor-only Venus lifetime is tabulated as 2.86 +/- 0.06 ns (relative SD 1 %), fitted with one exponential.", "high",
      [r"Venus mKate2 PM/ ER 2\.86 ± 0\.06 1% 1"]),
    L("fp", "SYFP2 (YFP variant, not EYFP)", 3.3, None, "single-exponential fit",
      "IN VITRO: purified recombinant protein; one-photon TCSPC (excitation line of Fig. 1c not restated in the text read)",
      "yes (single-exponential fit)", "10.1021/acs.jpcb.2c04627", "Results, first paragraph; Figure 1c",
      "Fitting the decay of purified SYFP2 gives 3.3 ns with one exponential.", "medium",
      [r"fluorescence lifetime of EGFP to be 2\.7 ns, of SYFP2 to be 3\.3 ns"]),
    # ------------------------------ mCherry ------------------------------
    L("fp", "mCherry", 1.490, 0.005, "intensity-weighted average lifetime (mean +/- SEM)",
      "IN CELLULO: mCherry-labelled optoFUS (Cry2 fusion) in living HEK293T cells before blue-light illumination; one-photon pulsed excitation 560 nm (40 MHz), FLIM. Lifetime falls to 1.18-1.33 ns after light-induced clustering",
      "no (multi-exponential decay reported for mCherry by Hendrix 2008, abstract)", "10.1021/acs.jpclett.5c00262", "Results text to Figure 3B,D,E; Materials and Methods",
      "The mCherry lifetime is 1.490 +/- 0.005 ns before illumination and decreases on light-induced clustering.", "medium",
      [r"decreased from 1\.490 ± 0\.005 ns before illumination", r"HEK293T", r"560 nm \(for mCherry\)"]),
    L("fp", "mCherry", None, None, "",
      "statement on decay shape only (time-resolved fluorescence spectroscopy of mRFP1, mCherry and mStrawberry)",
      "no (multi-exponential decays)", "10.1529/biophysj.107.123596", "Abstract",
      "Time-resolved spectroscopy of mRFP1, mCherry and mStrawberry shows multi-exponential decays.", "medium",
      [r"mRFP1, mCherry, and mStrawberry", r"multiexponential decays"], span=False),
    # ------------------------------ rhodamine B hexyl ester / rhodamine B ------------------------------
    L("fp", "rhodamine B hexyl ester", None, None, "",
      "no fluorescence lifetime found for the hexyl ester in any retrieved document (Europe PMC full-text search, OpenAlex, web search); rhodamine B rows below are the stated substitute",
      NOT_FOUND, "", "searched: see REFERENCES_NOTES.md", "No published lifetime of rhodamine B hexyl ester was found.", NOT_FOUND, [], span=False),
    L("fp", RHB, 1.72, 0.04, "single-exponential fit",
      "IN VITRO: water, 1e-4 M; TWO-PHOTON excitation 1020 nm, TCSPC, detection 540-620 nm; lifetime is concentration dependent",
      "yes at 1e-3 and 1e-4 M in water", "10.1007/s10895-014-1368-1", "Table 1 (row Water, 1e-4 M column); Results text",
      "Rhodamine B in water gives single-exponential lifetimes of 1.72 ns (1e-4 M) and 1.49 ns (1e-3 M).", "high",
      [r"Water \[see Table 2\]1\.49± 0\.04 1\.72 ± 0\.04", r"1020 nm two-photon excitation", r"lifetimes at 1\.49 and 1\.72 ns"]),
    L("fp", RHB, 1.49, 0.04, "single-exponential fit",
      "IN VITRO: water, 1e-3 M; TWO-PHOTON excitation 1020 nm, TCSPC, detection 540-620 nm; lifetime is concentration dependent",
      "yes at 1e-3 and 1e-4 M in water", "10.1007/s10895-014-1368-1", "Table 1 (row Water, 1e-3 M column); Results text",
      "Rhodamine B in water gives single-exponential lifetimes of 1.72 ns (1e-4 M) and 1.49 ns (1e-3 M).", "high",
      [r"Water \[see Table 2\]1\.49± 0\.04 1\.72 ± 0\.04"]),
    L("fp", RHB, 2.72, 0.06, "single-exponential fit",
      "IN VITRO: ethanol, 1e-5 M (2.68-2.72 ns for 1e-3 to 1e-6 M; 1.95 ns at 1e-2 M); TWO-PHOTON excitation 1020 nm, TCSPC",
      "yes", "10.1007/s10895-014-1368-1", "Table 1 (row Ethanol)",
      "Rhodamine B in ethanol: 2.72 +/- 0.06 ns at 1e-5 M, single exponential.", "high",
      [r"Ethanol 1\.95 ± 0\.05 2\.68 ± 0\.08 2\.71 ± 0\.06 2\.72 ± 0\.06 2\.69 ± 0\.07"]),
    L("fp", RHB, 2.41, 0.07, "single-exponential fit",
      "IN VITRO: methanol, 1e-5 M (2.32-2.43 ns for 1e-3 to 1e-6 M; 1.68 ns at 1e-2 M); TWO-PHOTON excitation 1020 nm, TCSPC",
      "yes", "10.1007/s10895-014-1368-1", "Table 1 (row Methanol)",
      "Rhodamine B in methanol: 2.41 +/- 0.07 ns at 1e-5 M, single exponential.", "high",
      [r"Methanol 1\.68 ± 0\.05 2\.42 ± 0\.08 2\.43 ± 0\.08 2\.41 ± 0\.07 2\.32 ± 0\.06"]),
    L("fp", RHB, None, None, "",
      "statement on decay shape only: rhodamine B is one of the inter-laboratory lifetime standards with single-exponential decay in liquid solution at 20 C (tabulated values not retrievable)",
      "yes", "10.1021/ac062160k", "Abstract",
      "Rhodamine B is listed among dyes with single-exponential decays proposed as lifetime standards.", "medium",
      [r"single-exponential fluorescence decays", r"rhodamine B"], span=False),
    # ------------------------------ FM4-64 ------------------------------
    L("fp", "FM4-64 (membrane-bound)", None, None, "",
      "no fluorescence lifetime of FM4-64 found in any retrieved document; FM4-64 appears only as FRET acceptor or membrane counterstain in the FLIM papers found",
      NOT_FOUND, "", "searched: see REFERENCES_NOTES.md", "No published lifetime of membrane-bound FM4-64 was found.", NOT_FOUND, [], span=False),

    # ============================== AUTOFLUORESCENCE ==============================
    L("auto", CHL_OPEN, 0.290, None, "average lifetime (multi-exponential FLIM)",
      "IN PLANTA: chloroplasts in intact Alocasia wentii leaves, untreated ('normal') leaf; TWO-PHOTON excitation 860 nm, TCSPC FLIM (IRF 25 ps)",
      "no (three components)", "10.1007/s11120-009-9431-5", "Results p. 5 (text to Fig. 5)",
      "Untreated leaves give an average chlorophyll lifetime of 290 ps; DCMU-infiltrated leaves 1.3 ns.", "high",
      [r"average lifetime is 290 ps", r"two-photon absorption of 860 nm light"]),
    L("auto", CHL_OPEN, 0.212, None, "average lifetime (multi-exponential FLIM)",
      "IN PLANTA: chloroplasts in leaves (in vivo) compared with isolated chloroplasts (180 ps); TWO-PHOTON excitation 860 nm, detection around 700 nm",
      "no (three components)", "10.1007/s11120-009-9431-5", "Fig. 4 legend (p. 5)",
      "Chloroplasts in leaves show an average lifetime of 212 ps versus 180 ps for isolated chloroplasts.", "high",
      [r"\(in vivo\) with an average lifetime of 212 ps", r"average lifetime of 180 ps"]),
    L("auto", CHL_OPEN, 0.25, None, "average lifetime, F0 state (approximate, abstract)",
      "IN PLANTA: chloroplasts in Alocasia wentii leaves, excitation-annihilation-free conditions; TWO-PHOTON excitation",
      "no", "10.1007/s11120-009-9431-5", "Abstract",
      "Average lifetimes are about 250 ps in the F0 state and about 1.5 ns in the Fm state.", "high",
      [r"average lifetimes are .?250 ps and .?1\.5 ns"]),
    L("auto", CHL_OPEN, None, None, "decay components 59.5 ps (44.1 %), 205 ps (35.3 %), 588 ps (20.6 %)",
      "IN PLANTA: pixel-averaged three-exponential fit of chloroplasts in an intact leaf; TWO-PHOTON excitation 860 nm",
      "no (three components)", "10.1007/s11120-009-9431-5", "Results p. 4 (text and legend of Fig. 2)",
      "The decay needs three components of 59.5, 205 and 588 ps with amplitudes 44.1, 35.3 and 20.6 %.", "high",
      [r"59\.5 ps \(44\.1%\)", r"205 ps \(35\.3%\)", r"588 ps \(20\.6%\)"], span=False),
    L("auto", CHL_CLOSED, 1.3, None, "average lifetime (multi-exponential FLIM)",
      "IN PLANTA: leaf infiltrated with DCMU in Hepes buffer pH 7.5 (closed photosystem II); TWO-PHOTON excitation 860 nm, TCSPC FLIM",
      "no (three components: 116 ps, 1027 ps, 3957 ps)", "10.1007/s11120-009-9431-5", "Results p. 5 (text to Fig. 5 and Fig. 6)",
      "With DCMU the average lifetime rises to 1.3 ns; global fit components are 116, 1027 and 3957 ps.", "high",
      # 'infiltrated' is typeset with an fi ligature in the PDF text, hence the shortened anchor
      [r"ltrated with DCMU is 1\.3 ns", r"buffer with pH 7\.5", r"1,027 ps", r"3,957 ps"]),
    L("auto", CHL_CLOSED, 1.5, None, "average lifetime, Fm state (approximate, abstract)",
      "IN PLANTA: chloroplasts in Alocasia wentii leaves, Fm state; TWO-PHOTON excitation",
      "no", "10.1007/s11120-009-9431-5", "Abstract",
      "Average lifetimes are about 250 ps in the F0 state and about 1.5 ns in the Fm state.", "high",
      [r"average lifetimes are .?250 ps and .?1\.5 ns"]),
    L("auto", "chloroplast autofluorescence in the green-yellow detection window (495-561 nm), in planta", None, None,
      "no lifetime measured; time-gating result only",
      "IN PLANTA: Marchantia polymorpha (and Arabidopsis thaliana) cells; one-photon pulsed white-light laser 488 / 514 nm; a detection gate of 0.3-12.0 ns removed the chloroplast signal in the 520-561 nm window, i.e. that signal decays within about 0.3 ns",
      "not stated", "10.1371/journal.pone.0152484", "Results (text to Fig. 1D, 1G)",
      "Gating detection to 0.3-12.0 ns after the pulse eliminates chloroplast autofluorescence in the yellow window under normal physiological conditions.", "medium",
      [r"0\.3–12\.0 ns was used, it completely eliminated the autofluorescence", r"520–561 nm"], span=False),
    L("auto", LIGNIN, 0.473, None, "mean lifetime tau_m (three-exponential TCSPC FLIM)",
      "IN PLANTA (wood sections): pine normal wood, lignified walls; TCSPC FLIM; excitation wavelength not given in the abstract",
      "no (three components)", "10.1111/jmi.12059", "Abstract",
      "Lignified pine wood decays with three components; mean lifetime 473 ps in normal wood and 418 ps in compression wood.", "medium",
      [r"three exponential decay components", r"473 ?ps in normal wood and 418 ?ps in compression wood"]),
    L("auto", LIGNIN, 0.418, None, "mean lifetime tau_m (three-exponential TCSPC FLIM)",
      "IN PLANTA (wood sections): pine compression wood, lignified walls; TCSPC FLIM; excitation wavelength not given in the abstract",
      "no (three components)", "10.1111/jmi.12059", "Abstract",
      "Lignified pine wood decays with three components; mean lifetime 473 ps in normal wood and 418 ps in compression wood.", "medium",
      [r"473 ?ps in normal wood and 418 ?ps in compression wood"]),
    L("auto", LIGNIN, 1.3, None, "decay component tau_1 of a two-exponential fit",
      "IN PLANTA (isolated fibres): untreated sugarcane bagasse fibres; one- and two-photon excitation, TCSPC FLIM (about 100 ps response), two-exponential fit",
      "no (two components)", "10.1186/1754-6834-6-43", "Results and discussion (text to Figure 4a); Methods 'Confocal microscopy and FLIM'",
      "Untreated bagasse fibres show components of 1.3 ns and 4 ns; decay times lengthen as lignin becomes less densely packed.", "high",
      [r"τ 1 = 1\.3 ns \(filled square\) and for τ 2 = 4 ns", r"Two-exponential fit"]),
    L("auto", LIGNIN, 4.0, None, "decay component tau_2 of a two-exponential fit",
      "IN PLANTA (isolated fibres): untreated sugarcane bagasse fibres; as the row above",
      "no (two components)", "10.1186/1754-6834-6-43", "Results and discussion (text to Figure 4a)",
      "Untreated bagasse fibres show components of 1.3 ns and 4 ns.", "high",
      [r"τ 1 = 1\.3 ns \(filled square\) and for τ 2 = 4 ns"]),
    L("auto", LIGNIN, 0.3, None, "estimated decay time, densely packed lignin film (lower limit)",
      "IN VITRO: lignin film; the same study extrapolates 4.9 ns for a non-interacting lignin molecule (upper limit)",
      "no", "10.1186/1754-6834-6-43", "Results and discussion (Figure 4a legend and text)",
      "Decay time is about 0.3 ns in a dense lignin film and extrapolates to 4.9 ns for isolated lignin.", "high",
      [r"dense film, the decay was estimated to be around 0\.3 ns", r"4\.9 ns was estimated for a non-interacting lignin"]),
    L("auto", LIGNIN, None, None, "order of magnitude: a few hundred picoseconds",
      "REVIEW statement for wood lignin (points to Donaldson and Radotic 2013)",
      "not stated", "10.3390/molecules25102393", "Section 9.1 'Fluorescence Lifetime Spectroscopy (FLIM)'",
      "The review describes wood lignin as having a short lifetime of a few hundred picoseconds.", "low",
      [r"few hundred picoseconds"], span=False),
    L("auto", "secretory-cavity metabolites, Eucalyptus polybractea (oleuropeic acid glucose esters)", 1.45, None,
      "mean lifetime tau_m, reported as a range 1.4-1.5 ns (mid-point entered; low/high give the range)",
      "IN PLANTA: intact isolated secretory cavities, MULTIPHOTON FLIM. Value quoted from the Donaldson 2020 review; the primary paper (Heskes 2012) was retrievable as abstract only, which confirms the system but not the number",
      "not stated", "10.3390/molecules25102393", "Section 9.1 (citing Heskes et al. 2012, doi 10.1111/j.1365-2818.2011.03593.x)",
      "Secretory cavities contain autofluorescent oleuropeic acid glucose esters with tau_m of 1.4-1.5 ns.", "low",
      [r"oleuropeic acid glucose esters \(τ m = 1\.4–1\.5 ns\)"]),
    L("auto", "secretory-cavity metabolites, Eucalyptus polybractea (oleuropeic acid glucose esters)", None, None, "",
      "primary paper, abstract only: multiphoton FLIM of intact secretory cavities to about 80 um depth; autofluorescent non-volatile oleuropeic acid glucose esters form a layer between secretory cells and essential oil",
      "not stated", "10.1111/j.1365-2818.2011.03593.x", "Abstract",
      "Multiphoton FLIM separates the autofluorescent non-volatile fraction from the essential oil inside intact cavities.", "medium",
      [r"oleuropeic acid glucose esters", r"multiphoton fluorescence lifetime imaging"], span=False),
    L("auto", "cell-wall phenolics other than lignin (ferulate / hydroxycinnamates)", None, None, "",
      "no numeric lifetime found. REVIEW statement only: the walls of the cells next to Eucalyptus leaf glands contain components with much shorter lifetimes than the gland contents (1.4-1.5 ns), possibly ferulate or flavins",
      NOT_FOUND, "10.3390/molecules25102393", "Section 9.1 'Fluorescence Lifetime Spectroscopy (FLIM)'",
      "Cell-wall components near the cavities have much shorter lifetimes than the cavity contents; identity uncertain.", NOT_FOUND,
      [r"contained autofluorescent components with much shorter lifetimes"], span=False),
    L("auto", "flavonoids (incl. anthocyanins)", None, None, "",
      "no numeric lifetime retrievable. Abstract statement only: anthocyanin tau_m is shorter in the vacuole than outside it and shortens with lower pH (Arabidopsis seedlings, FLIM in vitro and in vivo)",
      NOT_FOUND, "10.1111/tpj.13297", "Abstract",
      "Anthocyanin lifetime depends on compartment and pH; the vacuolar pool decays faster than the pool outside the vacuole.", NOT_FOUND,
      [r"vacuolar pool of anthocyanins exhibited shorter"], span=False),
]

# --------------------------------------------------------------------------------------
# 3. EVIDENCE: spectra (one row per source). Strings are written as given; 'not found' explicit.
# --------------------------------------------------------------------------------------
def S(fluor, ex, em, tp, doi, loc, note, conf, anchors):
    return dict(fluorophore=fluor, ex=ex, em=em, tp=tp, doi=doi, loc=loc, note=note, confidence=conf, anchors=anchors)

SPECTRA = [
    S("eGFP", "488", "509", NOT_FOUND, "10.1038/s41592-023-02085-6", "Table 1 (row EGFP; absorbance / emission maxima)",
      "absorbance maximum used as excitation maximum; measured side by side with the StayGold variants", "high", [r"EGFP 488/509 51 51 0\.71"]),
    S("eGFP", "489", "510", "911", "10.1021/acs.jpclett.7b00960", "Table 1 (row EGFP: 1PA maximum, fluorescence maximum, 2PA maximum)",
      "one-photon absorption maximum; two-photon absorption maximum 911 nm", "high", [r"EGFP 489 510 0\.76 \(0\.61\) 42 58 300 \(55 000\) 42 911"]),
    S("eGFP", NOT_FOUND, NOT_FOUND, "927", "10.1038/nmeth.1596", "Table 1 (row EGFP (Clontech), long-wavelength 2PA band)",
      "two-photon absorption maximum 927 nm (a second, short-wavelength band peaks at 660 nm); differs from the 911 nm of Molina 2017", "high", [r"EGFP \(Clontech\) 660 22 17 927 39 30"]),
    S("eGFP (mEGFP, as compiled)", "488", "507", NOT_FOUND, "10.1038/nmeth.2413", "Table 1 (row mEGFP; values compiled from the literature by the authors)",
      "compiled value, not measured in that study", "low", [r"mEGFP 2 488 507 56 0\.60"]),
    S("mStayGold", "499", "510", NOT_FOUND, "10.1038/s41592-023-02085-6", "Table 1 (row QC2-6 FIQ (mStayGold); absorbance / emission maxima)",
      "absorbance maximum used as excitation maximum; no two-photon excitation maximum found in any retrieved document", "high", [r"QC2-6 FIQ \(mStayGold\) 499/510"]),
    S("mStayGold2 (QC2-6(PT))", "499", "509", NOT_FOUND, "10.1038/s41592-023-02085-6", "Table 1 (row QC2-6(PT) (mStayGold2))",
      "absorbance maximum used as excitation maximum", "high", [r"QC2-6\(PT\) \(mStayGold2\) 499/509"]),
    S("StayGold (parent dimer)", "496", "505", NOT_FOUND, "10.1038/s41592-023-02085-6", "Table 1 (row StayGold)",
      "absorbance maximum used as excitation maximum", "high", [r"StayGold 496/505 159 105 0\.93"]),
    S("mScarlet3-S2", "550", "587", "not stated in text (two-photon excitation spectrum 680-1300 nm shown in Extended Data Fig. 7; excited at 920 and 1045 nm there)",
      "10.1038/s41592-025-02962-2", "Table 1 (row mScarlet3-S2); Extended Data Fig. 7 legend",
      "excitation / emission maxima of purified protein; quantum yield 0.18 in the same row; the paper notes weak green emission in addition to red", "high",
      [r"mScarlet3-S2 550 587 83 0\.18", r"Two-photon excitation and emission spectra of mScarlet3-S2", r"920 nm \(blue\) and 1045 nm \(red\)"]),
    S("mScarlet3 (parent)", "569", "590", NOT_FOUND, "10.1038/s41592-025-02962-2", "Table 1 (row mScarlet3, measured alongside mScarlet3-S2)",
      "quantum yield 0.64 in this table (0.75 in the original mScarlet3 report)", "high", [r"mScarlet3 569 590 110 0\.64"]),
    S("mNeonGreen", "506", "517", NOT_FOUND, "10.1038/nmeth.2413", "main text p. 3; Table 1 (row mNeonGreen)",
      "original description", "high", [r"\(506 nm and 517 nm", r"mNeonGreen ‡ 506 517"]),
    S("mNeonGreen", "506", "517", "944", "10.1021/acs.jpclett.7b00960", "Table 1 (row mNeonGreen)",
      "one-photon absorption maximum; two-photon absorption maximum 944 nm", "high", [r"mNeonGreen 506 517 0\.78 \(0\.80\) 26 116 000 \(116 000\) 26 944"]),
    S("mNeonGreen", "505", "518", NOT_FOUND, "10.1038/s41592-023-02085-6", "Table 1 (row mNeonGreen; absorbance / emission maxima)",
      "absorbance maximum; differs by 1 nm from the original description", "high", [r"mNeonGreen 505/518 112 64 0\.87"]),
    S("ECFP (CFP)", "430 and 445 (two absorption maxima)", "474 and 500 (two emission maxima)", NOT_FOUND, "10.1371/journal.pone.0049149", "Results, first section (text to Figure 1)",
      "purified protein, neutral pH, room temperature; double-humped bands", "high", [r"two absorption maxima at 430 nm and 445 nm, and two emission maxima at 474 nm and 500 nm"]),
    S("ECFP (CFP)", NOT_FOUND, NOT_FOUND, "857", "10.1038/nmeth.1596", "Table 1 (row ECFP (Clontech), long-wavelength 2PA band)",
      "two-photon absorption maximum 857 nm (short-wavelength band 550 nm)", "high", [r"ECFP \(Clontech\) 550 15 7\.8 857 23 12"]),
    S("EYFP (YFP)", "514", "527", NOT_FOUND, "10.1038/nmeth.2413", "Table 1 (row EYFP; values compiled from the literature by the authors)",
      "compiled value, not measured in that study; no primary measurement of EYFP maxima could be retrieved", "low", [r"EYFP 2 514 527 83 0\.61"]),
    S("Citrine (YFP variant, not EYFP)", NOT_FOUND, NOT_FOUND, "968", "10.1038/nmeth.1596", "Table 1 (row Citrine, long-wavelength 2PA band)",
      "no two-photon maximum for EYFP itself was found; Citrine is the nearest YFP in the table", "medium", [r"Citrine 44 590 34 23 968 10 6\.7"]),
    S("mCherry", "585 (excitation maximum; absorption maximum 587)", "610", NOT_FOUND, "10.3389/fbioe.2025.1613582", "Results (text citing its Table 1)",
      "measured on isolated protein", "high", [r"mCherry were located at 587 nm, 585 nm, and 610 nm"]),
    S("mCherry", NOT_FOUND, NOT_FOUND, "1080", "10.1038/nmeth.1596", "Table 1 (row mCherry, long-wavelength 2PA band)",
      "two-photon absorption maximum 1080 nm (short-wavelength band 740 nm)", "high", [r"mCherry 31 740 101 24 1080 27 6\.4"]),
    S("rhodamine B hexyl ester", NOT_FOUND, "578 (under two-photon excitation at 780 nm)", "not found (780 nm is the excitation used, not a maximum)",
      "10.3390/pharmaceutics15092272", "review text on two-photon imaging of dyes in skin",
      "SECONDARY source (review); the primary measurement was not retrieved. One-photon excitation maximum not found", "low",
      [r"two-photon excitation at 780 nm, the fluorescence emission maxima for the hydrophobic rhodamine B hexyl ester and hydrophilic sulforhodamine B fluorescent dyes at 578 and 586 nm"]),
    S("rhodamine B (parent dye; substitute for the hexyl ester)", "about 550 (absorption maximum)", "about 570", "not found (1020 nm used for two-photon excitation)",
      "10.1007/s10895-014-1368-1", "Results 'Absorption and Emission' (Fig. 4)",
      "water, ethanol and methanol give nearly the same maxima", "high", [r"absorption maximum at around 550 nm and emission maximum at around 570 nm", r"1020 nm two-photon excitation"]),
    S("FM4-64 (membrane-bound)", "not found (515 nm used for fluorimetry)", "not found (640 nm used for fluorimetry)", NOT_FOUND,
      "10.1083/jcb.128.5.779", "Materials and Methods (fluorimetry of FM 4-64 in yeast membrane fractions)",
      "instrument wavelengths chosen by the authors, not stated to be the maxima; no primary report of the membrane-bound maxima could be retrieved (Bolte et al. 2004, J. Microsc., is behind a paywall)", "low",
      [r"excitation and emission wavelengths of 515 and 640"]),
    S("chlorophyll a in vivo", "not stated as a maximum (excited by UV, blue or green light)", "685 and 720-730 (bimodal)", "not found (860 nm used by Broess 2009)",
      "10.3390/molecules25102393", "Section on chlorophyll (text to Figure 2)",
      "REVIEW statement", "medium", [r"maxima at 685 and 720–730 nm"]),
    S("chlorophyll a in vivo", "not stated as a maximum (633 nm used)", "685 with a shoulder at 700-750", NOT_FOUND,
      "10.3390/plants7010010", "Results (chlorophyll paragraph)",
      "pine needle sections, confocal spectral imaging", "high", [r"photosystem II at 685 nm with a shoulder from 700 to 750 nm"]),
    S(LIGNIN, "no maximum given (excitable with UV 355 nm or blue 488 nm)", NOT_FOUND, NOT_FOUND,
      "10.3390/molecules25102393", "Section on lignin",
      "REVIEW statement; lignin emission is broad (blue to green) and excitation dependent", "medium", [r"excited with UV \(355 nm\) or blue \(488 nm\) light"]),
    S("flavonoids", NOT_FOUND, NOT_FOUND, NOT_FOUND, "10.3390/molecules25102393", "Figure legends (pine needle epidermis)",
      "only qualitative: flavonoids bound to the walls of epidermal cells give bright green fluorescence with 488 nm excitation; no maxima retrieved", NOT_FOUND,
      [r"bright green fluorescence in the epidermis \(E\) originates from flavonoids"]),
    S("phenolic secondary metabolites in living cells (chlorogenic acid; mangiferin)", "not found (multiphoton excitation 720 nm)", "about 425 (chlorogenic acid); about 520 (mangiferin)", "not found (720 nm used)",
      "10.3390/molecules20035024", "Results (spectral analysis of coffee leaf cells)",
      "IN PLANTA spectral imaging under multiphoton excitation", "medium", [r"peaks at about 425 and 520 nm", r"720 nm excitation"]),
]

# Packages of the lmproc environment. used_here=True -> imported by this script.
PACKAGES = [("requests", True, "HTTP client for Crossref / Europe PMC calls of this script"),
            ("pypdf", True, "text extraction from the retrieved article PDFs (session step; versions recorded here)"),
            ("numpy", False, "array maths of the lmproc treatment-QC modules"),
            ("pandas", False, "tables of the lmproc treatment-QC modules"),
            ("scipy", False, "decay fitting / statistics of the lmproc treatment-QC modules"),
            ("tifffile", False, "OME-TIFF pixel reader of lmproc"),
            ("scikit-image", False, "segmentation / masks of lmproc"),
            ("phasorpy", False, "phasor FLIM analysis of lmproc"),
            ("liffile", False, "Leica LIF reader of lmproc"),
            ("matplotlib", False, "figures of lmproc")]

LIFE_COLS = ["fluorophore", "tau_ns", "tau_low_ns", "tau_high_ns", "conditions", "mono_exponential", "doi",
             "source_location", "confidence", "tau_sd_ns", "tau_type", "n_values_in_span", "supporting_statement", "source_version"]
SPEC_COLS = ["fluorophore", "ex_max_nm", "em_max_nm", "two_photon_ex_max_nm", "doi", "source_location",
             "confidence", "note", "source_version"]
COL_DOC = {
    "fluorophore": "fluorophore or autofluorescent component; variants that are not the requested protein are named as such",
    "tau_ns": "published fluorescence lifetime in ns for this source, or 'not found'; empty when the row documents the decay shape only",
    "tau_low_ns": "lowest verified published value for this fluorophore label across all rows with a numeric tau (same in every row of the label)",
    "tau_high_ns": "highest verified published value for this fluorophore label (same in every row of the label)",
    "conditions": "measurement conditions: in vitro / in cellulo / in planta, medium and pH where given, one- or two-photon excitation, method",
    "mono_exponential": "whether the source describes the decay as mono-exponential: yes / no / not stated / not found",
    "doi": "DOI of the document the value was read from (verified through Crossref, see doi_verification.csv)",
    "source_location": "table / figure / section of that document",
    "confidence": "high = primary measurement read from the primary full text with conditions; medium = primary source but abstract only, accepted manuscript, or incomplete conditions; low = secondary source (review, compiled table) or an instrument setting rather than a measured maximum; 'not found' = no value",
    "tau_sd_ns": "uncertainty printed by the source (SD or SEM as stated under tau_type); empty when none is given",
    "tau_type": "what kind of lifetime the number is (mean of fits, amplitude-weighted mean, phase / modulation lifetime, decay component ...)",
    "n_values_in_span": "number of numeric values that define tau_low_ns / tau_high_ns for this fluorophore label",
    "supporting_statement": "short paraphrase of the supporting statement (not a quotation)",
    "source_version": "which version of the work was read (version of record, accepted manuscript, abstract ...)",
    "ex_max_nm": "one-photon excitation (or absorption, where the source gives absorption) maximum in nm, or an explicit 'not found' text",
    "em_max_nm": "emission maximum in nm, or an explicit 'not found' text",
    "two_photon_ex_max_nm": "two-photon excitation / absorption maximum in nm, or an explicit 'not found' text",
    "note": "what exactly the numbers are and any caveat",
}


def norm(text: str) -> str:
    """Collapse all whitespace so that anchors are insensitive to PDF line breaks."""
    return re.sub(r"\s+", " ", text)


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def strip_xml(xml: str) -> str:
    return norm(html.unescape(re.sub(r"<[^>]+>", " ", xml)))


def snapshot(workspace: str, cache: str) -> None:
    """Copy the text of the retrieved documents from the session workspace into the cache."""
    os.makedirs(cache, exist_ok=True)
    for doi, s in SOURCES.items():
        name = s["cache"]
        dst = os.path.join(cache, name)
        if name.startswith("EPMC_"):
            src = os.path.join(workspace, "articles", name.replace(".txt", ".xml"))
            if os.path.exists(src):
                with open(src, encoding="utf-8") as fh:
                    txt = strip_xml(fh.read())
                write_whole(dst, txt)
        elif name.endswith("_crossref_abstract.txt"):
            continue  # written by refresh_open_sources()
        else:
            src = os.path.join(workspace, "articles_txt", name)
            if os.path.exists(src):
                with _prov.written_whole(dst, []) as tmp:
                    shutil.copyfile(src, tmp)


def write_whole(path: str, text: str) -> None:
    """A document that is there is not fetched again, so it takes its name only when it is complete."""
    with _prov.written_whole(path, []) as tmp, open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)


def refresh_open_sources(cache: str, session) -> None:
    """(Re)download the documents this script can fetch itself: Europe PMC OA XML and Crossref abstracts."""
    os.makedirs(cache, exist_ok=True)
    for doi, s in SOURCES.items():
        name = s["cache"]
        dst = os.path.join(cache, name)
        if name.startswith("EPMC_") and not os.path.exists(dst):
            pmcid = name[len("EPMC_"):-4]
            r = session.get(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML", timeout=120)
            if r.status_code == 200 and len(r.text) > 5000:
                write_whole(dst, strip_xml(r.text))
            time.sleep(0.3)
        elif name.endswith("_crossref_abstract.txt") and not os.path.exists(dst):
            r = session.get(f"https://api.crossref.org/works/{doi}", timeout=60)
            if r.status_code == 200:
                msg = r.json()["message"]
                abstract = strip_xml(msg.get("abstract", ""))
                if abstract:
                    write_whole(dst, "TITLE: " + norm(" ".join(msg.get("title", []))) + "\nABSTRACT (Crossref): " + abstract + "\n")
            time.sleep(0.3)


def check_anchors(records, cache, kind):
    """Return rows for anchor_verification.csv; each anchor must match the cached text of its DOI."""
    rows, texts = [], {}
    for i, rec in enumerate(records):
        doi = rec["doi"]
        if not doi:
            rows.append(dict(kind=kind, record=i, fluorophore=rec["fluorophore"], doi="", anchor="(no source: value not found)", found="n/a"))
            continue
        path = os.path.join(cache, SOURCES[doi]["cache"])
        if doi not in texts:
            texts[doi] = norm(open(path, encoding="utf-8", errors="replace").read()) if os.path.exists(path) else None
        for a in rec["anchors"]:
            if texts[doi] is None:
                ok = "cache file missing"
            elif a.startswith("ABSENT:"):
                # negative anchor: the word must NOT occur anywhere in the document
                ok = "yes" if not re.search(a[7:], texts[doi], re.I) else "NO (word present)"
            else:
                ok = "yes" if re.search(a, texts[doi]) else "NO"
            rows.append(dict(kind=kind, record=i, fluorophore=rec["fluorophore"], doi=doi, anchor=a, found=ok))
    return rows


def crossref_verify(session, doi):
    """Resolve the DOI through Crossref and compare first author + title with the retrieved document."""
    s = SOURCES[doi]
    out = dict(doi=doi, resolves="no", crossref_title="", crossref_first_author="", crossref_year="", crossref_container="",
               expected_first_author=s["author"], author_match="no", title_match="no")
    r = session.get(f"https://api.crossref.org/works/{doi}", timeout=60)
    if r.status_code != 200:
        out["resolves"] = f"no (HTTP {r.status_code})"
        return out
    m = r.json()["message"]
    title = norm(html.unescape(re.sub(r"<[^>]+>", "", " ".join(m.get("title", [])))))
    fam = (m.get("author") or [{}])[0].get("family", "")
    year = ""
    for k in ("published-print", "published-online", "published", "issued"):
        if m.get(k, {}).get("date-parts"):
            year = str(m[k]["date-parts"][0][0]); break
    def key(t):
        return re.sub(r"[^a-z0-9]", "", t.lower())
    out.update(resolves="yes", crossref_title=title, crossref_first_author=fam, crossref_year=year,
               crossref_container=norm(" ".join(m.get("container-title", []))),
               author_match="yes" if key(s["author"]) in key(fam) else "no",
               title_match="yes" if key(title)[:60] == key(s["title"])[:60] else "no")
    return out


def crossref_bibtex(session, doi):
    """Unedited BibTeX of one DOI from the Crossref transform endpoint ('' when not available). Crossref sends UTF-8;
    the response is decoded as UTF-8 explicitly, because an HTTP library falls back to ISO-8859-1 for a text/*
    response without a charset, which turns characters such as U+2212 into mojibake."""
    r = session.get(f"https://api.crossref.org/works/{doi}/transform/application/x-bibtex", timeout=60)
    r.encoding = "utf-8"
    return r.text.strip() if r.status_code == 200 and r.text.strip().startswith("@") else ""


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore", quoting=csv.QUOTE_MINIMAL)
        w.writeheader()
        for r in rows:
            w.writerow(r)


def fmt(x):
    return "" if x is None else (f"{x:.3f}".rstrip("0").rstrip(".") if isinstance(x, float) else str(x))


def lifetime_rows(table, unverified):
    recs = [(i, r) for i, r in enumerate(LIFETIMES) if r["table"] == table]
    span = {}
    for i, r in recs:
        if r["tau"] is not None and r["span"] and i not in unverified:
            span.setdefault(r["fluorophore"], []).append(r["tau"])
    rows = []
    for i, r in recs:
        vals = span.get(r["fluorophore"], [])
        lo, hi = (min(vals), max(vals)) if vals else (None, None)
        if "single-exponential fit (3.96 ns" in "".join(x["tau_type"] for _, x in recs if x["fluorophore"] == r["fluorophore"]) and vals:
            lo = min(lo, 3.96)
        tau = fmt(r["tau"]) if r["tau"] is not None else (NOT_FOUND if r["mono"] == NOT_FOUND else "")
        rows.append({
            "fluorophore": r["fluorophore"], "tau_ns": tau, "tau_low_ns": fmt(lo), "tau_high_ns": fmt(hi),
            "conditions": r["conditions"], "mono_exponential": r["mono"], "doi": r["doi"], "source_location": r["loc"],
            "confidence": "unverified" if i in unverified else r["confidence"], "tau_sd_ns": fmt(r["sd"]), "tau_type": r["tau_type"],
            "n_values_in_span": len(vals), "supporting_statement": r["paraphrase"],
            "source_version": SOURCES[r["doi"]]["version"] if r["doi"] else ""})
    return rows


# --------------------------------------------------------------------------------------
# 4. Notes (REFERENCES_NOTES.md). Static text records the literature search; the tables
#    inside are generated from the verified records above.
# --------------------------------------------------------------------------------------
NOT_RETRIEVED = [
    ("10.1038/nmeth.4074", "Bindels 2016/2017, mScarlet", "paywall; only the abstract page was readable (mScarlet 3.9 ns in the abstract; mScarlet-H and mCherry lifetimes of its Table 1 not readable)"),
    ("10.1038/nmeth.1415", "Goedhart 2010, mTurquoise", "paywall; original source of the ECFP phase / modulation lifetimes"),
    ("10.1038/nbt1037", "Shaner 2004, mFruits", "paywall; original mCherry maxima"),
    ("10.1038/nbt945", "Rizzo 2004, Cerulean", "paywall; ECFP decay components"),
    ("10.1021/bi0516273", "Kremers 2006, SCFP / SYFP", "paywall; ECFP and EYFP lifetimes"),
    ("10.1016/s0960-9822(99)80117-1", "Pepperkok 1999, GFP-variant FLIM", "not retrieved (publisher full text not openly available); EGFP / ECFP / EYFP lifetimes in cells"),
    ("10.1016/s0006-3495(02)75359-9", "Suhling 2002, GFP and refractive index", "PubMed Central holds a scanned PDF; only the abstract was retrievable"),
    ("10.1016/j.bpj.2009.07.044", "Padilla-Parra 2009, FRET-FLIM couples", "abstract only"),
    ("10.1007/s10895-005-2523-5", "Borst 2005, ECFP / EYFP decays", "paywall"),
    ("10.1117/1.2937212", "Tregidgo 2008, GFP lifetime and refractive index", "abstract only"),
    ("10.1111/j.0022-2720.2004.01348.x", "Bolte 2004, FM dyes in plant cells", "paywall; likely source of the FM4-64 maxima used by plant labs"),
    ("10.1111/j.1365-313x.2009.04102.x", "Jelínková 2010, FM dyes in plant membranes", "abstract only"),
    ("10.1016/j.bbabio.2016.05.005", "Iermak 2016, two-photon FLIM of leaves", "not retrievable"),
    ("10.1016/j.micron.2019.102733", "Wightman 2019, FLIM-Raman of lignin", "abstract only"),
    ("10.3791/59925", "Terryn 2020, sFLIM of lignin", "abstract only"),
    ("10.1007/s00709-013-0595-7", "Buecherl 2014, FRET-FLIM in plants", "not retrievable"),
]


def write_notes(out, summary, ver, arows, stamp, sw, n_rows):
    nver = sum(1 for r in arows if r["found"] == "yes")
    nbad = sum(1 for r in arows if r["found"] not in ("yes", "n/a"))
    ok = sum(v["resolves"] == "yes" and v["author_match"] == "yes" and v["title_match"] == "yes" for v in ver)
    lines = []
    A = lines.append
    A("# Reference fluorescence lifetimes and spectra - notes")
    A("")
    A("Credit: " + CREDIT)
    A("")
    A("Generated " + (stamp + " " if stamp else "") + "by `python -m lmproc.qc references` (conda environment `lmproc`, Python " + sw[0]["version"] + ").")
    A("Purpose: published lifetimes and spectra for the lifetime flags of lmproc.qc (flim-flags, sub-step reference).")
    A("The values were read in one literature-retrieval session (routes and cached-text checksums in retrieval_log.csv). Queries held fluorophore and method names, DOIs and PMC ids only.")
    A("")
    A("## 1. Files in this folder")
    A("")
    A("| file | content |")
    A("|---|---|")
    A(f"| reference_lifetimes.csv | {n_rows[0]} rows: fluorescent proteins and stains, one row per published value or decay-shape statement |")
    A(f"| autofluorescence_lifetimes.csv | {n_rows[1]} rows: chlorophyll, lignin, other cell-wall phenolics, flavonoids |")
    A(f"| reference_spectra.csv | {n_rows[2]} rows: one-photon excitation / emission maxima and two-photon maxima |")
    A("| *.csv.meta.json | credit, column dictionary and generation stamp for each CSV |")
    A("| references.bib | BibTeX from the Crossref REST API only, one entry per cited DOI |")
    A("| register_additions.json | citations with DOI and purpose, and the package versions of the `lmproc` environment, prepared for the analysis citations and software register |")
    A("| doi_verification.csv | Crossref check of every DOI (resolves, first author, title) |")
    A("| anchor_verification.csv | proof that every value is present in the cached text of its source |")
    A("| retrieval_log.csv | how each document was obtained, which version was read, SHA-256 of the cached text |")
    A("| lifetime_summary.json | verified lifetime range per fluorophore |")
    A("| _source_cache/ | text of the retrieved documents, kept locally for the anchor check; not for redistribution (not in the repository) |")
    A("| lmproc/qc/references.py | the module that produced everything above |")
    A("")
    A("## 2. How to re-run")
    A("")
    A("```")
    A("python -m lmproc.qc references --out <folder with _source_cache> [--online]")
    A("```")
    A("The step re-checks every evidence anchor against `_source_cache` and rewrites all tables. Offline (the default) it keeps the BibTeX entries and Crossref results of the last online run; `--online` re-verifies every DOI through Crossref and re-downloads the BibTeX. `--refresh-open-sources` (with `--online`) re-downloads the Europe PMC open-access texts and the Crossref abstracts if their cache files are missing. Publisher PDFs that were obtained as full text by DOI (Unpaywall, PubMed Central) or by direct download cannot be re-downloaded by the step; their route is in retrieval_log.csv.")
    A("")
    A("## 3. Verification status of this run")
    A("")
    A(f"- Evidence anchors found in the cached source text: {nver}; not found: {nbad}.")
    A(f"- DOIs checked through Crossref: {len(ver)}; resolving with matching first author and title: {ok}.")
    A("")
    A("## 4. Verified lifetime ranges")
    A("")
    A("| fluorophore | verified range (ns) | numeric values | DOIs |")
    A("|---|---|---|---|")
    for f, s in summary.items():
        rng = f"{s['low']} - {s['high']}" if s["low"] else NOT_FOUND
        A(f"| {f} | {rng} | {s['n']} | {', '.join(sorted(s['dois'])) or '-'} |")
    A("")
    A("The range is the span of the published values that were verified, across different conditions; it is not a confidence interval. Conditions for every value are in the CSV rows.")
    A("")
    A("## 5. What was searched")
    A("")
    A("1. OpenAlex (keyword and semantic search; open-access locations): 62 queries in three batches covering each fluorophore name with 'fluorescence lifetime', 'FLIM', 'two-photon', the stains, chlorophyll, lignin and flavonoid terms.")
    A("2. Europe PMC REST API, full-text search restricted to open access (14 distinct queries), followed by pattern search inside the returned full texts for a number with the unit ns next to the fluorophore name.")
    A("3. Web search (mScarlet3-S2 lifetime; FM4-64 lifetime; rhodamine B hexyl ester lifetime and maxima). Web pages served only as pointers; no value in the tables comes from a web page, a vendor sheet or FPbase. FPbase lists no lifetime for mScarlet3-S2, consistent with the result below.")
    A("4. Full text by DOI for every candidate primary paper (open-access sources first, then publisher access); direct download where OpenAlex listed an open-access location. europepmc.org and onlinelibrary.wiley.com answered HTTP 403 to automated requests; no mirror, cache or changed user agent was used.")
    A("5. Crossref REST API for DOI verification, abstracts of four paywalled papers, and BibTeX.")
    A("")
    A("## 6. Not found")
    A("")
    A("- **mScarlet3-S2 fluorescence lifetime**: not reported in the describing paper (published version of record including the Extended Data legends; the word 'lifetime' does not occur in its text; the separate Supplementary Information file was not retrieved) and not found elsewhere. The parent mScarlet3 (4.0 ns, mono-exponential, purified protein) is listed separately and must not be used as a proxy: the same table of the mScarlet3-S2 paper gives quantum yields of 0.18 (S2) and 0.64 (mScarlet3), so a much shorter lifetime than 4.0 ns is to be expected for S2. That expectation is an inference, not a published value, and is not entered in any table.")
    A("- **mScarlet3-S2 two-photon excitation maximum**: a two-photon excitation spectrum is published (Extended Data Fig. 7) but no maximum is stated in the text; the figure was not digitised.")
    A("- **mStayGold / mStayGold2 two-photon excitation maximum**: not found.")
    A("- **StayGold (parent dimer) lifetime**: the mStayGold paper states that StayGold was measured as well, but the main text gives values for mStayGold and mStayGold2 only.")
    A("- **Rhodamine B hexyl ester lifetime and one-photon maxima**: not found. Only a review statement of the emission maximum under two-photon excitation (578 nm) and in-planta imaging settings were retrieved. Rhodamine B (parent dye) is given as the stated substitute; its lifetime depends on solvent and concentration (1.49 - 2.72 ns), so it does not predict the lifetime of the membrane-bound ester.")
    A("- **FM4-64 lifetime (membrane-bound)**: not found. In the FLIM papers retrieved FM4-64 is a FRET acceptor or a counterstain. **FM4-64 maxima**: no primary measurement retrieved; only the fluorimeter wavelengths of Vida and Emr 1995 (515 / 640 nm).")
    A("- **EYFP two-photon maximum**: not found for EYFP itself (Citrine 968 nm is listed as the nearest YFP).")
    A("- **Flavonoid lifetimes**: no numeric value retrievable (anthocyanin FLIM paper available as abstract only).")
    A("- **Cell-wall phenolics other than lignin (ferulate)**: no numeric lifetime.")
    A("")
    A("## 7. Disagreements between sources")
    A("")
    A("- **eGFP lifetime**: 2.61 ns in planta (leaf cells), 2.7 ns purified, 2.44 ns in U2OS cells. Spread 0.26 ns.")
    A("- **eGFP two-photon maximum**: 927 nm (Drobizhev 2011) versus 911 nm (Molina 2017).")
    A("- **mNeonGreen lifetime and decay shape**: 2.88 ns in planta (one-photon) versus 3.05 ns in HEK293A cells (two-photon 950 nm); both studies fit one exponential, whereas the original description reports a two-component decay.")
    A("- **mNeonGreen maxima**: 506 / 517 nm (Shaner 2013; Molina 2017) versus 505 / 518 nm (Ando 2023).")
    A("- **ECFP**: average lifetime 2.52 ns (TCSPC, purified) versus phase 2.3 ns and modulation 3.0 ns (frequency domain); all sources agree the decay is not mono-exponential.")
    A("- **EYFP**: 3.23 ns (EYFP-LAPTM5, M10 cells) versus about 2.9 ns (TDP-43-eYFP), with about 2.8 ns in the nucleus and about 2.5 ns in nucleoli in the same study: fusion partner and compartment matter.")
    A("- **mScarlet3 quantum yield**: 0.75 in the original report versus 0.64 when re-measured in the mScarlet3-S2 paper.")
    A("- **Lignin**: mean lifetime 0.42 - 0.47 ns in pine wood (three exponentials) versus components of 1.3 and 4 ns in untreated sugarcane bagasse (two exponentials); the bagasse study shows the decay time rising from about 0.3 ns (dense film) to 4.9 ns (isolated molecule, extrapolated). Lignin autofluorescence therefore has no single reference lifetime.")
    A("- **Chlorophyll**: 0.21 - 0.29 ns with open reaction centres versus 1.3 - 1.5 ns with closed centres (DCMU or Fm); the value depends on excitation intensity and physiological state, and the decay is multi-exponential.")
    A("- **mCherry**: one retrieved abstract on ultrafast transient absorption (doi 10.1021/acs.jpcb.6c02790) mentions a lifetime of mCherry of about 0.5 ns without conditions. It is not a fluorescence-lifetime measurement by TCSPC or FLIM and is not entered; the only FLIM value retrieved is 1.49 ns in HEK293T cells.")
    A("")
    A("## 8. Limits that matter for a FLIM lifetime flag")
    A("")
    A("- Only eGFP, mNeonGreen and Venus have an IN PLANTA value (leaf cells, one-photon excitation). mStayGold is known from HeLa cells only; no source gives it in planta or under multiphoton excitation.")
    A("- The green proteins overlap (eGFP 2.44 - 2.7, mStayGold 2.79, mNeonGreen 2.88 - 3.05 ns): lifetime separates them from open-centre chlorophyll (0.2 - 0.3 ns) but not from each other.")
    A("- For mScarlet3-S2, rhodamine B hexyl ester and FM4-64 no reference lifetime exists; a lifetime match cannot be assessed against the literature for these labels ('not assessed').")
    A("- Values quoted from an abstract, an accepted manuscript or a review carry confidence 'medium' or 'low' in the tables.")
    A("")
    A("## 9. Documents identified but not retrievable (not cited, no value taken)")
    A("")
    A("| DOI | work | reason |")
    A("|---|---|---|")
    for d, w, why in NOT_RETRIEVED:
        A(f"| {d} | {w} | {why} |")
    A("")
    A("Supplementary tables that hold further values but were not retrieved: Shaner 2013 Supplementary Table 3 (mNeonGreen lifetime), Gadella 2023 Extended Data Table 1 (lifetimes and maxima of red proteins; an image in the accepted manuscript), Ando 2023 Supplementary Figures 10-11.")
    A("")
    A("## 10. Consulted sources without a usable value")
    A("")
    for d, s in SOURCES.items():
        if not s["register"]:
            A(f"- {d} ({s['author']}): {s['purpose']}.")
    if all(s["register"] for s in SOURCES.values()):
        A("- none listed (only sources that gave a value are kept in this version)")
    A("")
    with open(os.path.join(out, "REFERENCES_NOTES.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lmproc.qc references", allow_abbrev=False, description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--snapshot-from", default=None)
    ap.add_argument("--refresh-open-sources", action="store_true")
    ap.add_argument("--offline", action="store_true", help="accepted for compatibility: offline is the default")
    ap.add_argument("--online", action="store_true", help="verify DOIs and download BibTeX through Crossref (network)")
    ap.add_argument("--allow-unverified", action="store_true")
    a = ap.parse_args(argv)
    if a.offline and a.online:
        ap.error("--offline and --online exclude each other")
    if a.refresh_open_sources and not a.online:
        ap.error("--refresh-open-sources needs --online")
    a.offline = not a.online

    out = a.out
    from lmproc.qc.guards import refuse_inside_repository
    refuse_inside_repository({"--out": out})       # write outside the repository; copy finished tables in by hand
    # the time of the run; with --identical-bytes the manifest alone holds it (since 1.4.1)
    stamp = None if _prov.identical_bytes() else _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")
    cache = os.path.join(out, "_source_cache")
    os.makedirs(out, exist_ok=True)
    session = None
    if not a.offline:
        import requests
        session = requests.Session()
    if a.snapshot_from:
        snapshot(a.snapshot_from, cache)
    if a.refresh_open_sources and session is not None:
        refresh_open_sources(cache, session)

    # ---- anchor verification -------------------------------------------------------
    arows = check_anchors(LIFETIMES, cache, "lifetime") + check_anchors(SPECTRA, cache, "spectrum")
    write_csv(os.path.join(out, "anchor_verification.csv"), ["kind", "record", "fluorophore", "doi", "anchor", "found"], arows)
    bad = [r for r in arows if r["found"] not in ("yes", "n/a")]
    unv_l = {r["record"] for r in bad if r["kind"] == "lifetime"}
    unv_s = {r["record"] for r in bad if r["kind"] == "spectrum"}
    if bad and not a.allow_unverified:
        for r in bad:
            print("ANCHOR NOT VERIFIED:", r["kind"], r["fluorophore"], r["doi"], r["anchor"], "->", r["found"])
        sys.exit("Stopping: evidence anchors missing (see anchor_verification.csv).")

    # ---- retrieval log ---------------------------------------------------------------
    rl = []
    for doi, s in SOURCES.items():
        p = os.path.join(cache, s["cache"])
        if os.path.exists(p):
            _prov.note_kept(p)                         # not fetched again
        rl.append(dict(doi=doi, first_author=s["author"], cache_file=s["cache"], route=s["route"], version=s["version"],
                       in_register="yes" if s["register"] else "no (consulted, no usable value)",
                       cache_chars=len(open(p, encoding="utf-8", errors="replace").read()) if os.path.exists(p) else 0,
                       cache_sha256=sha256(p) if os.path.exists(p) else "missing"))
    write_csv(os.path.join(out, "retrieval_log.csv"), ["doi", "first_author", "cache_file", "route", "version", "in_register", "cache_chars", "cache_sha256"], rl)

    # ---- Crossref: DOI verification + BibTeX -----------------------------------------
    ver, bib, bibkeys = [], [], {}
    if session is not None:
        for doi, s in SOURCES.items():
            v = crossref_verify(session, doi)
            ver.append(v)
            if s["register"] and v["resolves"] == "yes":
                b = crossref_bibtex(session, doi)
                if b:
                    bib.append(b)
                    m = re.match(r"@\w+\{([^,]+),", b)
                    bibkeys[doi] = m.group(1) if m else ""
            time.sleep(0.25)
        write_csv(os.path.join(out, "doi_verification.csv"), list(ver[0].keys()), ver)
        with open(os.path.join(out, "references.bib"), "w", encoding="utf-8") as fh:
            fh.write("% references.bib - reference lifetimes and spectra (lmproc.qc references)\n")
            fh.write("% Credit: " + CREDIT + "\n")
            fh.write("% Every entry below is the unedited BibTeX returned by the Crossref REST API\n")
            fh.write("% (https://api.crossref.org/works/<doi>/transform/application/x-bibtex); no entry was typed by hand.\n")
            fh.write("% Generated " + (stamp + " " if stamp else "") + "by python -m lmproc.qc references\n\n")
            fh.write("\n\n".join(bib) + "\n")
    else:
        vp = os.path.join(out, "doi_verification.csv")
        if os.path.exists(vp):
            ver = [v for v in csv.DictReader(open(vp, encoding="utf-8-sig")) if v["doi"] in SOURCES]   # cited sources only
        # offline: keep the existing references.bib and recover its keys (DOI -> BibTeX key)
        bp = os.path.join(out, "references.bib")
        if os.path.exists(bp):
            for entry in re.split(r"\n\s*\n", open(bp, encoding="utf-8").read()):
                mk = re.match(r"\s*@\w+\{([^,]+),", entry)
                md = re.search(r"DOI=\{([^}]+)\}", entry)
                if mk and md:
                    bibkeys[md.group(1).lower()] = mk.group(1)
                    bib.append(entry.strip())
            bibkeys = {d: bibkeys.get(d.lower(), "") for d in SOURCES}
            # rewrite the file with the entries of the cited sources only (unedited Crossref text, in SOURCES order)
            keep = {d.lower() for d, s in SOURCES.items() if s["register"]}
            ent = {re.search(r"DOI=\{([^}]+)\}", e).group(1).lower(): e for e in bib}
            bib = [ent[d.lower()] for d in SOURCES if d.lower() in keep and d.lower() in ent]
            with open(bp, "w", encoding="utf-8") as fh:
                fh.write("% references.bib - reference lifetimes and spectra (lmproc.qc references)\n")
                fh.write("% Credit: " + CREDIT + "\n")
                fh.write("% Every entry below is the unedited BibTeX returned by the Crossref REST API\n")
                fh.write("% (https://api.crossref.org/works/<doi>/transform/application/x-bibtex); no entry was typed by hand.\n")
                fh.write("% Entries kept offline from the last online run (cited sources only).\n\n")
                fh.write("\n\n".join(bib) + "\n")

    # ---- tables ----------------------------------------------------------------------
    fp_rows = lifetime_rows("fp", unv_l)
    au_rows = lifetime_rows("auto", unv_l)
    sp_rows = [{"fluorophore": r["fluorophore"], "ex_max_nm": r["ex"], "em_max_nm": r["em"], "two_photon_ex_max_nm": r["tp"],
                "doi": r["doi"], "source_location": r["loc"], "confidence": "unverified" if i in unv_s else r["confidence"],
                "note": r["note"], "source_version": SOURCES[r["doi"]]["version"]} for i, r in enumerate(SPECTRA)]
    write_csv(os.path.join(out, "reference_lifetimes.csv"), LIFE_COLS, fp_rows)
    write_csv(os.path.join(out, "autofluorescence_lifetimes.csv"), LIFE_COLS, au_rows)
    write_csv(os.path.join(out, "reference_spectra.csv"), SPEC_COLS, sp_rows)
    for name, cols, rows in (("reference_lifetimes.csv", LIFE_COLS, fp_rows), ("autofluorescence_lifetimes.csv", LIFE_COLS, au_rows),
                             ("reference_spectra.csv", SPEC_COLS, sp_rows)):
        with open(os.path.join(out, name + ".meta.json"), "w", encoding="utf-8") as fh:
            json.dump({"file": name, "credit": CREDIT, "generated": stamp, "generator": "python -m lmproc.qc references",
                       "n_rows": len(rows), "encoding": "utf-8 with BOM, comma separated, header in row 1",
                       "columns": {c: COL_DOC[c] for c in cols},
                       "rule": "every value is traceable to the DOI and location in the same row; 'not found' means no value could be retrieved and verified in the retrieval session recorded in retrieval_log.csv; nothing is filled from memory"},
                      fh, indent=1, ensure_ascii=False)

    # ---- software versions (read from the running environment) --------------------------
    sw = [{"package": "python", "version": platform.python_version(), "used_by_this_step": True, "purpose": "interpreter of the lmproc environment"}]
    for pkg, used, purpose in PACKAGES:
        try:
            v = _im.version(pkg)
        except _im.PackageNotFoundError:
            v = "not installed"
        sw.append({"package": pkg, "version": v, "used_by_this_step": used, "purpose": purpose})

    # ---- register additions ----------------------------------------------------------------
    vmap = {v["doi"]: v for v in ver}
    used_l = {r["doi"] for r in LIFETIMES if r["doi"]}
    used_s = {r["doi"] for r in SPECTRA}
    cites = []
    for doi, s in SOURCES.items():
        if not s["register"]:
            continue
        v = vmap.get(doi, {})
        cites.append({"doi": doi, "bibkey": bibkeys.get(doi, ""), "first_author": v.get("crossref_first_author", s["author"]),
                      "year": v.get("crossref_year", ""), "title": v.get("crossref_title", s["title"]),
                      "container": v.get("crossref_container", ""), "purpose": s["purpose"],
                      "used_in": [t for t, ok in (("reference_lifetimes.csv / autofluorescence_lifetimes.csv", doi in used_l), ("reference_spectra.csv", doi in used_s)) if ok],
                      "version_read": s["version"], "retrieval_route": s["route"],
                      "crossref_verified": v.get("resolves") == "yes" and v.get("author_match") == "yes" and v.get("title_match") == "yes"})
    reg = {"credit": CREDIT, "generated": stamp, "generator": "python -m lmproc.qc references",
           "scope": "lmproc.qc - reference lifetimes and spectra",
           "integration": "Written to --out only. To be merged into a citation and software register by the user.",
           "bibtex_source": "Crossref REST API transform endpoint only (no DataCite DOI occurred in this set)",
           "citations": cites,
           "consulted_without_usable_value": [{"doi": d, "first_author": s["author"], "note": s["purpose"]} for d, s in SOURCES.items() if not s["register"]],
           "software_environment": "conda environment 'lmproc'", "software": sw}
    with open(os.path.join(out, "register_additions.json"), "w", encoding="utf-8") as fh:
        json.dump(reg, fh, indent=1, ensure_ascii=False)

    # ---- summary for the notes / console -----------------------------------------------------
    summary = {}
    for rows in (fp_rows, au_rows):
        for r in rows:
            f = r["fluorophore"]
            summary.setdefault(f, {"low": r["tau_low_ns"], "high": r["tau_high_ns"], "n": r["n_values_in_span"], "dois": set()})
            if r["tau_ns"] not in ("", NOT_FOUND) and r["doi"]:
                summary[f]["dois"].add(r["doi"])
    with open(os.path.join(out, "lifetime_summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"credit": CREDIT, "generated": stamp,
                   "summary": {f: {"tau_low_ns": s["low"] or NOT_FOUND, "tau_high_ns": s["high"] or NOT_FOUND,
                                   "n_values": s["n"], "dois": sorted(s["dois"])} for f, s in summary.items()}},
                  fh, indent=1, ensure_ascii=False)
    write_notes(out, summary, ver, arows, stamp, sw, (len(fp_rows), len(au_rows), len(sp_rows)))
    print("rows: reference_lifetimes", len(fp_rows), "| autofluorescence_lifetimes", len(au_rows), "| reference_spectra", len(sp_rows))
    print("anchors checked", len([r for r in arows if r["found"] != "n/a"]), "| not verified", len(bad))
    print("sources", len(SOURCES), "| in register", len(cites), "| bib entries", len(bib))
    if ver:
        print("Crossref: resolves", sum(v["resolves"] == "yes" for v in ver), "/", len(ver),
              "| author match", sum(v["author_match"] == "yes" for v in ver), "| title match", sum(v["title_match"] == "yes" for v in ver))
    for f, s in summary.items():
        print(f"  {f[:70]:70s} {s['low'] or NOT_FOUND} - {s['high'] or NOT_FOUND} ns (n={s['n']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
