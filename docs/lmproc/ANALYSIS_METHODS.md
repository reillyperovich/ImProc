# lmproc step `analyse`: intensity and spectral analysis methods

Modules: `lmproc/analysis.py` (intensity), `lmproc/spectral.py` (detection windows, emission profile),
`lmproc/combine.py` (one combined PDF per micrograph). FLIM products come from `lmproc/flim.py`, called through
`flim.analyse_lif_flim`; their methods are in [FLIM_METHODS.md](FLIM_METHODS.md). Parameters:
`config/lmproc/blocks/analysis.yaml`; every value used is copied into each JSON sidecar. Where this text and a module
header disagree, the code is authoritative.

## 1. Running

Run from the repository root (the folder that contains `lmproc/`), or set `PYTHONPATH` to it.

```
conda activate lmproc
python -m lmproc --config <run config> --steps analyse            # after convert (and render)
python -m lmproc --config <run config> --steps analyse --match "<regex>" --limit 3 --force
python -m lmproc --config <run config> --steps analyse --combine  # only rebuild the combined PDFs
python -m unittest discover -s tests/lmproc                        # synthetic ground-truth tests
```

`analyse` reads `<work_dir>/catalog_series.csv` and takes the series with `action == convert` (after `--match`,
`--match-base` and `--limit`). A series without a verified OME-TIFF (no OME-TIFF, no `conversion.json`, or `status`
other than `ok`) is skipped, and the reason is written to `<work_dir>/reports/analysis_skipped.csv`. A series is not
analysed again when its `<base>__analysis.json` records status `ok` for the same OME-TIFF size in bytes and the same
digest of the plane SHA-256 list recorded at conversion, and, since 1.4.0, the same pixel size (in Y and Z only for an
image with more than one row or Z plane) and channel names, for an image of a `.lif` the same SHA-256 of that file (the laser lines,
the decays and the maps of LAS X are read from it), and when every file that it lists is there. An image is also analysed
again when its image panels have another display range than `render` uses now (changed percentiles or display groups; since
1.4.1), and an image with FLIM figures when its PTU export was put into its folder or replaced since (since 1.5.0).
`run.log` says why it is analysed again, and `--force` analyses it in any case. Another changed setting under
`analysis:` or `render:` is no such reason: the figures and tables keep the setting that they were made with, and since 1.4.1
one `WARNING` in `run.log` names these series and settings. The files of the earlier analysis are first moved to
`<folder>/_superseded/<UTC time>__<name>`, also those that are not made again (since 1.4.0; nothing is deleted or
overwritten).

Output location (`analysis.output_root`): `null` writes into each session folder of `output_root`
(`<output_root>/<session folder>/analysis/`); a path writes the same layout under that path, for trial runs that must
not write next to the converted data. The command line refuses a path inside the repository.

## 2. Outputs

Per converted series `<base>`, in `<session folder>/analysis/`:

| File | Content |
|---|---|
| `<base>__chNN_intensity.{pdf,png,csv,json}` | MIP panel (linear greyscale, calibrated scale bar) and histogram of the raw counts of all voxels, one per channel |
| `<base>__intensity_stats.csv` | one row per channel and population (`all_voxels`, `mip`): n, minimum, maximum, mean, median, SD, percentiles, saturation value and fraction, background, Otsu threshold and mask statistics. Colour-camera (RGB) images: one row per colour sample, `all_voxels` only, without background and Otsu columns. Since 1.5 a mosaic with places that no tile covers has the column `pixels_in_no_tile_per_plane`, a `WARNING` and a row in `analysis_skipped.csv`: the statistics count these places, so do not compare the means with those of other images (known issue 562). With `second_decoder.enabled: false` such places are not known, and nothing says so |
| `<base>__z_profile.*` | z-stacks only: mean and 99th percentile of each plane against z (µm) |
| `<base>__t_profile.*` | time series only: mean of each time point against time (s); bleaching ratio last/first, raw and, where the camera offset is stated, background-subtracted. Not for a `.lif` whose wavelengths, or a `.czi` whose phases (axis H), are stored as time points (since 1.4.1; listed in `analysis_skipped.csv`) |
| `<base>__rgb_histogram.*` | colour-camera (RGB) images: R, G and B histograms only |
| `<base>__spectral_windows.*` | excitation lines and detection windows recorded in the vendor metadata (section 4) |
| `<base>__emission_profile.*` | background-subtracted mean of each fluorescence channel at its detection-band centre (section 5) |
| `<base>__analysis.json` | status (`ok`; `partial` when the spectral or FLIM part raised an error; `FAILED` when the analysis of the series ended with an error, since 1.4.0), errors, inputs, outputs, skipped items, parameters, versions; also the resume marker (only `ok` is resumed, and only while every file that it lists is there) and, since 1.4.0, the rows of the series in the tables below (`index`, `skipped`, `spectral_missing`) |
| `../analysis_ALL/<base>__analysis_ALL.pdf` | cover page and every analysis PDF of the series, copied page by page, with bookmarks (section 6) |

