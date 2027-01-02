# Third-party software and material

ImProc's own code is licensed under the Apache License, Version 2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)).
This file lists the software ImProc depends on and the licence each component is under. It is information, not legal
advice. The dependency licences are not part of ImProc's licence and do not change it.

**What ImProc distributes.** The repository and its release archives hold only ImProc's own source code,
documentation, configuration templates, synthetic test fixtures and figures, plus the reference tables described in
section 4. No third-party library, binary, Java archive (`.jar`), font, icon or dataset is bundled or vendored. A scan
of the source tree for copyright lines, licence statements and "adapted / copied / ported from" notes found none
belonging to another party. Every dependency below is downloaded and installed by the user, from conda-forge
or PyPI, through `environment-lmproc.yml` or `environment-emproc.yml`, and Bio-Formats from its own release page, by the
command `python -m lmproc.tools.get_bioformats`. Each comes under its own licence.

## How each licence was verified (2026-12-06; for the environments with Python 3.12, 2026-12-25)

| Code | Source of the licence statement |
|---|---|
| **P** | Python core metadata (`License-Expression`, `License`, classifiers) and the licence file in the installed distribution's `.dist-info`. Read in the test environments, whose versions match the pins in `environment-*.yml`: Python 3.11.18, Windows 64-bit, on 2026-12-06, and for the packages of section 5b and those that are new since then Python 3.12.16, Linux x86-64, on 2026-12-25. |
| **C** | The `license` field of the conda package's own `info/index.json`, for the exact `name=version=build` recorded in `environment-*.lock.txt`. Read from conda.anaconda.org. |
| **Y** | PyPI JSON API for the exact version (`https://pypi.org/pypi/<name>/<version>/json`). |
| **X** | Inspection of the package contents. The files are named in the entry. |

Where P and C give different identifiers for the same licence, both are shown. A component whose licence could not be
established from these sources is marked **not verified**.

## 1. Components that need care

### 1a. Bio-Formats (OME): GPL, not distributed, installed separately

* **What it is.** Bio-Formats 9.0.0 is the Java library that reads vendor light-microscopy formats (Leica `.lif`,
  Evident/Olympus cellSens `.vsi`/`.ets`, and others) and supplies the OME-XML model. ImProc uses the file
  `bioformats_package.jar` of its release page, <https://github.com/ome/bioformats/releases/tag/v9.0.0> (52,385,751 bytes,
  SHA-256 `3bcb9913d433d1afe7c5b4954ab709d2f323f2f605982d30987d017e73a6e4fb`). Up to ImProc 1.4.2 it was the file of the
  conda package bftools 8.0.0 (bioconda).
* **Licence: GPL-2.0-or-later.** Verified as follows. (X) `bioformats_package.jar` (jar manifest Implementation-Version
  9.0.0, build 8683f316a394f145f567bf7078de9f5c6309c894) bundles the GPL `formats-gpl` component. The readers ImProc relies on
  (`loci.formats.in.LIFReader`, `loci.formats.in.CellSensReader`) are in it, and the jar's `plugins.config` carries
  the header "either version 2 of the License, or (at your option) any later version" of the GNU GPL. The OME
  component documentation states that everything in `formats-gpl` is GPL-licensed and that `bioformats_package.jar`
  is a bundle of `formats-gpl` with its optional dependencies. The bundle also contains BSD-2-Clause (`ome-xml`,
  `ome-common`, `ome-codecs`), Apache-2.0, LGPL-2.1-or-later (`ome-mdbtools`) and GPL-2.0-or-later (`metakit`)
  components, per the Maven POMs inside the jar; 15 of the 41 POMs there name no licence.
* **Not bundled, not redistributed.** ImProc contains no Bio-Formats code and no jar. The user fetches the file with
  `python -m lmproc.tools.get_bioformats`, which downloads it from the release page of the Open Microscopy Environment, checks
  its SHA-256 and puts it into the user's environment. `lmproc/bf.py` locates
  the jar at run time (environment variable `LMPROC_BF_JAR`, else a fixed place in the environment whose Python
  runs). It calls Bio-Formats in-process through JPype (`lmproc/bf.py`, `lmproc/convert.py`, `lmproc/cli.py`; the
  `java.*`, `loci.*` and `ome.*` imports in those files are JPype views of the Java classes, not Python packages).
