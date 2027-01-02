# Instruments, vendor software and file formats

What the readers of ImProc expect from each instrument family, its acquisition software and the files it writes.
The code was written and tested against files from the instrument models named below; other models of the same
vendor software usually write the same formats, but this is not guaranteed. Per-acquisition settings (objective,
laser power, dwell time, pixel or voxel size) always come from each file's own metadata, never from this page or
from a default. An unconfirmed item is marked `TODO`; at present there is none.

## 1. Electron microscopy

### Zeiss Crossbeam 350 FIB-SEM (SmartSEM, SmartFIB, Atlas 5)

**Voxel size is a per-run property.** FIB-SEM volumes are commonly acquired at 4–5 nm isotropic but can be coarser
(up to about 8 nm). The code reads it from the data or requires it as an explicit parameter. It never defaults.

**Volumes (read by vEmProc, `emproc/vem/`).** Atlas 5 writes one image per slice (TIFF) plus run metadata; aligned
volumes are often exchanged as MRC (`.mrc`), optionally with a depth-resampling sidecar. Segmentation done in
Dragonfly is stored in `.ORSSession` session files. vEmProc reads the aligned MRC volume, its sidecar and the session file, not the
single slice images.

**Single SEM micrographs (SmartSEM TIFF; read by SEmProc, `emproc/sem/`).** SmartSEM stores its metadata in the
private TIFF tag 34118 (`CZ_SEM`): a numeric header, then about 800 `label = value unit` parameters (latin-1 text).
Use `AP_IMAGE_PIXEL_SIZE` for the pixel size of the stored image; `AP_PIXEL_SIZE` refers to a 1024-pixel raster
(it is 2x or 6x the image pixel size on 2048- or 6144-pixel frames). `Width`/`Height` give the field of view. Values
are printed to 4 significant figures (relative rounding up to 5 x 10^-4). When the data zone is switched on it is drawn
over the bottom rows of the stored frame (the image is not extended): a light panel between dark frame lines that are
one row thick per 1024 columns. Micrographs taken with a cryo stage carry the cryo-stage parameters (fitted, set and
actual temperature) in the same tag. Bio-Formats 8.0.0 (LEOReader) was seen to report twice the pixel size for some
2048-pixel SmartSEM frames; SEmProc does not use Bio-Formats to read these files.

### Hitachi SU8700 FE-SEM (Hitachi SEM software)

**Formats (read by SEmProc).** Each image (TIFF; since 1.5 also BMP and JPEG) has a sidecar text
file of the same stem, UTF-16 with a byte-order mark, starting `[SemImageFile]`, about 85 `Key=Value` lines. Parse it
line by line and split at the first `=`. `PixelSize` is in nm, `MicronMarker` is the scale-bar length in nm, `FOV`
is the field width with its unit, `Vacuum` is the chamber pressure without a unit (Pa assumed; empty in high vacuum).
The software can save an annotated image and an unenhanced `_raw` twin; both carry the information bar, a
semi-transparent darkening of the bottom rows with white text and a tick scale bar. The software version is read from each sidecar (key `SemVersion`);
no particular version is assumed.

### Dragonfly (Comet Technologies)

Segmentation, deep-learning model training and 3D quantification. Sessions are saved as `.ORSSession` files, which
vEmProc reads without Dragonfly (format notes: [emproc/vem/SESSION_FORMAT.md](emproc/vem/SESSION_FORMAT.md)).
Dragonfly's Python macro interface runs inside Dragonfly only; the export macro used by vEmProc is in
`macros/emproc/`. Versions whose session containers were read: see [emproc/vem/HANDOVER.md](emproc/vem/HANDOVER.md).

## 2. Light microscopy

### Evident IXplore SpinSR (spinning-disk confocal, super-resolution; cellSens)

The Yokogawa CSU-W1 scan head of this system has two disks, a 50 µm pinhole disk (confocal) and SoRa
(super-resolution). They are different optical configurations: record which one was used for every image, and
compare images only within one configuration. **Formats (read by LmProc):** cellSens files (`.vsi` with `.ets` pixel
data, or `.oir`); cellSens deconvolution and projection outputs are recognised by their file-name suffixes (see the
configuration template). Check each acquisition's export.

### Leica Stellaris 8 DIVE (confocal and multiphoton, FLIM; LAS X)

FLIM on this platform is done with FALCON / TauSense; which modules are available depends on the installation.
A lifetime result reports photons per pixel, the decay model and number of components, the instrument response and
the goodness of fit. **Formats (read by LmProc):** LAS X project files (`.lif`, with `.lifext` where present). The
excitation lines active in each acquisition are read from its own LAS X settings. The lifetime step of `lmproc.qc`
(`flim-flags`) and its instrument constants are written for this model only.

### Other light-microscopy formats

LmProc also reads, through Bio-Formats: Olympus FluoView `.oif` with its `.oif.files` companion folder, `.oib` and `.oir`; Zeiss
`.czi` and `.lsm`; Nikon `.nd2`; and Imaris `.ims`. Files of other formats are not converted, also when Bio-Formats can read them
(`.lof`, `.dv`, `.zvi`, `.svs` and others); `catalog` names them.