In `<work_dir>/reports/`: `analysis_index.csv` (columns `series`, `file`, `kind`, `channel`, `scale_bar_um`, `notes`,
`out_folder`; every image panel has a bar length or the reason it has none), `analysis_skipped.csv` (`series`, `kind`,
`channel`, `reason`, `out_folder`) and `spectral_missing.csv` (`series`, `source`, `channel`, `field`, `reason`,
`out_folder`). A series is its output folder and its base name (`out_folder` since 1.4.0). Rows of series that the current
run was not asked for are kept. Those of a series that is analysed already are taken from its `<base>__analysis.json`, so
a run that was stopped leaves none out (since 1.4.0). A record of 1.3.1 or earlier has no such rows: they are taken from the
table, and the series is analysed again when a figure has no row there or one with another scale bar.

Every figure is written as a vector PDF and a 300-dpi PNG, with the Okabe and Ito colour-blind-safe palette (the
saturation line uses the orange-red alarm hue `#D55E00`, never a data colour in that panel), units on every axis,
`Author = Reilly Perovich, ORCID 0009-0002-2767-9060` in the PDF and PNG metadata, a CSV of every plotted value (not for the figures of the LAS X maps, whose statistics are in
`<base>__flim_lasx_mapstats.csv`) and a JSON sidecar. The sidecar records the inputs (OME-TIFF path and size, digest of the conversion plane SHA-256 list,
SHA-256 of the source files, `sha256('<source path>::<series>')`), every parameter, the software versions and
`git_tree_lmproc` (the git tree id of the `lmproc/` folder).

## 3. Intensity analysis

**Data.** Analyses are run on the verified lossless OME-TIFFs: a file without the size and the SHA-256 of its conversion
record is not analysed (since 1.4.0). Planes are read with tifffile, independently of
Bio-Formats.

**Populations.** `all_voxels` = every pixel of every plane of the channel (all Z and T) at full resolution. `mip` =
the per-channel maximum-intensity projection (MIP) at full resolution: over Z and T for time series and over Z for
stacks (`intensity.projection: z_and_t`), or over Z at the first time point (`z_t0`). It is always computed from the OME-TIFF.
Only the image panel is drawn from `meta/<base>.proj.npz` written by `convert` (the same projection the PNGs were
rendered from, block-averaged for very large images), or from the OME-TIFF when that file is absent. Pixels of
floating-point data without a finite number (NaN, infinite) are left out, and `n_pixels` counts the others;
`otsu_mask_fraction` alone is a fraction of all pixels of the MIP.

**Histograms and percentiles.** Integer data of at most 16 bits are counted in an exact histogram with one bin per
grey value (offset for signed types). Wider integer types and floating-point data keep every value. Percentiles are
exact, numpy method `inverted_cdf`: the smallest value v with CDF(v) ≥ p. The table lists the percentiles
`intensity.table_percentiles` (0.1, 1, 5, 25, 50, 75, 95, 99, 99.9, 99.99); the histogram figure marks
`intensity.percentiles` (1, 50, 99, 99.99). For plotting only, integer histograms are summed into equal integer-width
bins so that at most `intensity.histogram_max_bins` (1024) bins are drawn; the CSV holds the drawn bins. The width is the smallest
whole number that is enough: 1 while the values of the channel span at most 1024 grey values. For wider bins the figure gives counts
divided by the width (voxels per grey value), and the label of the axis names the width; a higher `histogram_max_bins` gives narrower
bins. Up to 1.4.0 the bins of such images grew in width with the grey value (the figure said "log-spaced bins"); figures with them
are named in `run.log` and made again with `--force`. Floating-point data use `intensity.float_bins` (256) bins for the histogram and the Otsu threshold.