* **Which features need it.**
  * The light-microscopy pipeline command `python -m lmproc` needs it. Every run starts the Java virtual machine
    with Bio-Formats (`lmproc/cli.py`) and records the Bio-Formats version. Bio-Formats is used directly by the
    steps `catalog` (opens and classifies every vendor file) and `convert` (decodes every plane and writes the
    OME-XML through Bio-Formats' OMEXMLService). `render`, `analyse` and `report` do not call Bio-Formats
    themselves, but as currently written they run only through that same command.
  * The tool `python -m lmproc.tools.crosscheck_lif` needs it.
  * Not needed by: `lmproc.qc` (all 14 quality-control steps), `lmproc.tools.qa_full_run`, `emproc.vem`,
    `emproc.sem`, or the Dragonfly macro. The emproc environment does not contain Bio-Formats. One emproc test
    (`tests/emproc/sem/test_sem_ometiff.py`) optionally cross-reads output with Bio-Formats' `showinf` and is
    skipped unless `EMPROC_SEM_SHOWINF` is set. Of the lmproc tests that need Java or Bio-Formats, a part skips and others fail when these are
    absent.
  * In short: Bio-Formats is an optional, separately installed dependency of ImProc as a whole, but a required one
    for the lmproc pipeline.

### 1b. Dragonfly export macro: ORSModel and PyQt6 belong to the Dragonfly application

`macros/emproc/dragonfly_export_session.py` is a macro that runs **inside** the commercial application Dragonfly
(Comet Technologies). It imports `ORSModel` (Dragonfly's object model) and `PyQt6` (`QFileDialog`, used only to ask
for an output folder when `OUTPUT_DIR` is empty). Both are supplied by the user's own Dragonfly installation and
are loaded from Dragonfly's bundled Python. ImProc ships only the macro's source code: no Dragonfly, ORSModel, Qt or
PyQt6 file. Neither library is in either ImProc environment, and no ImProc module outside the macro imports them.
The tests replace them with a stand-in object model.

* **ORSModel:** part of Dragonfly, used under the user's own Dragonfly licence agreement. **Licence not verified
  here** (the terms are not available from public package metadata).
* **PyQt6:** (Y) PyPI declares `GPL-3.0-only` for PyQt6 6.12.1; Riverbank also sells commercial PyQt licences.
  Which licence covers the PyQt6 copy bundled in Dragonfly is **not verified here**: it is set by Dragonfly's
  vendor, and its version is not known here.

### 1c. openjdk and jpype1: required by lmproc, not distributed

Both are pinned in `environment-lmproc.yml` and installed by conda from conda-forge. ImProc redistributes neither.

* **openjdk 17.0.18** (conda-forge `h56f2b75_18`, Azul Zulu build): (C) `GPL-2.0-or-later WITH
  Classpath-exception-2.0`. (X) the package's `Library/lib/jvm/legal/java.base/LICENSE` contains GPL v2 and the
  "CLASSPATH" EXCEPTION TO THE GPL, with `ASSEMBLY_EXCEPTION` and `ADDITIONAL_LICENSE_INFO` alongside. It provides the
  Java virtual machine that JPype starts in-process.
* **jpype1 1.7.1**, the Python-Java bridge: Apache-2.0 (P, C). Its LICENSE is the standard Apache 2.0 text.

## 2. Direct dependencies (imported by ImProc code)

| Package | Version (lmproc / emproc) | Used for | Licence | Verified |
|---|---|---|---|---|
| Python | 3.12.16 / 3.12.16 | interpreter | Python-2.0 (C; PSF licence) | C |
| numpy | 2.4.6 / 2.4.6 | arrays, every arm | BSD-3-Clause (C); `BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0` for the wheel with its bundled parts (P) | P, C |
| pandas | 3.1.0 / 3.1.1 | tables, every arm | BSD-3-Clause | P, C |
| scipy | 1.17.1 / 1.17.1 | fitting, filters, labelling | BSD-3-Clause (C; P: BSD licence text). The Windows wheel's LICENSE also lists bundled runtime libraries, e.g. libgfortran under GPL-3.0-or-later WITH GCC-exception-3.1. | P, C |
| tifffile | 2026.12.12 / 2026.3.3 | TIFF / OME-TIFF reading and writing | BSD-3-Clause | P, C |
| imagecodecs | 2026.11.11 / - | compression codecs for tifffile | BSD-3-Clause; the wheel carries the licences of its bundled codec libraries in `imagecodecs/licenses/` | P, C |
| pillow | 13.0.0 / - | PNG output, scale bars, contact sheets | MIT-CMU (P) / HPND (C), the same historical-permission licence family | P, C |
| PyYAML | 6.0.3 / 6.0.3 | configuration files | MIT | P, C |
| matplotlib | 3.11.2 / 3.11.2 (`matplotlib-base`) | figures; in the emproc environment only for the figure scripts in `docs/` | Matplotlib licence (PSF-based): PSF-2.0 (C) | P, C |
| liffile | 2026.12.12 / - | second decoder of Leica `.lif` sources (no code in common with Bio-Formats) | BSD-3-Clause | P |
| nd2 | 0.12.1 / - | second decoder of Nikon `.nd2` sources (no code in common with Bio-Formats; since 1.2.0) | BSD-3-Clause (P: `BSD 3-Clause License`, licence file in dist-info) | P (Linux) |
| h5py | 3.16.0 / - | second decoder of Imaris `.ims` sources (no HDF5 code in common with Bio-Formats; since 1.4.0) | BSD-3-Clause; the wheel holds the HDF5 library (2.0.0) and libaec, and the licences of HDF5 and of the code that h5py took over in `licenses/` of its dist-info | P (Linux) |
| czifile | 2026.12.12 / - | second decoder of Zeiss `.czi` sources (no code in common with Bio-Formats; JPEG and JPEG XR are decoded with the same libraries by both; after 1.4.2) | BSD-3-Clause | P (Linux) |
| oiffile | 2026.10.15 / - | second decoder of Olympus `.oib` and `.oif` sources (no code in common with Bio-Formats; after 1.4.2) | BSD-3-Clause | P (Linux) |
| hdf5plugin | 7.1.0 / - | compression filters that HDF5 itself lacks, for Imaris `.ims` sources that are compressed with LZ4 | MIT for its own code; each filter library that it bundles keeps its own licence (`doc/information.rst` of its source) | P (Linux) |
| oirfile | 2026.12.16 / - | reader of Olympus/Evident `.oir` files, used by a test only, which compares ImProc's own reader with it (no code in common with Bio-Formats; after 1.4.2) | BSD-3-Clause | P (Linux) |
| zarr | 3.1.6 / - | tiled read-back of OME-TIFF in `convert` | MIT | P |
| phasorpy | 0.7 / - | FLIM phasor analysis | MIT | P |
| pypdf | 7.1.0 / - | combined PDF per micrograph | BSD-3-Clause (P metadata; LICENSE text is a three-clause BSD with "The name of the author may not be used") | P |
| requests | 2.34.2 / - | only `python -m lmproc.qc references --online` | Apache-2.0 (its own NOTICE file is part of its distribution) | P |
| tzdata (Python package) | 2026.6 / - | IANA time zones for `zoneinfo` on Windows | Apache-2.0 (P); the conda `tzdata` package (IANA database) is public domain (C) | P, C |
| jpype1 | 1.7.1 / - | in-process Java bridge to Bio-Formats | Apache-2.0 | P, C |
| zstandard | - / 0.25.0 | Dragonfly session container decoding | BSD-3-Clause | P, C |
| scikit-image | 0.26.0 / 0.25.2 | lmproc: one test (Otsu cross-check); emproc: `morpho`, `mesh` | BSD-3-Clause (C; P: BSD licence text) | P, C |
| xarray | 2026.9.0 / - | required by phasorpy (not imported by ImProc) | Apache-2.0 | P |
| scikit-learn | 1.9.1 / - | required by phasorpy (not imported by ImProc) | BSD-3-Clause | P |
| ptufile | not pinned | optional: PicoQuant PTU FLIM exports (`lmproc/flim.py`) | BSD-3-Clause (Y, latest 2026.11.18; not installed in the tested environment) | Y |
| Bio-Formats, openjdk | see section 1 | | | |

## 3. Vendor software and file formats

ImProc reads files written by vendor software: Leica LAS X, Evident cellSens, Nikon NIS-Elements, Zeiss SmartSEM,
Hitachi SU-series SEM software and Dragonfly. It contains no code, library or documentation from those vendors. The
format knowledge in the readers comes from the files themselves, from the open readers listed above, and from the
sources cited in the documentation. Vendor and product names are used only to identify formats and instruments, and
remain the trademarks of their owners.

## 4. Published data (`lmproc/qc/references/`)

The reference tables (`reference_lifetimes.csv`, `autofluorescence_lifetimes.csv`, `reference_spectra.csv`) hold
numeric values (lifetimes, spectral maxima) reported in peer-reviewed publications. Each value carries its DOI and the
location in the source. `supporting_statement` columns are short paraphrases (at most 25 words, no quotation marks),
not quotations. `references.bib` holds bibliographic metadata obtained from the Crossref REST API, without abstracts.
No publisher text, figure or table is reproduced.

## 5. Transitive packages of the recorded environments

The complete package sets of the environments in which the tests were last run are in `environment-lmproc.lock.txt`
and `environment-emproc.lock.txt`. Most of these are installed only because a direct dependency needs them (codec and
graphics libraries, Qt for matplotlib's interactive backend, the BLAS/LAPACK runtime). ImProc does not import them and
does not redistribute them. Their licences, as declared by each package (C for conda entries; P, or Y where the
tested venv had a different version, for pip entries), are listed in the tables below. Points worth knowing:

* Copyleft, dynamically linked libraries, all LGPL or dual-licensed: cairo (LGPL-2.1-only OR MPL-1.1), freetype
  (GPL-2.0-only OR FTL), fribidi, glib and libintl (LGPL-2.1-or-later), graphite2 (LGPL-2.0-or-later), libiconv
  (LGPL-2.1-only), and Qt 6 / PySide6 (LGPL-3.0-only; shiboken6 LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only).
  They are installed as dependencies of other packages (the graphics stack of Pillow, matplotlib and Qt). ImProc
  does not import or call them directly.
* Proprietary but freely redistributable runtimes: Intel MKL (`LicenseRef-IntelSimplifiedSoftwareOct2022`), the
  BLAS/LAPACK provider in both recorded environments (`libblas` build `12_h8455456_mkl`), and the Microsoft Visual C++ runtime
  and Universal CRT. Users who prefer an open BLAS can pin `libblas=*=*openblas` when creating the environment.
* Fonts installed in the environments by conda: DejaVu Sans Mono (BSD-3-Clause as declared by the conda package),
  Inconsolata and Source Code Pro (OFL-1.1), Ubuntu font (Ubuntu-font-1.0). The repository contains no font file.


### 5a. Conda packages (both Windows lock files; licence from the `license` field of each package in the channel's index)

| Package | Version | Build | Environment | Licence (declared) | Channel |
|---|---|---|---|---|---|
| _libavif_api | 1.4.2 | h11686cb_7 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| _python_abi3_support | 1.0 | hd8ed1ab_3 | lmproc | MIT | conda-forge/noarch |
| aom | 3.15.3 | pl5321h06fc181_0 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| blosc | 1.21.7 | hfbd7581_3 | lmproc | BSD-3-Clause | conda-forge/win-64 |
| blosc | 1.21.7 | h8d774de_2 | emproc | BSD-3-Clause | conda-forge/win-64 |
| brotli | 1.2.1 | hc8c2fe1_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| brotli-bin | 1.2.1 | hd477307_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| bzip2 | 1.0.8 | h0ad9c76_10 | lmproc, emproc | bzip2-1.0.6 | conda-forge/win-64 |
| c-blosc2 | 3.10.1 | h98241cb_0 | lmproc | BSD-3-Clause | conda-forge/win-64 |
| c-blosc2 | 3.7.0 | h1c6651c_0 | emproc | BSD-3-Clause | conda-forge/win-64 |
| ca-certificates | 2026.11.20 | h4c7d964_0 | lmproc, emproc | ISC | conda-forge/noarch |
| cairo | 1.18.6 | h3b62391_3 | lmproc, emproc | LGPL-2.1-only OR MPL-1.1 | conda-forge/win-64 |
| certifi | 2026.11.20 | pyhd8ed1ab_0 | lmproc | ISC | conda-forge/noarch |
| cffi | 2.1.1 | py312he06e257_4 | emproc | MIT | conda-forge/win-64 |
| charls | 2.4.5 | hac47afa_0 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| charset-normalizer | 3.5.3 | hdf863ae_0 | lmproc | MIT | conda-forge/win-64 |
| contourpy | 1.4.0 | py312hcdc3c8d_3 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| cpython | 3.12.16 | py312hd8ed1ab_0 | lmproc | Python-2.0 | conda-forge/noarch |
| cycler | 0.12.1 | pyhcf101f3_2 | lmproc, emproc | BSD-3-Clause | conda-forge/noarch |
| double-conversion | 3.4.0 | h5461014_1 | lmproc | BSD-3-Clause | conda-forge/win-64 |
| font-ttf-dejavu-sans-mono | 2.37 | hc364b38_1 | lmproc, emproc | BSD-3-Clause | conda-forge/noarch |
| font-ttf-inconsolata | 3.000 | hc364b38_1 | lmproc, emproc | OFL-1.1 | conda-forge/noarch |
| font-ttf-source-code-pro | 2.038 | hc364b38_1 | lmproc, emproc | OFL-1.1 | conda-forge/noarch |
| font-ttf-ubuntu | 0.83 | hc364b38_5 | lmproc, emproc | Ubuntu-font-1.0 | conda-forge/noarch |
| fontconfig | 2.18.4 | hbf4c354_0 | lmproc, emproc | MIT | conda-forge/win-64 |
| fonts-conda-ecosystem | 1 | hc364b38_1 | lmproc, emproc | BSD-3-Clause | conda-forge/noarch |
| fonts-conda-forge | 1 | hc364b38_1 | lmproc, emproc | BSD-3-Clause | conda-forge/noarch |
| fonttools | 4.69.1 | py312h86e620d_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| freetype | 2.15.0 | h8bda4ef_2 | lmproc, emproc | GPL-2.0-only OR FTL | conda-forge/win-64 |
| fribidi | 1.0.18 | hfd05255_0 | lmproc, emproc | LGPL-2.1-or-later | conda-forge/win-64 |
| giflib | 6.1.3 | h918f4b6_2 | lmproc, emproc | MIT | conda-forge/win-64 |
| graphite2 | 1.3.15 | h5112557_1 | lmproc, emproc | LGPL-2.0-or-later | conda-forge/win-64 |
| icu | 79.1 | h5112557_0 | lmproc, emproc | MIT | conda-forge/win-64 |
| idna | 3.22 | pyh5ded981_0 | lmproc | BSD-3-Clause | conda-forge/noarch |
| imagecodecs | 2026.11.11 | py312h7e6ae1a_7 | lmproc | BSD-3-Clause | conda-forge/win-64 |
| imagecodecs | 2026.11.11 | py312h3aa6d7c_3 | emproc | BSD-3-Clause | conda-forge/win-64 |
| imageio | 2.39.0 | pyh5ded981_0 | emproc | BSD-2-Clause | conda-forge/noarch |
| jpype1 | 1.7.1 | py312hbb81ca0_1 | lmproc | Apache-2.0 | conda-forge/win-64 |
| jxrlib | 1.1 | hcfcfb64_3 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| kiwisolver | 1.5.1 | py312hcdc3c8d_5 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| krb5 | 1.22.5 | pl5321hc8d586f_1 | lmproc | MIT | conda-forge/win-64 |
| lazy-loader | 0.6 | pyhd8ed1ab_0 | emproc | BSD-3-Clause | conda-forge/noarch |
| lcms2 | 2.20 | hf2c6c5f_0 | lmproc, emproc | MIT | conda-forge/win-64 |
| lerc | 4.3.0 | hd936e49_0 | lmproc, emproc | Apache-2.0 | conda-forge/win-64 |
| libaec | 1.1.8 | h78347af_1 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| libavif16 | 1.4.2 | h2664428_7 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| libblas | 3.11.0 | 12_h8455456_mkl | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| libbrotlicommon | 1.2.1 | hf02afa3_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| libbrotlidec | 1.2.1 | h84f9c24_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| libbrotlienc | 1.2.1 | he2a975b_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| libcblas | 3.11.0 | 12_h2a3cdd5_mkl | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| libclang13 | 23.1.7 | default_h552c0b6_0 | lmproc | Apache-2.0 WITH LLVM-exception | conda-forge/win-64 |
| libdav1d | 1.5.5 | h11686cb_0 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| libdav1d7 | 1.5.5 | h7a3f0e1_0 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| libdeflate | 1.26 | h1a1d4e4_0 | emproc | MIT | conda-forge/win-64 |
| libdeflate | 1.27 | h22eda64_0 | lmproc | MIT | conda-forge/win-64 |
| libexpat | 2.11.0 | h5461014_0 | lmproc, emproc | MIT | conda-forge/win-64 |
| libffi | 3.7.0 | h3d046cb_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| libfreetype | 2.15.0 | h11686cb_2 | lmproc, emproc | GPL-2.0-only OR FTL | conda-forge/win-64 |
| libfreetype6 | 2.15.0 | hb26be4d_2 | lmproc, emproc | GPL-2.0-only OR FTL | conda-forge/win-64 |
| libglib | 2.90.3 | h7c262e9_0 | lmproc, emproc | LGPL-2.1-or-later | conda-forge/win-64 |
| libharfbuzz | 15.2.0 | h9acc90c_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| libhwloc | 2.15.0 | default_hae90fe0_1001 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| libhwy | 1.4.0 | h2419aca_2 | lmproc, emproc | Apache-2.0 OR BSD-3-Clause | conda-forge/win-64 |
| libiconv | 1.18 | hc1393d2_3 | lmproc, emproc | LGPL-2.1-only | conda-forge/win-64 |
| libintl | 0.22.5 | h5728263_4 | lmproc, emproc | LGPL-2.1-or-later | conda-forge/win-64 |
| libjpeg-turbo | 3.2.2 | h7a3f0e1_2 | lmproc, emproc | IJG AND BSD-3-Clause AND Zlib | conda-forge/win-64 |
| libjxl | 0.13.0 | h932607e_0 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| liblapack | 3.11.0 | 12_hf9ab0e9_mkl | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| liblzma | 5.8.5 | h6590445_0 | lmproc, emproc | 0BSD | conda-forge/win-64 |
| libpng | 1.6.59 | hdc8cecf_0 | lmproc, emproc | zlib-acknowledgement | conda-forge/win-64 |
| libpython | 3.12.16 | hfb4101e_0_cpython | lmproc, emproc | Python-2.0 | conda-forge/win-64 |
| libraqm | 0.11.0 | haf93dea_1 | lmproc, emproc | MIT | conda-forge/win-64 |
| libsqlite | 3.55.0 | h6990d8e_100 | lmproc, emproc | blessing | conda-forge/win-64 |
| libtiff | 4.7.2 | h6a3b6d3_4 | lmproc | HPND | conda-forge/win-64 |
| libtiff | 4.7.2 | hef6d50c_2 | emproc | HPND | conda-forge/win-64 |
| libvulkan-loader | 1.4.370.0 | h18f690b_0 | lmproc | Apache-2.0 | conda-forge/win-64 |
| libwebp-base | 1.6.0 | h4d5522a_1 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| libwinpthread | 12.0.0.r688.g6b2176247.1 | h57928b3_0 | lmproc, emproc | MIT | conda-forge/win-64 |
| libxml2 | 2.15.4 | hf08daa0_2 | lmproc, emproc | MIT | conda-forge/win-64 |
| libxml2-16 | 2.15.4 | hff74698_2 | lmproc, emproc | MIT | conda-forge/win-64 |
| libxslt | 1.1.45 | ha5384fd_1 | lmproc | MIT | conda-forge/win-64 |
| libzlib | 1.3.2 | h6590445_4 | lmproc, emproc | Zlib | conda-forge/win-64 |
| libzopfli | 1.0.3 | h0e60522_0 | lmproc, emproc | Apache-2.0 | conda-forge/win-64 |
| llvm-openmp | 23.1.7 | ha52be66_0 | lmproc, emproc | Apache-2.0 WITH LLVM-exception | conda-forge/win-64 |
| lz4-c | 1.11.1 | h6a83c73_0 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| matplotlib | 3.11.2 | py312h2e8e312_2 | lmproc | PSF-2.0 | conda-forge/win-64 |
| matplotlib-base | 3.11.2 | py312h28e6989_2 | lmproc, emproc | PSF-2.0 | conda-forge/win-64 |
| mkl | 2026.3.0 | h5461014_544 | lmproc, emproc | LicenseRef-IntelSimplifiedSoftwareOct2022 | conda-forge/win-64 |
| munkres | 1.1.4 | pyhd8ed1ab_1 | lmproc, emproc | Apache-2.0 | conda-forge/noarch |
| networkx | 3.7 | pyhc364b38_0 | emproc | BSD-3-Clause | conda-forge/noarch |
| numpy | 2.4.6 | py312ha3f287d_0 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| openjdk | 17.0.18 | h56f2b75_18 | lmproc | GPL-2.0-or-later WITH Classpath-exception-2.0 | conda-forge/win-64 |
| openjpeg | 2.5.4 | h90fa87c_2 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| openjph | 0.33.0 | hf13a347_0 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| openssl | 3.6.5 | hf411b9b_0 | lmproc, emproc | Apache-2.0 | conda-forge/win-64 |
| packaging | 26.4 | pyhc364b38_0 | lmproc, emproc | Apache-2.0 | conda-forge/noarch |
| pandas | 3.1.0 | np2py312hea30aaf_0 | lmproc | BSD-3-Clause | conda-forge/win-64 |
| pandas | 3.1.1 | np2py312h41187b1_1 | emproc | BSD-3-Clause | conda-forge/win-64 |
| pcre2 | 10.49 | h8466c1e_0 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| pillow | 13.0.0 | py312h7bb5964_1 | lmproc, emproc | HPND | conda-forge/win-64 |
| pip | 26.3.1 | pyh8b19718_0 | lmproc, emproc | MIT | conda-forge/noarch |
| pixman | 0.46.4 | h5112557_3 | lmproc, emproc | MIT | conda-forge/win-64 |
| pycparser | 3.12 | pyh5ded981_1 | emproc | BSD-3-Clause | conda-forge/noarch |
| pyparsing | 3.3.4 | pyh5ded981_0 | lmproc, emproc | MIT | conda-forge/noarch |
| pyside6 | 6.12.1 | py312h23226f7_1 | lmproc | LGPL-3.0-only | conda-forge/win-64 |
| python | 3.12.16 | hb12b558_0_cpython | lmproc, emproc | Python-2.0 | conda-forge/win-64 |
| python-dateutil | 4.0.0 | pyh5ded981_0 | lmproc, emproc | Apache-2.0 | conda-forge/noarch |
| python-gil | 3.12.16 | hd8ed1ab_0 | lmproc | Python-2.0 | conda-forge/noarch |
| python-tzdata | 2026.6 | pyh5ded981_0 | lmproc, emproc | Apache-2.0 | conda-forge/noarch |
| python_abi | 3.12 | 9_cp312 | lmproc, emproc | BSD-3-Clause | conda-forge/noarch |
| pywavelets | 1.10.0 | py312he5662c2_1 | emproc | MIT | conda-forge/win-64 |
| pyyaml | 6.0.3 | py312h6fa65f5_4 | lmproc, emproc | MIT | conda-forge/win-64 |
| qhull | 2020.2 | h47c9fd8_6 | lmproc, emproc | LicenseRef-Qhull | conda-forge/win-64 |
| qt6-main | 6.12.1 | pl5321hd7eaefa_5 | lmproc | LGPL-3.0-only | conda-forge/win-64 |
| rav1e | 0.8.1 | h5012fac_2 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| requests | 2.34.2 | pyhcf101f3_0 | lmproc | Apache-2.0 | conda-forge/noarch |
| scikit-image | 0.25.2 | py312hc128f0a_2 | emproc | BSD-3-Clause | conda-forge/win-64 |
| scipy | 1.17.1 | py312h9b3c559_1 | emproc | BSD-3-Clause | conda-forge/win-64 |
| setuptools | 84.2.1 | pyhe730653_0 | lmproc, emproc | MIT | conda-forge/noarch |
| snappy | 1.3.1 | hc23be69_2 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| svt-av1 | 4.3.0 | hac47afa_0 | lmproc, emproc | BSD-2-Clause | conda-forge/win-64 |
| symlink-exe-runtime | 1.0 | h6590445_3 | lmproc | BSD-3-Clause | conda-forge/win-64 |
| tbb | 2023.2.0 | hdd624b6_0 | lmproc, emproc | Apache-2.0 | conda-forge/win-64 |
| tcm | 1.6.0 | hdd624b6_0 | lmproc, emproc | Apache-2.0 WITH LLVM-exception | conda-forge/win-64 |
| tifffile | 2026.12.12 | pyhc364b38_0 | lmproc | BSD-3-Clause | conda-forge/noarch |
| tifffile | 2026.3.3 | pyhd8ed1ab_0 | emproc | BSD-3-Clause | conda-forge/noarch |
| tk | 8.6.13 | h967ab96_4 | lmproc, emproc | TCL | conda-forge/win-64 |
| tornado | 6.6.2 | py312hf7cb1f0_0 | lmproc | Apache-2.0 | conda-forge/win-64 |
| tzdata | 2026e | h5d301ff_0 | lmproc, emproc | LicenseRef-Public-Domain | conda-forge/noarch |
| ucrt | 10.0.28000.0 | h57928b3_0 | lmproc, emproc | LicenseRef-MicrosoftWindowsSDK10 | conda-forge/win-64 |
| unicodedata2 | 18.0.0 | py312hcd56023_2 | lmproc, emproc | Apache-2.0 | conda-forge/win-64 |
| urllib3 | 2.8.1 | pyh5ded981_0 | lmproc | MIT | conda-forge/noarch |
| vc | 14.5 | h17caf24_46 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| vc14_runtime | 14.52.37029 | h0e191be_46 | lmproc, emproc | LicenseRef-MicrosoftVisualCpp2015-2022Runtime | conda-forge/win-64 |
| vcomp14 | 14.52.37029 | h54d7a3b_46 | lmproc, emproc | LicenseRef-MicrosoftVisualCpp2015-2022Runtime | conda-forge/win-64 |
| vs2015_runtime | 14.52.37029 | h17caf24_46 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| wheel | 0.48.0 | pyhd8ed1ab_0 | lmproc, emproc | MIT | conda-forge/noarch |
| yaml | 0.2.7 | h7a3f0e1_0 | lmproc, emproc | MIT | conda-forge/win-64 |
| zfp | 1.0.1 | h2f0f97f_6 | lmproc, emproc | BSD-3-Clause | conda-forge/win-64 |
| zlib | 1.3.2 | h6590445_4 | lmproc, emproc | Zlib | conda-forge/win-64 |
| zlib-ng | 2.3.3 | h0261ad2_1 | lmproc, emproc | Zlib | conda-forge/win-64 |
| zstandard | 0.25.0 | py312hf7cb1f0_6 | emproc | BSD-3-Clause | conda-forge/win-64 |
| zstd | 1.5.7 | h534d264_7 | emproc | BSD-3-Clause | conda-forge/win-64 |
| zstd | 1.6.0 | h49982e4_0 | lmproc | BSD-3-Clause | conda-forge/win-64 |

### 5b. Packages installed by pip in the lmproc environment (`# pip` section of the lock file)

Versions and licences as each package states them (P), read on 2026-12-25 with `importlib.metadata` in the Linux environment;
the Windows environment has the same packages and `colorama`.

| Package | Version | Licence |
|---|---|---|
| annotated-types | 0.8.0 | MIT |
| click | 8.5.1 | BSD-3-Clause |
| cloudpickle | 3.1.3 | BSD-3-Clause |
| colorama | 0.4.6 | BSD (classifier; licence text in dist-info); Windows only |
| czifile | 2026.12.12 | BSD-3-Clause |
| dask | 2026.11.0 | BSD-3-Clause (its `dask/array/NUMPY_LICENSE.txt`: NumPy's BSD-3-Clause, for code adapted from NumPy) |
| donfig | 0.8.1.post1 | MIT |
| fsspec | 2026.9.0 | BSD-3-Clause |
| google-crc32c | 1.9.1 | Apache-2.0 |
| h5py | 3.16.0 | BSD-3-Clause; the wheel holds the HDF5 library (2.0.0) and libaec with their licences |
| hdf5plugin | 7.1.0 | MIT for its own code (licence text in dist-info); the bundled filter libraries keep their own licences |
| ImageIO | 2.39.0 | BSD-2-Clause |
| joblib | 1.6.0 | BSD-3-Clause |
| lazy-loader | 0.6 | BSD-3-Clause |
| liffile | 2026.12.12 | BSD-3-Clause |
| locket | 1.0.0 | BSD-2-Clause |
| narwhals | 2.31.0 | MIT |
| nd2 | 0.12.1 | BSD-3-Clause |
| networkx | 3.7 | BSD-3-Clause |
| numcodecs | 0.18.0 | MIT |
| oiffile | 2026.10.15 | BSD-3-Clause |
| oirfile | 2026.12.16 | BSD-3-Clause |
| ome-types | 0.7.0 | MIT |
| partd | 1.4.2 | BSD (metadata; three-clause BSD licence text in dist-info) |
| phasorpy | 0.7 | MIT |
| platformdirs | 4.16.0 | MIT |
| pooch | 1.9.0 | BSD-3-Clause |
| pydantic | 2.14.4 | MIT |
| pydantic-extra-types | 2.11.1 | MIT |
| pydantic_core | 2.50.5 | MIT |
| pypdf | 7.1.0 | BSD-3-Clause |
| resource-backed-dask-array | 0.1.0 | BSD-3-Clause |
| scikit-image | 0.26.0 | BSD (classifier; licence text in dist-info) |
| scikit-learn | 1.9.1 | BSD-3-Clause |
| scipy | 1.17.1 | BSD (classifier; licence text in dist-info) |
| threadpoolctl | 3.8.0 | BSD-3-Clause |
| toolz | 1.2.0 | BSD-3-Clause |
| tqdm | 4.70.2 | MPL-2.0 AND MIT |
| typing-inspection | 0.4.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
| xarray | 2026.9.0 | Apache-2.0 |
| xsdata | 26.12 | MIT; its distribution also holds `THIRD_PARTY_LICENSES.md` and, for bundled XML schemas, `LICENSE.W3C` |
| zarr | 3.1.6 | MIT |

## 6. Re-checking this file

When a pin changes, re-read the licences of the affected packages with the same sources, P (`importlib.metadata`
in the environment), C (`info/index.json` of the exact build) and Y, and update the tables. Licence identifiers
are SPDX expressions as declared by each package. A declared licence is the package maintainer's statement and is
reproduced here as found.