**Saturation.** Saturation value = 2^b − 1, with b the OME `SignificantBits` when it is present and smaller than the
storage bit depth, otherwise the maximum of the storage type. Floating-point data have no saturation value, and the columns of saturated voxels are empty. Saturated
fraction = fraction of voxels at or above the saturation value. For `.lif`, `.czi`, `.vsi` and `.nd2` files, b is the number of bits that the
file states (`Resolution`, `ComponentBitCount`, `Camera Actual Bit Depth` and `uiBpcSignificant`), because Bio-Formats gives 16 for
12-bit and 14-bit values of the first three, and of a TIFF file with the ending `.nd2` (known issue 100; since 1.4.0). The same holds, since
after 1.4.2, for an `.ims` that Imaris made from a `.lif` (`Resolution`) and for the reference image of an `.oif` or `.oib`
(`ValidBitCounts`; known issue 592). When Bio-Formats gives 16 bits and the image holds a higher value than the
stated bits allow, as some images do that LAS X computed, or when its channels have different bits, the maximum of the storage type is used. The column `saturation_rule` says which rule was used.

**Background.** One rule per detector class (`intensity.background`):

| Detector class | Assigned when | Background |
|---|---|---|
| `photon_counting` | Leica `ChannelType` = `PhotonCounting` | constant 0 (no offset in counting mode) |
| `integrating` | Leica `ChannelType` = `PhotonIntegration` (PMT, analogue integration) | 1st percentile of the channel MIP |
| `camera` | source `.vsi`, `.nd2` or `.czi`, channel role not RGB (sCMOS camera offset), unless the file states a laser scanning microscope or a detector such as a PMT (since 1.5, known issue 671) | 1st percentile of the channel MIP |
| `unknown` | any other channel | 1st percentile of the channel MIP |

The 1st percentile of the MIP (`mip_p1`) is reported for every channel, whatever the rule. For deconvolved images
this percentile is an intensity floor, not a camera offset. They get it also when `method: constant` is set for the camera (since 1.5, known issue 614).

**Planes that are not in the file.** Bio-Formats gives zeros for planes that were never recorded. Since 1.5 they are left out of every mean, percentile, histogram, profile and
ratio, with a `WARNING`, a row in `analysis_skipped.csv` and the column `planes_not_in_the_file` of `<base>__intensity_stats.csv` (known issue 613). `convert` notes which planes they are, with the second decoder on.

**Foreground mask.** Otsu (1979) threshold on the channel MIP, maximising the between-class variance on the exact
integer histogram (256 bins for floating-point data); mask = MIP > threshold. Reported: threshold, number of mask
pixels, mean of the MIP in the mask, and `mean above background` = mean(MIP[mask]) − background. A mask smaller than
`intensity.otsu_min_mask_fraction` (0.001, i.e. 0.1 %) of the MIP pixels is flagged (`otsu_flag` in
`intensity_stats.csv`, note in `analysis_index.csv`): a few very bright outliers (for example sCMOS hot pixels) can
capture the threshold. Flagged statistics are reported, not hidden. An image of one value has no mask, and the flag says so
(since 1.4.1).

**Z and T profiles.** Z-stacks: mean and the `intensity.z_profile_percentile` (99th) percentile of each plane at the
first time point, against z = plane index × `PhysicalSizeZ`. Time series: mean over all planes of each time point
against the OME `Plane DeltaT` of its first plane (the one that was recorded first), or, in a file without `DeltaT`, against time
point index × `TimeIncrement` (the label of the axis says which); bleaching ratio = last mean / first mean, raw and
background-subtracted. The raw ratio holds the offset of the camera and lies nearer to 1 than the bleaching. The background-subtracted one is given only
where the offset is stated, that is for photon counting (0) and for a detector class with `method: constant` in `intensity.background`, for example
`camera: {method: constant, value: 100}` with the mean of a picture taken with the shutter closed; otherwise its column is empty and the notes say why. Up to 1.4.2 it was
calculated with the 1st percentile of the maximum projection, which lies above the offset (known issue 394). The times of an `.oir` are those that the microscope wrote into the frames (since 1.4.1). Up to 1.4.1 a `.vsi` has no times ([KNOWN_ISSUES.md](../../KNOWN_ISSUES.md), 106).
Bio-Formats counts the phases of a `.czi` (axis H, for example of structured illumination) as time points; such an image
has no T profile and no bleaching ratio (since 1.4.1).

**Channels that are not intensities.** Channels whose type is listed in `intensity.skip_channel_types`
(`MeanArrivalTime`: Leica mean arrival time, unit s) are not analysed here; they are listed in `analysis_skipped.csv`
and left to the FLIM analysis.

**Display.** No non-linear adjustment is applied. MIP panels use the same linear display range as the PNG renders of
`render` (`render.fl_percentiles` 1 / 99.99 for fluorescence and unrecognised channels, `render.tl_percentiles`
0.5 / 99.5 for transmitted light; here with linear interpolation between values, not `inverted_cdf`) of the same
projection, in greyscale. The panel of a member of a display group (`render.display_groups`) has the range of the group, like its PNG, and names the group (since 1.4.1; before, it always had its own
percentiles); when `render` makes no PNG of this member on that range, the panel says that it has its own range. For the figure only, panels are block-averaged
(mean of f × f pixels, f integer, recorded) to at most `figure_panel_max_px` (1024) pixels on the long side (f is
never larger than the short side, so the panel of an image of very few rows can be longer). The scale
bar uses the OME pixel size × the render binning factor × f (`lmproc/scalebar.py`); an image without a calibration has
no bar and is listed with the reason.

## 4. Detection windows

Excitation and detection settings are read from vendor metadata only and are never assumed.

**Leica LAS X (`.lif`, read with liffile, XML only).** The image is the LAS X element whose path equals the
Bio-Formats series name, compared without leading and trailing spaces of each path component (k-th occurrence for
repeated names, as matched by `catalog`, column `lif_entry`, which counts the tiles of a tile scan; the same
resolver, `lmproc.naming.resolve_image`, is used by the lifetime track). An image or occurrence that does not exist
is never replaced by another image of the same name: the series gets rows of kind `spectral_windows` and
`emission_profile` in `analysis_skipped.csv` (and `flim` for the lifetime track) whose reason names the image, the
occurrence and how many images of that name the file holds. For each channel:

| Item | Source in the LIF XML |
|---|---|
| detector, dye, channel type, gating, sequential-setting index s | the image's own `ChannelDescription` k: `DetectorName`, `DyeName`, `ChannelType` (`PhotonCounting`, `PhotonIntegration`, `MeanArrivalTime`), `DigitalGatingMode`, `SequentialSettingIndex` |
| hardware setting | `HardwareSetting/ATLConfocalSettingDefinition` (master); for sequential acquisitions with more than one sequence, the s-th `LDM_Block_Sequential_List` definition for lasers and detectors |
| detector properties | `DetectorList/Detector[@Name = DetectorName]`: `Type`, `ScanType` (`Internal` = descanned HyD, `RLD` = non-descanned, `TLD` = transmitted), `Gain`, `AcquisitionModeName`, channel number |
| detection band | `MultiBand[@Channel = Detector@Channel]` in `Spectro` (internal detectors) or `Spectro_RLD` (non-descanned 4Tune detectors): `LeftWorld` to `RightWorld`, nm |
| excitation | `AotfList/Aotf/LaserLineSetting` with `IntensityDev` > `spectral.laser_min_intensity_percent` (0 %), per sequence |

A wavelength scan has no detection band (since 1.5; known issue 565): the window is another one at each step, and the setting holds one of them.

LAS X stores the band settings only in the master setting. In an acquisition with more than one sequential setting, the
master band is therefore used for every sequence, also the first, and flagged `band_confidence = master_setting_only`.
Most files of LAS X 3 and older, and a few images of LAS X 4, have no `DetectorName` and no `SequentialSettingIndex` beside a channel: s is then the sequence of the k-th active detector
(`lmproc/lif_channels.py`, with the conditions of [WORKFLOW.md](WORKFLOW.md), section 3.2, step 1), and detector and band are listed
as missing. When the file does not show the sequence, no laser line is given and the reason is listed (since 1.4.0; known issue
102: earlier versions gave each channel the laser lines of the first sequence). Laser lines outside
the wavelength axis `spectral.axis_nm` (350–800 nm), such as multiphoton lines, are listed in the figure as text and
not drawn.

**Evident cellSens (`.vsi`; `<base>.original_metadata.json`).** cellSens stores the light-path element names under
`Microscope Objective Name #k`: the objective first, then one group per channel; the remaining elements are split
equally into SizeC groups. A band-pass name `B<centre>/<width>` (`spectral.cellsens_band_regex`) gives the band
centre ± width/2; dichroic names match `spectral.cellsens_dichroic_regex`. A band is accepted only when exactly one
distinct band-pass of the channel's group contains that channel's OME `EmissionWavelength` (after the correction made
by `convert`, see [WORKFLOW.md](WORKFLOW.md), section 3.2); it is then marked `band_confidence = inferred_validated`,
otherwise it is listed as missing. cellSens does not record laser lines; they are listed as missing (an OME
`ExcitationWavelength` is used if present). Exposure per channel = OME `Plane ExposureTime`; that of a `.czi` is the
time that the file records for the channel (since 1.4.1), and empty when Bio-Formats gives none for it. That of an `.nd2` is the time that the file records for the channel, too (known issue 451).

**Zeiss `.czi`.** ZEN writes the best wavelength of the dye into `ExcitationWavelength` (353 nm for DAPI, whatever the light was). Since 1.5
the lines are those of the light that the file states for each channel: the lasers in `LightSourceSettings`, or `IlluminationWavelength` of a lamp with
several colours; the column `laser` says which. When the file states neither, no line is drawn, and `spectral_missing.csv` gives the reason. The
value of `ExcitationWavelength` is in the column `vendor_excitation_nm` (known issue 475). Bands are listed as missing, as for the other formats.

**Olympus `.oir`.** Since 1.5 the lines are all lasers that the file names for the channel and that were on (known issues 560 and 615); the bands of a wavelength scan have those of their one channel; up to 1.4.2 it was
the lower edge of the detection band.

**Other formats.** OME `ExcitationWavelength` (line) and `EmissionWavelength` (a single value without band edges, so
the band is listed as missing).

Every absent value is listed in `<work_dir>/reports/spectral_missing.csv`.

## 5. Coarse emission profile

Lambda-scan (spectral-axis) images are not handled. The emission profile is therefore not an emission spectrum: it is
the background-subtracted mean intensity of each fluorescence channel plotted at the centre of its detection band.

Channels: role FL with an accepted band; at least `spectral.min_channels_for_profile` (2) such channels. Common mask:
Otsu threshold (256 bins) on S = Σ_c (MIP_c − background_c), mask = S > threshold. Per channel: mean ± SD of
(MIP_c − background_c) over the mask pixels, n = number of mask pixels; plotted at the band centre with a horizontal
error bar of half the band width; one panel raw, one normalised to the largest mean. Channels that differ in detector,
detector type, detector mode, gain, exposure time, excitation setting or acquisition sequence are flagged
`not directly comparable` in the figure and the CSV, and the differing settings are recorded. When these are equal,
but the file does not state the excitation, or neither gain nor exposure time, for one of the channels, the profile is
marked `not known whether directly comparable` (since 1.5.0).

## 6. Combined PDF per micrograph

After every `analyse` run (or alone, with `--steps analyse --combine`), every individual analysis PDF of one series
is also collected into `<session folder>/analysis_ALL/<base>__analysis_ALL.pdf` (folder name: `combined_dir`, default
`analysis_ALL`, a sibling of `tif/`, `png/`, `meta/` and `analysis/`). The individual files are not changed.

* Page 1 is a cover: item name, source path and series, instrument, sample annotation (`construct` column),
  organism (display text from `naming.organism_names`, else the code from the folder name), pixel size, acquisition
  date, lmproc code ids (git tree of the figures and of the combine step, and the commit when `code_commits` names
  it), credit, and a table of contents with page numbers. Since 1.4.0 these are the values of the catalogue
  and of the conversion record, no longer those of `worked_up_images.csv`, which `report` writes after this step.
* The figure pages follow, copied with pypdf as page objects (not re-rendered), in the order intensity → spectral →
  LAS X FLIM maps → own decay-curve fits → phasor → fast FLIM → other, alphabetically by file name within a group,
  with one bookmark per source figure.
* Inputs are the top-level `<base>__*.pdf` files of `analysis/` whose longest matching item base is `<base>` (so
  `X__DECON__*.pdf` never lands in item `X`); combined PDFs and `_superseded/` are never inputs. A figure of a kind that
  `analyse` makes and that `<base>__analysis.json` does not list is of an earlier analysis: it is left out and named in the
  column `detail` (since 1.4.0). A PDF of any other kind, `<base>__<your name>.pdf`, is an input. (Do not
  name files of your own `<base>__<name>__flim_summary.json`: beside such a file, a file `<base>__<name>__flim_…`
  with a name that `analyse` uses, such as `flim_fits.csv`, counts as one of a FLIM image of the series.)
* An item is skipped (`up-to-date`) when its combined PDF is newer than every input, the input list is unchanged and, since 1.4.0,
  the cover page would say the same of the image (output folder, series, instrument, organism, construct, date, pixel size; the PDF
  records them in its metadata as `/LmprocCover`), unless `--force`. The path of the source file and the versions on the cover are those of
  the time when the PDF was made. A combined PDF that is rebuilt is moved to `analysis_ALL/_superseded/` first; the new file is
  written under a temporary name and renamed.
* Check: the new file is opened under its temporary name, and its page count must equal the sum of the input page
  counts + 1 before it replaces the combined PDF; on a mismatch the earlier combined PDF is kept. Unreadable or
  locked inputs, a page mismatch or a write failure give a non-ok status with the reason and exit code 1; an item
  with an unreadable input gets no new combined PDF. A series whose `conversion.json` or `__analysis.json` records a
  status other than `ok`, or whose figures were made from other planes, or with another pixel size or other channel names,
  than those of the present conversion, or from another state of the `.lif` (`ANALYSIS_OF_ANOTHER_CONVERSION`, since 1.4.0), or can be those of a changed OME-TIFF that
  `convert` has made again since (`ANALYSIS_OF_A_CHANGED_FILE`, since 1.4.0), or are of a source file whose
  bits or laser lines 1.3.1 or earlier did not read, or of a `.lif` whose decays it fitted
  (`ANALYSIS_OF_AN_EARLIER_READING`, since 1.4.0), or whose image panels are in false colours
  (`ANALYSIS_PANEL_IN_FALSE_COLOURS`) or have another display range than `render` uses now, or whose figures are to be
  made again for another reason that `detail` gives (`ANALYSIS_DRAWN_OTHERWISE`; both since 1.4.1), or of which a listed file is gone
  (`ANALYSIS_FILES_MISSING`, since 1.4.0), or which has figures and no
  `__analysis.json` because the analysis was stopped (`NOT_ANALYSED`, since 1.4.0), or figures and no `conversion.json`
  because `convert` was stopped (`NOT_CONVERTED`, since 1.4.0), is not combined (status `not-verified`). When the conversion
  or the analysis failed, an earlier combined PDF is moved to `analysis_ALL/_superseded/` (since 1.4.0). Rows:
  `<work_dir>/reports/qa_combined_pdfs.csv`.

## 7. Methods text (template for a manuscript)

Replace the bracketed parts with the values of the run (`<work_dir>/run_config.used.yaml`, the JSON sidecars).

**Intensity analysis.** Analyses were run on the verified lossless OME-TIFFs with lmproc [version, git tree id],
reading planes with tifffile independently of Bio-Formats. For each channel, an exact histogram of all voxels (all
z-planes and time points, full resolution; one bin per grey value for integer data of up to 16 bits) gave n, minimum,
maximum, mean, SD and percentiles (inverted empirical CDF). The saturation value was 2^b − 1, with b the recorded bit
depth (the bits stated by the Leica, Zeiss, cellSens or Nikon file, else OME SignificantBits) or the storage type; the saturated
fraction is the fraction of voxels at or above it.
Per-channel maximum-intensity projections (MIP) over z (and t for time series) were computed at full resolution. The
background was estimated as the 1st percentile of the MIP for camera, analogue-integration and unclassified channels
and taken as 0 for photon-counting channels; the 1st percentile of the MIP is reported for every channel. A foreground
mask was obtained by Otsu thresholding of the MIP (exact integer histogram; mask = MIP > threshold), and the mean
above background within the mask is reported with the number of mask pixels. For z-stacks, the mean and 99th
percentile were computed per plane at the first time point and plotted against z = plane index × PhysicalSizeZ; for
time series, the mean over all planes of each time point was plotted against the OME Plane DeltaT of its first plane
(or, without DeltaT, against time point index × TimeIncrement), and the bleaching ratio is the last/first mean (raw,
and background-subtracted where a constant background was set). Mean-arrival-time channels (unit s) are not intensities and were left to the FLIM analysis. No non-linear adjustment was applied: MIP panels use the same
linear display range as the PNG renders (1st/99.99th percentile for fluorescence, 0.5th/99.5th for transmitted light;
members of a display group: the range of the group), are block-averaged (integer factor, recorded) only to fit the figure, and carry a scale bar computed from the OME
physical pixel size; images without a calibration have no bar and are listed with the reason.

**Detection windows.** Excitation and detection settings were read from vendor metadata only. For Leica LAS X files
(liffile, XML), each channel's detector, dye, channel type and sequential-setting index were taken from the image's own
ChannelDescription (where it names no sequence, as in most files of LAS X 3 and older, the sequence from the order of the
active detectors); the detector (type, scan type, gain and acquisition mode) from the hardware setting; the
detection band from the MultiBand entry with the detector's channel number (`Spectro` for internal, `Spectro_RLD` for
non-descanned detectors); laser lines with an AOTF intensity above 0 %. LAS X stores band settings only in the master
setting, so the bands of acquisitions with more than one sequential setting are flagged `master_setting_only`. For
Evident cellSens files, the emission band-pass was inferred from the light-path element names (`B<centre>/<width>`) of the channel's group and
accepted only if exactly one band-pass of the group contained the channel's recorded emission wavelength; laser
wavelengths are not recorded by cellSens and are listed as missing. For Zeiss `.czi` files, the excitation is the wavelength of the light source that the
file states for the channel, not the best wavelength of the dye.

**Coarse emission profile.** For acquisitions with at least two fluorescence channels of known band, a common mask
was obtained by Otsu thresholding (256 bins) of the sum over channels of (MIP − background); the mean ± SD of
(MIP − background) over the mask pixels is plotted at each band centre, with the band as a horizontal bar, raw and
normalised to the largest channel. Channels that differ in detector, detector type, detector mode, gain, exposure
time, excitation setting or acquisition sequence are flagged as not directly comparable, and profiles for which the
file does not state the excitation, or neither gain nor exposure time, as not known to be comparable. These profiles are not
emission spectra.

## 8. Known limitations

- Otsu on a MIP can be captured by a few very bright outliers (for example sCMOS hot pixels), giving a mask of a few
  pixels. Such masks (below `otsu_min_mask_fraction` of the pixels) are flagged, not hidden.
- MIP-based statistics are biased upwards relative to single planes (the maximum of noise); they are labelled as MIP
  statistics. `all_voxels` statistics are not. The background is a percentile of the MIP too, so the background-subtracted
  bleaching ratio of a weak signal can be far from the true one: do not quote it ([KNOWN_ISSUES.md](../../KNOWN_ISSUES.md), 394).
- cellSens laser and lamp intensity values are recorded raw (a list in the sidecar), because their mapping to channels
  is not documented in the metadata.
- liffile can resolve the `parent_image` of a child element to a differently-cased image of the same name. The FLIM
  hook therefore decides nesting on the XML element tree itself (exact, case-sensitive).
- PNG renders and MIP panels are auto-scaled per image, except those of a display group; brightness is not comparable between
  images outside a group. Quantify on the OME-TIFF or on the tables.

## References

- Otsu N (1979) A threshold selection method from gray-level histograms. IEEE Trans Syst Man Cybern 9:62–66.
  doi:10.1109/TSMC.1979.4310076
- Okabe M, Ito K (2008) Color Universal Design (CUD): how to make figures and presentations that are friendly to
  colorblind people. J*FLY. https://jfly.uni-koeln.de/color/
- Linkert M et al. (2010) Metadata matters: access to image data in the real world. J Cell Biol 189:777–782.
  doi:10.1083/jcb.201004104

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
