# Known issues

This file lists what is known not to work as documented, or not to be checked yet, in ImProc 1.5.0
(its changes are under "1.5.0" in [CHANGELOG.md](CHANGELOG.md)). It has these parts.
**Open in this release**: each entry states what happens, what the user sees, and what to do until it is fixed.
**Closed in this release**: one or two lines for each entry that this release fixes or decides, with a link to the
changelog. A line **Since 1.5.0** in an open entry says what this version does. The numbers never change and are never reused, so that a number
quoted elsewhere keeps pointing at the same issue.

Upgrading from 1.4.2 or earlier: [docs/UPGRADING.md](docs/UPGRADING.md) lists every change that alters the result, the
exit code or an output name of a run that worked in the earlier version, with what the user sees and what to do.

Report a problem that is not listed here at <https://github.com/reillyperovich/ImProc/issues>.

## Open in this release

### LmProc (light microscopy)

#### 1. Leica LAS X tile scans: tiles 2 to N have no channel metadata where their channel count differs

- Changed in 1.2.0: `catalog` matches the k-th series of a name to the LAS X image it belongs to, counting
  the tiles of each image. Tiles 2 to N inherit the channel descriptions of tile 1 of the same scan when the
  channel counts are equal, and their channel rule says so (`lif-tile(t of N; channel descriptions of tile 1)`).
  See [CHANGELOG.md](CHANGELOG.md).
- Still open: where tile 1 and the scan's descriptions have different channel counts, tiles 2 to N keep the
  1.1.0 behaviour: channel role `UNKNOWN` with rule `lif-xml-mismatch(0 descriptions vs C channels)` in
  `channel_table.csv`, no detector, dye or display colour, grey PNGs labelled `unnamed`. Tiles 2 to N carry no
  LIF identifier and take no part in the LIF duplicate detection. The change was checked on synthetic tile scans
  only; TODO: a real LAS X tile scan.
- Pixel data: not affected. Each tile is converted and verified plane by plane (SHA-256) like any other series.
- Until fixed: read channel identity for tiles 2 to N from the first tile of the same scan. Treat each tile as a
  separate image; ImProc does not stitch tiles.

#### 5. What the second reading of the pixel size cannot find

- Since 1.4.1 `convert` reads the pixel size of every `.lif`, `.czi`, `.nd2`, `.lsm`, `.oif`, `.oib`, `.oir`, `.ims` and `.vsi` image a second time, and compares it with that of
  Bio-Formats before the scale bar is drawn. For `.oif` and `.oib` both come from the same text, which Bio-Formats passes on; for the others the second reading does not use Bio-Formats. An
  image whose size could not be compared is named in a `WARNING` of `run.log`, and the tables and its PNGs say `NOT COMPARED` ([docs/UPGRADING.md](docs/UPGRADING.md), entry 78). Up to 1.4.0
  only `.lif`, `.ims` and in part `.vsi` were compared, nothing said so of the others, and wrong scale bars had the status `ok` (entries 127, 128, 132, 133, 146 and 147 below).
- Both readings take what the microscope wrote. A wrong calibration, a wrong objective in the settings of the microscope or a wrong adapter of the camera is in both, and no program can see it. Four public `.oib` files of two data
  sets state the size of another objective than the one in use, as other pictures of the same specimens show. Compare
  a scale bar once with a stage micrometer.
- An image for which the file gives no second value, or one that could not be read, is `NOT COMPARED`.
- An image with exactly 1 µm per pixel in X and Y is named in `run.log`, because programs also write this number when they know no size. It can be right, so it stays.
- `.lif`: the size is the length / (N − 1), in Bio-Formats and in the second reading. Ten merged mosaics in public files confirm it; in four others the length is that of N pixels, so that the
  size is 0.1 to 0.2 % too large.
- `.ims`: a smaller copy whose number of pixels is not that of the full image halved has no exact size. It is `NOT COMPARED`, with this reason, when the size is within 5 %, and is refused otherwise. No public file has one.
- LAS X analysis images (class `lasx_derived`, not converted by default) often state a length that is none, and most show a mismatch by a factor of 10 to 1,000.
- With `convert.on_pixel_size_mismatch: ome`, which keeps the size of Bio-Formats, sizes that are no length stay, too: the height of the rows of a line scan, which are times, without a word; and the size of a Leica snapshot or
  of an image with 72 dots per inch, with a bar and a `WARNING`. An image that this version made with this setting, or for which 1.4.0 had found the difference and kept the size, stays as it is, also after a change back to
  `refuse`, and for the height of a line scan no message says so. After such a change run `--steps catalog,convert --force` and then the other steps: this makes the images again, or refuses them ([docs/UPGRADING.md](docs/UPGRADING.md), entry 78). Outputs that were
  always made with the default, `refuse`, are not concerned.

#### 159. Leica `.lif` tile scans with a tile width that is no multiple of 4 pixels, or in colour stored red first, are refused

- Bio-Formats 8.0.0 and 9.0.0 give wrong pixels for them. ImProc 1.4.0 and earlier wrote these with the status `ok`; since 1.4.1 they fail (`FAILED_VERIFICATION`; [docs/UPGRADING.md](docs/UPGRADING.md), entry 99). The files that show it were made for the
  test: no tile scan of 623 public `.lif` files is of this kind.
- A single colour image that is stored red first fails too, in 1.4.0 as well, because its two decoders differ (Bio-Formats exchanges red and blue). One of the 623 files holds such an image.
- What to do: export the image from LAS X as TIFF; a tile scan can also be saved as single images.

#### 160. Leica `.lif` wavelength scans at several Z positions are refused when they are stored wavelength by wavelength

- The same: ImProc 1.4.0 and earlier wrote planes at the wrong Z position and wavelength; since 1.4.1 such an image fails, with Bio-Formats 9.0.0 too. Also seen in a file made for the test only.

#### 151. Olympus `.oif` and `.oib`, and Imaris `.ims`: the pixel size of some images has few digits

- FluoView writes the pixel size with three decimals, in µm, and cuts the rest. ImProc and Bio-Formats can only give what the file states, so the true pixel size can be up to
  0.001 µm larger, and the scale bar is too long by as much: at 60x, zoom 50 and 256 pixels the file states 0.016 µm for 0.0166 µm (3.6 %). In 190 of 198 images
  of 191 public files the difference is below 0.7 %, in 6 it is 1.0 %, in 2 it is 3.6 %, measured against 18 mm / √2 / magnification / zoom / pixels of the full frame,
  which gives the stated size, cut after three decimals, in all 198.
- Imaris writes the two ends of an image as places on the stage, each with six digits, so a small image far from the origin of the stage is known less well. In 1 of 19 public files, an image 27.2 µm wide from 25636.2 to 25663.4 µm, the
  true pixel size can be 0.4 % larger or smaller; in the 18 others it is below 0.06 % in X and Y but for one (0.2 % in Y).
- Some `.ims` name no unit for these ends (4 of 24 public files). Both readings then take micrometres, and nothing in the file can confirm it. `run.log` has a `WARNING` with the names.
- What you see: `pixel_size_x_note` in `conversion_log.csv` says by how many per cent the true size can be wrong, for an `.oif` or `.oib` below 0.1 µm and for an `.ims` from 0.05 %. For more than 1 %, `run.log` has a `WARNING` with the names.
- ImProc never calculates a pixel size from the objective: the scale bar follows the size that the file states. For a measurement in such an image, compare with the software of the microscope.

#### 7. Display details of Leica LAS X channels

- Detection band limits are printed as LAS X stores them (for example `600.000001`-`649.999999` nm), not rounded.
- The dye shown for a channel is the LAS X dye preset of the detector setting, which is not necessarily the
  stain in the sample. Check the stain against the laboratory record before using the label in a figure.
- Every series of a `.lif` carries the file-level LAS X metadata in its OME-XML. For a tile scan of many small
  tiles this is most of each OME-TIFF's size and of the conversion time.

#### 8. Author field of figures

- The PNG and PDF figures written by `analyse` (intensity, spectral, FLIM and the combined PDF) carry the name
  and ORCID of the tool's author in the metadata field `Author`, as `docs/lmproc/ANALYSIS_METHODS.md` describes.
  The field credits the software; it does not name the person who acquired or analysed the data. Set the author
  of a publication figure in the software used for the final layout.

#### 25. Nikon `.nd2`: Bio-Formats 8.0.0 decodes some 8-bit and 32-bit multichannel files wrongly, and `convert` refuses them

- A fault of Bio-Formats 8.0.0, the decoder that this release pins, and outside ImProc's control: ImProc cannot
  decode such a file correctly in its place. Fixed in Bio-Formats 8.3.0 (pull request 4309 of `ome/bioformats`).
  Found after the third release candidate, by comparing LmProc's OME-TIFFs with readers that share no code with
  Bio-Formats 8.0.0.
- What happens: the ND2 reader of Bio-Formats 8.0.0 takes the padding at the end of each row of uncompressed,
  interleaved multichannel planes to be one sample when the width and the channel count are both odd, and none
  otherwise; the file pads each row to a multiple of 4 bytes, which is how Bio-Formats reads it from 8.3.0. The two
  readings agree for 16-bit data and can differ for 8-bit and 32-bit data. Where they differ, the samples move
  between channels from row to row.
- What the user sees (since 1.2.0): `convert` decodes every `.nd2` series a second time with the `nd2` package and
  compares every plane (CHANGELOG.md, "Added"). Such a series is written as `tif/_failed/<base>.ome.tif` with status
  `FAILED_VERIFICATION`; `verification.second_decoder` has status `MISMATCH` and lists the planes with both
  digests; the run ends with exit code 1. 1.1.0 converted the same series with status `ok`.
- Found so far: in the public `.nd2` test files converted for 1.2.0, one series, of an 8-bit RGB file
  2,223 pixels wide with 44 Z planes, differed in every plane. In the tests of 1.4.1 one more: an 8-bit file with a single channel, 1,750 pixels wide (Zenodo
  17186598), whose rows Bio-Formats moves against each other by 2 pixels each; it is refused. In 1.2.0 every other series that the second decoder compared
  gave every plane unchanged; the series of one file were not compared, because `nd2` and Bio-Formats cut that file
  differently. Compared outside `convert`, whole file against whole file, that file
  holds the same planes in both readers, placed in other series and dimensions. Its images were wrong; since 1.4.1 they are refused (entry 176 below).
- Until fixed: no ImProc setting avoids it (`second_decoder.enabled: false` only hides it). Convert such a file with
  Bio-Formats 8.3.0 or later outside ImProc (for example `bfconvert`), or read it with the `nd2` package
  (`nd2.imread`). A newer Bio-Formats in the lmproc environment is planned for a later release. A `.nd2` series
  recorded as `not compared` rests on Bio-Formats 8.0.0 alone: take particular care with 8-bit and 32-bit
  multichannel ones, RGB included.
- **Since 1.5.0:** fixed. LmProc uses Bio-Formats 9.0.0, and all 132 planes of the file above are equal in both readers
  (UPGRADING, entry 61).

#### 26. Zeiss `.czi`: for some files Bio-Formats 8.0.0 builds OME-XML that the OME schema rejects, and `convert` refuses them

- A fault of Bio-Formats 8.0.0, outside ImProc's control. Fixed in Bio-Formats 8.3.0 (pull request 4331 of
  `ome/bioformats`).
- What happens: Bio-Formats 8.0.0 gives some dichroics of a `.czi` file an ID without the `Dichroic:` prefix that the
  OME schema requires. `convert` builds the OME-XML of the output with Bio-Formats, checks it against the OME schema
  with Bio-Formats' validator before writing, and does not verify a conversion whose OME-XML is not valid.
- What the user sees: `tif/_failed/<base>.ome.tif` with status `FAILED_VERIFICATION`,
  `verification.ome_xml_schema_valid: false` and exit code 1. The pixels are written and both read-backs find every
  plane unchanged; only the metadata is refused. In a set of 66 public `.czi` files it happens in 26 (35 of 101 images,
  27 of them from one data set).
- Until fixed: the planes of such a file in `tif/_failed/` are verified, but its OME-XML is not valid OME, and software
  that validates it may refuse the file. For a valid file, convert with Bio-Formats 8.3.0 or later outside ImProc.
- **Since 1.5.0:** fixed. LmProc uses Bio-Formats 9.0.0, and the OME-XML of both files is valid (UPGRADING, entry 61).

#### 27. Imaris `.ims`: Bio-Formats 8.0.0 cannot read some files

- Faults of Bio-Formats 8.0.0, outside ImProc's control. Two kinds are understood:
  - Datasets compressed with LZ4 (HDF5 filter 32004): `catalog` lists the file as `unreadable`, with
    `RuntimeException('Unknown filter type=32004')` or `IOException('... Invalid argument')`, and the run ends with exit
    code 1. Bio-Formats reads LZ4 from 8.1.0 (pull request 4249 of `ome/bioformats`), but do not use a newer release with ImProc 1.4.0
    or earlier for that: from 8.1.0 to 9.0.0 it can give planes of zeros for an `.ims`, without an error. With 1.4.0 and
    any release other than 8.0.0, an `.ims` series that the second decoder did not compare is `FAILED_VERIFICATION`, with exit code 1
    (UPGRADING, entry 73). An output that 1.3.1 or earlier made with such a release stays `ok` until it is converted again with
    `--force`; the `WARNING` of `convert` on `.ims` files counts it, but in 1.4.0 speaks of scale bars only. For a file in LZ4,
    `--force` with 1.4.0 changes nothing: 8.0.0 cannot open the file, `catalog` ends with exit code 1, no `WARNING` names the earlier output,
    and it stays `ok`. Do not use that output. Move its files out of the archive, or convert the file again with 1.5.0.
    `pip install hdf5plugin` in the lmproc environment lets the second decoder read LZ4.
  - A file that holds several datasets of different sizes: the Imaris reader of Bio-Formats takes the X, Y and Z
    sizes of the first series from any attribute named `X`, `Y` or `Z` in the file, the last one read winning, so
    the first series can be given a size larger than its stored data. Reading its first plane then fails
    (`InvalidRangeException`): `run.log` has a line `ERROR`, the tables say
    `FAILED_NOT_CONVERTED` with the error (up to 1.3.1 `NOT_RUN`; entry 73 below), no OME-TIFF is written for this series, and the run ends with
    exit code 1. The same code is in Bio-Formats 8.5.0 (read in the source, not run); no report of it was found upstream.
- Of 23 public `.ims`, 17 were converted. Three are of the first kind and one of the second. Two more are `unreadable`, with
  `Invalid argument` (not compressed with LZ4) and `Invalid C size: 0`; their cause was not looked for.
- A third fault concerns the smaller resolution levels of the image, which Bio-Formats lists as series of their own when
  they have fewer Z planes. For some files it gives them the pixel size of the full image. A fourth concerns the pixel
  size of the image itself: when a file holds several images, the last length that is read wins, and the unit of the
  length is not read. Since 1.4.0 `convert` finds both (entries 64 and 65 below).
- Until fixed: no ImProc setting avoids the first two. Read such a file with an HDF5 reader such as `h5py`, or export it
  from Imaris in another format.
- Since 1.4.0, `convert` decodes every `.ims` that Bio-Formats can open a second time with `h5py` (UPGRADING, entry
  41). That finds a wrong plane; it does not make the first two kinds of file readable. The size that Bio-Formats takes from a
  second dataset can also be smaller than the image, or larger without a read error. Up to 1.3.1 such a file could be
  converted with status `ok` and a part of the image missing, or with added pixels (tried on files built for the test; not
  seen in a real file). Since 1.4.0 the sizes are compared too, and such a series fails its verification.
- **Since 1.5.0:** fixed in part. With Bio-Formats 9.0.0, which ImProc installs now, the three files with LZ4 are read (entry 91 gives a limit), and the two
  others that were `unreadable` (UPGRADING, entry 60). The rule for another release holds now for every release but 9.0.0, 8.0.0 too,
  and the environment has `hdf5plugin`. `--force` makes an earlier output of zeros right for a file in LZ4 as well, but for the blocks of entry 91. The second kind is as it was: 9.0.0 takes the sizes in the same way, the first plane of
  the public file of this kind cannot be read, and its first series is failed. The third and fourth fault are in 9.0.0 too, and
  `convert` finds them as before. The third is in one of 24 public files: its two smaller levels get 0.143 µm, where 0.571 and 1.143 µm
  are right. Since 1.4.1 `convert` corrects the size of such a level (UPGRADING, entry 96).

#### 91. Imaris `.ims` compressed with LZ4: Bio-Formats cannot read every such file (after 1.4.2)

- Two faults of Bio-Formats 8.1.0 to 9.0.0, outside ImProc's control. Up to 1.4.0 no file with LZ4 can be read at all (entry 27).
- **A block that did not get smaller.** The LZ4 filter of HDF5 stores a block as it is when compression would not make it smaller,
  which is likely for an image of pure noise. Bio-Formats decompresses such a block all the same and ends with an error
  (`MalformedInputException`): `catalog` lists the file as `unreadable`, or, when the first such block is met later, `run.log` has a
  line `ERROR` and the series the status `FAILED_NOT_CONVERTED`, with this error in both. The exit code is 1, and no image is
  written.
- **A block in several pieces.** The filter can compress a block in pieces of a size that the writing program sets. Bio-Formats
  decompresses the first piece and **returns zeros for the rest, without an error**. ImProc finds this: h5py decodes the file a second
  time, the planes differ, and the series fails its verification. A file with LZ4 that h5py could not decode, because `hdf5plugin`
  is not installed, fails too, with the reason. Two ways are left in which the wrong image is accepted: without `h5py` ImProc does
  not know how the file is compressed, and the `WARNING` at the end of the step says that the pixels of the `.ims` were not checked;
  and `second_decoder.enabled: false` gives a `WARNING` that names LZ4.
- Found with files built for the test. The three public files with LZ4 that were tried have neither kind of block: each of their
  blocks is one piece.
- Until fixed: read the file with `h5py` and `hdf5plugin`, or save it again from Imaris with another compression.

#### 92. Imaris `.ims`: an image that is not stored in blocks cannot be read (after 1.4.2)

- A fault of Bio-Formats 8.1.0 to 9.0.0, outside ImProc's control. Bio-Formats 8.0.0, and so ImProc 1.4.0, reads such a file.
- What happens: HDF5 can store an image in blocks (*chunked*) or in one piece (*contiguous*). Imaris writes blocks. For an image
  in one piece, which another program can write, the Imaris reader of these releases ends with a `NullPointerException`.
- What the user sees: `catalog` lists the file as `unreadable`, and the run ends with exit code 1. Found with a file built for
  the test; no public file that was tried is of this kind.
- Until fixed: open the file in Imaris and save it again, or convert it with ImProc 1.4.0.

#### 95. Zeiss `.czi`: files that Bio-Formats 8.0.0 and 9.0.0 decode wrongly, or not at all

Found on 2026-12-25 with the second decoder of `.czi` (for 1.5.0; UPGRADING, entry 63), in public files where
"public" is written, else in small files made for the test. In every version up to 1.4.0 such a series is `ok`, because every
check compares with the reading of Bio-Formats. Since 1.4.1 `catalog` refuses the files of which the list of the blocks shows the fault (110 and 174
under "Closed in this release"). Bio-Formats 9.0.0, which ImProc uses after 1.4.2, gives the same as 8.0.0, unless it is said
below.

- What Bio-Formats gives:
  - **planes that are black although the file holds them**: when one block holds several Z planes or time points, as in some
    line scans (public: 1,920 of 2,000 planes of one file are black), and when the time points in the file do not begin at 0
    or have gaps, as in a part that was saved out of a longer recording;
  - **an empty image**: a slide of which the file holds only the smaller copies and not the full size (public: a white image of
    77,952 × 47,744 pixels);
  - **a scene that is black, or moved and cut**, in a file with several scenes and smaller copies of them (pyramid): a scene of several
    tiles that is narrower than the smallest copy of the scene before it, or than that scene when it has no copies (9.0.0: only when it is
    at most two thirds as wide);
  - **an image that is cut on the right or below**, when its tiles are not all of one size, with one scene or several, with or without a
    pyramid: its width and height follow from one tile, as a rule the one at the lower right corner, and are too small when that tile is
    narrower or lower than another one at the same edge. A mosaic that is cropped along its right and lower edge comes out right;
  - **a first image that is cut, or has a black border**: it can get the size of the tile that is stored last in the file, or first when the
    tiles have no number (axis M). This was seen with scenes of one tile each that are not all of one size, with scenes that are not stored in
    their order, and with a first scene whose only tile has no number before a mosaic whose tiles have one. It does not happen when a smaller
    copy is stored last;
  - **scenes that are exchanged or put together**, in a file whose scenes are not numbered from 0, as when some scenes were saved out of a
    larger file: with the numbers 1 and 2 each scene gets the name and the stage position of the other one; with 5 and 6 both are in the first image and
    the second is black, or Bio-Formats cannot open the file;
  - **an image at the wrong place**: a plane of a mosaic whose left column or upper row of tiles is missing is moved to
    the corner;
  - **empty places in a mosaic, or an empty or scrambled plane**, where the file stores a tile or a plane in another size than it has in
    the image;
  - wrong or black channels in a file with channels of different data types;
  - an empty image for a scene that the file does not hold, when the numbers of its scenes have a gap;
  - for the **raw data of an ApoTome** (compression number 121; public), the first of the raw images of each plane and nothing
    about the others.
- Two more faults have entries of their own: the image of another file, because its name ends with brackets (entry 107 below), and one tile
  in the place of a mosaic (entry 110). Since 1.4.0 `catalog` and `convert` refuse such a file before any decoding, and since 1.4.1 most of the files listed above.
- How often a scene is black, moved, exchanged or put together with another one, or an image is cut: in one of 805 public `.czi` whose lists
  of blocks were read. That file holds one scene of two tiles, of which Bio-Formats gives one, and it is refused since 1.4.0 (entry 110).
  19 of the 805 have tiles of several sizes. 123 have several scenes: 104 with several tiles, all with smaller copies, and 19 with one
  tile each, all of one size.
- Not a loss: an image with a pyramid can be a little larger than its tiles, because Bio-Formats takes the rounded size of a smaller copy: in 27 of
  the 805 public files, by at most 232 pixels and less than 1 % of the width or height. The strip on the right or below is black, in a
  colour image (RGB) white; every recorded pixel is there, and a `WARNING` gives both sizes.
- What the user sees: as a rule the class `unreadable` in `catalog_files.csv`, with the reason (UPGRADING, entry 111). Of a file that `catalog`
  accepts, the second decoder gives the status `FAILED_VERIFICATION`, exit code 1, the image in `tif/_failed/`, and the
  cause in `second_decoder_reason`, for example `Bio-Formats gives an empty plane for ...`. For the second decoder the
  raw data of an ApoTome, a file with channels of different data types, and the empty image of a scene that the file does not hold are
  `not compared`, with the status `ok` and a `WARNING`: look at these images. Parts of one image in several files
  are compared together and named in a `WARNING`, and so is a copy. A file that holds one scene of several can have the name and
  the stage position of the first scene: a `WARNING`, because the pixels are right.
- A damaged `.czi` can also keep Bio-Formats busy until its memory is full, without an end (3 of 1,600 files that were changed at
  random places): `convert` and `catalog` stand still at this file. Stop the run with Ctrl+C and copy the file again.
- What to do (advice that was not tried): open the file in ZEN, or ZEN lite, which costs nothing, and save the image again: the whole image at full size,
  one data type, time points from the first one, ApoTome images after processing. Then convert the new file.

#### 96. Zeiss `.lsm`: rare files that Bio-Formats 8.0.0 and 9.0.0 decode wrongly

Found in the same way as entry 95, in files made for the test. None of 325 public `.lsm` files is concerned.

- Channels with 8 and with 16 bits in one file: Bio-Formats reads every channel with the depth of the first one, and the others are
  noise. A plane whose place in the file is given as 0, because the recording was not completed: Bio-Formats gives the first bytes
  of the file as pixels. A recording of several positions that was stopped: Bio-Formats gives every position the same
  number of images, so images are lost or belong to another position.
- What the user sees with the second decoder: `FAILED_VERIFICATION` with the cause, or `not compared` when the position of an image is
  not known.
- Z and T can be exchanged in the numbers that Bio-Formats gives, with the pixels right. A `WARNING` says so.
- What to do (not tried): save the image again with ZEN, one channel depth for all.
- An `.lsm` of 4 GiB or more: the format gives only 32 bits of the position of each strip, and Bio-Formats completes them by a rule of its
  own. The second decoder completes them by another rule (every strip lies in the file, and none lies on another) and compares, or
  says `not compared` with a `WARNING`. No public file of this size was found.

#### 97. Olympus `.oib` and `.oif`: a recording with "GST" in its name stops `catalog` or ends it with an error

Found in the same way as entry 95, by changing the name inside a public file. Bio-Formats 8.0.0 and 9.0.0.

- What happens: every plane inside the file has the name that the recording had when it was saved. When it contains the capital
  letters `GST`, Bio-Formats looks for a part to remove and does not end: `catalog` stands still at this file (a name that
  begins with `GST`) or fails with `OutOfMemoryError`. The name of the file or of its folder does not matter.
- What to do: stop the run with Ctrl+C, take the file out of the source folder and run again. Open the file in FluoView, save it under a
  name without `GST`, and convert the new file (not tried).
- Also in Bio-Formats: planes of a lambda scan that also has Z or T can get the wrong Z, T and channel numbers, and so can
  planes of a recording that was stopped. The second decoder finds both (`FAILED_VERIFICATION`, with the name of the plane that
  stands in the wrong place). No public file of this kind was found.
- An `.oif` and its folder `<name>.oif.files` belong together. When both were renamed, Bio-Formats finds the planes and leaves out the
  reference images; when only the `.oif` was renamed or copied, it reads the folder that is named inside the file, which can
  meanwhile belong to another recording. The second decoder gives a `WARNING` in both cases. What to do: give both their old name
  again.

#### 42. LmProc `convert`: limits of worker processes (`--jobs`)

- What happens: `--jobs N` (or `convert.jobs: N`) above 1 converts N source files at a time in worker processes
  (section 3.2 of [docs/lmproc/WORKFLOW.md](docs/lmproc/WORKFLOW.md)). The default, 1, is not affected. The
  limits with N above 1:
  - Memory: each job costs about the memory of one run with one job (its own Java virtual machine with the heap
    of `jvm_heap`, plus planes and projection). Nothing limits N against the memory of the machine; too many
    jobs end with workers that run out of memory, which are reported as failed (see below).
  - The work is divided by source file, not by series: one `.lif` with many series is still converted by one
    process, and a run on a single source file gains nothing. A run starts no more workers than it has source
    files (a note in `run.log` says so, since 1.4.0).
  - `run.log` shows the lines of a later file only when every file before it is finished. During a long first
    file the log is silent about the others although they are being converted.
  - A source file whose worker process ended without reporting is not tried again in the same run; its
    unreported series are counted as failed and the next run converts them.
  - `tiff.threads` is not lowered when jobs x `tiff.threads` is more than the logical processors; `run.log`
    notes it.
  - Every pair of source files is compared once before the first conversion (to find files that depend on one
    another): about 2 s for 10 000 files and some minutes for 100 000.
  - What Java or a library prints directly to the console of a worker is not in `run.log` (as with one job).
- What the user sees: the points above; no wrong output is known, apart from the file names of known issue 53, where
  the order of the files decides. Outputs have the same bytes as with one job.
- Until changed: choose N so that N times the memory of a run with one job fits the machine; run again after
  a run that reported a stopped worker.

#### 45. LmProc `convert`: a file with much metadata needs a larger Java heap than the default of `1g`

- What happens: `convert` builds the metadata of each series from the OME-XML of the whole source file, inside
  the Java virtual machine, whose heap is limited by `jvm_heap` (`1g` in the template). The peak of this step
  is about 50 to 110 bytes of heap per character of that OME-XML. Seen with two `.lif` files with FLIM data,
  of about 8 GB and 21 GB, each with about 1000 series and 21.1 and 18.4 million characters of OME-XML: the
  step alone needs 0.8 to 1.9 GiB, so with `jvm_heap: 1g` the heap runs out during some or all of their series
  (`java.lang.OutOfMemoryError: Java heap space`). Whether a series near the limit fails depends on what else
  the heap holds at that moment, so two runs of the same file can fail different series.
- What the user sees (changed in 1.3.0; [docs/UPGRADING.md](docs/UPGRADING.md), entry 21): before the series of such
  a file are converted, a `WARNING` line in `run.log` names the file, the length of its OME-XML, the expected
  peak, `jvm_heap` and the value to set. A series that runs out of heap is converted once more in the same run. If
  that fails too, its `ERROR` line in `run.log` and the `reason` in `<name>.conversion.json`
  (`status: FAILED_JAVA_HEAP`) name the Java heap, the step and the value to set; the series is counted as failed
  and the exit code is 1. The other series are correct, and no file under an output name is wrong or unverified.
- Still open:
  - The default stays `1g`, because every job has a heap of its own and most files need far less. A file whose
    metadata does not fit fails until `jvm_heap` is raised.
  - The second attempt helps only when the heap is close to enough. With `1g`, it converted both series that had
    failed in the larger of the two files above, and the run ended with exit code 0. In the other file it converted
    none of the 12 that had failed: there each series is converted twice, takes about twice the time and still fails.
  - Copies that were written but not verified before the heap ran out stay in `tif/_staging/` of the output folder
    (and in its `_superseded/`). They use disk space only: no manifest lists them and no step reads them. Since 1.4.0
    a line before the counts of `convert` gives their number and folders.
  - When the heap runs out while the length of the OME-XML is read, there is no `WARNING` line for the file, the
    message says "length not known", and `ome_xml_characters` in the record is `null`.
- Until fixed: when the `WARNING` line appears, stop the run, set `jvm_heap` to at least the value it names
  (2 x characters of the OME-XML x 100 bytes, rounded up to whole GiB; a rule of thumb) and run again; the run
  converts the series that are missing. For the two files above the line names `4g`. That value was tested on the
  file with 21.1 million characters and converted all 12 series, with 2.2 GiB more peak memory per process than
  `1g`. `8g` was tested on both files and converted every series at the same speed, with 3.7 to 4.0 GiB more. With
  `--jobs N`, keep N times that memory within the memory of the computer. After every series is converted,
  `tif/_staging/` can be deleted.

#### 80. LmProc: two runs at the same time in one output folder are not supported

Found after the release of 1.3.1. Also in 1.3.1 and earlier.

- What happens: nothing stops a second `python -m lmproc` or `python -m lmproc.qc` that is started in the same `output_root`,
  `work_dir` or `--qc` folder while the first one goes on. Each run compares the folder at its end with what was there at its
  start, and each writes the same tables, so a run can list a file of the other one, or lose rows of a table that both wrote.
- What the user sees: since 1.4.0, `improc verify` can give right files as CHANGED after such runs, mostly tables, and
  the console can have lines `WARNING: ... was changed by something else`. Up to 1.3.1 nothing says so. No wrong
  image is known to come from it, and `convert` compares each OME-TIFF with the SHA-256 in its record at every run.
- The other way round, a file that was changed can be listed as right: the second run takes the first one for a stopped run and
  lists what that one has finished so far. When somebody then changes one of these files before the first run ends, for example a table
  that is saved in a spreadsheet program, the first run lists it as it is then, without a warning.
- What to do: use `--jobs` for more speed (known issue 42), or give each run its own output folder. After two such runs, run the
  same steps once more, alone, without `--match` and `--limit`; for a series that is CHANGED after that, with `--force` and
  `--match`. When a step of `lmproc.qc` still says that something else changed a file that is right, move this file to
  another folder and run the step again.
- **Since 1.5.0:** fixed in part. A second `python -m lmproc` with the same `work_dir` stops at once with exit code 2 and changes nothing (issue 367, [docs/UPGRADING.md](docs/UPGRADING.md), entry 301).
  Two runs with the same `output_root` and different `work_dir`, and two runs of `lmproc.qc`, are still not stopped.

#### 81. LmProc: a folder inside the output root that was replaced by a link is not followed

Found after the release of 1.3.1. Also in 1.3.1 and earlier.

- What happens: a session folder is moved, for example to a larger drive, and a symbolic link or a Windows junction is left in
  its place. LmProc goes on to write through the link, but the manifests of later runs do not list what it writes there,
  or list it under the place that the folder was moved to.
- What the user sees: `improc verify` gives files behind the link as CHANGED, although they are right: the PNGs after the next
  run with the step `render`, all of them after a run with `--force`. It does so after every later run. New files behind the
  link are in no manifest, and nothing says so.
- What to do: leave the session folders where LmProc made them. When a drive is full, move the whole output root, and set
  `output_root` and `work_dir` to the new place or leave a link at the old one. Both ways work, also for `improc verify`.
- **Since 1.5.0:** `improc verify` prints `NOT CHECKED` with the number of links to folders, so the new files behind such a link are no longer passed over without a word (issue 472). The rest is as it was.

#### 83. `lmproc.qc`: a step that ran once with `--out` and once without it leaves right files CHANGED

Found after the release of 1.3.1. Also in 1.3.1 and earlier.

- What happens: `intensity-metrics`, `intensity-flags` and `intensity-report` write into `<qc>/intensity/`. Their run manifest is
  in the QC folder, but with `--out <qc>/intensity` it is in that folder. A run of the one kind does not replace the manifest of
  the other.
- What the user sees: when the later run makes a file with other content, `improc verify <qc>` gives this file as CHANGED,
  although it is right, because the other manifest lists the earlier one. This is so in both orders.
- What to do: do not give `--out` when it names this folder. When it has happened, move `improc_manifest.json` and
  `_superseded/` from `<qc>/intensity/` to another folder, and run the three steps once more without `--out`
  (`intensity-metrics` with `--force`).

#### 103. LmProc `convert`: the saved vendor metadata lack entries of lists, such as detector gains and laser lines

Found after the release of 1.3.1. Also in 1.3.1 and earlier.

- What happens: `<base>.original_metadata.json` and the `OriginalMetadata` annotations in the OME-TIFF hold the vendor metadata as
  Bio-Formats returns them. In some lists, Bio-Formats (8.0.0, and also 9.0.0) gives every entry the same name, for example
  `DetectorList #0|Detector #0|Gain` or `Aotf #2|LaserLineSetting #0|LaserLine`, and the last one replaces the others.
- Where: in 92 of 93 public `.lif` files (detectors, laser lines, filter wheels). In 59 of them the gain of only one detector of a list is
  left, and in 57 a detector that was on is replaced by one that was off, such as a transmitted-light detector. In 66 the
  intensity of laser lines is lost: only the last line of each laser or AOTF is left, often one that was off. Also in the
  public `.ims` and `.nd2` files that were looked at (names, colours, wavelengths and exposure times of the channels: only the
  last one), and in `.czi` files for the display settings only. Not in `.lsm`, `.oib`, `.oir` and `.vsi` files.
- What the user sees: nothing says that entries are missing. The pixels, the PNGs, the figures and the tables do not depend on
  them.
- What to do: keep the source files, and do not compare detector gains or laser powers by the saved metadata. For a `.lif`, the laser
  lines that were on, with their intensity in percent, are in `<base>__spectral_windows.csv`, which `analyse` reads from the
  file itself (up to 1.3.1 with the fault of entry 102 below), and so is the gain of the detector where the file names it beside the
  channel, as most files of LAS X 4. Some older files (112 images of 15 of the 95 public `.lif` files) store the setting as a
  `HardwareSettingList`, which `analyse` does not read: `spectral_missing.csv` says so. Read other settings in the program of the vendor.

#### 106. Olympus `.vsi`: the time points have no times

Found after the release of 1.3.1. Also in 1.3.1 and earlier.

- What happens: Bio-Formats 8.0.0 does not read the time of a plane from a `.vsi` (it does from 8.4.0), so `DeltaT` is missing in the
  OME-XML. All six public `.vsi` files that were tried are of this kind; one of them is a time series.
- What the user sees: `time_s` of `<base>__t_profile.csv` is empty, and the axis of that figure is "Time point index (uncalibrated)".
- Until fixed: read the times in the acquisition software. A newer Bio-Formats is planned for a later release.
- **Since 1.5.0:** fixed. LmProc uses Bio-Formats 9.0.0, which reads the time of each plane of the main image in all six files. The small
  overview image has none (UPGRADING, entry 61).

#### 112. Imaris shows an `.ims` mirrored top to bottom, compared with the pictures of ImProc

Also in 1.3.1 and earlier.

- What happens: Imaris Viewer draws the first stored row of an image at the bottom. ImProc draws it at the top, in its PNGs and figures, and so does
  Fiji with the Bio-Formats importer. So the two pictures are mirror images of each other, top to bottom; left and right are the same. This was
  seen with both public `.ims` files that were compared.
- Not affected: the pixels (the rows of the OME-TIFF are those of the `.ims`, in the same order), the pixel size, the scale bar, intensities,
  lengths and areas.
- Affected: what depends on the direction. A structure that turns to the right in one picture, such as a helix or a spiral, turns to the left in the other.
- What to do: before you compare a picture with Imaris, flip a copy of one of them (in Fiji: `Image > Transform > Flip Vertically`). Do not flip
  a file in an output folder of ImProc. The file does not say which of the two views shows the sample as it lay on the microscope: before
  you report a direction of rotation, check it with a sample of which you know it.

#### 120. LmProc: a file that is changed while a run still goes on can be listed as right

Found by the review before the release of 1.4.0. Also in 1.3.1 and earlier. Two rare cases were made for a test:

- The step `render` notes its PNGs when it has made all of them. A PNG that somebody opens in another program and saves under the same
  name before that is listed as it is then, without a warning, and `python -m improc verify` ends with `OK`.
- A run has made a file again, and before the run ends somebody copies the earlier version back with its original time: `improc verify`
  accepts it, because the manifest of the earlier run lists it. A table can then hold the numbers of an earlier source file. An
  OME-TIFF that was put back is found by the next run of `convert` or `analyse`; a figure or a table is not.
- What to do: do not change or copy anything in an output folder while a run goes on, and save an annotated picture under another name or
  in another folder. When it has happened, run the same steps once more with `--force`, and `--match` for the image.

#### 122. LmProc: a changed setting under `analysis:` does not make figures again that are there

Also in 1.3.1 and earlier.

- What happens: `analyse` compares its figures with the image and its conversion, not with the settings. After a change of the
  background, of the percentiles or of the FLIM fit, new images have the new setting, and the others keep the earlier one. In the same way, the label
  in the annotation of an OME-TIFF (`construct_annotation`) stays that of the conversion after a change under `constructs`; the tables
  of `report`, the PNGs and the cover of a combined PDF have the new one. For a PTU export that came or was
  replaced later, see 357.
- Changed in 1.4.1: changed percentiles or display groups under `render:` make the figures again, without `--force`.
- What the user sees: since 1.4.1, one `WARNING analyse` in `run.log` names the images and the settings under `analysis:` and `render:` that differ; for the other cases above, nothing. The status stays `ok` and the exit code 0. Each `<figure>.json` states the settings that it was made with
  (`analysis_config`; for the FLIM figures `flim_config`), and `<base>__intensity_stats.csv` states the background (column
  `background_method`). The other tables do not, and `run_config.used.yaml` already holds the new setting.
- What to do: after a change under `analysis:`, run `--steps analyse --force`; after a new PTU export the same, with `--match` for its image.
  For the annotation in the OME-TIFF, run `--steps catalog,convert --force`, then all steps.

#### 178. `lmproc.qc review-select`: some images of the blinded sheets have no control scale

- What happens: an image that may not be compared in absolute terms (tier D) has no control scale, and a reference that no image was compared with has none either. Their middle panel is a grey field. When only references, or only other images, have such a
  field, or have a picture there, the scorer can tell what these rows are.
- The same happens to all references when `thresholds.csv` is not beside the table of the flags; `review-select` says so.
- What the user sees: the step gives both numbers and prints a `WARNING` in this case, and `consolidate` repeats it when the key lies in `<qc>/visual_review`.
- What to do: say it with the scores, or score round 1 from the first and the third panel only.

#### 184. LmProc: images that no second decoder can compare, and files that keep Bio-Formats busy

Also in 1.4.0 and earlier.

- What happens: a second program decodes each plane, independent of Bio-Formats (up to 1.4.2 only for `.lif`, `.nd2` and `.ims`). It cannot do so for every image: a FLIM histogram, images of the same name that cannot be told apart, a file that the
  second program cannot open, or a package that is not installed. Such an image is converted all the same, with the status `ok` and exit code 0. Its pixels rest on Bio-Formats alone.
  A damaged `.nd2` of another kind than the one that 1.4.1 refuses can still keep Bio-Formats busy, also for ever. LmProc does not end this by itself.
  A single number in the configuration is checked for its type, but not for its size: `tiff.zlib_level: 99` is not refused before the run starts.
  A linked folder inside a source folder is named, but not searched. When it leads to a folder that is under `sources` or excluded anyway, it stands only in `excluded_paths.csv`, and the exit code stays 0.
- What the user sees: a `WARNING` at the end of `convert`, with the reason and the names of up to 20 images. The others have `not compared` in the column `second_decoder` of `conversion_log.csv`. For a file that takes long, `run.log` has a line with its name after one minute and after ten minutes.
- What to do: when the reason is a missing package, install it and run `--steps convert --force` with `--match` for the file. Otherwise compare one plane with the program of the maker. For a file that never ends, stop the run, compare the file with the original, copy it again or
  name it in `exclude_files`, and start again. For a linked folder, give the place that it leads to under `sources`.

#### 185. LmProc: the wavelengths of a Leica `.lif` wavelength scan, and the phases of a Zeiss `.czi`, are time points in the OME-TIFF

- What happens: Bio-Formats has no dimension for wavelengths and gives them as time points (T), and so does the OME-TIFF. A PNG with `Tmax` in its name, and the words "MIP over Z and T" in a figure, then mean the maximum over the wavelengths.
  The same holds for the phases of a `.czi` (axis H, for example of structured illumination): `size_t` is the number of phases times the number of time points.
- What the user sees: a line of `run.log` and a row in `analysis_skipped.csv` name these images. No time profile and no bleaching ratio is made of them since 1.4.1.
- What to do: for a spectrum, use the planes of the OME-TIFF in the order of the wavelengths. For the phases of a `.czi`, use the image that ZEN calculated from them.

#### 207. Zeiss `.czi`: a channel of a mosaic can lie some pixels beside the others

Also in all earlier releases, without a message.

- What happens: some files hold one channel of a mosaic with its tiles a few pixels further to the right or below than those of the other channels. Bio-Formats draws each channel from its own first corner, so the channels lie beside each other by these pixels in the
  OME-TIFF and in the merged pictures. Two of 891 public files are so, each with one channel 3 pixels too far to the left (Zenodo 17725097 and 17948627). Both files state the shift itself, too (`PixelShiftX`, 3 pixels), and other programs draw it. In the
  pixels, the channel fits best on the other channels when it is moved to the right by 1.2 to 3.0 pixels; the median of six comparisons is 2.3.
- What the user sees since 1.4.1: a `WARNING` in `run.log` that names the channel, the direction and the number of pixels; the same text in the column `source_check_note` of `conversion_log.csv` and, for images that 1.4.1 converts, under `source_check` in
  `<base>.conversion.json`; and a TODO in the methods text. The status is `ok`, because every plane is whole and unchanged. A shift of more than a tenth of a tile is refused (entry 111).
- Not affected: the pixels of each plane, the pixel size, the scale bar, and what is measured in one channel alone.
- What to do: move the channel back by these pixels before you compare channels pixel by pixel (colocalization, ratios, merged pictures), and look whether structures that belong together then fit. Or export the image from ZEN.

#### 202. LmProc `render`: few bright points on an even background are drawn fully white

- What happens: when both percentiles of `render.fl_percentiles` fall on the same grey value, the display range is this value to the next one. It happens in images of zeros with a few bright points, for example after a background was subtracted. Every pixel above that value is
  white, whatever its own value. The OME-TIFF and the tables are right.
- What the user sees: `lo` and `hi` in `display_ranges.csv` differ by 1; nothing in `run.log`.
- What to do: set the upper percentile to 100 for such images (`render.fl_percentiles: [0.5, 100]`), or give them fixed limits in a display group.

#### 204. LmProc: the earlier picture of an image whose source file is damaged later stays in use

- What happens: when a source file is cut short, or replaced by an incomplete one, after a good run, `convert` counts it as failed. `render`, `analyse` and `report` of the same run still use the earlier image, which was verified when it was made, and the table of `render` says `ok` for it.
- What the user sees: an `ERROR` line that names the file, and exit code 1. After 1.4.2 also a `WARNING` that names the image (issue 280).
- What to do: look at the files that `convert` names as failed. Copy them again from where they were first saved, and run all steps again.

#### 235. macOS with Apple silicon: a Zeiss `.czi` stored with JPEG XR is not converted

- What happens: ZEN can store the pixels of a `.czi` with the compression JPEG XR; slide scanners often do. Bio-Formats 8.0.0 and 9.0.0 bring a library for it for Windows, Linux and Macs with an Intel processor, and none for Apple silicon.
- What the user sees: `ERROR <image>: UnsatisfiedLinkError("'long ome.jxrlib.JXRJNI.new_DecodeContext()'")` in `run.log`, the status `FAILED_NOT_CONVERTED` and exit code 1. There is no wrong picture. All other images are converted.
- What to do: convert such files on Windows, on Linux or on a Mac with an Intel processor.

#### 250. LmProc `catalog`: a deconvolved Zeiss `.lsm` can get the confirmed names of another day when its raw image is away

- What happens: a deconvolved image is filed under the day of its raw image. When the raw `.lsm` is away in a later run and the deconvolved file states another day itself (or none, with `undated.action: convert`), it goes to the row of that day in `sessions.csv`, and gets the names
  that were confirmed there for other images. When the raw image is back, the image is in its own row again.
- What the user sees: the names and the status `CONFIRMED`, without a `WARNING` of `catalog`; when the image had been converted before, `convert` names it as one that has another folder or name now. Pixels, sizes and scale bars are right. None of 922 public files is a deconvolved `.lsm`.
- What to do: keep a raw image beside what was made of it, in every run.

#### 257. LmProc `convert`: a damaged `.czi` stored with JPEG XR can end the whole run

- What happens: ZEN can store the pixels of a `.czi` with the compression JPEG XR. When such a block is damaged, the library that Bio-Formats uses for it can crash, and Java and ImProc end with it. This depends on chance: with a copy of a public file whose last part was
  filled with zeros it happened in 4 of 5 runs. Also in all earlier releases.
- What the user sees: `SIGSEGV` and the name `libjxrjava` on the screen, no line `convert: ok ...` in `run.log`, and an exit code that is not 0. The files that come after this one are not converted, and no report is written. There is no wrong picture: the image that was being
  written is not in the folder `tif/` of its session. An unfinished file of it can be left in `tif/_staging/`, which no step reads: do not use it.
- Since 1.5.0, `convert` with one job gives such a file (JPEG XR) to a worker process, so that only this file fails, with one file in the run, too ([docs/UPGRADING.md](docs/UPGRADING.md), entry 185). It looks at every block of the file, because one file can hold blocks that are stored in different ways. `catalog` and `verify` still read in the one process, and the library of the second reader can crash with a damaged block, too (1 of 12,000 made-up blocks).
- Up to 1.4.2: run the same command once more with `--jobs 2`. Finished images stay done; when the file crashes again, only one worker process ends, `run.log` names the file, the other files are converted, and the exit code is 1. This needs two or more source files in the run: with one alone, also by `--match`, no worker process is started. Then copy the file again from where it was first saved, or leave it out with `exclude_files`.

#### 397. `lmproc.qc flim-flags`: the 5 % holds for one comparison, and for references of the same day

- What happens: a phasor counts as shifted when it lies outside the 95 % region of its references, so 5 % of the unlabelled values do by chance. An image that is compared in more than one combination of detector and excitation is flagged when one of them is outside: 10 % with two, 14 % with three, 18 % with four (independent comparisons, five references).
  And when all references come from one other day, the difference between the days is not in their spread. In made-up data in which days differ as much as the images of one day, 8 % of the unlabelled values were outside with three references, 16 % with five and 26 % with ten:
  more references of the same other day make it worse. Also in all earlier releases that have this step.
- What the user sees: `flim_flag` and `shift_beyond_baseline_dispersion` in `flim_flags.csv`; the number of combinations is in `n_combinations_tested`, the day in `baseline_date_relation` ("other date(s) only"). Exit code 0.
- What to do: with more than one combination, take `phasor_p` as evidence only below 0.05 divided by `n_combinations_tested`. Record at least three references on the day of the images, better five; where that is not possible, some on each of several days instead of many on one. The phasors, lifetimes and p values are right as they stand.

#### 399. `lmproc.qc avg-build`: the "95 %" interval of a mean is too narrow for few images

- What happens: the interval comes from drawing the images again at random (bootstrap). With few images that shows too little of the spread. In made-up groups (log-normal, standard deviation of the logarithm 0.5) the interval held the true mean in 72 % of the groups of 3 images, 79 % with 5, 88 % with 10 and 92 % with 20, instead of 95 %.
  The interval of the ratio of two medians held it in 92 % or more. Also in all earlier releases that have this step.
- What the user sees: the rows "group mean 95% bootstrap CI low" and "... high", and those of the references, in the table of each averaged document (`n_images` stands beside them).
- What to do: do not quote this interval for fewer than 20 images. Show the single values with their median and range, which are in the same table, or calculate a t interval of the logarithms. The means and medians are right.

#### 473. LmProc `catalog`: an image can be filed under the name of another session folder

- What happens: when a session folder has a date in its name and an image in it was recorded on another day, the image gets the name of the one folder that is named for that day. This is meant for images that lie in the wrong folder. It also happens to the later days of a time course, to images recorded after midnight, and to folders whose dates have the month first:
  `2020_11_04_growth/day4.oir`, recorded on 8 November, is filed in `2020_11_08_Xx_treatment` when a folder `2020_11_08_treatment` exists. Also in 1.4.1. Pixels, sizes and dates are right.
- What the user sees: another experiment in the name of the output folder, of the pictures and in the tables. Since 1.4.2 a `WARNING` of `catalog` names the images and both folders; 1.4.1 and earlier say nothing. Since 1.5 `folder_date_issues.csv` has a row `FILED_UNDER_OTHER_FOLDER` for them, too. The column `name_session_rule` of `catalog_series.csv` begins with `folder-named-for-date`, and `source_relpath` in `worked_up_images.csv` has the true folder.
- What to do: read the `WARNING`, or look for `folder-named-for-date` in `catalog_series.csv`. Where the image belongs to its own folder, take the date out of the name of that folder, or put the images of each day into a folder with that date, and run all steps again.

#### 478. `lmproc.qc flim-flags`: a lifetime inside the published range can be called "not toward fluorophore"

- What happens: with a published value for the dye itself, the test looks at three points only: the value and the two ends of its range. When the references scatter little and the range is wide, a lifetime between these points fails. For a range of 2.3 to 3.0 ns, made-up decays of 2.40, 2.65, 2.75 and 2.85 ns were called "lifetime shifted, not toward fluorophore"; 2.30, 2.52 and 3.00 ns were called consistent. Also in 1.4.1. [METHODS.md](docs/lmproc/qc/METHODS.md), section 4, says so since 1.5.0; the test has not changed.
- What the user sees: this flag beside a lifetime that lies between `tau_low_ns` and `tau_high_ns`.
- What to do: compare each image with this flag with the published range yourself.

#### 339. LmProc `catalog`: a Leica `.lif` with certain letters in its settings cannot be opened

- What happens: Bio-Formats (8.0.0 and 9.0.0) keeps only the low byte of each letter in the settings of a `.lif`. A letter whose low byte is that of a quotation mark, of `&` or of `<` breaks them, for example U+F022, which macOS and Samba write for a quotation mark in a folder name, U+4E26 or U+033C. One such letter is enough, also in the path
  under which LAS X saved the file. Also in 1.4.1. Seen with a public file; with the letters in its path replaced it is converted, and all 171 planes are right.
- What the user sees: `file_class` `unreadable` with `SAXParseException` in `catalog_files.csv`, and exit code 1. No image of the file is converted. The words "the source file may be incomplete" can stand in front; they are misleading here.
- What to do: open the file in LAS X, save it under a path and with image names without such letters, and convert the new file (not tried). Other letters beyond Latin-1, such as Greek ones, do not stop the file.

#### 436. Olympus `.vsi`: colour slides compressed with JPEG 2000 with loss come out about 0.7 grey levels too bright

- What happens: Bio-Formats decodes colour tiles of 8 bits that were compressed with JPEG 2000 with loss 0.65 to 0.78 grey levels (of 255) too bright in the mean. Measured on made-up pictures whose original is known; the decoder OpenJPEG gives
  the right mean (0.00). Colour tiles of 16 bits are 0.7 to 1 of 65,535 too bright. Grey tiles, and compression without loss, are not concerned. Also in all earlier releases.
- What the user sees: `second_decoder` is `not compared` for such an image, with the reason that the two decoders round differently (after 1.4.2; up to 1.4.2 `.vsi` images had no second decoder).
- What to do: nothing for pictures and measurements of size: the compression itself changes single pixels by more. Do not compare the mean brightness of such slides with that of slides of another compression, or decoded by other software,
  when a difference below one grey level matters.

#### 670. LmProc: the emission wavelength of a damaged `.nd2` is not compared

- What happens: when a part of the metadata was lost, Bio-Formats can give a channel the emission wavelength of another one. Seen for 1 of about 20 places of damage in a public file: Cy3 had that of Cy5. The pixels were right. Pixel size and exposure times are compared with a second reader, wavelengths are not. Also in all earlier releases.
- What the user sees: no message.
- What to do: compare the SHA-256 of the file with that of the original, and the wavelengths in `channel_table.csv` with the dyes.

#### 600. LmProc `convert`: a `.lif` with many images takes long, because each OME-TIFF holds the settings of all of them

- What happens: Bio-Formats gives the vendor settings of a whole `.lif` for each of its images, and `convert` keeps all of them in each OME-TIFF. In a public file with 24 images these are 26,664 entries, 7.6 MB of text beside 1 MB of pixels, and `convert` needs 30 to 43 s for such an image. Also in all earlier releases.
- What the user sees: long conversions and files that are larger than their pixels. No pixel, name or size is wrong.
- What to do: nothing. Not changed, because it would change what the files hold.

#### 601. Olympus `.vsi`: Bio-Formats can fail on a sound tile that is compressed with lossless JPEG

- What happens: the decoder of Bio-Formats (9.0.0) looks one byte behind its data when the last byte that it was given is FF, and stops with `Index 786316 out of bounds for length 786316` or other numbers. Seen in one tile of 448 of a public slide; two other decoders agree on that tile. One tile in 256 could be concerned if the bytes were evenly spread, so large slides are at risk.
- What the user sees: the image ends with an error and has no OME-TIFF; exit code 1. Nothing wrong is written. Since after 1.4.2 the record of the image (`reason`) says that the file can be sound.
- What to do: export the image from the program of the microscope as TIFF, or save it there with another compression (neither tried), and convert that file.


#### 683. LmProc `catalog`: sample numbers of eight digits are taken for a date

- What happens: eight digits in the name of a folder are left out of its description, also when they are no date. `P12345678 leaf` and `P12345679 leaf` get the same one and can share an output folder. Undated images of different days can share a folder in the same way. Also in all earlier releases.
- What the user sees: no message. No image replaces another: images with the same name in one folder get a number.
- What to do: write a description for each folder into `description_confirmed` of `sessions.csv`, and run all steps again.

#### 684. LmProc: a saved projection of an Olympus `.oir` is called raw

- What happens: FluoView can save a Z projection as an `.oir` of one plane with the channel `CH1_Projection`. LmProc gives it the class `raw` and no channel name. The pixels, the pixel size and the scale bar are right. Also in all earlier releases.
- What to do: look at the channel name in FluoView when a stack of this sample has one plane. Do not compare the intensity of a projection with that of a single plane.

#### 685. LmProc: the bands of an `.oib` wavelength scan have names of detectors that do not exist

- What happens: the one detector of the scan stands for the first band, and the others are called `ch1`, `ch2` and so on. The laser stands for the first band only. Seen in two public files; wavelengths and pixels are right. Also in all earlier releases.
- What to do: take the detector and the laser of the first band for all bands.

#### 686. LmProc `analyse`: a time series that was stopped has an axis of numbers, not of seconds

- What happens: when a plane of the series is not in the file, its time is missing, and the profile is drawn against the number of the time point. A time point of which one plane is missing has the mean of the planes that are there. Also in all earlier releases.
- What the user sees: the note "no DeltaT in OME", and the column `planes_missing` in `<base>__t_profile.csv`. The times that are known stand in the same table.
- What to do: draw such a series from the table, without the time points with `planes_missing` above 0.

#### 687. LmProc: some Olympus `.oir` and Leica `.lif` files are refused with the words of Bio-Formats

- What happens: an overview map without pixels of its own (`Map_A01.oir`) and a `.lif` of a Leica LMD7 cannot be read, and the reason is a message of Java. One such file gives exit code 1. Also in all earlier releases.
- What to do: name the map in `exclude_files`. Export images of the LMD7 from its software as TIFF.

#### 688. LmProc `catalog`: the catalogue has a pixel size for Leica snapshots without a unit

- What happens: `physical_size_x_um` of `catalog_series.csv` holds the number of the file although no unit stands beside it. The OME-TIFF has no pixel size, and the pictures have no scale bar, which is right. Also in all earlier releases.
- What to do: take pixel sizes from the OME-TIFF or from `worked_up_images.csv`, not from the catalogue.

#### 689. LmProc: tables that name what is gone, and tables without a header

- What happens: `analysis_index.csv`, `analysis_skipped.csv`, `spectral_missing.csv` and `qa_combined_pdfs.csv` keep the rows of an image that you deleted. `scale_bars.csv` and `scale_bar_missing.csv` have no header line when they have no row, and `pandas.read_csv` stops with `EmptyDataError`. The last line of a run with `catalog` alone names `<work_dir>/reports`, which is not there yet. Also in all earlier releases.
- What to do: after deleting images, check that the file of a row exists. Treat an empty table as one without rows.

#### 690. LmProc: `earlier_folder_can_be_deleted` with two configurations in one `output_root`

- What happens: when the sources of two configurations lie inside each other, the same file has an image in two folders. Each `earlier_images.csv` can call the folder of the other one deletable. Also in all earlier releases.
- What to do: give each configuration an `output_root` of its own, or delete by one of the two tables only.

#### 691. LmProc: a part of the section `tiff` stops every image, and each run keeps one more copy of the PNGs

- What happens: `tiff: {zlib_level: 4}` is accepted, and every image then fails with `KeyError('bigtiff_above_gb')`. `render` moves the earlier PNGs to `png/_superseded/` also when nothing changed, which fills a disk when it runs every night. Also in all earlier releases.
- What to do: keep all keys of the section, as in `config/lmproc/pipeline.example.yaml`. Leave `render` out of a run that has nothing new, or delete `png/_superseded/` from time to time.

### vEmProc (volume EM)

#### 187. vEmProc: what a step cannot find out by itself

- `mrc`, 8-bit volumes: whether the voxels of mode 0 are signed is known only when the header has the stamp of the program IMOD and its flag, or (since 1.5) a minimum below 0. ImProc reads all others as unsigned, as FIB-SEM programs write them. Only `truez` and the cross-check use the voxels. When a program wrote signed values, as MRC2014 says, the negative ones are read as 128 to 255, and the cross-check with `mrcfile` cannot show it. The note in
  `mrc_crosscheck.csv` says so. Until fixed: compare the grey values of one slice with the program that wrote the volume.
- `session-read`: on images with as many columns as rows the order of x and y cannot be tested. When no other control is decisive either, the step ends as `NOT DECIDED`, exit code 1, since 1.5 (with `ok` and a `WARNING` before). Compare one object with an export made inside Dragonfly (`export-compare`).
- `session-read`: a right session can still fail with a layout control, because the control judges the picture. Since 1.4.1 it fails only when the exchanged order of x and y fits the picture better than the right one, and since 1.5 only when it does so by more
  than chance (known issue 322). In all other cases the row says `not decisive`, and it is no failure. Until fixed: look at the two numbers in the row, compare one
  object with an export made in Dragonfly (`export-compare`), and set `session_read.controls: report`.
- `mrc`: a volume that ends in slices of zeros gets a `WARNING` and exit code 0, because an aligned volume can end in empty slices too. Compare the file with the original.
- `--session` without `--tag`: the tag is made from the file name. Two session files of the same name in different folders get the same tag. Since 1.4.1 the second one is refused with exit code 2, and the message asks for a `--tag`. The file
  `session_tags.csv` in the folder of the step says which tag belongs to which file. Tables that an earlier version wrote are not in it.
- `session-read` cannot see damaged grey values. Dragonfly packs images without checksums (none in the sessions and objects that were looked at), so a byte that changed on a disk can give other grey values and no message. Damaged labels and cut files are nearly always named. Compare the SHA-256 of a session with that of the original when a copy is in doubt.
- `mesh` compares volumes. A surface that was smoothed or thinned out in Dragonfly loses volume, and can then differ by more than 5 % from the voxels: `does not agree`, exit code 1. In a public example 10 rounds of smoothing took 10.5 %, and a
  step of 2 voxels took 52 %. Compare a surface that was not smoothed.
- A `work_dir` that is the folder of the session file is accepted. The step folders then stand beside the session. No source file is changed. To avoid it, choose another `work_dir`.

#### 502. vEmProc: `truez` misses steps of the noise, and finds steps that are none

- What happens: `truez` cuts a volume into parts of equal noise (`noise_regimes.csv`) where the running median over 9 slices changes by more than `truez.regime_step` (default 0.15) from one slice to the next. Blending between slices changes the noise, too. In
  made-up volumes a true step of 20 to 60 % was not found in 45 of 60 runs, most of them with blended slices. Where fully and half blended slices alternate and the noise is constant, the rule can cut the volume into single slices, and then nothing is analysed.
- What the user sees: one part for the whole volume, or many parts of one slice, and exit code 0. When a step is missed, `ratio_half_to_pure` compares slices of two noise levels.
- Until fixed: plot `sigma` against the slice from `noise_vs_blend.csv`, for the slices of one blend only, before you use `ratio_half_to_pure`. Measure the parts before and after a step separately. Another rule changes results, so it is not changed without a decision.
- The region that `truez` measures is one row and one column smaller than `truez.margin_px` says. The noise changed by at most 0.3 % by this in a trial.

#### 692. vEmProc `session-read`: noisy sessions, and sessions exchanged as a whole

- What happens: when the image is very noisy and no outline helps, a right session ends `NOT DECIDED`, because the control asks for a difference of 0.2 between the two orders. A session whose image and regions are both stored in the other order can end with `ok` when the image is noisy and about twice as wide as high (6 of 10 made-up ones); no real session of this kind is known. 1.4.2 ends all of these with `ok`.
- What to do: compare one object with an export made in Dragonfly (`export-compare`).

### SEmProc (2D SEM)

#### 12. A pixel size without a second value in the file is used as stored

- Changed in 1.2.0: when the SmartSEM key `ap_image_pixel_size` is absent, `ap_pixel_size`, which SmartSEM
  defines for a 1024-pixel raster, is scaled to the stored raster (× 1024 / columns; column `pixel_size_scaling`
  of `micrographs.csv`). The tolerance of the cross-check is the setting `catalog.calibration_tolerance` (default
  0.5 %), recorded in `micrographs.csv` and `run_info.json`. See [CHANGELOG.md](CHANGELOG.md) and [docs/UPGRADING.md](docs/UPGRADING.md).
- Changed in 1.4.1: a file without a field width is compared with another value of its header (Zeiss: `ap_pixel_size` or the fourth unnamed value; Hitachi: `Magnification` and `DataSize`), and with the raster that the header
  names. The scaling to the stored raster rests on 398 public SmartSEM headers of 41 instruments: field width / value is 1023.6 to 1024.4 columns.
- Still open: a size that has no second value is used as stored, and a `WARNING` names the image (5 of 816 public micrographs; for one of them the size was scaled from 5.825 to 11.65 nm by the rule above). An image that was cropped and then
  enlarged to its first size, a montage that keeps the header of one frame, an image cropped by less than 0.5 % of its width, and another picture under the same name cannot be found from the file. Since 1.5 the scale that a Hitachi microscope
  drew into the picture is measured, and a length that is not round contradicts the size (known issue 313). Its label is not read, because that needs text recognition (not a dependency), so a round length confirms nothing.
- All values in a file come from one calibration of the microscope, so none of them shows that the calibration is right.
- Until fixed: for the micrographs that a `WARNING` names, compare the scale bar with the one in the picture before you measure. The settings `field_width` and `pixel_size` apply to every mismatching micrograph of a run; since 1.5 `on_calibration_mismatch_of` chooses for single files (`field_width` gives no size where the file stores no field width and only the magnification contradicts the pixel size); check
  one micrograph per session against its data bar before choosing either.
- In one public Hitachi file (SU3800) the bar in the picture and the pixel size of the sidecar differ by 2.3 %. Which one is right cannot be told from the file.

#### 239. SEmProc: white text on black below a picture that is black there, too, is not recognized as an information bar

- What happens: the step `catalog` finds an information bar by its edge. White text on a black band has none when the picture above it is also black, as with a reduced raster (1 of 159 public Zeiss pictures). The rows with the text then count as image in `min`, `max`, the mean and the histogram, and ImProc's scale bar can lie on the text. The bar and its length are right.
- What the user sees: the column `reason` of `catalog/databar.csv` says "no qualifying bar".
- What to do: look at the lower edge of the pictures with this reason, and use the measures of such an image only after a look at its rows. It is the same in all earlier releases.

#### 503. SEmProc: three checks that could say more

- Hitachi: the text file can hold a length of the scale bar in micrometres (`MicronMarker`). It is not compared with the pixel size. A size without a second value is still named by a `WARNING` (12).
- Zeiss: when the header names a raster of 1024 columns, the picture has 512 and its field width fits the pixel size, the status is `ok`, and only `catalog/reader_notes.csv` names the difference. Until fixed: read that table.
- `render`: when the number of columns cannot be divided by `downsample`, `bar_fraction` relates the bar to the reduced picture, whose last column stands for fewer pixels, and `field_width_display_um` to the source columns. The two differ by less than one reduced column (0.24994 and 0.25006 in a trial).
  The bar and its label are not affected.

#### 545. vEmProc `session-read`: cases in which the layout control decides nothing or wrongly

- Two label classes of like grey value, and a dark corner of a turned stack or a bright, charged spot that by chance lies on one of them in the exchanged order: 15 of 60 made-up right sessions of this kind, with classes of equal grey value, failed. No voxel is read wrongly. Until fixed: `session_read.controls: report` when only this row fails and the row of the image passed.
- A region of level stripes with a regular distance can have fewer borders in the wrong order than in the right one, so a right session could fail. This was calculated for single planes and not seen in a file.
- In an image that is nearly as wide as high, or for very small regions without a grey value of their own, an exchange of x and y is not found. Nor is it for a layer across an image that is 2 or 3 times as wide as high: 0 of 20 made-up sessions. A `WARNING` says so when no region was decisive.

#### 543. vEmProc `traced`: a case that the files do not settle

- `traced` names a label image with labels on two neighbouring slices, but not one on three or more: annotated slices next to each other cannot be told from a thin object. Until fixed: compare the label images of the session with `traced_slices.csv` if you annotated neighbouring slices.

#### 509. SEmProc: three cases that the files do not settle

- A level edge of the specimen above a clipped black background can be taken for an information bar. In made-up pictures with an edge inclined by 0.2 degrees or less, 205 of 768 rows were left out of the picture and of the measures, and the methods text names a bar. No sign of it in 603 public
  pictures. The converted OME-TIFF and the picture of the whole frame hold all rows. Until fixed: look at `catalog/databar.csv` for pictures that you know to have no bar, and set `databar.method: none` for a folder of such pictures.
- Text files of Hitachi and Zeiss that are not UTF-8 or UTF-16 are read as Western European (cp1252). Text in a Chinese or Russian code page, such as a sample name, then becomes other letters, in the tables and in the OME-TIFF. Numbers are not affected. The column `metadata_encoding`
  says `cp1252`. No public file with this was found.
- Windows and macOS: when `ImageName` in the text file and the name on the disk differ only in capital letters (`A.tif`, `A.TIF`), the picture is left out, and the `WARNING` gives `exclude_globs` as the reason (simulated on Linux, not run on Windows). Until fixed: give both the same letters.

#### 693. SEmProc: pictures that 1.4.2 rendered in a folder of this version are not noticed

- What happens: `report` knows the tables of `convert` and `analyse` of 1.4.2 (known issue 619), but that of `render` is equal in both versions. The pictures that were compared were equal, too; only the version in the methods text is wrong.
- What to do: use one version for one work folder.

### All arms

#### 15. Lock files and environment files

- `environment-lmproc.lock.txt` and `environment-emproc.lock.txt` record 64-bit Windows (`win-64`) environments in
  which the suites were run during development. `environment-lmproc.linux-64.lock.txt` and
  `environment-emproc.linux-64.lock.txt` record 64-bit Linux (`linux-64`) environments built from the `.yml` files
  on 2026-12-12 in which the suites passed: every conda package with its build, address and MD5 (explicit format,
  usable with `conda create --file`), and the packages that pip installed by name and version only. All four are
  records of tested environments; the `.yml` files stay the input for a new build. The evidence runs recorded in
  `paper/README.md` for 1.1.0 were made on Linux before the Linux lock files existed, so their exact packages are
  not archived. `environment-lmproc.yml` pins `requests` as a conda package, while the lock file records it as
  installed by pip (same version); the release was tested in environments newly created from the `.yml` files.
- **Since 1.5.0:** all four files are of 2026-12-25 (Python 3.12). Each records an environment in which the tests passed on its system.
  `requests` is a conda package in both lmproc files, as in the `.yml`.
  Bio-Formats is in none of them: `python -m lmproc.tools.get_bioformats` fetches it and checks its SHA-256.

#### 18. Bio-Formats command-line tools on Windows

- The conda package `bftools` installs only the POSIX script `showinf` on Windows. The optional SEmProc
  cross-read needs the wrapper described in `docs/emproc/sem/WORKFLOW.md` ("EMPROC_SEM_SHOWINF").
- **Since 1.5.0:** `bftools` is no longer in the LmProc environment. That section gives a wrapper that uses the Bio-Formats file which
  `python -m lmproc.tools.get_bioformats` fetches, for every system.

#### 123. Windows: a run ends without a message when its conda environment is not activated

Also in 1.3.1 and earlier.

- What happens: on Windows, conda gives numpy with the Intel library MKL. At the first matrix calculation, also of a matrix of 3 x 3
  numbers, it needs a file (`libomp.dll`) that lies in `<environment>\Library\bin`. Windows finds it there only when the environment is
  activated. So the process ends at this calculation when `<environment>\python.exe`, or a program in `<environment>\Scripts`, is started
  by its path, for example from a scheduled task, an editor or another program. It goes on when the `PATH` holds a `libomp.dll` that fits,
  as that of LLVM does, so the same command can work on one computer and not on another.
- What the user sees: exit code 3228369023 (0xC06D007F) and no message. In LmProc, `analyse` ends at its first figure, for every kind of
  image, because matplotlib inverts a matrix for the axes; `catalog`, `convert`, `render` and `python -m improc quickstart --arm lm` run
  to their end. In SEmProc, `analyse` ends too (it fits a line), and `quickstart --arm sem` says `FAILED`. No output is wrong, and the
  next run goes on where this one ended.
- Not affected: an activated environment, `micromamba run` and `conda run`, with all processes that ImProc starts itself (they get the
  same `PATH`); Linux; and an installation with pip outside conda, whose numpy has another library.
- What to do: activate the environment, or start the command with `micromamba run -n lmproc python -m lmproc ...` (or with
  `conda run -n lmproc ...`). Where neither is possible, put `<environment>\Library\bin` on the `PATH`, in front of everything else.

#### 54. LmProc `convert`: a source file that was cut short can give wrong images with status `ok`

Found after the release of 1.3.0. Also in 1.2.0, tried with one `.lif`, `.lsm` and `.czi`; earlier versions were not tried.

- **Fixed in part in 1.3.1** ([docs/UPGRADING.md](docs/UPGRADING.md), entry 27): a `.lif`, `.lsm`, `.czi` or `.nd2` that is
  shorter than its own tables say is refused, and a `.vsi` when Bio-Formats can still open it. What stays open:
  - a file that was cut short so that Bio-Formats, or for a `.lif` the package liffile, cannot open it is refused by
    `catalog`, not by `convert`: it is `unreadable` in `catalog_files.csv` and the exit code is 1. Since 1.4.0 the reason
    there, and a line `INCOMPLETE` in `run.log`, say that the file was cut short; in 1.3.1 only
    `python -m lmproc.tools.check_sources` did. This is the usual case for a `.vsi` with a cut `.ets` file: in the `.ets`
    files that were looked at, the table of the tiles is at the end, so a copy that stopped early has lost it. It is also
    what happens to a `.lif` in which whole blocks of pixel data are missing: liffile stops at the first of them, and the
    message of 1.3.1 is only `KeyError('MemBlock_...')`;
  - a file of full size with an unfilled end is still converted with status `ok` and exit code 0, because a complete file
    with black pixels at its end looks the same. This was seen with `.lif`, `.lsm` and `.czi`. When the image
    data at the end of a file end with 4096 or more zero bytes, the last lines of `convert`, the column `source_check` of
    `conversion_log.csv` (`ends in zeros`), `summary.json` and the methods text say so: look at the last planes of these
    series (of a `.czi` that ZEN divided into several files, at the planes or tiles of the file that the `WARNING` names, which can lie anywhere in the image), or compare the file with the original. Fewer zeros in the image data are not reported, also when more follow
    behind them;
  - a `.lsm` with compressed pixel data (LZW or Deflate) that is cut inside the last block of pixel data in the file is
    still converted with status `ok` and exit code 0, up to 1.4.2 with no warning (after 1.4.2 the second decoder can find the damaged plane, and a `WARNING` names it): the tables of the file give the place where
    each block begins, and the length of a compressed block only for the first plane. The file is refused when it is
    cut before the place where its last block begins, and when a block begins with 16 zero bytes (that place was never
    filled; compressed data do not begin so). Zeros further inside a block are seen only as `ends in zeros`, when 4096
    or more of them reach the end of the file. A `.lsm` without compression has no such limit. In 1,075 public
    `.lsm` the first image is not compressed in any. The check was tried on one real `.lsm` whose pixel data were compressed for the
    test, with LZW and with Deflate: it was not refused, all 60 planes were right, and copies that were cut or
    filled with zeros from 50 % or 95 % on were refused;
  - an `.nd2` that the recording program did not finish has no index, so the file does not say how many images it
    should have. It is refused when it ends inside a chunk, or when zeros begin where a chunk should begin and reach
    the next multiple of 4096 bytes; since 1.4.1 also when the block with the width, the height and the channels of its
    images is missing, which can stand behind the images: earlier versions wrote images of another shape, with status
    `ok` and the mark `not closed` (one public file, cut at 16 of 3,627 places). It is converted with status `ok` and exit code 0, and marked `not closed` with a
    `WARNING` and the line `convert: LOOK AT ...`, when it is cut exactly between two chunks, or when the zeros after
    its last whole chunk end before the next multiple of 4096 bytes: images at the end can then be missing, and
    nothing else says so. An `.nd2` with its index is not concerned;
  - damage in the middle of a file is not looked for, and `.oib` and the other formats have no such check. An `.ims` has one
    since 1.4.0 (UPGRADING, entry 41), and an `.oir` and an `.oif` since 1.4.1 (entries 101 and 134).
  - Since 1.4.0, `convert.on_suspect_source: refuse` leaves out the files that are marked `ends in zeros` or `not
    closed`, so that no such image has the status `ok` before somebody looked at it. Of a `.czi` that ZEN divided
    into several files each one is looked at, and the worst result holds for the whole recording (known issue 251). The default stays `convert`, because
    about one in ten of the complete `.lif` above are marked.
  - Of the 27 wrong results in the table below, 19 are now refused (all 17 files that were cut short and 2 with an
    unfilled end) and 8 are converted and marked `ends in zeros` (6 `.lif`, 2 `.lsm`). 7 copies whose planes were right
    are refused too, because other data are missing in them.
  - Bytes behind the last data that a file names are no reason to refuse it.
  - On 1,314 complete public files (`.lif` 499, `.czi` 398, `.nd2` 318, `.lsm` 99) the check refused none. 12 of these
    `.lif` have zeros up to a multiple of 4096 bytes behind their last block. 48 of the `.lif` and 3 of the `.lsm` are
    marked `ends in zeros`. In 17 of these `.lif` the zeros begin where a row of the last plane or the last time point
    begins, as after a recording that was stopped; in the others nothing points to that. Five more public files are not
    whole. The check calls four of them incomplete: two `.lif` that are cut short (5 of 47 and 18 of 71 images are
    whole), and two `.czi` of 11.5 GB each, in which 2,151 of 16,400 and 173 of 14,555 blocks of pixel data stand behind
    the end of the file. A run converts none of the four: `convert` refuses the two `.czi`, and the two `.lif` are
    already `unreadable` in `catalog` (first point above). The fifth, an `.nd2` that the recording program never
    finished, is converted and marked `not closed`, and all its 141 planes are right.
  - The check of `.vsi` was tried on complete public `.ets` files, on small files built by the tests, and on a Windows
    workstation: it called none of 1,582 real files incomplete, 1,238 of them `.vsi` (240 of these have no `.ets` file and are
    `not checked`, entry 57), and it found the two `.vsi` of which an `.ets` file was cut for the test. The check of a compressed
    `.lsm` was not tried on a file that a microscope compressed.
- The points below describe 1.3.0.
- What happens: where a source file is incomplete, Bio-Formats 8.0.0 can return zeros (black) for the missing bytes
  instead of an error. `convert` compares the OME-TIFF with that reading, so every check passes. This concerns a copy
  or download that stopped early, and a file of full size whose end was never filled (some programs reserve the
  whole size before they copy).
- What the user sees: nothing. The status is `ok`, the exit code is 0, and `python -m improc verify` finds no difference,
  because the OME-TIFF is the file that was written. Some planes are black in part or in whole, as a rule the last ones. A
  `.czi` cut to half its size also lost the last 6 of its 21 Z slices, and a `.nd2` gave scrambled planes of another
  width and height.
- Tested with 9 public files (three `.lif`, one each of `.lsm`, `.czi`, `.nd2`, `.oib`, `.oir` and `.ims`). Of each,
  copies were made that end early or have zeros from that place on, with 50 % to 99.9 % of the file kept or all but the
  last 4096 bytes. Of these 103 copies, 47 were refused (exit code 1), 29 gave the right planes because the damage lay
  outside them, and **27 gave wrong planes with status `ok`**:

  | Format | Damaged copies | Wrong planes, status `ok` | Right planes | Refused |
  |---|---|---|---|---|
  | `.lif` | 21 | 14 | 5 | 2 |
  | `.lsm` | 7 | 4 | 3 | 0 |
  | `.czi` | 7 | 5 | 2 | 0 |
  | `.nd2` | 17 | 4 | 2 | 11 |
  | `.oib` | 17 | 0 | 0 | 17 |
  | `.oir` | 17 | 0 | 13 | 4 |
  | `.ims` | 17 | 0 | 4 | 13 |

  One file of a format does not show that the format is safe: another public `.oir` gave wrong planes when it was cut (known issue 161 below). `.vsi`, `.oif` and the other formats were not tried. Of a
  FLIM `.lif` only the intensity planes were compared, not the photon data that `analyse` reads.
- The second decoder does not stop it. For a `.lif` or `.nd2` that was cut short it cannot read the damaged image, which
  is recorded as `not compared`, with the reason only in `meta/<base>.conversion.json` (`verification.second_decoder`). For a
  `.lif` of full size whose end holds zeros it reads the same zeros and reports `identical`. The other formats have none; those
  of Zeiss and Olympus get one in 1.5.0 (UPGRADING, entries 63 and 246), which names the planes and rows that a file
  does not hold.
- Until fixed: compare each source file with the original, on the microscope computer or wherever it was first saved,
  before you delete the original. The size in bytes finds a file that was cut short; only a checksum also finds a file
  of full size with an unfilled end. For a series that is already converted, `source_used_files_sha256` in
  `meta/<base>.conversion.json` holds the SHA-256 of each source file as ImProc read it. Compute that of the original with
  `Get-FileHash <file>` (Windows PowerShell), `sha256sum <file>` (Linux) or `shasum -a 256 <file>` (macOS). If they differ,
  copy the file again and convert it with `--force` (entry 55). Where no original exists, look at the last planes of
  each stack. If the file was already incomplete when the microscope saved it, the missing planes cannot be recovered.

#### 694. `improc verify`: a table that was changed by hand can count as right after `_superseded/` was deleted

- What happens: the first `verify` after the deletion says what is missing. When the steps then run once more without making the table again, the new manifest takes the changed table as it is, and `verify` says `OK`. Also in all earlier releases.
- What to do: run `improc verify` before you delete a `_superseded` folder, and make what it names again with `--force`.

#### 695. vEmProc `session-read`: padding still counts in the control of a label image

- The variance that the labels explain is measured with the padding of an aligned stack, when the label image labels it, too. The controls of regions leave it out (675). Also in all earlier releases.
- What to do: look at the rows of the regions and of the image in `reader_validation_<tag>.csv`.

#### 696. LmProc: a channel `PC` with a colour in the file is grey

- `PC` can be phase contrast or phycocyanin. The channel is `UNKNOWN`, grey, and a `WARNING` of `catalog` names it; `PC autofluorescence` and `RNA interference` keep the colour. 1.4.2 draws all of them in grey, too.
- What to do: name the channel in the setting for dyes.

#### 697. LmProc `analyse`: a bleaching ratio of a channel that keeps planes that are only partly in the file

- When no plane of a channel is there as a whole, its planes stay in the statistics (673). If the last time point lacks more tiles than the first, its zeros lower the bleaching ratio. A `WARNING` says that the zeros count.
- What to do: do not use the ratio of such a channel.

#### 698. LmProc `lmproc.qc avg-summary`: a treatment `1.0` that a spreadsheet program saved as `1`

- The names of treatments are compared as text, so the log of `avg-build` is refused.
- What to do: run `avg-build` for the whole study again, or name treatments with a letter in them.

#### 705. LmProc `render`: the colour of a channel of an Olympus `.oir` that was changed during the recording

- Some `.oir` files hold the colours of the channels twice, as they were set at the start and as they were saved last. Bio-Formats gives the first ones. In three public files (Zenodo 17645091) the channel `CH2` (Alexa Fluor 647) is blue in the merged pictures, and the file was saved with red. Pixels, names and numbers are right.
- Until corrected: where the colour matters, name the channel after its dye, or compare the merged picture with the microscope software.

#### 706. LmProc `convert`: the plane times of a stack in a `.vsi` that was stopped

- When planes are missing in the `.ets` file, Bio-Formats gives the times of the later planes to other planes. In a public file (Zenodo 25162412) the planes got 0.02, 1.23, none, 0.87, 4.12 and none; the file has 0.02, 0.87, 1.23 and 4.12 s for the four that are there. The `WARNING` names the missing planes, not their times. Pixels are right.
- Until corrected: do not use `DeltaT` of an image for which this `WARNING` was given.

#### 704. LmProc `catalog`: pandas 4 is not tried

- pandas 3.1.2 warns, in tests only, that a later version will refuse the way in which `catalog` fills its table. The results are the same with pandas 3.1.0 and 3.1.2.
- Until corrected: keep pandas below 4 when you install with pip (`pip install "pandas<4"`). The conda environments have a fixed version.

## Closed in this release

What a user of 1.4.2 sees and has to do is in [docs/UPGRADING.md](docs/UPGRADING.md), at the entry given.

### LmProc, and all arms

- **472.** `python -m improc verify <work_dir>`, in all earlier releases: `OK` and exit code 0 when a whole step folder of vEmProc is gone, because its manifest is gone with
  it, and no word about files behind a link to a folder, which is not followed. Both are named in a line since then; the exit code stays 0, because a step that the
  configuration does not have looks the same (UPGRADING, entry 220).
- **488.** `python -m improc verify`, only in unreleased versions after 1.4.2: after `session-read` of vEmProc with other `export_titles`, the TIFFs that the second run had moved to
  `export_<tag>/_superseded/` (329) counted as missing, with exit code 1.
- **489.** `python -m improc verify`, only in unreleased versions after 1.4.2: a first run of vEmProc or SEmProc that was stopped was not named, and `step_status` was `ok` for the steps of a run that had
  failed because the session was saved meanwhile. `tools/check_install.py`, in all releases that have it: a `WARNING` of the quick start, about another Bio-Formats for example, was not shown.
- **25.** LmProc `convert`, Nikon `.nd2`: 8-bit and 32-bit multichannel files are decoded rightly, by Bio-Formats 9.0.0 (entry 61).
- **26.** LmProc `convert`, Zeiss `.czi`: the OME-XML that was not valid is valid, by Bio-Formats 9.0.0 (entry 61).
- **27, in part.** LmProc, Imaris `.ims`: files that are compressed with LZ4 are read (but see 91) and compared with h5py, and so are two files
  that were `unreadable` for another reason (entry 60). What stays open is under 27 and 91 above.
- **54** and **161, in part.** LmProc `convert`, `catalog`, `check_sources`, Olympus `.oir`: the further files of a long recording are checked too, where 1.4.1
  looks at the first one only; and an `.lsm` of 4 GiB or more is refused when its uncompressed pixels are longer than the file (entry 64).
- **197**, the rest. LmProc on Windows: an address of the form `file://computer/folder` in the XML of an image is not opened any more. The XML parser of Bio-Formats 9.0.0 asks for nothing outside the XML; that of 8.0.0, which 1.4.2 and earlier use, does. Shown on Linux with a
  file in the place of the shared folder (`tests/lmproc/test_published_promises.py`), not on Windows itself.
- **90.** LmProc `convert`, Imaris `.ims`, in no release of ImProc: **Bio-Formats 8.1.0 to 9.0.0 returns zeros, without an error,
  for an image of more than one Z plane that is stored in HDF5 blocks of one plane.** Its Imaris reader keeps the last blocks of a
  stack in memory, and the code that takes a plane out of that memory does not know the shape in which the HDF5 library returns such blocks. Seen in one
  public file, in which all 33 planes were zeros. ImProc switches that memory off before it reads a plane, and the 33 planes are
  those of Bio-Formats 8.0.0 and of h5py. In a second public file, the one of 27 that no release can read whole, the same memory
  gave 5 planes of zeros in the place of an error; switched off, they end with the error. Should that fail
  in another release, or the zeros have another cause, the series is not accepted: planes of zeros of an `.ims` need a second reader that finds the same (entry 60).
  With `second_decoder.enabled: false` that holds for a series of which every plane is zeros; fewer give a `WARNING`. Any other program that reads `.ims`
  files with these releases of Bio-Formats can be concerned.
- **331**, a part of **166**, with liffile 2026.10.3 and later, which an installation with pip can have: LmProc finds every image of a repeated name, and each has its own names,
  sizes and place. In an archive of 1.4.0 or earlier, the wrong names of 166 are found with this liffile too, and `convert` makes the image again; 1.4.1 and 1.4.2 take them for right
  ones there when the archive was made with `second_decoder.enabled: false`. With them, run all steps once with `--force --match '<name of the .lif>'`. The
  file of `environment-lmproc.yml` had an older liffile up to 1.4.2 and was not concerned.
- **166**, and the rest of **177.** Leica `.lif`, with the environment of 1.4.2 and earlier: liffile 2026.2.16 gives only one of several images with the same name, so their channels were UNKNOWN (up to 1.4.0 the first one could get the dyes of the last, or be left out
  as a duplicate of it: [docs/UPGRADING.md](docs/UPGRADING.md), entry 99), and it does not skip the bytes that fill up the rows of a colour snapshot. The environment now has liffile 2026.12.12, which does both (UPGRADING, entry 405). No image of 11,941 in public files has such a name.
- **104**, **105.** LmProc, Zeiss `.czi` and Olympus `.oir`: 1.4.1 corrected these times from what the file records (entry 110). Bio-Formats 9.0.0 now gives
  the unit of 104 and the times of 105 rightly by itself; the correction stays, because the number of 93 can still be another one than the recorded.
- **106.** LmProc `convert`, `analyse`, Olympus `.vsi`: the planes of the main image have their times, by Bio-Formats 9.0.0 (entry 61).
- **95, 96 and 97** are faults of Bio-Formats that stay open; `convert` finds what 95 and 96 name, with the second decoders of the Zeiss
  and Olympus formats (entry 63). `catalog` refuses the `.czi` files of 110 and 174 as 1.4.1 does; the check knows how Bio-Formats 9.0.0 finds the corner
  of a scene behind a smaller copy, which is another rule than that of 8.0.0.
- **363.** `lmproc.qc flim-flags`, in all earlier releases: when the references of one day, with different laser settings, disagree, none of them is a baseline for a third
  setting. `flim_shift_vs_baseline.csv` then said "n < 3 usable acquisitions", also of groups with four references each. The reason is right now (entry 247).
- **338.** `lmproc.qc flim-flags`, in all earlier releases: **three references were always found to agree with three others**, however far apart they were, because the
  permutation test cannot give p below 0.1 for them. Such groups are not pooled any more, and the table says why (entry 270). Flags can change.
- **390.** `improc.provenance.embed_tiff`, in all earlier releases, an OME-TIFF that is cut short: the record was written at the end of the file, where the
  missing pixels belong. The file could then be read without an error, with wrong pixels. Such a file is now left as it is, with a `WARNING`. No step of
  ImProc is concerned: LmProc and SEmProc write the record together with the image, and the exports of vEmProc have no OME-XML and are skipped. Only a
  script that calls this function on a damaged OME-TIFF of another program is.
- **391**, **392**, **393**, **394** and **395.** `lmproc.qc intensity-flags`: from three references on "above control" asks for a mean above their 95 % prediction limit, with fewer the flag is at most "candidate", and the probability by
  chance stands beside it (entry 271). The leave-one-out of the references is not called specificity any more (entry 272). Another exposure (entry 273; an image that cannot be told is "not assessable") and a
  saturated other channel (entry 275) no longer lift a flag. LmProc `analyse`: no background-subtracted bleaching ratio without a stated camera offset (entry 274).
- **398**, and most of **396.** LmProc `analyse`: a fitted lifetime whose error is above 20 % of it, or not known, has the quality `poor`, not `ok` (setting `fit.max_relative_se`; entry 276).
  With several lifetimes in one decay a wrong mean can still have a small error.

#### 270. LmProc `convert`: a source file that changes while it is converted gave an image with the status `ok`

- When a source file was replaced, or a copy of it was still running, while `convert` read it, the pixels of an image could come from two states of the file, and the SHA-256 in its record was that of one of them. The status was `ok`
  and the exit code 0. Seen in made-up runs only.
- Corrected: the size and the time of every source file are looked at before the file is opened, after its SHA-256 and after the last reading of each image. When one of them is another one, the file is read once more. With another content, the image
  that is being read and those after it fail. [docs/UPGRADING.md](docs/UPGRADING.md), entry 170.
- Up to 1.4.2: do not start `convert` while files are being copied into the source folders.

#### 271. LmProc: pictures of an image that is not verified any more were drawn again, or stayed under their names

- `render` drew an image whose OME-TIFF was gone, or had another size than the verified file, from its stored projection, while `conversion_log.csv` of the same run said `OUTPUT_MISSING` or `OUTPUT_CHANGED`. The pictures showed the image as it had been verified.
- When the source file of a converted image was replaced and the new conversion failed, `convert` alone left the pictures and figures of the earlier image under their names. Only a later `render` and `analyse` moved them. The exit code was 1 in both cases.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 171.
- Up to 1.4.2: after a run that ended with exit code 1, use only pictures of images with the status `ok` in `conversion_log.csv`.

#### 272. LmProc `analyse`: a very large image needed 8 bytes of memory for each value on top of itself

- The grey values of a whole plane were counted in one piece. For a public photo of 32,534 x 36,252 pixels in colour this took about 13 GB, and the system ended the run without a message of ImProc.
- Corrected: the values are counted in parts of 2^24. The counts, the statistics and the Otsu threshold are the same. The image itself still had to fit into the memory (for colour pictures corrected with known issue 334).
- Up to 1.4.2: run `analyse` for such an image alone (`--match-base`), on a computer with more memory.

#### 273. LmProc `verify`: the first line said `VERIFIED` alike with and without a second reader of the source

- When no second reader had compared the planes of the source (its package is not installed, it cannot decode the file, or the format has none), the first line was still `VERIFIED: ...`. Only a line further down said `NOT CONFIRMED: they rest on Bio-Formats alone`. Whoever kept the first line alone lost this.
- When the source does not hold some planes (a recording that was stopped), or holds them only in part, a `WARNING` said so, but the table `<name>.verify.csv` had one row `pass` for all planes.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 172.
- Up to 1.4.2: read all lines, and the key `source_second_decoder` of `<name>.verify.json`.

#### 274. LmProc `convert`: a change of `convert.on_pixel_size_mismatch` did nothing for images that were converted before

- An image of which Bio-Formats and the file state different pixel sizes was `already done` after the setting had been changed from `ome` to `vendor`, or from `vendor` to `ome`. It kept the size, and the scale bar, of the former setting, with exit code 0 and no line that said so.
- After a change from `ome` or `vendor` back to `refuse` the accepted size stayed too. A `WARNING` named images kept with `ome`, but not that the setting is another one now.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 173.
- Up to 1.4.2: after a change of this setting, run `convert` with `--force` and `--match` for the images that `conversion_log.csv` lists with `MISMATCH` or `replaced` in the column `pixel_size_x_check`, then `render` and `analyse`.

#### 236. Nikon `.nd2` and others: planes that are copies of an earlier plane were not named

- NIS-Elements can record a channel only at some time points, or once, and stores its last picture again for the time points between. Other recordings hold a picture twice by a fault of the microscope, or a channel of one value in every depth. The pixels of ImProc were those of the file, and nothing said that some planes are copies. A time course of such a channel is flat.
- Of 1,066 public images with several planes, 11 hold a plane more than once.
- Corrected: `convert` ends with a `WARNING` that names these images, and the column `source_check_note` of `conversion_log.csv` says which planes. See [docs/UPGRADING.md](docs/UPGRADING.md), entry 174.
- Up to 1.4.2: planes with equal pixels have equal values in `plane_sha256` in the `<name>.conversion.json` of the image.

#### 252. LmProc `catalog`: a `.vsi` whose folder of pixel files is a link to a folder that you may not read gave its small preview picture

- When `_<name>_` beside a `.vsi` was a link, and the folder that it points to, or one below it, could not be read, nothing named the folder. Of some of these files Bio-Formats gives the small picture that the `.vsi` itself holds, and `convert` wrote it with the status `ok` and exit code 0 (3 of 15 public files).
- A folder that is no link was named, with exit code 1, but its `.vsi` was opened and could be converted in the same way.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 175.
- Up to 1.4.2: see that the user who runs ImProc can open the folders behind such links. A `.vsi` image that is much smaller than the recording is such a picture.

#### 254. LmProc `analyse`: the unit of an amplitude map of a FLIM z-stack was called `mismatch` although it is right

- For the amplitude maps that LAS X fitted (`flim_lasx_components`), the sum over the planes of a z-stack was compared with the range that LAS X stored for the planes. The column `unit_check` of `<base>__flim_lasx_mapstats.csv` said `mismatch`. The maps, the lifetimes and their units were right. An image with one plane was not concerned.
- Corrected: the range over all planes is compared, as for the lifetimes since 1.4.1.
- Also corrected: two raw FLIM images of one series whose names differ in capitals only (`FLIM`, `Flim`) got file names that are one name on Windows and macOS, where the second replaced the first. The second one gets `_2`.
- Up to 1.4.2: do not take this `mismatch` for a fault of the file.

#### 275. LmProc: one recording in two files was converted twice without a word when the name or the time of the image differs

- `catalog` finds copies of a file by their content, also under another file name. When a program wrote the same pixels into another file with another image name, time or identifier, both were converted. A count of images then counts one recording twice.
- Corrected: `convert` compares the SHA-256 values of the planes of all images of the run, and a `WARNING` at its end names those with exactly the same pixels. Both stay converted, because only a person can say which file is the recording. An image that is empty or has one row is left out.
- Up to 1.4.2: equal lists `plane_sha256` in two `<name>.conversion.json` files show it.

#### 276. LmProc `analyse`, FLIM: a lifetime at the end of its allowed range had the quality `ok`, and a phasor without a pulse frequency gave `inf`

- When a fit ends with a lifetime at the lower or upper end of the range in which it is looked for, the decay does not fix this lifetime. The column `valid` was `False`, but `quality` could be `ok`, and the figure had no `[POOR FIT]`. This concerns fits of which no model was valid.
- When the file gives a pulse frequency of 0, the two apparent lifetimes of the phasor were `inf` in `<base>__flim_phasor.csv`.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 176.
- Up to 1.4.2: use a lifetime only when `valid` is `True` too.

#### 277. LmProc: a run that was stopped while it wrote a picture, a figure or a report table left a part of the file under its name

- `render`, `analyse` and `report` wrote these files straight to their place. A run that was killed, or a full disk, in that moment left a cut picture or table. The next run made it again, and `improc verify` found it, but until then the table of an earlier run could call the picture ok.
- Corrected: such a file is written beside its place under a name `.<random>.tmp` and takes its own name when it is whole, as the OME-TIFFs and the tables of `catalog` do already.
- Up to 1.4.2: after a run that was stopped, run the same steps again before you use the files.

#### 278. LmProc: numbers of `render.scale_bar` that have no meaning were taken, and a key without a value could switch the scale bars off

- With `target_fraction: 0`, or a number below 0, every scale bar was the shortest one that is allowed (8 to 20 pixels). A per cent number (`15` for 15 %) was taken as a fraction and gave the longest bar allowed. The length of each bar and its label agreed in all these cases.
- `enabled:` or `label:` with nothing behind it left out the bars or their labels. The other keys without a value ended each picture with a `TypeError`.
- With a `font_path` to a font that has the sign µ but no digits, the label could show boxes in place of the number.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 177.
- Up to 1.4.2: keep the values of the template, or look at the column `scale_bar_um` of `scale_bars.csv`.

#### 205. LmProc `render.label_display_range`: a long name was cut at the edge of the picture

- When the setting is on and the name of the display group or of its reference image is long, the line with the display range was wider than the picture, also in pictures of 1024 pixels. Its end was missing, and nothing in the picture showed that. The text `DisplayRange_label` in the PNG and `display_ranges.csv` held all of it.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 178.
- Up to 1.4.2: give the range in the legend of the figure, from `display_ranges.csv`.

#### 279. LmProc `render`: a wholly saturated projection was drawn black, like one that holds nothing, and nothing said which it was

- When (nearly) every pixel of a projection has the same value, there is no contrast to show, and the picture is black. That is also so when the value is 255 of 255. The column `saturated_fraction` of `display_ranges.csv` was 0 for it, because the display range began at that value. Public example: `LineScan_T3500.czi` ([Zenodo 10577621](https://zenodo.org/records/10577621)), whose maximum over time is 255 in each pixel.
- The OME-TIFF and its values are right, and `analyse` counts the saturated pixels.
- Corrected: `render` names such channels in a `WARNING`, with the value. See [docs/UPGRADING.md](docs/UPGRADING.md), entry 179. The pictures are as before.
- Up to 1.4.2: for a black picture look at `lo` in `display_ranges.csv`. When `hi` is `lo` + 1 and `lo` is not 0, it is such a projection.

#### 280. LmProc: an image whose source file was replaced by an incomplete one was taken as before without a word

- `render`, `analyse` and `report` compare each source file with the one that was converted. When an incomplete file had taken its place, nothing was said, and the image of the earlier conversion was used, with exit code 0. The image is right for the file from which it was made. (A file that cannot be read is known issue 260.)
- Corrected: a `WARNING` names these images. See [docs/UPGRADING.md](docs/UPGRADING.md), entry 180.
- Up to 1.4.2: run `catalog` too, which names incomplete files.

#### 281. LmProc: on a full disk the record of an image with a wrong pixel size was lost

- When an earlier image has a wrong pixel size and its source file is gone, its record is marked. On a full disk the former record was moved aside and the new one could not be written, so the image had no record, and only this one run named its size.
- Corrected: the former record stays until the new one is whole.
- Up to 1.4.2: after a run with a message on a full disk, make room and run the same steps with `--force`.

#### 282. LmProc `render`: a colour picture that can be up to 64 times brighter than others of the same camera was named only in a table

- A colour-camera image of more than 8 bits is drawn over all grey values that its camera can give. When `<name>.original_metadata.json`, which holds the bits that the file states, is damaged or cannot be read, the fewest bits that hold the image are taken (1,023 in place of 65,535 for a dark image). The column `range_source` of `display_ranges.csv` says so since 1.4.2 (known issue 262), but not `run.log`.
- The OME-TIFF, the pixel size and the scale bar are not concerned.
- Corrected: a `WARNING` names these pictures.
- With 1.4.2: look for "could not be read" in the column `range_source`; with 1.4.1, compare the column `hi` between images of one camera.

#### 283. LmProc `analyse`: after a change of `analysis.output_root` the figures in the former folder stayed under good names, and nothing named them

- No later run looks at the former folder, so its figures and tables can show an earlier state of an image that was converted or analysed again since.
- Corrected: a `WARNING` names the former folders: the one beside the OME-TIFF as long as an analysis lies there, any other one in the first run after the change.
- Up to 1.4.2: move the former folders away when you change `analysis.output_root`.

#### 284. LmProc QC: treatments, organisms or sessions that are numbers lost their leading zeros, so that `01` and `1` became one group

- When every treatment in `04_control_assignment.csv` was a number, the steps of `python -m lmproc.qc` read the column as numbers. The treatments `01` and `1` were counted, averaged and drawn as one, and `007` was written as `7`, without a message. The same held for `organism` and `session_folder`. A column with one name that is not a number was read as text and is not concerned.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 181.
- Up to 1.4.2: use names with a letter, for example `t01` and `t1`.

#### 285. LmProc `analyse`: the caption of a Z or time profile gave the number of all pixels, also when pixels without a number were left out

- In a floating-point image, pixels that hold no finite number (NaN) have no part in a mean. The profile was right, and so was the column `n_pixels` of its table, but the text in the figure and `n_pixels_per_plane` in its JSON file gave width times height.
- Corrected: the text, the notes of `analysis_index.csv` and `n_pixels_without_a_number` in the JSON file say how many pixels were left out.
- Up to 1.4.2: take the number from the column `n_pixels` of the table.

#### 286. LmProc: channels with the names that ZEN gives to the Alexa Fluor dyes (`AF488`, `AF594`) were drawn in grey only

- The rules of `lmproc/channels.py` knew `Alexa 488` and `A488`, but not `AF488`, `AF546`, `AF555`, `AF568`, `AF594`, `AF633`, `AF647`, `AF660` and `AF405`. Such a channel had the role `UNKNOWN`: it had a grey picture, was in no merge, and `report` listed it for a person to decide.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 182.
- `AF532`, `AF680` and `i594` stay `UNKNOWN` on purpose, as `Alexa Fluor 532` and `Alexa Fluor 680` do: no rule gives these a colour.
- Up to 1.4.2: make the merge from the OME-TIFF.

#### 287. LmProc: the same file converted at the same commit from two clones could differ in one character of its metadata

- The commit that is written into the OME-XML and the tables had the length that git chooses, 7 or 8 characters, which depends on the number of objects in the clone. The SHA-256 of two such files differ, although the pixels and everything else are equal. An installed package holds no commit and is not concerned.
- Corrected: always 12 characters.
- Up to 1.4.2: compare `plane_sha256` in the conversion records, or the pixels, and not the whole files.

#### 288. LmProc: a table that is open in a spreadsheet program ended the run when it came to write the table

- On Windows a file that is open in such a program cannot be replaced. The run ended with a traceback at the end of its step, sometimes after hours, and the steps after it did not run. The images and pictures that were finished stayed, and the next run went on with them.
- Corrected: the tables that the chosen steps replace are tried first. When one is held, the run names it and ends with exit code 2 before anything is done. A table that is opened while the run goes on still ends it as before.
- Up to 1.4.2: close the tables of `_pipeline/` before a run, and run again after the error.

#### 291. LmProc QC: an acquisition with several FLIM images counted as one without a fit

- `analyse` gives each FLIM image of such a series files of its own, `<image>__<FLIM image>__flim_*` (known issue 153). `lmproc.qc flim-flags evidence` looks for `<image>__flim_*` only. The rows of the acquisition had no lifetime and said "no selected reconvolution fit", without a message.
- Corrected: a WARNING names the acquisition and its FLIM images, and the column `own_model` says that none of them was read. They are still not evaluated: a row of table 04 stands for one image.
- Up to 1.4.2: look for files `<image>__*__flim_summary.json` in the analysis folder.

#### 292. LmProc: on Linux, the later files of a divided `.CZI` recording with its ending in capitals gave images of a part

- Bio-Formats reads `Exp.CZI` together with `Exp (1).CZI`, and that image is whole. On a disk that tells capitals apart it reads `Exp (1).CZI` alone, because it looks for `Exp.czi`. The image of this file, with its part of the recording only, had the status `ok`. For `.czi` names of other kinds this was corrected in 1.4.1 (known issue 162).
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 183.
- Up to 1.4.2: rename such files to `.czi`, and use the image of the first file only.

#### 293. LmProc `report`: the reason why a source file was not checked was not given

- For some formats, and for images of a divided `.czi` that 1.4.0 made, nothing shows whether the source file held all its planes. `conversion_log.csv` has `not checked` in the column `source_check` for them, without the reason.
- Corrected: the column `source_check_note` gives it. The number of these images is in the methods text since 1.4.2 (known issue 266).

#### 294. LmProc: with a damaged `improc_manifest.json` a run did not say that it could not look for changed tables

- Before a step uses a table or a conversion record of an earlier run, it compares it with the last run manifest. When the manifest itself could not be read, there was nothing to compare with. Since 1.4.2 `convert` says so for the output folder (known issue 262); the other steps, and the manifest of the work folder, stayed without a message.
- Corrected: a WARNING at the beginning of the run names the manifest.
- With 1.4.2: `improc verify <folder>` names a manifest that cannot be read.

#### 295. LmProc: a damaged later file of a divided `.czi` recording was not found when the numbers in the names begin above 2

- Each file of a divided recording is checked, because Bio-Formats fills what is missing in one of them with black (known issue 251). When a file states only its own tiles, the other files were looked for by the names `Exp (1).czi` and `Exp (2).czi`. With `Exp.czi`, `Exp (3).czi` and `Exp (4).czi`, or `Exp (01).czi`, nothing was looked for, and the image of a recording with a file that was cut short was black there, with the status `ok`.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 184.
- Up to 1.4.2: compare the size of each file with the original. Shown with files made for the test.

#### 297. LmProc: colour snapshots in a `.lif` were not compared by the second decoder

- LAS X fills the rows of a colour picture up to a multiple of 4 bytes. When a row is then no whole number of pixels, `liffile` refuses the picture (`stride=2730 % dim.bytes_inc=2732`), and the record says `not compared`. The pixels were right in the four public files that were read by hand.
- Corrected: such a picture of one plane is read by the places of its rows, which its XML states, and compared. Shown with a public file (Zenodo 3896128): identical.
- Up to 1.4.2: nothing. The images are converted, and the end of `convert` counts them as decoded by Bio-Formats alone.

#### 298. LmProc `render`: the text in a PNG gave the pixel size in X only

- `PixelSize_um` holds the size in X. For an image with another size in Y, the label of the scale bar and `run.log` said so, but a program that reads the text of the PNG did not see it.
- Corrected: a second key, `PixelSize_y_um`. `PixelSize_um` is as it was.
- Up to 1.4.2: take the size in Y from the OME-TIFF or from `catalog_series.csv`.

#### 299. LmProc `catalog`: a projection could get the day of another sample without a message

- A cellSens projection of a deconvolved image gets the day of the raw image. When several deconvolved images of its name are there and none is certainly the one, the raw image of that name beside the projection was taken, without a word. In a folder that was filled from two others this can be another sample. Seen in 1 of 5,418 images of made-up archives.
- Corrected: the same day is taken, and a WARNING names the projection, the raw image and the deconvolved images of another day.
- Up to 1.4.2: look at the column `raw_parent` of `catalog_series.csv` for projections in folders that hold copies.

#### 330. LmProc `convert`: a very large image could need more memory than the computer has

- A large plane was read in bands of rows, of the least common multiple of `tiff.tile` (512) and of the factor by which the picture is made smaller for its PNG. When that factor is odd, the band was high: 5,632 rows for an image of 83,350 x 47,388 pixels (factor 11). For 8-bit colour that is 1.4 GB, held twice, and four times that for the averaged picture. The system could end the run without a message (exit code 137 on Linux). Nothing wrong was written: the image was missing, and those after it.
- Corrected: at most 256 MB are read at once (one row of tiles at least), and at most 64 MB are averaged at once. With a made-up colour plane of 36,000 x 17,000 pixels and the factor 11, reading and averaging took 0.5 GB in place of 3.1 GB. Pixels and projections are the same, bit for bit.
- With 1.4.2: convert this image with a configuration of its own (another `output_root`) in which the factor divides `tiff.tile`, for example 16: `render.max_png_px: 5210` for the image above. An unfinished file can be left in `tif/_staging/`: do not use it.

#### 350. LmProc QC `review-sheets`: an image that was converted again after its measurement was shown as if it were the measured one

- The sheets of round 1 show each image on the control scale of the tables of `intensity-metrics`. When the image was replaced between the two steps, only the column `raw_max_matches_metrics` of `render_log.csv` could show it (`False`): the status was `ok`, the exit code 0, and no line said it. When the highest value was the same, for example that of a saturated image, the column said `True`.
- Corrected: the lowest, highest and mean value of the shown projection are compared with the table. An image that differs is still drawn, and has the status `not the image that intensity-metrics measured`, with exit code 1.
- Up to 1.4.2: look for `False` in the column `raw_max_matches_metrics`, and run the steps again from `intensity-metrics` on after every new conversion.

#### 332. LmProc `convert`: a strip at the right edge of a `.vsi` slide could be black where nothing was scanned

- A slide scan holds no tile for the places that the microscope left out, and the file states a grey value for them. Bio-Formats 8.0.0, which 1.4.2 and earlier use, writes this value into the gaps between tiles, but not into the last columns of tiles when none of them was recorded: there it leaves 0. Seen in one public slide, over 3.6 % of the width. Every pixel that was scanned is right, and so are the pixel size and the scale bar.
- Corrected by Bio-Formats 9.0.0, which gives the grey value there too. An image that an earlier version converted counts as done and keeps its strip: see [docs/UPGRADING.md](docs/UPGRADING.md), entry 61.
- Up to 1.4.2: leave the strip out of the area that you measure.

#### 351. LmProc `convert`: a divided `.czi` recording whose later files have two spaces before the number was converted in part

- ZEN divides a long recording into `Exp.czi`, `Exp (1).czi`, `Exp (2).czi` and so on. Bio-Formats finds the later files by their names, and does not find `Exp  (1).czi` with two or more spaces before the bracket. The later files were refused, with the reason. The image of `Exp.czi` was `ok` and held only the planes of this file. A note said that planes are missing when the metadata of the file state how many there are; nothing said that the others are beside it.
- Corrected: `Exp.czi` is refused, too, with the name of the file that is not read. Files with one space or none are read as before.
- An image that an earlier version made in this way is named by `convert` in the `WARNING` of known issue 162.
- Up to 1.4.2: give the files names with one space before the number.

#### 352. LmProc `verify`: the table did not name blocks that an Imaris `.ims` does not hold

- An `.ims` can lack blocks of the image. Every reader gives zeros for them, so Bio-Formats and h5py agree. A `WARNING` and the JSON record said so, but the table `<name>.verify.csv` had one row `pass` for the planes of the source, as known issue 273 describes for the other formats.
- Corrected: a row `not compared: ... block(s) of the ... are not in the source` stands in the table.
- With 1.4.2: read the `WARNING`, or `source_second_decoder.warning` of `<name>.verify.json`.

#### 353. LmProc `catalog`: a `.vsi` or `.oif` with the same pixel files and another pixel size was left out without a word

- When two of these files have equal pixel files and different headers, one is converted and the other is a duplicate. `catalog` did not open the duplicate, so nothing said that it states another pixel size, for example after a new calibration. The exit code was 0. The same fault for the other formats is known issue 269.
- Corrected: such a copy is opened, and when its size is another one both files are converted; a `WARNING` gives both sizes, also in the column `reason` of `catalog_files.csv` and in `duplicates.csv` (UPGRADING, entry 403).
- Shown with two copies of a public Olympus image, one with twice the pixel size.
- Up to 1.4.2: compare the sizes yourself for the rows with the relation `same-pixels-different-header` in `duplicates.csv`.

#### 334. LmProc `analyse`: a very large colour picture needed several times its size in memory

- `analyse` read each plane of a colour picture in one piece and copied each colour. A picture of 24,000 x 24,000 pixels (1.7 GB) ended the process on a computer with 5 GB free.
- Corrected: the values are counted tile by tile, with the same result. The same picture needs 0.2 GB now.
- Up to 1.4.2: run `analyse` for this picture alone (`--match-base`) on a computer with more memory: about five times the size of the uncompressed picture.

#### 335. LmProc `render`: a bright colour picture with signed 16-bit samples was drawn at half its brightness

- A colour image with samples of the kind `int16`, a highest value from 16,384 to 32,767 and no stated number of bits got the display range 0 to 65,535. A signed sample ends at 32,767, so the picture had half of its brightness. The table gave the range, and the values in the OME-TIFF are right.
- Corrected: the range ends at the highest value that the kind of sample can hold. For `int8` it is 0 to 127 (was 0 to 255).
- Up to 1.4.2: draw the picture from the OME-TIFF. No public file with such samples is known.

#### 354. LmProc `convert`: a pixel size that no microscope has was "confirmed" without a remark

- Both readings of the pixel size take what the file says. When one digit of this number is damaged or wrong, both agree, and the image was `ok` with, for example, 6 m per pixel, or with another size in Y than in X. `run.log` said nothing.
- Corrected: a `WARNING` at the end of `convert`, the column `pixel_size_x_note` and the text of every PNG name an image whose pixel is smaller than 1 nm or larger than 1 mm, or not square (more than 1 % between X and Y). No size is changed, and no image is refused for it.
- What it cannot find: a wrong number that is the same in X and Y and lies between these limits (known issue 5).
- Up to 1.4.2: look at `physical_size_x_um` and `physical_size_y_um` in `catalog_series.csv`.

#### 355. LmProc `convert`: a good colour snapshot of some widths in a Leica `.lif` was refused

- LAS X fills the rows of a colour picture up to a multiple of 4 bytes. When 3 bytes are added (a width of 1,063 pixels, or any other that leaves 3 when it is divided by 4), `liffile` takes them for one more pixel, and each row is moved against the one before. Bio-Formats reads the picture rightly, so the two disagreed: `FAILED_VERIFICATION`, `1 of 1 plane(s) decode differently in Bio-Formats and liffile`, exit code 1, and no image. Known issue 297 is the case in which liffile refuses the picture.
- Corrected: such a picture is read by the places of its rows, which its XML states. Shown with a public file (Zenodo 5895076) and with made-up pictures of 16 widths.
- Up to 1.4.2: set `second_decoder.enabled: false` for this file alone (`--match`), or export the snapshot from LAS X.

#### 333. LmProc `qa_full_run`, `analyse`: files that are gone or empty were not noticed

- `qa_full_run` ended with exit code 0 and no word when one of these files was gone, or was empty: a table or a `.json` beside a figure (`<base>__ch00_intensity.csv`, `__t_profile.csv`, `__spectral_windows.csv`), `<base>.original_metadata.json`, `<base>.proj.npz`, the combined PDF, a source file; or when a source file had been cut short since. `analyse` did not make the missing table again, because `<base>__analysis.json` lists the figures only.
- Corrected: `<base>__analysis.json` lists these files, too (`files_beside`). `analyse` makes them again, and `qa_full_run` gives the image the status `ANALYSIS_FILES_MISSING`. The other files have a line each and exit code 1. A source file that is not there any more, and a `.proj.npz`, which `convert` makes again (known issue 530), have a line that begins with `note` and do not change the exit code. Shown by taking 40 files, one by one, out of a run on three public files.
- An analysis of an earlier version has no such list. It stays valid, and one `WARNING` says for which images this was not checked.
- Up to 1.4.2: `python -m improc verify <output_root>` names each file that is gone or changed.

#### 356. LmProc `catalog`: one file name that is not UTF-8 text ended the whole step

- On Linux, an archive that was packed on an old Windows system can give file names whose letters with accents are no UTF-8 text. One such name, also that of a file that is no image, ended `catalog` with a `UnicodeEncodeError` that named no file, and no image was converted.
- Corrected: an image file or a folder with such a name is left out and named, with `\xf6` in place of the letter, in `run.log` and `access_denied.csv` (exit code 1). Any other file with such a name is listed in `excluded_paths.csv`. All other images are converted.
- Up to 1.4.2: rename the file (`convmv` does it for a whole folder), or name its folder in `exclude_paths`.

#### 357. LmProc `analyse`, FLIM: a PTU export that came or was replaced after the analysis was not noticed

- With `analysis.flim.ptu.search_dirs`, the lifetimes of a Leica FLIM image can be fitted from the photons of a PTU export. When the export was put into its folder, or replaced, after the first `analyse`, the image was `already analysed`. The lifetimes of the decay that LAS X stored, or of the earlier export, stayed, with exit code 0 and no word.
- Corrected: `<base>__flim_summary.json` holds the name, the size and the SHA-256 of the export. With another one, the image is analysed again.
- An export that is gone changes nothing, as before.
- Up to 1.4.2, and for analyses made by these versions: run `--steps analyse --force --match` for the image after a change of its export.

#### 119. `lmproc.qc flim-flags`: the spread of the phasor could be that of earlier maps in a `.lif`

- The centroid and the spread of the phasor of the single pixels (`ph_px_..._recomputed`, `ph_px_sd_G`, `ph_px_sd_S`, `ph_px_cov_GS` in `flim_evidence_per_channel.csv`) are kept in a cache while the fitted response of the instrument is the same. When LAS X had made the phasor maps in the `.lif` again, with another filter for example, the values of the earlier maps stayed. No lifetime, flag or figure uses these values.
- Corrected: the cache holds the SHA-256 of the `.lif` that was analysed, and the maps are read again when it is another one.
- Up to 1.4.2: run `python -m lmproc.qc flim-flags all` with `--recompute-pixel-spread` after such work in LAS X.

#### 121. `lmproc.qc avg-build` and `avg-summary` did not notice that a step before them was left out

- After an image was converted again from another source file, the averaged document showed its earlier picture beside the new numbers when `avg-thumbnails` was left out, and the new picture beside the earlier numbers when the `intensity-` steps were left out. The status was `ok` and the exit code 0.
- Corrected: both steps compare the planes, the channels and the pixel size of each thumbnail, and the planes of each measurement, with the conversion record of the image. When one is of another image, they refuse, and name the images and the steps to run.
- What this cannot see: an image without a conversion record, a thumbnail of 1.3.1 or earlier, and a step `analyse` of `lmproc` that was left out. For a measurement of 1.4.2 or earlier, only the size of the OME-TIFF is compared.
- One case more was made for a test and is not known from a real file: an image with the same bytes in another arrangement (width and height) keeps its earlier picture. Delete the folder `averages/_thumbs/` before the steps then.
- Up to 1.4.2: after images were converted again, run all steps of `lmproc.qc` in their order.

#### 358. LmProc: a missing middle file of a divided `.czi` recording was not refused from its first file

- When a file between the others was missing, the later files were refused as incomplete, and so was the first file when its metadata state how many time points, positions or tiles the recording has. When they do not state it, the first file looked whole: its image was made without the missing part. The status was `ok`, at most with a `WARNING`.
- Corrected: the first file is refused, too, when a file beside it says that it is a later part of the same recording and a part between them is not there. When only the last files are missing and no number states it, nothing shows it, as before.
- Up to 1.4.2: when `run.log` refuses one file of a divided recording as incomplete, do not use the images of its other files.

#### 359. LmProc `convert`, Leica `.lif`: Bio-Formats reads a stack with filled-up rows wrongly

- LAS X fills the rows of a colour picture up to a multiple of 4 bytes. Bio-Formats 9.0.0 reads a single plane of this kind rightly, but not a stack over Z or time or a grey image of several channels: every plane is wrong. When the stack is the last image in the file, Bio-Formats stops with `newPosition > limit`, and there is no image. When another image follows, it gives wrong pixels. `liffile` refuses many of these images, so up to 1.4.2 they had the status `ok` with the `WARNING` `not compared by the second decoder`.
- Shown with made-up colour and grey files. No public file with such a stack is known.
- Corrected: the second decoder reads such an image by the places of its rows, which its XML states. It finds the difference, and the image gets `FAILED_VERIFICATION`. Such a stack cannot be converted: export it from LAS X as TIFF. The new reader gives the same planes as `liffile` for 147 images of public files whose rows are not filled up.
- Up to 1.4.2: look for `stride=` in the `WARNING` lines of `run.log`, and do not use an image that is named there.

#### 337. LmProc `convert`: a stack of a `.lif` whose rows are filled up could have wrong pixels

- The same as entry 359, which says what is corrected. In 1.4.2 it is open.

#### 360. LmProc: a `.czi` or `.lsm` that lost some bytes among its pixels could be taken as whole

- The same as entry 336, which 1.4.2 corrects. The numbers were given on two branches.
- Tried with copies of 95 public files from which bytes were taken: 55 of 79 `.czi` and 10 of 16 `.lsm` were taken as whole; none is now. All 116 whole public files are still accepted.
- Still not found: a gap in an `.lsm` without the 48 bytes of ZEN at its end that the positions do not show, bytes that were changed but not lost, and a gap in an `.lsm` with compression that its decoder accepts.
- Up to 1.4.1: compare the size of each file with the original.

#### 361. LmProc `render`: a merged picture with other channels than before was not named

- When a rule or the configuration gave a channel another role or colour than in the earlier run, `render` drew `merge`, `merge_noTL` and the pairs with it, under the same file names. The earlier pictures went to `png/_superseded/`, and no line said that the new ones show other channels. This happens with every archive of 1.4.1 that holds channels such as `AF488` (known issue 286).
- Corrected: one `WARNING render` names the images, with the channels before and now.
- Up to 1.4.2: compare the text `Channels` in the PNG with that of the one in `png/_superseded/`.

#### 362. LmProc `convert`, `verify`: the pixels of a cellSens `.vsi` rested on Bio-Formats alone

Also in 1.4.0 and earlier.

- For a `.vsi` there was no second decoder. Its images had `not compared` in the column `second_decoder` and the status `ok`, and the list of images decoded by Bio-Formats alone did not name them. A fault of Bio-Formats in such a file could not be noticed.
- Corrected: ImProc reads the tiles of the `.ets` files itself, and every plane must be the same.
- Up to 1.4.2: compare a few planes with cellSens. What was compared when this was written is in `docs/lmproc/WORKFLOW.md`, section 3.2; no fault of Bio-Formats was found in those files.
- JPEG 2000 with loss: the two decoders round differently, by one grey value in 0.5 % of the pixels of a public slide. The standard allows it. For colour the difference has one direction (entry 436). Such an image is `not compared`, with this reason, when no pixel differs by more than 3 with 8 bits or 8 with 16 bits, and fails otherwise.
- Not found: a mistake that both readers make, because there is no public description of the format, and a fault of the JPEG library, which both can share.

#### 364. LmProc `analyse`: `analysis.flim.fit.z_mode: per_z` does nothing

Also in 1.4.0 and earlier.

- The setting was described as one decay for each plane of a stack. The decays were added up in memory and never fitted or written. The tables are the same as with `sum_all_z`, byte for byte.
- Corrected: the documents say so, and `analyse` writes one `WARNING`. A lifetime for each plane is still not made.
- What to do: fit planes separately only with another program, or export one PTU file for each plane.

#### 365. LmProc `convert`, `verify`: a compressed tile that lost a part was taken as good

- When a part of the compressed data of a `.czi` tile was not written or not copied, zeros can stand in its place. A decoder of JPEG or JPEG XR can give pixels for such data without an error. Bio-Formats and the second decoder use the same library for these two, so both gave the same wrong pixels: status `ok`, `identical`. A public slide with 600 zeros in the middle of one JPEG XR tile passed; with 4,096 zeros the decoder gave an error in this slide, but not in every one.
- Corrected: a tile with many zeros in a row inside its compressed data counts as damaged, in `.czi` and `.vsi`: 4,096 or more for JPEG XR and Zstandard, 512 or more for the others. A good JPEG XR tile can have about 1,300 where a bright part ends at a black one. The same holds for a picture that is a page of the `.vsi` itself, with JPEG or LZW.
- Also corrected: two entries in the table of an `.ets` file that name the same bytes. One of the two positions is wrong, and both tiles are reported as not compared. Before, only tiles that share a part of their bytes were found. No public file has such entries (41,635 tiles of 89 files).
- Not found: a smaller lost part, or one that holds other bytes; and lossless JPEG, in which a flat area is many zeros. Tiles without compression can hold zeros as pixels: planes of zeros are named, as before.
- Up to 1.4.2: run `lmproc verify` of the new version on the converted image, with its source.

#### 366. LmProc `catalog`: a file was listed as a duplicate of itself

Also in 1.4.0 and earlier.

- When one folder of `sources` lies in another one, each file in it was found twice. `duplicates.csv` listed it as a duplicate, with its own path as the copy to keep. A link to a file (symbolic or hard) was listed as a copy with the same content.
- Who deletes the files in `duplicates.csv` to save space can delete an only copy. **LmProc never deletes a source file.** The converted images were right, and each was made once.
- Corrected: a file is listed once, under the source that comes first, and `run.log` names the source that lies in another one. A link has `same-file-through-a-link` in `duplicate_relation`, and the reason says that it is no second copy. A copy of a `.vsi` or `.oif` whose pixel files are links says how many.
- Up to 1.4.2: before you delete anything named in `duplicates.csv`, compare `path` and `canonical_copy`, and look whether one of them is a link.

#### 367. LmProc: two runs with one `work_dir` at the same time mixed their tables

Also in 1.4.0 and earlier.

- Two runs that were started with the same `work_dir` both wrote `catalog_series.csv`, `conversion_log.csv` and the other tables. The last one won: a report could hold the images of the other run only. Both ended with exit code 0. The OME-TIFFs and pictures were right.
- Corrected: the second run is refused with exit code 2 before it writes anything. A run that was killed blocks nobody.
- Two runs can still write into one `output_root` at the same time when each has a `work_dir` and a `config_dir` of its own, and no two of their files have the same session and name (known issue 462).
- Not protected: a network drive without file locks. A `NOTE` says so at the start.
- Up to 1.4.2: start one run after the other. When two were mixed, run each configuration again without `--force`; what is converted stays.

#### 368. `check_sources`: files behind a link to a folder were left out without a word

Also in 1.4.0 and earlier.

- `python -m lmproc.tools.check_sources` does not follow a link to a folder, and it did not say so. The files behind it were not checked, and the exit code was 0. A link to a folder that is not there was not named either. `catalog` names both.
- Corrected: `NOT CHECKED` names the link and where it leads, and the exit code is 1. A link to a folder that is looked at anyway is not named.
- Up to 1.4.2: give the linked folder to the command too.

#### 369. FLIM: pixels without photons pulled the per-pixel phasor to (0, 0)

Also in 1.4.0 and earlier.

- The per-pixel phasor is smoothed with a 3 x 3 median. Pixels without photons went into it with the phasor (0, 0). Beside dark pixels the result was too small, or (0, 0) itself: thin or small structures on a dark background are concerned.
- Made-up images with one lifetime of 2 ns, true G 0.50: a full image gave 0.50, lines of 2 pixels 0.48, discs with a radius of 2 pixels 0.34, lines of 1 pixel 0.07.
- Concerned: the row `per-pixel maps` of `<base>__flim_phasor.csv`, the phasor plot with its maps and histograms, and the columns `ph_px_*` of `lmproc.qc flim-flags`. The fits, the phasor of the summed decay and the flags are right. The apparent phase lifetime was within 3 %.
- Corrected: a pixel without photons is left out of the median, as FLIM_METHODS.md says. The median is calculated by LmProc now: that of phasorpy 0.7 can be too high when the window holds an even number of pixels, which happens only beside such pixels.
- Up to 1.4.2: use the row `summed decay` and the fits.

#### 430. FLIM: one pixel without a number removed all per-pixel phasors

- When a phasor map of LAS X held one pixel that is no number, the check of the maps gave no number. No per-pixel phasor was reported, and the note said that the maps were not in the raw frame. Nothing wrong was reported. No file with such a pixel is known.
- Corrected: such pixels are left out of the check.

#### 431. FLIM: the statistics of the amplitude maps had no threshold and no weights

Also in 1.4.0 and earlier.

- The rows `FlimAmplitude` of `<base>__flim_lasx_mapstats.csv` have the columns `n_photons` and `photon_weighted_mean`, and FLIM_METHODS.md says that pixels with few photons are left out. For the amplitudes all pixels were used with the same weight, and `n_photons` was the number of pixels.
- Made-up image, half of it bright (amplitude 50) and half dark (amplitude 1): the table gave the mean 25.5 for all 400 pixels. It is 50 for the 200 bright ones.
- Corrected. The rows of the lifetimes and the maps were right.
- Up to 1.4.2: do not use these rows.

#### 433. `lmproc.qc avg-build`: the share of bright pixels was not counted at the value that the row names

Also in 1.4.0 and earlier.

- The table of each averaged document has three rows `fraction of mask pixels above background + x` for x = 10, 100 and 1000. The share was taken at the nearest point of the drawn curve, which can lie below x. Then it counted pixels with the value x, too.
- Seen with made-up images: 0.814 for 0.757 (8 bits, x = 10), and 0.534 for 0.480 (16 bits, x = 100). The figures, the signals, the ratios and the flags are right.
- Corrected: counted at x.
- Up to 1.4.2: do not use these three rows.

#### 434. `lmproc.qc consolidate`: references without recorded laser lines were left out without a word

Also in 1.4.0 and earlier.

- `reference_excitation_match` said `all references share the excitation lines` when only one of four references had recorded lines and these were the same. The three others were not named. In the same way it could say that no reference shares them.
- Corrected: the text says `some references share ...` or `no reference with recorded lines shares ...`, and names the references without a record. `avg-summary` counts such images among those without a reference at the same laser lines.
- Up to 1.4.2: look for references without `excitation` in table 03.

#### 435. LmProc `analyse`: an emission profile was called comparable although the excitation is not recorded

Also in 1.4.0 and earlier.

- `<base>__emission_profile.csv` said `directly_comparable` True and `same detector settings and excitation` when the file states no excitation for any channel. The figure said `Excitation not recorded`. The same happened when neither gain nor exposure time was recorded.
- Corrected: `directly_comparable` is False, and `comparability_note` says what the file does not state. The values are right.
- Up to 1.4.2: look at the columns `excitation`, `gain` and `exposure_s` first.

#### 432. `lmproc.qc flim-flags`: with a fit window, the pulse-resolved fit could fail without a reason

- With `flim.fit.fit_window_ns` set, `<base>__flim_fit_ch<k>.csv` can have rows that hold only the stored fit of LAS X. `flim-flags` read them as a part of the decay, and the table said `fit failed`. The image had no lifetime flag.
- Corrected: these rows are left out.
- Up to 1.4.2: run `analyse` without `fit_window_ns` for such images.

#### 437. LmProc `analyse`, FLIM: a lifetime whose amplitude has no standard error counted as well determined

Also in 1.4.0 and earlier.

- A fit of two or three lifetimes is valid only when each amplitude is at least twice its standard error. Where the error could not be calculated, the rule passed. That happens when the decay does not fix the amplitudes at all, for example when a lifetime and the tail of the instrument response are alike.
- What the user sees: a selected fit with an empty `tau_amp_ns_se` in `<base>__flim_fits.csv`, `valid` True and quality `ok`.
- Corrected: such a fit is not valid, and the reason says that the standard error cannot be calculated.
- Up to 1.4.2: do not use a fit whose standard errors are empty. In the four public recordings that were tried there was none.

#### 438. LmProc `analyse`, FLIM: a fit could be called `ok` although a refused model fits far better

Also in 1.4.0 and earlier.

- When the best model breaks a validity rule, a simpler one is selected. It can have a χ²_red near 1 and the quality `ok`, and lifetimes that are far off. In made-up decays of 50,000 photons with three lifetimes and a tail in the instrument response, the selected amplitude-weighted lifetime was up to 48 % too long, by 9 to 20 times its standard error. Nothing said so.
- Corrected: a `WARNING` in `run.log`, the column `selection_reason` and the caption name the better model, by how much its criterion is lower, its lifetimes, and why it was refused, and the quality is `poor`. The choice of the model is the same as before.
- Up to 1.4.2: in `<base>__flim_fits.csv`, compare the `aic` of the selected fit with those of the fits whose `valid` is False. A difference of 10 or more in favour of the latter is such a case. It was found in one of four public recordings.

#### 439. LmProc: a `.lif` image with a letter beyond Latin-1 in its name had channels without names and colours, and no lifetimes

Also in 1.4.0 and earlier.

- Such a letter is a typographic apostrophe (`H2B’mCherry`) or a Greek letter. Bio-Formats gives other characters for it, so LmProc did not find the image in the file by its name (see Validation status below, and 18 of 623 public `.lif` files there).
- What was wrong: the detectors, dyes and colours that the file states were not used. Mostly the channels had the role `UNKNOWN` and all PNGs were grey, although the file states red and blue. There was no `<base>__spectral_windows.csv`, no lifetimes of a FLIM image (`analysis_skipped.csv` said so), no search for the same image in another `.lif`, and an image that LAS X calculated was converted as if it were an acquisition. The column `rule` said `lif-xml-mismatch`.
- When only the letter tells two images of a file apart (`ΔrecA` and `recA`), both had the channels, the pixel comparison or the lifetimes of `recA`, or the conversion of one of them failed.
- The pixels, the pixel size and the scale bars were right.
- Corrected: the names in the file are spelled as Bio-Formats spells them before they are compared. A name with a tab or a line break is still not found. The names of the files and the column `name` are still made from what Bio-Formats gives (`H2B  mCherry`), so the folders and the OME-TIFFs keep their names.
- Up to 1.4.2: give the images names with Latin letters in LAS X, or look up the channels there.

#### 440. LmProc: a TIFF file with the ending `.nd2` was not decoded a second time

Also in 1.4.0 and earlier.

- When ImageJ or Fiji saves an opened `.nd2` as TIFF, the file can keep the ending `.nd2`. Of 95 public files with this ending, 4 are such files. Bio-Formats reads them, and the package nd2 does not, so their pixels rested on Bio-Formats alone. The record and a `WARNING` said `not compared`.
- Corrected: tifffile reads the planes again. All 4 files are `identical`.
- A file that ends between two of its directories looks like a whole file with fewer planes to both readers. The directories are counted separately, and such a file is `not compared`, with a `WARNING`. `convert` refuses it before that, unless it is a BigTIFF file.
- Not covered: a file of more than 4 GB, for which ImageJ writes one directory for all planes, and a file with pictures of several sizes. They stay `not compared`.
- The pixel size of such a file rested on Bio-Formats alone, too. It is read a second time from the TIFF tags now, if the file states it in micrometres. Three of the 4 files do, and both readings agree. The fourth states none.

#### 441. LmProc `analyse`: texts on top of each other, and lines that look alike, in figures

Also in 1.4.0 and earlier.

- `spectral_windows`: the title was printed over the names of the excitation lines, so that a wavelength such as 405 nm could not be read. Of 447 figures of public files, 208 have such lines. In 42 of these, two sequences used the same line, and their names were printed on the same place.
- `intensity`: the histogram and the lines of the percentiles went through the numbers of the legend. The colour bar of a picture with a single value read `4` with a small `+1.032e4` above it in place of 10324.
- `z_profile`, `t_profile`: two channels of one colour had the same line, so that the legend did not tell them apart (5 of 156 figures of public files). The second line is dashed with open markers now.
- `emission_profile`: long names of channels ran over the next point and into the second panel. The points have the number of the channel now, and the names are in a legend beside.
- In the profiles the legend stood on the lines when there was no free place.
- Corrected: the title stands above the names, sequences with the same line share one text, names of close lines are moved apart, the legends stand below the axis, and the colour bar gives its values in full.
- The tables beside the figures were right and are the same.

#### 442. LmProc `analyse`: detection bands and laser lines that the file states were called absent

Also in 1.4.0 and earlier.

- The figure `spectral_windows` said `band not in vendor metadata` and `excitation wavelengths not recorded in the metadata` when ImProc had not read them. `spectral_missing.csv` said `no emission band or wavelength in OME/vendor metadata`.
- Many of these files state both. Of 268 images of public files, 237 had this sentence, and for 139 of them (`.czi`, `.lsm` and `.lif`) the bands are in the file. A reader could think that the microscope had recorded none.
- Corrected: the figure and the table say that a band or a wavelength was *not read*, and why. For a `.lif` file whose channels name no detector the reason was `detector 'None' not in DetectorList`; it is said in words now. For a `.lif` of a camera it was `no HardwareSetting attachment`, although there is one with other settings, and for a laser without an AOTF, as in Raman images, that no laser was on; both sentences are right now.
- In a figure with one or two channels, the note stood on the name of the axis. It stands below it now.
- Not changed: which files the bands are read from. These are `.vsi`, and `.lif` files in which each channel names its detector. Read other bands in the program of the vendor.
- No band and no wavelength that was given is concerned.

#### 451. LmProc `convert`: exposure times of `.nd2` images at another channel, or none

Also in 1.4.0 and earlier.

- When a laser scanner recorded several channels in one scan, Bio-Formats (8.0.0 and 9.0.0) gives the first channel the time that was set, the second one the time that the scan took, and the others this time or none: 6 s, 5.795 s and none for three channels that all have 5.795 s. LmProc wrote these into the OME-TIFF (`Plane.ExposureTime`) and into `exposure_s` of `spectral_windows.csv`.
- With one channel, the time that was set stood there in place of the time that the scan took (1 s for 1.046 s).
- 6 of 54 images of public `.nd2` files have such a value. In the others, mostly from cameras, the times are right.
- Corrected: the time is the one that the file records in the setting of the channel. The record names each change under `enriched`. `convert` names the images of an earlier version, and `lmproc verify` fails for them.
- When the setting states no time, the value of Bio-Formats stays; it is left out when it differs between the channels of one scan.
- The text of a camera can be rounded (24 ms for 24.3 ms). The exact number of the file is taken then, and an earlier value that is one of the two is right.
- Pixels, pixel sizes and pictures are not concerned. A comparison of channels by `emission_profile` can be: it looks at the exposure times.
- Up to 1.4.2: read the exposure times in the program of the vendor.

#### 454. LmProc `report`: sentences of the methods text that are not true for the images

Also in 1.4.0 and earlier.

- `METHODS_batch_conversion.md` said `channel colours were assigned by fluorophore (GFP/mStayGold, green ...)` for every run. A `.lif` channel without a known dye is drawn in the display colour that is stored in the file. In a public file a GFP image is drawn red for this reason.
- It said `Images were filed by acquisition date` also when no image has a date.
- Corrected: the text names both ways to a colour, and says for how many images no date is known.
- Up to 1.4.2: look at the column `rule` of `channel_table.csv`, and at the names of the folders (`NODATE_...`), before you use the paragraph.

#### 460. LmProc `report`: PNGs that were moved aside were counted

Also in 1.4.0 and earlier.

- After `--steps convert,report --force` without `render`, the methods text and `summary.json` counted the scale bars and display ranges of PNGs that lie in `_superseded/` (29 for 1).
- Corrected: only the PNGs that are in the folder `png/` are counted, and `reports/scale_bars.csv`, `scale_bar_missing.csv` and `display_ranges.csv` have rows for these only.
- Up to 1.4.2: run `render` before `report`.

#### 461. LmProc `report`: `metadata_corrections.csv` did not name the folder

Also in 1.4.0 and earlier.

- The table had the columns `image`, `field` and `value`. Two images of the same name in two output folders could not be told apart.
- Corrected: the last column is `out_folder`.
- Up to 1.4.2: the same changes are in `enriched` of `meta/<image>.conversion.json`.

#### 450. LmProc: the pixels of the next image in a `.lif` image whose block is too short

Also in 1.4.0 and earlier. Found in a made-up file. None of 793 images of 114 public files is such a case.

- A `.lif` holds the pixels of each image in one block. When the block is shorter than the sizes of the image need, Bio-Formats reads on in the next block, and so does the second reader. The rest of the image held pixels of the next image, and the image was `ok` and `identical`.
- Corrected: `convert` compares the length of the block with the sizes that the file states. Such an image fails with `FAILED_VERIFICATION`, and the reason gives both numbers. The other images of the file are converted.
- Up to 1.4.2: nothing in the output tells it. Such a file is damaged, or was written by a program that is not LAS X.

#### 452. LmProc `catalog`: a copy with other channel names was left out without a word

Also in 1.4.0 and earlier.

- Of two files with the same pixels one is converted. When the other one states another dye or channel name, as after a correction in the program of the microscope, nothing said so. The output could have the name and the colour of the wrong dye.
- Corrected: a `WARNING` names both files and the channels that differ, and so does `duplicates.csv`. As for another pixel size (known issue 269), LmProc cannot tell which file is right, and it still converts the same one.
- Up to 1.4.2: compare the channel names of the files that `duplicates.csv` lists.

#### 458. LmProc `analyse`, FLIM: a photon export that could not be read was passed over without a word

Also in 1.4.0 and earlier.

- With `fit.source: auto` and `ptu.search_dirs`, the lifetimes come from the PTU export of an image when there is one. When it could not be read, for example because the optional package `ptufile` was not installed, the decay that LAS X stored was fitted in its place: another decay, without the mask of `fit.mask_min_photons_per_pixel`. Only `decay_source_note` in `<base>__flim_summary.json` said so. After `ptufile` was installed, `analyse` said `already analysed`.
- An export in which photons lie in one time bin more than the laser period holds could not be read at all (529 for 528 bins in a public export of LAS X).
- Corrected: a `WARNING` names the export and the reason, the image is analysed again once a `ptufile` is there that was not there before, and the bins are those of the laser period.
- Up to 1.4.2: look at `decay_source` in `<base>__flim_fits.csv`. It begins with `raw per-pixel histograms` when an export was used.
- A whole run with one public pair (a `.lif` and its export of 14,910,768 photons, `ptufile` 2026.11.18) reads the export with 528 bins and exit code 0; without `ptufile` the `WARNING` names the export and the stored decay is fitted. 5 photons in the bin after the laser period are left out.

#### 459. LmProc `analyse`, FLIM: the best of the refused models was called `selected`

Also in 1.4.0 and earlier.

- When every model breaks a validity rule, the numbers in the figure and in the summary are those of the refused model with the lowest AIC. The figure called it `selected`, the quality could be `ok`, and nothing else said so but one sentence of the caption. In a made-up decay with a wide instrument response (standard deviation 1.2 ns, the fit allows 1.0) the lifetime was 1.3 ns for 2.0 ns.
- Corrected: the figure says `not valid, lowest AIC` and `[NO VALID MODEL]`, `selection_reason` gives the reason, and `run.log` has a `WARNING`. The numbers and the quality are the same as before.
- Up to 1.4.2: such a decay has no row with `selected` True in `<base>__flim_fits.csv`.

#### 462. LmProc: two runs with one `output_root` could replace images of each other

Also in 1.4.0 and earlier.

- LmProc gives two files of the same session and name two output names, but only within one catalogue. Two runs with a `work_dir` each and one `output_root` know nothing of each other. When both have, for example, `roots/img001.lsm` of the same day, the second run moved the first image to `_superseded/` and put its own in the place. The exit code was 0, and the log said that the source file was changed.
- Corrected: a `WARNING` names both source files when the first one is still there. The documents said that `output_root` can be the same for two runs; they name this condition now.
- **What to do:** put both folders into `sources` of one run, or give each run an `output_root` of its own. An image that was replaced is in `_superseded/` of its folder.

#### 453. LmProc `convert`: a distance between planes that the file contradicts was not told

Also in 1.4.0 and earlier. Found in changed copies of public files; no public file is known that does so.

- An `.oif` or `.oib` can state one Z step by its positions and another one as its interval, and an `.lsm` two different ones in its two places. LmProc wrote the first, or none, and the reason stood in `conversion.json` only. `run.log` said `confirmed by a second reading of the file`, which is about X.
- Corrected: a `WARNING` at the end of `convert` names such Z stacks with the step that is written and the reason. The numbers in the files are the same as before. All 184 Z stacks of a test with public files whose metadata could be read have a confirmed step, so they give no such line.
- Up to 1.4.2: for a Z stack, look at `verification`, `pixel_size_check`, `axes`, `z` in `meta/<image>.conversion.json`. `not_checked` and `no_length` have a reason beside them.

#### 474. LmProc `catalog`: a recording without its pixels was told as safe because of an equal file name

Also in 1.4.0 and earlier.

- `missing_pixel_data.csv` lists the `.vsi` and `.oif` files whose folder of pixels is missing, and names a converted copy in the column `converted_copy`. Any converted file of the same name was taken, in any folder. cellSens names files `Image_01.vsi` in every session, so a lost recording could have the copy of another day beside it. No line of `run.log` named the file. The same holds for the files that cannot be read, in `catalog_files.csv` and in the table of `report`.
- Corrected: a copy is the canonical copy of the file, or a file at the same place of the same session folder or of the same name, but only with the same content (for a file that broke off: with the same beginning, at least 64 KiB). A `WARNING` names the files without pixels of which there is no copy.
- **What to do:** run `catalog` and `report` again, and look at `missing_pixel_data.csv` before you delete an original or a backup.

#### 475. LmProc `analyse`: the excitation of a `.czi` was that of the dye, not of the light

Also in 1.4.0 and earlier.

- ZEN writes the best wavelength of the dye into the field `ExcitationWavelength`, and the light into other fields. LmProc drew the first one as an excitation line "recorded at acquisition": 353 nm where a laser of 405 nm or a lamp of 385 nm was used. In 158 public `.czi` files, 283 channels state both; in 148 of them the two differ by more than 2 nm, for confocal and for widefield images.
- What the user sees: a wrong line in the figure `<base>__spectral_windows`, and wrong values in the columns `excitation` and `wavelength_nm` of its `.csv`. Pictures, intensities and the OME-TIFF are not concerned; the OME-TIFF has the value that Bio-Formats gives, which is that of the dye.
- Corrected: the lines are those of the light that the file states for each channel. Older versions of ZEN state the laser only with the track; it is taken when one track names the channel and has a laser of its `ExcitationWavelength`. When LmProc finds none, no line is drawn and `spectral_missing.csv` says why. The value of the dye is in the new column `vendor_excitation_nm`.
- **What to do:** do not take an excitation wavelength of a `.czi` from a figure of 1.4.2 or earlier, nor from the OME-TIFF. Run `--steps analyse --force`, or look at the light source in ZEN.

#### 443. LmProc `analyse`, FLIM: standard errors too small, or none, when the background is near 0

Also in 1.4.0 and earlier.

- The standard errors come from numerical derivatives. For a fitted background near 0 the step of the derivative was 1e-12 photons, which is lost in the rounding of the counts. For a decay of 10 million photons without background, the error of a lifetime of 4 ns came out as about half of the right one, and at 100 million photons as no number. At 1 million photons it was 5 to 15 % off. The quality was `ok`. The lifetimes themselves are right.
- What the user sees: `_se` and `_se_sys` of the lifetimes, fractions and means in `<base>__flim_fits.csv`, where `b_per_bin` is near 0. After 1.4.2, a missing error also made a model invalid (known issue 437).
- Corrected: the step has the size of the counts. In decays with a background of some photons per bin the errors are the same as before to six digits.
- **What to do:** where `b_per_bin` is below about 0.01 and the decay has more than a million photons, analyse again before you quote an error.

#### 444. LmProc `analyse`, FLIM: with `fit_window_ns`, the phasor of the summed decay was wrong

Also in 1.4.0 and earlier. It concerns only configurations that set `flim.fit.fit_window_ns`; the default is `null`.

- The phasor of the summed decay was taken from the bins of the window alone. A phasor belongs to a whole laser period. For a window of 1.2 to 8 ns, a decay of 2.0 ns got 1.67 ns by its modulation, and one of 3.0 ns got 2.01 ns, without a message. `n_photons` in the same row counted all bins.
- The IRF that calibrates the phasors of single pixels came from the window, too.
- Corrected: both use all bins. The column `what` says so when there is a window. The window holds for the fit only, so a disturbance that you left out of the fit is still in the phasor.
- **What to do:** analyse images again that were analysed with a window, before you use `tau_phase_ns`, `tau_modulation_ns` or the phasor plot.

#### 445. LmProc `qa_full_run`: a false reason where no FLIM model is valid

Also in 1.4.0 and earlier. When a decay was fitted and every model was refused, `not_fitted_reason` in `reports/flim_fit_summary.csv` said that LAS X stored no decay histogram. The table gives the reason of the analysis now, as `fit_selection` in `<base>__flim_summary.json` does. No fitted number was wrong.

#### 446. LmProc `analyse`: an image without a saturation value had 0 saturated voxels

Also in 1.4.0 and earlier.

- For an image of decimal numbers (`float32`, for example), `saturation_value` is empty in `<base>__intensity_stats.csv`, but `saturated_n` was 0 and `saturated_fraction` 0.0. Nothing had been counted. The two cells are empty now.
- The side file of an intensity figure named the percentile method of the table (`percentile_method`) and not the other one of the grey range of the panel. It is in `display_percentile_method` now: `linear`, between two values.
- No other number is concerned.

#### 447. LmProc, Leica `.lif`: the rule `no-dye` for a dye that the colour table does not know

Also in 1.4.0 and earlier. A channel whose dye setting is not in the table of names gets the colour of its LUT, as documented. But its `rule` in the channel table said `no-dye`, so you could not see that there is a dye to look at. It says `dye not in the table: <dye>` now. Colours and pictures are the same.

#### 448. LmProc `convert`: the log said that pictures stay, and then moved them

Only with `convert.on_suspect_source: refuse`. When an output that had changed was moved to `_superseded/`, its line in the log said that the PNGs and analysis files made from it are still in `png/` and `analysis/`. The next line said, correctly, that they are moved. The first sentence is taken out. No file was in a wrong place.

#### 449. LmProc `get_bioformats`: `--to` with a folder inside the clone was not refused

Also in 1.4.0. README.md says that the lmproc tools refuse an output folder inside the repository. `python -m lmproc.tools.get_bioformats --to <folder in the clone>` wrote the 52 MB file there. It is refused now, with exit code 2.

#### 476. `lmproc.qc consolidate`: a visual score of an unknown `item_id` was dropped

Also in 1.4.0 and earlier.

- The scores were joined to `04_control_assignment.csv` by `item_id`, and a score whose `item_id` is not there disappeared, for example when a spreadsheet had saved `001` as `1`. The image was `not reviewed`. In a made-up study the summary said "0 of 3 treated images show a clear, structured signal", where all three had this score. `validate` found no error.
- Corrected: `validate` has an error for such a score, and `consolidate` stops with exit code 1 and names the ids and their rows.
- **What to do:** run `validate` once more over studies of 1.4.2 and earlier.

#### 477. `lmproc.qc`: after a change in tables 03 or 04 the later steps used the old flags without a word

Also in 1.4.0 and earlier.

- `consolidate` and the `avg-` steps took the assignment of now and the flags and thresholds of the last `intensity-flags`. A reference that was marked as not assessable in between still set the threshold. In a made-up study 0 images were flagged in place of 3.
- Corrected: `intensity-flags` and `flim-flags` keep the cells that decide their flags in `inputs_of_flags.csv`. When one of them has changed, the later steps stop with exit code 1 and name the cell, what it was and what it is. Labels that decide no flag can be corrected without that, and so can the words behind the letter of a control tier, the name of a channel that is no fluorescence, and a date that a spreadsheet wrote in another form, when only one day can be meant.
- **What to do:** where you changed one of these tables after `intensity-flags`, run `intensity-flags`, `intensity-report`, `flim-flags` where there are lifetimes, `consolidate` and the `avg-` steps again.

#### 479. `lmproc.qc avg-build`: the lifetime baseline of a document held references that were left out

Also in 1.4.0 and earlier.

- References that table 04 marks as not assessable are left out by `flim-flags`, but were not left out by `avg-build`. In a made-up study the document had 9 references with a mean of 2.37 ns; the flags rest on 4 with 1.01 ns. The flags were right.
- Corrected: the document takes the references that `flim-flags` takes.
- **What to do:** run `avg-build` again where a FLIM reference is marked as not assessable, and correct a baseline that you quoted from a document or its `.csv`. `flim_baseline_groups.csv` was right.

#### 480. `lmproc.qc avg-build`: the document of a corrected name stayed without a word

Also in 1.4.0 and earlier.

- The name of a document has the date and the treatment in it. When one of them was corrected in table 04 and all steps were run again, the document of the wrong name stayed beside the new one in `analysis_AVG`, with its numbers.
- Corrected: a `NOTE` lists the documents that are of no group of the present tables. Nothing is deleted, because another study can have written them into the same folder.
- **What to do:** delete those that the `NOTE` names and that are of an earlier run, and the `.csv` beside each.

#### 481. `lmproc.qc review-select`: round 2 without references, and a wrong reason for few repeats

Also in 1.4.0 and earlier.

- Round 1 takes up to 30 references. A study with 30 or fewer has none left for round 2, and no message said so: a scorer who knows this knows that every image of round 2 is a treated one. When there were fewer repeats than asked for, the message said that round 1 had no more images with this score, also where references had it.
- Corrected: the step says how many references are mixed in, and a `WARNING` says when there is none. The message says that only treated images are repeated. The images that are chosen are the same.
- **What to do:** say with the scores of a second round whether references were among its images (`why` in `review_key_round2_UNBLINDED.csv`).

#### 482. `lmproc.qc avg-build`: two channels of one image were one point of the emission profile

Also in 1.4.0 and earlier.

- The centres of the detection bands are rounded to 10 nm, so that the bands of different images can be compared. Two channels of one image in one such step, for example at 515 and 525 nm, or one band with two laser lines, were averaged and counted as two images: 1.00 and 0.10 gave 0.55 with n = 6 for three images.
- Corrected: the channels of such a step are points of their own, with their name and their centre, and with their number where both are the same. Other steps are as before.
- **What to do:** run `avg-build` again where two channels of an image have band centres within 10 nm, and do not use the profile of the earlier document.

#### 483. `lmproc.qc`: sentences, counts and messages that did not hold

Also in 1.4.0 and earlier. No flag of an image that could be compared changes.

- An image marked `not converted` in `assessability` was counted as a treated image, a reference or a positive control. It is not evaluable now, as the methods text says.
- One FLIM reference without a date in table 03 ended `flim-flags` in a Python error. When all had none, the reason was "n < 3 usable acquisitions" beside four of them. A `WARNING` names them now, and the reason counts them.
- `flim_flags.csv` called every reference a member of the baseline, also one that is not assessable. `avg-summary` counted it as one.
- `avg-summary`: `mixed` where no laser line is recorded; "a median nan times the reference maximum"; copies that only table 04 marks were not counted ("0 copies"); the table of lifetime flags ran off the page after 43 lines; a damaged picture in `averages/_thumbs` ended it in a Python error and left a report cut short in place of the last one.
- `avg-build`: "above the reference autofluorescence" for a group without a reference.
- `intensity-report` counted images that are not assessable among the assessed items with saturated pixels.
- `validate --steps` did not ask for all columns that `intensity-report`, `review-select`, `avg-build` and `avg-summary` read.
- The second line of the lifetime tables named version 1.1.0 in every version.
- **What to do:** run `consolidate` and the `avg-` steps again before you quote a number of images from the summary.

#### 530. LmProc: an image whose stored projection was gone could not be drawn again

When `meta/<base>.proj.npz` was deleted, `render` ended with an error for this image and moved its good PNGs to `png/_superseded/`. `convert` took the image as done and did not make the file again, and `qa_full_run` said that `render` computes it. Now `convert` makes the image again when the file is not there, `render` says that `convert` has to be run, and `qa_full_run` says the same. `analyse` computes the projection from the OME-TIFF, as before.

Up to 1.4.2: run `convert` for this image with `--match-base` and `--force`, then `render`.

#### 531. LmProc: the fit of a lifetime as long as the laser period could end at noise

The search for the time of the laser pulse started at the largest difference of two neighbouring bins. In a decay whose lifetime is about as long as the laser period, with some 15,000 photons, that is often noise far from the pulse, and the fit could end there: 11 of 96 made-up decays of 12 and 20 ns at 80 MHz gave a wrong lifetime (0.01 to 3 ns, or 50 ns). Almost all of them are called `poor` in the column `quality`. The fit now also starts where the mean of half a nanosecond rises most, and takes that result only when its curve fits clearly better: 0 of the same 96 are wrong.

Up to 1.4.2: do not use a fit called `poor`; add up more pixels or set the laser to a lower rate for such lifetimes.

#### 568. LmProc `analyse`: a setting that was changed from or to `null` was not named

Also in 1.4.1 and earlier.

`analyse` keeps the figures and tables that were made with other settings and names these settings in a `WARNING` (known issue 122). When the old or the new value was `null` (`analysis.flim.fit.fit_window_ns`, `tail_end_ns`, `render.scale_bar.font_path`), there was no `WARNING`: after a fit window was taken out again, the table kept the lifetimes of the window. Now it is named like every other one.

Up to 1.4.2: run `--steps analyse --force` after such a change.

#### 560. LmProc: the edges of the detection band of an `.oir` stood as its excitation and emission wavelengths

Also in 1.4.1 and earlier.

For an `.oir`, Bio-Formats (8.0.0 and 9.0.0) can give the first edge of the detection band as `ExcitationWavelength` and the last one as `EmissionWavelength`: 430 and 470 nm for a channel excited at 405 nm. LmProc wrote them into the OME-TIFF, listed 430 nm as `excitation_line` in `<base>__spectral_windows.csv` and drew it in the figure. No microscope had this line. Now the excitation is the laser that the file names for the channel, and the emission wavelength is left out, because a band is no single wavelength. The record names both changes under `enriched`, and `metadata_corrections.csv` lists them. The table of `analyse` takes the lasers from the `.oir` itself, so it is right for an OME-TIFF of an earlier version, too.

**Up to 1.4.2:** take the wavelengths of the lasers from `<Laser>` in the OME-XML or from the software of the microscope, not from these columns.

#### 561. LmProc `convert`: lasers with the wavelength of another laser in the OME-XML of `.lsm` and `.oib`

Also in 1.4.1 and earlier.

- `.lsm`: Bio-Formats (8.0.0 and 9.0.0) gives the wavelengths of the light that was used to the lasers of the microscope in turn. A laser named `Diode 405-30` had 633 nm, and `HeNe633` 405 nm. Now a laser has the wavelength that its name states, and none when the name states no single line (`Argon/2`) and the wavelength can be that of another laser. It stays when the file has one laser only, or lasers without any name.
- `.oib` and `.oif`: a channel could refer to a laser of another wavelength (excited at 635 nm, laser of 488 nm). The reference is left out now. The wavelength of the channel is right when its laser was on (known issue 593).

The tables and figures of LmProc did not use these values. **Up to 1.4.2:** do not take a laser of these formats from `<Laser>` in the OME-XML.

#### 566. LmProc `convert`: every tile of a `.lif` tile scan has the date and the times of the first tile

Also in 1.4.1 and earlier. Bio-Formats (8.0.0 and 9.0.0) gives the tiles of a tile scan as images, all with the date and time of the first one, and `DeltaT` counted from it. In a public scan, tiles recorded 4 s and 8 s later had the same time. No image, no name and no pixel is wrong.

Now each tile has its own date and times, from the time stamps that LAS X wrote for the frames. Where they are missing or do not fit those of the first tile, `metadata_corrections.csv` says that the values are those of the first tile. The tiles of a scan stay in the folder of one date, also when it was recorded over midnight. **Up to 1.4.2:** take the time of a tile from LAS X.

#### 567. LmProc `convert`: the time between two time points of a `.lif` time series was the one that was set

Also in 1.4.1 and earlier; the fault of known issue 152 in another format. `TimeIncrement` in the OME-TIFF was 5 s for a public time series whose time points are 5.19 s apart. The times of the planes (`DeltaT`) were right, and the tables of `analyse` use those.

Now it is the mean time between the time points, or left out when they are not at equal intervals. `convert` names the images of an earlier version that have the wrong one. **Up to 1.4.2:** take the interval from `DeltaT`.

#### 563. LmProc `analyse`: the frames of a PTU export were taken for Z planes, so the mask left out most pixels

Also in 1.4.1 and earlier. **Lifetimes can be wrong.** Only for a FLIM image whose photons were read from a PTU export of LAS X with more than one frame (a scan that was repeated). The mask (`mask_min_photons_per_pixel`, 20) was applied to each frame and not to the pixel. In a made-up image of 300 and 100 photons in a pixel, recorded in 10 frames, the dim half was left out: a lifetime of 4.0 ns alone in place of 4.0 and 1.0 ns. With fewer photons in a frame no pixel was left.

Now the frames are added first. An export with as many frames as the acquisition has Z planes is still taken for a stack. The column `decay_source` of the table of the fits says which was done. **Up to 1.4.2:** set `mask_min_photons_per_pixel` to 0, or to 20 divided by the number of frames.

#### 564. LmProc `analyse`: lifetimes of a LAS X fit that was never made

Also in 1.4.1 and earlier. LAS X keeps the start values of a fit that nobody made in the file. The table `lasx_fitparams` had mean lifetimes that LmProc derived from them, like those of a real fit. The rows of LAS X itself said `Valid = 0`.

Now no value is derived when LAS X marks no parameter as valid and its chi-square is 0. **Up to 1.4.2:** do not use the derived rows of a channel whose parameters all have `valid` 0.

#### 562. LmProc `analyse`: places of a mosaic that no tile covers were counted as measured, and nothing said so

Also in 1.4.1 and earlier. Bio-Formats fills the places between the tiles of a mosaic with one value. Means, percentiles, histograms and the background of `analyse` count them.

The numbers stay, but now a WARNING, `analysis_skipped.csv` and a column in `intensity_stats` give the number of these pixels. It is known only where the second decoder of `convert` compared the image. **Up to 1.4.2:** look at the image; `pixels_in_no_block` in the conversion record has the number.

#### 565. LmProc `analyse`: one detection band for a whole wavelength scan of a `.lif`

Also in 1.4.1 and earlier. In a wavelength scan the detection band moves at each step, and the settings in the file hold one of them only. The table and the figure of the spectral windows gave this one for the image.

Now the band is missing, with the reason. **Up to 1.4.2:** do not use the band of a wavelength scan.

#### 569. LmProc `analyse`: wrong excitation lines of an earlier version stayed in the tables of `.czi` and `.oir`

Only in trials of 1.5, which correct known issues 475 and 560. After an update the tables of an earlier run were kept, and nothing said that their excitation line can be the best wavelength of the dye or the edge of a band.

Now such a table is made again.

#### 571. LmProc `convert`: the objective of a `.vsi` was the name of a mirror

Also in 1.4.1 and earlier. cellSens writes the objective and the filters and mirrors of the light path under one name, and Bio-Formats (8.0.0 and 9.0.0) can take the last one: `<Objective Model="D405/488/561/640">` for an `UPLSAPO S`. The magnification, the numerical aperture and the pixel size are right.

Now it is the first name, as in the table of `analyse`, and `metadata_corrections.csv` has a row. **Up to 1.4.2:** take the objective from `<name>__spectral_windows.json`.

#### 573. LmProc `catalog`: a good copy of a `.czi` was left out as the duplicate of one that could not be read

Also in 1.4.1 and earlier. **An image can be missing.** Whether a `.czi` can be read depends on its name and on the files beside it too. When the copy that was chosen could not be read (`... (high resolution).czi` beside a file without the brackets), another copy with the same bytes and a good name was left out as its duplicate. `catalog` named the unreadable file, but not that a good copy was there.

Now the next copy is opened in its place, as known issue 209 did for copies with another header. **Up to 1.4.2:** look in `catalog_files.csv` for a duplicate whose `canonical_copy` is `unreadable`, and take the unreadable file out of the source folder.

#### 570. LmProc `render`: a display group was lost when the folder of its images got another name

Also in 1.4.1 and earlier. The folder of an image changes with its date (UPGRADING, entry 100) or with a name in `sessions.csv`. `render.display_groups` still names the earlier folder. The images were then drawn each on its own range, so a control can look as bright as the sample. The exit code was 1, but the message did not say why.

Now a WARNING names the earlier and the present name of each image, and says that the pictures are not those of the group. **Up to 1.4.2:** when `render` says that members of display groups were not rendered, compare the names in the configuration with the column `out_folder` of `catalog_series.csv`.

#### 572. LmProc `catalog`: files with pixels that cannot be read were passed over

Also in 1.4.1 and earlier. **An image can be missing.** Two cases:

- The first file of a recording is not there (the `.oir` of `name_00001`, the `.oif` of a folder `name.oif.files`, the `.vsi` of a folder `_name_`). Nothing named it, and for two of them `catalog_files.csv` said that the pixels were read.
- On Windows, a file whose path has more than 259 characters is listed and cannot be opened. For the pixel files of a `.vsi` no message came from `catalog`.

Now a WARNING names each recording without its first file, and a path that is too long is in `access_denied.csv` with its length, with exit code 1; the `.vsi` or `.oif` that it belongs to is refused. **Up to 1.4.2:** compare the number of recordings with that in `catalog_series.csv`.

#### 574. `lmproc.qc flim-flags`: the lifetime of another detector

Also in 1.4.2 and earlier.

- The FLIM channels of a file are numbered in the order of the detectors that were in use. Channel 1 was taken for `HyD NDD 1`, channel 2 for `HyD NDD 2`. With NDD 1 switched off, the row of NDD 2 got the decay of NDD 3: 3.0 ns in place of 1.0 ns in a made-up study. No file of this kind was at hand; whether LAS X numbers them so is not checked.
- Corrected: the detector name that `analyse` writes beside each channel decides, also when it is none of `HyD NDD 1` to `3`: the decay of such a detector is given to none of them. Without a name it is as before.
- **What to do:** look into `<base>__flim_fits.csv`, columns `channel` and `detector`, for images that were taken with fewer than three detectors. Where channel 1 is not `HyD NDD 1`, run `flim-flags` and the steps after it again.

#### 575. `lmproc.qc flim-flags`: bin width and pulse rate were not compared with the file

Also in 1.4.2 and earlier.

- The step computes with `flim.tcspc_bin_ns` and `flim.rep_rate_mhz` of the configuration (0.09697 ns, 80 MHz). For a file with bins of twice this width it counted 13,845 photons where there are 7,153, which passes the limit of 10,000. The fitted lifetimes were right.
- Corrected: an image whose `__flim_summary.json` states a value that differs by more than 1 % stops the step with exit code 1. The message names both values. Where the summary states no bin width, the times in the decay table are compared. An image that table 04 marks as not assessable gets a `WARNING` and does not stop the step, because no flag uses its values.
- **What to do:** compare `tcspc_resolution_s` and `frequency_hz` in `<base>__flim_summary.json` with your configuration. Where they differ, set the right values and run `flim-flags` and the steps after it again.

#### 576. `lmproc.qc avg-build`: Z profile of a stack below its background

Also in 1.4.2 and earlier.

- When every plane mean lies below the background of the image, the profile was divided by 1e-9, and the page showed values such as -4.1e9 for a profile normalised to 1.
- Corrected: such a stack is left out, and the page names it. The page also gives the right reason when it has no emission profile.
- **What to do:** do not use the Z profiles of a page whose axis is not between 0 and 1.

#### 577. `lmproc.qc`: documents with the flags of before when `consolidate` was left out

Also in 1.4.2 and earlier.

- After a new `intensity-flags`, the steps `avg-thumbnails`, `avg-build` and `avg-summary` ran without `consolidate` and showed the old flags.
- Corrected: `consolidate` keeps the SHA-256 of the cells of the tables that it joins in `inputs_of_consolidate.csv`. The `avg-` steps stop with exit code 1 when one of them has changed; a table that a spreadsheet saved again with the same cells has not. For a study that an earlier version consolidated, the flags themselves are compared, but not the visual scores.
- **What to do:** run `consolidate` and the `avg-` steps again after the last change of flags or visual scores.

#### 578. `lmproc.qc`: a second laser line was dropped, and dates in the form of a spreadsheet

Also in 1.4.2 and earlier.

- Of two laser lines beside 1045 nm `flim-flags` kept the first and called the image single-line. A date such as `1/1/2000` in table 04 ended `avg-build` with `No such file or directory`, because it is part of a file name.
- Corrected: two such lines count as not recorded, with a `WARNING`, so that the lifetimes are not assessable. A line whose power is 0 % was off and does not count. The name of the document has `-` for `/`, and `validate` names dates that are not written as YYYY-MM-DD.
- **What to do:** do not use the lifetime flags of images with two lines beside 1045 nm. Write dates as YYYY-MM-DD.

#### 579. LmProc `report`: sentences of the methods text that did not hold

Also in 1.4.2 and earlier.

- The text said that emission wavelengths were re-assigned for every `.vsi`, and that FLIM channels were preserved for every `.lif`. It called all projections of time series projections over T, although half of the PNGs show the first time point. It described the scale bars by the settings of now, not by those of the pictures. It called every TIFF previously exported, gave the percentiles of channels without a known kind to transmitted light, and did not mention files that could not be read.
- Corrected: these sentences follow the tables of what was done. A `WARNING` at the end of `report` counts the files that could not be read.
- **What to do:** run `--steps report` again and compare the text with the one that you used.

#### 580. LmProc `catalog`: an excluded folder in another spelling was converted

Also in 1.4.2 and earlier.

- With `sources` on a mapped drive letter and `exclude_paths` with the name of the share (`\\server\share\raw\old`), or the other way round, nothing was excluded, and no message said so. The same with a symbolic link.
- Corrected: an entry that lies in no source as it is written is compared by its real folder. A link inside a source is left out as a link; the folder that it points to stays when it lies in a source, too. A `WARNING` names an entry that lies in none of the sources.
- **What to do:** look into `excluded_paths.csv`: each folder that you exclude has to be there.

#### 581. LmProc `catalog`: output names lose signs that name a condition

Also in 1.4.2 and earlier.

- Output names hold only the letters A to Z, digits and `. _ + -`, and do not begin or end with `-`. So `-Auxin/Image1` becomes `Auxin__Image1`, in the same output folder as `+Auxin__Image1`, `10 µM` becomes `10_M`, and `Δatg5` becomes `atg5`. The tables name the source of each image.
- The description of a session keeps no `+` and no `-`, also not in brackets as in `WT (-)`, and the end of a long name is cut.
- Not corrected, but named: a `WARNING` lists these images, with the output name and what it lacks. The names are the same as before.
- **What to do:** check the output names of such images against the column `source_relpath` of `worked_up_images.csv` before you use them in a figure.

#### 582. LmProc on Windows: `sessions.csv` open in a spreadsheet program

Also in 1.4.2 and earlier.

- `catalog` read every source file and then ended with a traceback, because it could not replace the table. So did `report` with `METHODS_batch_conversion.md` open in a text program.
- Corrected: both are tried before the run starts, as the other tables are since 1.5.0. Exit code 2, and nothing is run.
- **What to do:** close these files before a run.

#### 583. `lmproc.qc avg-build`: images that are not assessable were shown as images without evidence

Also in 1.4.2 and earlier.

- `treatment_flags.csv` calls an image without a usable reference and without a visual score "not assessable". The averaged documents counted it under "no evidence" and drew it in the same colour.
- Corrected: "not assessable" is a class of its own on every page and in the table beside the document.
- **What to do:** compare the number of images without evidence in a document with the column `evidence_summary_posthoc` of `treatment_flags.csv`.

#### 584. `lmproc.qc consolidate`: a traceback in a study without a second round of scores

Also in 1.4.2 and earlier.

- In a small study, `review-select --round 2` can have no image left. `consolidate` then ended with `FileNotFoundError`.
- Corrected: the scores of the first round are used, and a note says so. Without the first round the step stops with exit code 1 and names the missing table. Empty rows, which a spreadsheet can leave at the end of a table of scores, are left out.
- **What to do:** nothing; no table was written.

#### 585. LmProc `catalog`: an excluded file in another spelling was converted

Also in 1.4.2 and earlier.

- As known issue 580, for `exclude_files`. A folder in `exclude_files` and a file in `exclude_paths` excluded nothing, and no message said so.
- Corrected: `exclude_files` is compared as `exclude_paths` is, and a `WARNING` names entries of the wrong kind.
- **What to do:** look into `excluded_paths.csv`: each file that you exclude has to be there.

#### 532. LmProc `convert` on Windows: with 32 or more jobs no file was converted

Also in 1.4.1 and earlier. Windows waits for 63 things at once, and each worker process needs two of them. With `--jobs 32` or more, and as many source files, `convert` ended with `ValueError: need at most 63 handles`.

Now at most 31 are started on Windows, and `run.log` says so. **Up to 1.4.2:** use `--jobs 31` or less on Windows.

#### 593. LmProc: the excitation line of an `.oif` or `.oib` channel can be a laser that was off

Also in 1.4.1 and earlier. The file states a wavelength with each channel, and in a list which lasers were on. In a public `.oif` the channel states 488 nm, and only the laser of 635 nm was on. The table, the figure `<base>__spectral_windows` and the OME-XML had 488 nm.

Now such a wavelength is taken out, and `metadata_corrections.csv` names the lasers that were on. When the file does not say of every laser whether it was on, nothing is changed. **Up to 1.4.2:** compare the excitation of these formats with the laser settings in the microscope software.

#### 594. LmProc `analyse`: one laser line for all steps of an excitation scan of a `.lif`

Also in 1.4.1 and earlier. In an excitation scan (axis Λ) the laser is another one at each step, and the settings hold one of them. The table and the figure showed it as the line of the whole scan. Now they show none, and `spectral_missing.csv` says why. Shown with a public file whose axis was changed; no public excitation scan with a wrong line is known.

#### 595. LmProc `analyse`, FLIM: a PTU export in which a detector has no photon

Also in 1.4.1 and earlier. `ptufile` leaves out the channels before the first and after the last one with photons. The next detector took the place of a dark one: its lifetime stood in figures under the wrong detector, and the analysis ended with an `IndexError`.

Now an export with another number of channels than the acquisition has detectors is not used, and a `WARNING` says so. With `fit.source: auto` the decay that LAS X stored is fitted. Shown with made-up files. **Up to 1.4.2:** do not use the FLIM figures of an acquisition whose analysis ended with this error.

#### 596. `lmproc.tools.qa_full_run`: a channel without a valid model could be missing in the table

Also in 1.4.1 and earlier. When the tail fit of a channel worked, or another channel was fitted, `flim_fit_summary.csv` did not say that no reconvolution model of the channel was valid. Now each such channel has a row `NOT FITTED` with the reason, and `qa_summary.json` lists them under `flim_channels_not_fitted`.

#### 597. LmProc `analyse`, FLIM: the apparent lifetimes of the phasor are not exact when the bins do not fill the laser period

Not corrected; also in 1.4.1 and earlier. The phasor is divided by that of the instrument response, which is exact only over a whole period. Calculated without noise for 80 MHz and 128 bins of 97 ps, where 0.9 of a bin is missing: 4.0 ns gives 4.03 ns by phase (+0.8 %), and 8.0 ns gives 8.44 ns (+5.5 %). With a pulse late in the window it is more: 4.14 and 9.08 ns. This concerns `tau_phase_ns`, `tau_modulation_ns` and the phasor plots and maps. The fitted lifetimes are not concerned: use these.

#### 598. LmProc `convert`: an image with damaged planes had the status `ok`

- The second decoder found planes whose data are damaged in the source file, and only a `WARNING` and the column `second_decoder_reason` said so. The status was `ok`, and the exit code 0. Every release before this check said nothing at all.
- Bio-Formats can give wrong pixels for such planes without an error, so a figure or a measurement could rest on them.
- Corrected: such an image fails (UPGRADING, entry 404).
- Up to 1.4.2: no step finds such planes in `.czi`, `.lsm`, `.oib`, `.oif`, `.oir` and `.vsi` files. Look at the images.

#### 599. LmProc: a stated camera offset was refused as a background

Also in 1.4.2 and earlier.

- `analysis.intensity.background.camera: {method: constant, value: 100}` ended every step with exit code 2: `value` "is not a known configuration key". The same held for `integrating` and `unknown`, although the word `constant` was listed as valid and the calculation takes it.
- Corrected: each class of detector takes `constant` with a `value` and `mip_percentile` with a `percentile`; a method without its number is refused with the reason (UPGRADING, entry 274).
- Up to 1.4.2: subtract the offset from the means in `<base>__t_profile.csv` yourself.

#### 586. LmProc `convert`: an accepted pixel size stayed after a change back to `refuse`

Also in 1.4.2 and earlier.

- An image whose two pixel sizes differ and that was accepted with `convert.on_pixel_size_mismatch: ome` or `vendor` stayed in use, with its scale bar, after the setting had been changed back to `refuse`. A `WARNING` named it; the exit code was 0.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 406.
- **What to do** up to 1.4.2: run `convert` with `--force` and `--match` for the images that the `WARNING` names.

#### 587. LmProc `catalog`: letters with accents became an underscore in output names

Also in 1.4.2 and earlier.

- `Größe` became `Gr_e` and `Léa` became `L_a` in the names of output folders and files, and another name when macOS had stored the letter as two signs. The tables named the source of each image rightly.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 407.

#### 203. LmProc: a Nikon `.nd2` was held as undated

Also in 1.4.2 and earlier.

- An `.nd2` holds its date, but Bio-Formats (8.0.0 and 9.0.0) does not give it. The images had the status `NODATE` and were not converted, or went to a folder `NODATE_...` with `undated.action: convert`.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 408. An older `.nd2` (JPEG 2000) and an `.nd2` without this number stay undated.

#### 456. Nikon `.nd2` of a colour camera: three grey pictures in place of a colour one

Also in 1.4.2 and earlier.

- Bio-Formats gives the three colours of such a file as three channels named Blue, Green and Red. Each was drawn in grey with a display range of its own, and there was no colour picture. The pixels in the OME-TIFF were right.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 411. Tried on two public files: every pixel of the PNG is the one of the file, and the dye Alizarin Red is red.

#### 457. Imaris `.ims`: the times of a time series were not in the output

Also in 1.4.2 and earlier.

- An `.ims` states the date and time of each time point, and Bio-Formats does not pass them on. The OME-TIFF had no `DeltaT`, and `time_s` in `<base>__t_profile.csv` was empty.
- Corrected: [docs/UPGRADING.md](docs/UPGRADING.md), entry 412. Times that begin on 2000-01-01 are a placeholder and stay out.

#### 588. Figures of `analyse` depended on the matplotlib settings of the computer

- Affected: LmProc up to 1.4.2, on computers with a `matplotlibrc` or with `MATPLOTLIBRC`. Letters, lines and the size of figures; no number, table or image pixel.
- Found in public `.vsi` and `.lif` files that were run with and without such a file: titles 16 pixels wider.
- Corrected: every figure starts from the settings of matplotlib itself (UPGRADING, entry 413). Test: `tests/lmproc/test_figures_as_documented.py`.

#### 589. LmProc, trials of 1.5: a wrong date for some older `.nd2` files

- NIS-Elements 3 and 4 added the milliseconds of the first picture to the Julian day of some files as if they were days. LmProc saw that the text date was another time, said so, and still filed the image under the wrong day. Never in a release: up to 1.4.2 an `.nd2` has no date (known issue 203).
- A file whose frames have lost their times had no date although its text states one.
- Corrected: UPGRADING, entry 408. Test: `tests/lmproc/test_what_the_file_states.py`.

#### 590. LmProc, trials of 1.5: which of two equal copies was converted depended on the computer

- Only for copies of an `.oif` or `.vsi` with the same pixels and another pixel size than the first file (known issue 353), when there were two or more of them with the same size: the first in the order of the folder was converted, and the other was called its copy. Pixels and sizes were the same.
- Corrected: the one with the shortest path, as for other copies. Found by a test that failed on one of three computers. Test: `tests/lmproc/test_cut_copies.py`.

#### 591. LmProc `analyse`: the second of two FLIM images of one name got the lifetimes of the first

- Two acquisitions of a `.lif` with the same name, each with FLIM data: `analyse` read the first of them for both, and nothing said so. Maps, phasors and decays too. Affected are 1.4.1 and 1.4.2 when installed with pip and liffile 2026.10.3 or later, by their code, and trials of 1.5. With liffile 2026.2.16, which the conda environment of these releases pins, such images were not told apart and got no FLIM results.
- No public file with two such images is known. Found with a made-up file with lifetimes of 2 and 4 ns.
- Corrected: UPGRADING, entry 414. Test: `tests/lmproc/test_published_promises_analysis.py`.

#### 592. LmProc `analyse`: 12-bit `.ims` files and reference images had the saturation value of 16 bits

- Affected: an `.ims` that Imaris made from a `.lif` of 12 bits, and the reference image of an `.oif` or `.oib` line scan. The saturation value was 65535 in place of 4095, so no voxel was counted as saturated. All versions up to 1.4.2.
- An `.ims` made from another format, or by another program, states no such number: its saturation value is still the maximum of the storage type. When the channels of an `.ims` state different numbers, the one of the last channel is taken, unless the image holds a higher value: Bio-Formats passes on one only.
- Corrected: UPGRADING, entry 415. Test: `tests/lmproc/test_lif_channels.py`.

#### 602. LmProc `catalog`: channel names that only contain `ph`, `trans`, `chl` or `uv`

- `pH3`, `S-phase EdU`, `PH-Halo` and `trans-Golgi` were taken for transmitted light: the channel was grey and missing in `merge_noTL`. `Durchlicht` and `Chlamydia` were drawn as chlorophyll, and `HUVEC` in blue. A transmitted-light detector with a colour in the file was drawn in that colour. Pixels and intensities were right. Also in all earlier releases.
- Corrected: these words count as words of their own, and the cell cycle, pH and phosphohistone H3 are known. `Chloroplast`, `Chloro` and `AutoChl` stay chlorophyll. An image that is converted already gets the same role and colour. A name that can be both (`PH-GFP`) stays `UNKNOWN`. When the name speaks weakly for transmitted light and the file states a colour, the channel is `UNKNOWN` and a `WARNING` names it. Test: `tests/lmproc/test_channel_names.py`.

#### 603. LmProc `catalog`: the catalogue repeated a height for rows that are times

- For a line scan in an `.oif`, `.oib` or `.lsm`, or an XT scan in a `.lif`, `physical_size_y_um` of `catalog_series.csv` held the value of Bio-Formats, which is the width of a pixel. The same held for an XZ scan whose rows are planes in an `.oif`, `.oib` or `.lsm`. The OME-TIFF and its record have had no such height since 1.4.1 (known issue 148); the scale bar goes by X and was right.
- Corrected: the cell is empty, and `vendor_pixel_size` in the column `enrich` says why. Test: `tests/lmproc/test_oif_pixel_size.py`.

#### 604. LmProc: a rule with an accented letter did not fit a name that macOS wrote

- An accented letter can be stored as one sign or as a letter and an accent. `exclude_dir_names`, `exclude_paths`, `constructs`, `--match` and the patterns of `duplicates` took the two for different: a folder to be excluded was converted, and an image got the label of the next rule. Also in all earlier releases.
- Corrected: both forms fit, and a `WARNING` names an entry of `exclude_dir_names` that fits no folder. Test: `tests/lmproc/test_names_in_any_spelling.py`.

#### 605. LmProc: `duplicates.prefer` in another spelling of a source folder was ignored

- With another case on Windows, a link or `..` in the path, the other copy was converted without a word. Also in all earlier releases.
- Corrected: the path is compared as `sources` is, and a `WARNING` names one that lies in no source. Test: `tests/lmproc/test_names_in_any_spelling.py`.

#### 606. LmProc: names of `.lif` images with letters beyond Latin-1 were wrong in output names

- Bio-Formats replaces letters such as ł or τ by other signs, and the output name was made from these: `Łódź` became `A_dz`. Also in all earlier releases.
- Corrected: output names, constructs and lost signs use the name as the file holds it (column `lif_name`). The name inside the OME-TIFF stays that of Bio-Formats. Test: `tests/lmproc/test_names_in_any_spelling.py`.

#### 607. LmProc `catalog`: folders of several samples could share one output folder without a word

- `P123456 leaf` and `P123457 leaf` gave the same description, because six digits were taken for a date. Also in all earlier releases.
- Corrected: six digits are taken out only when they are a date, and a `WARNING` names source folders that share an output folder by a proposed name. Folders that you confirmed in `sessions.csv` are not named. Test: `tests/lmproc/test_names_in_any_spelling.py`.

#### 608. LmProc: images of files that were left out stayed without a word

- After a file was put into `exclude_files` or deleted, its image, pictures and figures stayed in the output folder, also with a wrong scale bar. The advice to leave a file out did not say that this leaves out every image of a `.lif`. Also in all earlier releases.
- Corrected: `convert` names them in a `WARNING` and in `earlier_images.csv`, and the advice says so. Nothing is deleted or moved. Images of another configuration with the same `output_root`, whose source file is in its place, are counted in one line without advice. Test: `tests/lmproc/test_confirmed_pixel_sizes.py`.

#### 609. LmProc: an image with damaged planes stayed `ok` after `convert.on_incomplete_source` was set back to `refuse`

- Only an image that was converted with `convert` at first was concerned. The methods text did not mention such images.
- Corrected: the image is made again and refused, and the methods text has a TODO with their number. With the second decoder switched off it stays as it was accepted, and every run names the damage. Test: `tests/lmproc/test_confirmed_pixel_sizes.py`.

#### 610. LmProc `catalog`: a `.nd2` that is cut short and has no date was held as undated

- The exit code was 0, and nothing said that the file is not whole. Also in all earlier releases.
- Corrected: it is `unreadable` with the line `INCOMPLETE`, exit code 1. Test: `tests/lmproc/test_confirmed_pixel_sizes.py`.

#### 611. LmProc `convert`: a lost part of an `.ims` with LZ4 compression was `ok`

- LZ4 has no check sum. When a block of the file was zeros, wrong pixels were decoded by both decoders alike. Files with LZ4 are read since this version only.
- Corrected: 4,096 zero bytes or more inside a compressed block count as damage. In 51 blocks of 3 undamaged public files the longest run was 106 bytes. Fewer lost bytes, or other bytes in their place, are not seen: see the chapter of open issues on formats without a check sum. Test: `tests/lmproc/test_second_decoder_ims.py`.

#### 612. LmProc `convert`: an `.oib` or `.oif` with every plane damaged was `ok`

- When no plane gave a data type, nothing was said of the damage. With one whole plane it was found. Versions up to 1.4.2 do not find damage in LZW data at all.
- Corrected: each plane is named, and the image fails. Test: `tests/lmproc/test_second_decoder_vendors.py`.

#### 613. LmProc `analyse`: planes that are not in the file counted as measured zeros

- In a public `.czi` without 6 of its 16 planes the mean of one channel was 2.53 in place of 10.11. A time series that was stopped had the bleaching ratio 0. `convert` named the planes, the tables and figures did not. Also in all earlier releases, which refused some of these files.
- Corrected: such planes are left out of statistics, histograms, profiles and ratios, with a `WARNING`, a row in `analysis_skipped.csv` and the column `planes_not_in_the_file`. No ratio is given when a plane of the first or last time point is missing. Test: `tests/lmproc/test_analysis.py`.

#### 614. LmProc `analyse`: the stated camera offset was subtracted from deconvolved images

- Deconvolution takes the offset away. With `method: constant` the background-subtracted bleaching ratio of a made-up series was -0.04 in place of 0.60. Also in all earlier releases.
- Corrected: a deconvolved image gets the percentile as its background and no background-subtracted ratio, and the note says why. The background 0 of photon counting stays. A note also says so when the first mean is not above the stated offset. Test: `tests/lmproc/test_analysis.py`.

#### 615. LmProc: an `.oir` channel with several lasers had the last one only

- A channel that was excited with 488 and 561 nm had 561 nm, and a laser that was switched off counted when its percentage was left. No unchanged public file with a wrong line is known. Only in trials of this version; 1.4.2 gives the edge of the detection band (known issue 560).
- Corrected: every laser of the channel that was on is taken. The bands of a wavelength scan have the lasers of their one channel. Test: `tests/lmproc/test_light_sources.py`.

#### 616. LmProc `analyse`, FLIM: a tail fit was `ok` although a refused model fits clearly better

- The rule of known issue 438 was not applied to tail fits. In a made-up decay of 0.2 and 3.0 ns the tail fit gave 2.93 ns; the intensity-weighted lifetime is 1.88 ns. Also in all earlier releases.
- Corrected: the quality is `poor: a refused model fits clearly better`, and the reason names the model. Test: `tests/lmproc/test_flim.py`.

#### 617. LmProc: an image of one plane had a Z step

- A setting of the Z drive that was not used stood as `PhysicalSizeZ` and `z_step_um`: 0.042 µm in images of public `.lif` files, 1.0 and 7.15 µm in `.oir`. Also in all earlier releases.
- Corrected: an image of one plane has none, for every format. `metadata_corrections.csv` keeps the value. Test: `tests/lmproc/test_pixel_size_corrections.py`.

#### 618. LmProc `analyse`, FLIM: a second peak was named at the end of the decay, where there is none

- In a public `.lif` the fit moved the second peak to the last bin. That fit was `poor` for another reason. Also in all earlier releases.
- Corrected: a second peak at the end of the decay counts as a value at its bound, so that this model is not valid.

#### 619. SEmProc: a work folder that 1.5, then 1.4.2 and then 1.5 had used was taken for one of 1.5

- 1.4.2 leaves `settings.csv` and `made_by.csv` and writes other tables. 1.5 then used pixel sizes that it refuses itself. Only in trials of this version.
- Corrected: `made_by.csv` holds the SHA-256 of the rows of the main table of its step. Another table counts as one of a version before 1.5, and the later steps stop. Test: `tests/emproc/sem/test_sem_repeated_runs.py`.

#### 620. LmProc `lmproc.qc dup-apply`: a decision was carried out also when the pixels differ

- `duplicate_sets.csv` was not compared with the pixel hashes of `dup-hash`. With a wrong item in `keep_item`, or after one of the two images was replaced, an image took the treatment and the flag of another one and was not counted. Two images could be copies of each other, and then none was counted. All versions up to 1.4.2.
- Corrected: UPGRADING, entry 427. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 621. LmProc `lmproc.qc avg-summary`: the numbers of old documents beside the counts of now

- After a correction of table 04, `avg-summary` read the tables of the averaged documents as `avg-build` had left them when that step was not run again: counts and ratios were of different images. All versions up to 1.4.2.
- Corrected: UPGRADING, entry 425. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 622. LmProc `lmproc.qc consolidate`: the score by eye of an image that was replaced

- When an image was converted again from another file and measured again, it kept the score that the scorer had given to the image before. A dark image could be "visual evidence only". All versions up to 1.4.2.
- Corrected: UPGRADING, entry 424. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 623. LmProc `lmproc.qc`: flags of an image that was replaced

- When an image was converted again and `intensity-metrics` was not run again, `intensity-flags`, `intensity-report`, `consolidate` and `review-select` went on with the measurements of the image before and ended with exit code 0. The same with `intensity-metrics` run again and `intensity-flags` not. `avg-build` and `avg-summary` noticed the first (known issue 121).
- Corrected: UPGRADING, entry 423. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 624. LmProc `lmproc.qc intensity-flags`: a label that is cut off at the largest grey value could be "not above control"

- Saturated pixels (0.1 % or more) make the signal of the expected channel a lower limit. The ratio to the other channels was compared as if it were whole, so a label that was too bright for the detector could be called "not above control", which says that there is none. All versions up to 1.4.2. A saturated other channel was corrected before (known issue 395).
- Corrected: UPGRADING, entry 420. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 625. LmProc `lmproc.qc`: a positive control was known by the first word of its name

- `intensity-flags` compares `reference_class` with `vocabulary.positive_control_class`; `consolidate`, `review-select`, `intensity-report`, `avg-build` and `avg-summary` asked whether it begins with "positive". With another word in the configuration, positive controls were counted and described as references. A treatment whose name begins with "positive control" got no averaged document.
- Corrected: UPGRADING, entry 428. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 626. LmProc `lmproc.qc`: a step that could not write its table

- On Windows a table that is open in a spreadsheet program cannot be written. `consolidate` and `intensity-metrics` stopped then, and left marks by which the next steps took the old table for the new one. The same after a full disk or a closed terminal.
- Corrected: UPGRADING, entry 423. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 627. LmProc `lmproc.qc flim-flags`: the LAS X fit of a region as that of the whole image

- When LAS X had fitted a region that was drawn in the image, and not the whole image, `lasx_fit_tau_amp_ns` and `lasx_fit_tau_int_ns` in `flim_evidence_per_channel.csv` held the lifetimes of the region. These columns are for comparison; no flag uses them.
- Corrected: UPGRADING, entry 431. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 628. LmProc `lmproc.qc consolidate`: a further stain made a matched comparison "uninformative"

- `reference_excitation_match` compared all laser lines of two acquisitions. An image with one more channel than its references, which no criterion used, was said to share no line with them, and the summary counted it so.
- Corrected: UPGRADING, entry 429. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 629. LmProc `lmproc.qc intensity-report`: a projection that was not converted stopped the study

- A derived image with `assessability` "not converted" has its own flag, "not assessable", as the documents say. The check of `intensity-report` expected the flag of its parent, ended with exit code 1, and every later step refused the tables.
- Corrected: UPGRADING, entry 432. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 630. LmProc `lmproc.qc intensity-flags`: `c1_probability_by_chance` was that of one channel

- An image with several expected channels takes the highest flag of them. With two channels an image without label meets c1 in 9.75 % of cases, not in 5 %; the column and the documents said 5 %. No flag changes.
- Corrected: UPGRADING, entry 422. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 631. LmProc `lmproc.qc`: a corrected name was not seen in the documents

- After a date, name, organism or treatment was corrected in table 04 and `consolidate` was not run again, `avg-build` and `avg-summary` wrote the old one without a word. Only cells that decide a flag were compared (known issue 434).
- Corrected: UPGRADING, entry 426. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 632. LmProc `lmproc.qc dup-apply`: a reference was lost with its copy

- A copy was taken out of `control_items` also when the list did not name its original. The image then had one reference less than there are, and with two left it was at most "candidate".
- Corrected: UPGRADING, entry 427. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 633. LmProc `lmproc.qc`: sentences that named the limit of 1.4.2

- The averaged documents, the summary and `INTENSITY_METHODS.md` of trials of 1.5 called the highest reference the limit of criterion c1 in four places. Since UPGRADING entry 271 it is the 95 % prediction limit from three references on. The flags were right.
- Corrected: UPGRADING, entry 432. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 634. LmProc `lmproc.qc review-select --round 2`: the scores of round 1 with the key of another draw

- The codes of every draw are V001, V002 and so on. When a new key had taken the place of the one with which the scores were joined, round 2 repeated other images than those with these scores.
- Corrected: UPGRADING, entry 424. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 635. LmProc `lmproc.qc`: the documents did not say how often "candidate" is chance

- The ratio of an image without label is above that of its n references in about 1 of n + 1 images, and it is "candidate" then. `METHODS.md` said so; the averaged documents and the summary counted such images as "evidence of signal" and did not.
- Corrected: UPGRADING, entry 432. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 636. LmProc `lmproc.qc`: two items whose ids differ only in capital letters

- `IT-04` and `it-04` have one file of measurements on Windows and macOS, and the second image got the numbers of the first. An id with `/` ended in an error that did not name the cause.
- Corrected: UPGRADING, entry 430. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 637. LmProc `lmproc.qc intensity-flags`, trials of 1.5: different exposures within the references

- When one reference has another exposure than the image, the limit in counts per second can be above that in grey values. Criterion c1 was called met when the mean was above the second only, against its definition (UPGRADING, entry 273).
- Corrected: UPGRADING, entry 421. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 638. LmProc `lmproc.qc validate`: one text in `sig_strict` for different exposures

- Equal text in `sig_strict` is taken as equal settings. When a study left the exposure out of that text, images of 0.3 s were compared with references of 0.1 s in grey values, and no message said so.
- Corrected: UPGRADING, entry 430. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 639. LmProc `lmproc.qc flim-flags`: `own_fit_poor` was False beside the quality "poor"

- The column looked at the reduced chi-square only. A fit can be `poor` for other reasons: few photons, a large error of the lifetime, or a model that was refused and fits better. `own_fit_quality` beside it was right.
- Corrected: UPGRADING, entry 431. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 640. LmProc `lmproc.qc avg-build`: two small faults of the pages

- A group with stacks of two planes was called a group without a Z stack, and the legend of the dots ran over the right edge of the page.
- Corrected: UPGRADING, entry 432. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 641. LmProc `lmproc.qc dup-apply`: "identical pixels and timestamp"

- `treatment_source` of a relabelled copy said that the time was identical too. It was never compared.
- Corrected: UPGRADING, entry 427. Test: `tests/lmproc/qc/test_replaced_images_and_roles.py`.

#### 642. LmProc `lmproc.qc intensity-metrics`: right images were called wrong, trials of 1.5

- The step had rules of its own beside those of `analyse`. It counted the zeros of planes that are not in the source file, which `analyse` leaves out (613), took the 1st percentile where a camera offset was stated (UPGRADING, entry 274), and 0 for photon counting that was deconvolved. Each such image was a `MISMATCH`, and the later steps refused the study. Up to 1.4.2 the zeros counted on both sides, without a message.
- Corrected: UPGRADING, entry 434. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 643. LmProc `lmproc.qc intensity-flags`: "not above control" while one of two labels could not be judged

- For an image with several expected channels, one of which was saturated (624) or had another exposure than its references (393), the flag came from the other channel, and nothing said so. 1.4.2 gave "candidate" in the case of the exposure.
- Corrected: UPGRADING, entry 433. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 644. LmProc `lmproc.qc`: the steps that a message named were not enough after a correction of table 03

- After a corrected `em_class`, `name` or `exposure_s` the message asked for `intensity-flags` and the steps after it. The measurements depend on these columns too. Done as written, the steps ended with 0 and a wrong flag, or, for an exposure, with a stop of `avg-build` that named no way out. Also in 1.4.2.
- Corrected: UPGRADING, entry 435. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 645. LmProc `lmproc.qc`: two exchanged images that were put right kept each other's flags

- Another `tif_path` in table 04 was taken for an archive that had been moved, and nothing was compared. Also in 1.4.2. In the trials of 1.5 an image that was marked as not converted while its OME-TIFF was still there stopped the whole study.
- Corrected: UPGRADING, entry 435. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 646. LmProc `lmproc.qc`: the right file in place of a wrong copy stayed "identical pixels"

- The image kept the flag of the other one and was in no count, because the messages did not name `dup-hash` and `dup-apply`, and no later step looked. Also in 1.4.2.
- Corrected: UPGRADING, entry 435. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 647. LmProc `lmproc.qc avg-summary`: documents with the scale bars of before

- After a corrected pixel size the message named every step but `avg-build`. The summary then accepted the old documents, whose bars had the wrong length. Also in 1.4.2.
- Corrected: UPGRADING, entry 435. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 648. LmProc `lmproc.qc consolidate`: the lifetime flag of an image that was replaced

- The lifetime flags did not say which images they were made from, and the messages did not name `flim-flags`. Also in 1.4.2.
- Corrected: UPGRADING, entry 435. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 649. LmProc `lmproc.qc avg-build`, trials of 1.5: an image that was replaced was called scored in another channel

- The sentence on the cover was wrong. The score was not used, as it should be.
- Corrected: UPGRADING, entry 436. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 650. LmProc `lmproc.qc consolidate`, trials of 1.5: scores were dropped after a corrected class

- In archives without a SHA-256 in the conversion record (1.2.0 or earlier, or no record), one channel more or less in the measurements was taken for another image. The `WARNING` for images that were replaced did not say that a new draw can give the images other codes and their pictures other grey levels, so that all of them have to be scored.
- Corrected: UPGRADING, entry 436. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 651. LmProc `lmproc.qc avg-summary`, trials of 1.5: a new session made the documents of the others "changed"

- The running number of the comparison groups was compared. It moves when the images of a new session stand before the others in table 04.
- Corrected: UPGRADING, entry 438. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 652. LmProc `lmproc.qc dup-apply`: a third identical image was not named

- When two of three identical images had a decision, the third was counted on its own without a message. Also in 1.4.2.
- Corrected: UPGRADING, entry 437. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 653. LmProc `lmproc.qc avg-summary`, trials of 1.5: a log that a spreadsheet program saved

- `FALSE` in place of `False` in `avg_build_log.csv` was enough for "no longer there" and "without a document" for every group.
- Limit: a date that the spreadsheet program wrote so that day and month cannot be told apart, such as `2/1/2000`, is still refused. Run `avg-build` again.
- Corrected: UPGRADING, entry 438. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 654. LmProc `lmproc.qc consolidate`, trials of 1.5: scores of new images beside the earlier ones

- A key and a table of scores that both hold two draws were called "of different draws", and replaced images were then not looked for. The scores were used rightly.
- Corrected: UPGRADING, entry 436. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 655. LmProc `lmproc.qc consolidate`: an image with two scores ended in `AssertionError`

- This happened when round 1 was drawn again after round 2. Also in 1.4.2.
- Corrected: UPGRADING, entry 436. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 656. LmProc `lmproc.qc dup-apply`: a copy of a copy, and a wrong reason

- A relabelled copy of a relabelled copy took its label before or after the other one got its own, by the order of the rows. It is in no count. Also in 1.4.2. Of two copies of one reference, the trials of 1.5 called the second a copy of "no reference of its class".
- Corrected: UPGRADING, entry 437. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 657. LmProc `lmproc.qc`, trials of 1.5: two numbers that said something else

- The share of saturated pixels in `reason` is that of the tissue mask, and the text said "of the pixels". METHODS gave 20 % and 10 % for "candidate" by chance with 3 and 5 references; right are about 21 % and 14 %.
- Corrected: UPGRADING, entry 433. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 658. LmProc `lmproc.qc`: two exchanged images with files of one name kept each other's flags

- Neighbour of 645. Without the SHA-256 of both images (measurements of 1.4.2 or earlier, or no conversion record) another `tif_path` was compared by the name of the file and its size. Two session folders can hold files of one name and size. Also in 1.4.2.
- Corrected: session folder and name are compared. UPGRADING, entry 435. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 659. LmProc `lmproc.qc`, trials of 1.5: two names that Python reads as one number were one

- The plant lines `2_11` and `21_1`, or the clones `1E3` and `10E2`, were one group in `avg_build_log.csv`: `avg-build --group` removed the line of the other one, and `avg-summary` accepted its document of before. A treatment, class or channel name that was changed from one to the other was no change for `intensity-flags`, `flim-flags` and the steps after them. The flags and the documents themselves were not mixed.
- Corrected: names are compared as text; only channels, exposure times and band limits are read as numbers. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 700. LmProc `lmproc.qc intensity-metrics`: a result with the zeros of missing planes was kept

- Neighbour of 642. When 1.4.2 had measured a stack with planes that are not in the source file, the step took that result from its cache and ended with 0: in a made-up stack a mean of 179.99 in place of 239.98. Without the cache it refused, and named a second conversion as the only cause.
- Corrected: such an item is measured again, and the message names `analyse` of 1.4.2 or earlier as a cause. UPGRADING, entry 434. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 701. LmProc `lmproc.qc consolidate`, trials of 1.5: a right score was "in another channel"

- Neighbour of 643. Where the flag of an image with two expected channels moved to the one that could not be judged, its score, made on a picture of the other one, was called wrong, and the whole review was asked for again.
- Corrected: for an image that is "not assessable", a picture of each channel that was compared is a right one. UPGRADING, entry 433. Test: `tests/lmproc/qc/test_out_of_date_results.py`.

#### 660. SEmProc: a picture whose end was never written was `ok`

- A copy that broke off in a file that already had its full size ends in zeros. In a public picture that was cut in this way the mean was 51.9 in place of 89.5. Also in all earlier releases.
- Corrected: zeros up to the end of the file are named when they begin at a multiple of 4,096 bytes inside a row of the picture. No false alarm in 431 public pictures, 127 of which end in black; 78 of 78 cut copies were found. Not named: a cut that falls on the beginning of a row, and a compressed picture. Test: `tests/emproc/sem/test_sem_pictures.py`.

#### 661. vEmProc `session-read`: a control of the regions could pass by luck or be missing without a word

- A control passed when its value was 3 times that of the exchanged order, also when both were near zero, and the outlines of the regions were then not looked at. A label image with an unlabelled background, an image of one slice and a square image beside another one were not tested, and nothing said so. Concerns made-up sessions; no real session in the wrong order is known.
- Corrected: a value that noise alone can give does not pass, the outlines are always compared, and the `WARNING` comes whenever no region was tested. Test: `tests/emproc/vem/test_session_read.py`.

#### 662. vEmProc `session-read`: right sessions of stacks with black padding on two sides were refused

- 9 of 12 made-up aligned stacks ended with exit code 1; 12 of 12 in 1.4.2.
- Corrected: grey values alone do not fail a control when the outlines show that the order is right. Test: `tests/emproc/vem/test_session_read.py`.

#### 663. SEmProc: a pattern of `exclude_globs` that fits nothing was not named

- With `\\` between the folders, another case or a typing error nothing was left out. On Windows with Python 3.11 a linked folder that was called `not scanned` was scanned. Also in all earlier releases.
- Corrected: a `WARNING` names the pattern, and a linked folder is not entered. Test: `tests/emproc/sem/test_sem_repeated_runs.py`.

#### 664. vEmProc: later steps did not say that the order of x and y was not confirmed

- After `session-read` ended `FAILED` or `NOT DECIDED`, `morpho`, `traced` and `mesh` alone ended `ok` without a word. Shapes, areas and numbers of objects are wrong in an exchanged session. `versions` did not name a `damaged_marker` that fits no folder. Also in all earlier releases.
- Corrected: one `WARNING` each. No exit code changes.

#### 665. LmProc: a TODO for a folder that is gone, and a section that is missing

- The methods text and the log asked for the organism of folders whose files are not there any more. A configuration without the section `tiff` or `render` ended with a `KeyError` for each image. Also in all earlier releases.
- Corrected: only folders of the present catalogue count, and a missing section is refused before the run (exit code 2).

#### 666. LmProc: output names that Windows keeps for devices

- An image `(aux).czi` or `nul-.czi` got the name `aux.ome.tif`, which many versions of Windows cannot make. Also in all earlier releases.
- Corrected: such an image is called `image_aux`. Test: `tests/lmproc/test_names_in_any_spelling.py`.

#### 667. LmProc: after a change of `timezone` the methods text named a zone that the folders do not have

- This happened when only `render` or `report` was run after the change. Also in all earlier releases.
- Corrected: the catalogue keeps its zone (column `timezone`), the methods text names that one, and a `WARNING` says that `catalog` has to run. Test: `tests/lmproc/test_names_in_any_spelling.py`.

#### 668. LmProc: snapshots were called pictures of a colour camera, and phases time points

- The methods text called snapshots of LAS X pictures of colour cameras, and `analysis_skipped.csv` brightfield images. It counted the detector phases of a `.czi` as time points without saying so. It also said that dye names are used for every format; they are for `.lif`, `.oif` and `.oib`. Also in all earlier releases.
- Corrected: the sentences name both cases.

#### 669. `lmproc verify`: a source file with damaged planes ended with `0 failed`

- The `WARNING` named the planes, but the exit code was 0. Concerns images of 1.4.2 and those of `on_incomplete_source: convert`.
- Corrected: a row `FAIL`, exit code 1. Test: `tests/lmproc/test_confirmed_pixel_sizes.py`.

#### 702. LmProc, trials of 1.5: the laser of one channel of an Olympus `.oir` stood with another

- The settings in the file list the channels in the order in which they were recorded, phase by phase (`CH4`, `CH2`, `CH3`), and the image has them in the order of their names. `spectral_windows.csv` took one for the other: in a public file (Zenodo 14895059) 488 nm stood with `CH3`, which was excited at 594 nm. Pixels, names of channels and detection bands were right. No release had this: 1.4.2 gives the edge of the detection band (known issue 560).
- Corrected: the channels are matched by their names, also for `ExcitationWavelength` in the OME-TIFF, which was left empty for such files. Where the names do not fit, no laser is given, and `spectral_missing.csv` has the reason. Test: `tests/lmproc/test_light_sources.py`.

#### 703. LmProc `convert`: a cancelled scan in a `.vsi` came out as a white image without a word

- An `.ets` file that holds no tile (292 bytes) is a scan that was cancelled. Bio-Formats gives the background that the file states for every pixel, and only the general `WARNING` that Bio-Formats alone read the image was given. Seen in a public slide (Zenodo 2649233), two of its images. Also in all earlier releases.
- Corrected: the `WARNING` of planes that are not in the file, which names the image. It is converted, as other images with such planes are; do not use its numbers. UPGRADING, entry 453. Test: `tests/lmproc/test_second_decoder_vsi.py`.

#### 707. LmProc: names, colours and wavelengths of the channels of a `.vsi` could stand with other channels

- **What happened.** Bio-Formats lists the names of the channels without their numbers and leaves out an empty one. When a channel before others had no name, or the file listed the channels in another order than their numbers, LmProc gave the names to the wrong channels, without a word: of a channel without a name, GFP and mCherry it made GFP, mCherry and mCherry. Role, colour, merged pictures, tables and file names of the pictures followed. The pixels are right. Emission wavelengths and exposure times could be exchanged in the same way. In all earlier releases.
- **How it was found.** By a review, on files that were made for it. In the public files that we have, all channels have names and stand in order, and nothing changes.
- **Corrected.** Names, wavelengths and exposure times are read from the `.vsi` by the number of the channel (`lmproc/vsi_channels.py`). Where the file does not show which channel is which, no channel gets a name, and a `WARNING` says so. An image that an earlier version converted with exchanged channels is made again. UPGRADING, entry 454. Test: `tests/lmproc/test_vsi_channels.py`.

#### 708. LmProc `catalog`: a small colour image in a `.vsi` was taken for the preview

- **What happened.** Every 8-bit colour image of at most 1,024 pixels on its longer side counted as the small overview that cellSens writes. An image of a colour camera of this size, for example 960 x 600 pixels, was not converted. Alone in its file, the file was `header_only`, with the wrong sentence that the folder with its pixels is missing; beside larger images, as a small region of a slide scan, only the row `skip:thumbnail` in `catalog_series.csv` showed it, and the exit code was 0. In all earlier releases.
- **How it was found.** By a review, on files that were made for it.
- **Corrected.** An image whose pixels lie in an `.ets` file, or that the `.vsi` names as an image with pixels in itself, is converted whatever its size. UPGRADING, entry 455. Test: `tests/lmproc/test_vsi_channels.py`.

#### 709. LmProc: a good image was set aside when its source file was cut short later

- **What happened.** Since 1.4.0 an image stays in use when its source file becomes incomplete after the conversion (known issues 204 and 280). That did not hold for an `.oib` or `.oif` that was cut anywhere, nor for an empty `.ims` or `.vsi` (in 1.5.0rc1 also an empty `.oir`): LmProc did not see that these files are incomplete and took them for other recordings. `render` and `report` left the image out, and `convert` moved the good OME-TIFF to `_superseded/`. Nothing was deleted.
- **Corrected.** An empty file of any format, an `.oib` that ends before the last data that its own tables name, and an `.oif` whose text ends inside a line are incomplete. `check_sources` names them, too, and `convert` refuses them. About 90 whole public `.oib` and `.oif` files are complete by this check, among them one that ends with its last byte of data and not with a full sector. Not found: the text of an `.oif` that was cut exactly between two lines behind its list of files. UPGRADING, entry 456. Test: `tests/lmproc/test_complete.py`.

#### 671. LmProc `analyse`: 100 grey levels were taken off as the offset of a camera in scanned images

- A `.czi` or `.nd2` from a laser scanning microscope has no camera, but without a dye setting its channels counted as those of one. The background-subtracted background and the values above it (bleaching ratio, mean above background) were then wrong; raw values were right. Concerns `method: constant` of the class `camera`, which is not the default. Also in all earlier releases.
- Corrected: what the file states of the detector, the pinhole and the kind of microscope decides. A `.nd2` that does not say it is not taken for a picture of a camera. A catalogue of 1.4.2 does not hold what the `.nd2` says: the image then counts as that of a camera, as before, and with `method: constant` a `WARNING` asks for a new `catalog`. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 672. LmProc `analyse`: planes that are not in the file still counted for images of 1.4.2, without the second decoder, and in colour pictures

- Known issue 613 was corrected for images that this version converts with the second decoder. The record of 1.4.2 has the number of such planes only, and with `second_decoder.enabled: false` nothing looked for them. In colour pictures the zeros stayed in every number. Also in all earlier releases.
- Corrected: when as many planes hold nothing but zeros as the record says are missing, or as a `.czi` with one image says, these are the ones, and `analyse` makes the tables again. In every other case (a `.czi` with several scenes, for example) a `WARNING` says that the zeros count as measured, also for images that are analysed already. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 673. LmProc `analyse`: planes that are only partly in the file counted as whole

- A recording that was stopped inside a plane has zeros below the last row. They lowered the mean of that plane and the bleaching ratio. Also in all earlier releases.
- Corrected: such a plane is left out as a missing one is, and the `WARNING` gives the number. When no plane of a channel is there as a whole (a mosaic with a missing tile, for example), its planes stay in the statistics, and the `WARNING` says that the zeros count. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 674. LmProc `convert`: the image of a disk that is away gave way to one of the same name from another disk without a word

- Two disks can hold a folder and a file of the same name. When the first was not connected and the second had its file, the OME-TIFF of the first went to `tif/_superseded/`, and the log said only that the source file is another one. Exit code 0. Also in all earlier releases.
- Corrected: a `WARNING` names the former source file, and says that the image in `_superseded/` can be the only one of it. Connect the disk and run again: the two then get two names. Test: `tests/lmproc/test_missing_planes_and_disks.py`, `tests/lmproc/test_source_state.py`.

#### 675. vEmProc `session-read`: sessions that are right ended `NOT DECIDED`

- Padding of an aligned stack decided the controls of regions: black raised the limit of chance above what a membrane gives (6 of 12 made-up stacks). Outlines that show the order did not count when no grey value decided. White failed right sessions, also in all earlier releases.
- Corrected: the controls of regions see padding as the mean grey value of the slice (not when the flat layer is most of the region, or of what is around it, as platinum or vacuum above a sample), and outlines that fall into strips in the exchanged order are a control of their own. When only they decided, or only how regions fit the image, a `WARNING` says that the image was not tested. Not changed: the control of a label image, see 695; and with white padding over more than 60 % of an image a right session can still end `NOT DECIDED`. Test: `tests/emproc/vem/test_session_read.py`.

#### 676. LmProc `catalog`: an empty source folder beside a full one was not named

- The place of a disk that is not connected is often an empty folder. The run ended with exit code 0 and "every requested step ran", and the images of that disk were missing in the tables of the day. Also in all earlier releases.
- Corrected: the folder is a row in `access_denied.csv`, and the exit code is 1, as for a folder that does not exist. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 677. SEmProc: with an empty source folder the outputs of its disk were moved aside

- Since the correction of known issue 206, outputs without a source go to `_superseded/`. An empty mount point moved the whole archive of a disk, with exit code 0. Only in trials of this version.
- Corrected: an empty source folder, or a folder that cannot be read, is an error, and no step moves anything in such a run; what stays is named. Folders that the system keeps closed on every drive (`System Volume Information`, `lost+found`) do not count. A source folder that still holds some file (`.DS_Store`, or a second disk below it) does not show that a disk is away: the files are moved, and the `WARNING` says to connect the disk. Test: `tests/emproc/sem/test_sem_repeated_runs.py`.

#### 678. LmProc `report`: the methods text named colours that the pictures do not have

- When `render` was left out after the change to this version, the tables and the methods text had the channel colours of now, and the pictures were still the grey ones of 1.4.2.
- Corrected: a TODO in the methods text gives the number of such PNGs. Colour pictures are left out of it. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 679. LmProc: transmitted light with a name in another language was drawn as fluorescence

- `Nomarski`, `Hoffman`, `champ clair` or `明視野` with a colour in the file was drawn in this colour and merged. Only in trials of this version; 1.4.2 draws such channels in grey.
- Corrected: these words count as transmitted light when the file states a colour; the channel is `UNKNOWN`, grey, and a `WARNING` names it. Test: `tests/lmproc/test_channel_names.py`.

#### 680. LmProc `catalog`: `session_containers` did not fit a folder with an accent that macOS wrote

- Two samples then shared one output folder. Also in all earlier releases. Two tables, `folder_date_issues.csv` and the column `duplicate_of`, showed names of `.lif` images as Bio-Formats spells them (known issue 606).
- Corrected. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 681. LmProc `catalog`: a year of the Buddhist calendar was taken as it stands

- A computer with the region Thailand can write 2569 for 2026. Seen with made-up files only. Also in all earlier releases.
- Corrected: a year from 2401 to 2699 is that of the Buddhist calendar, also on 29 February. For an `.nd2` the date comes from its day number, and the text is only compared with it, also with a year of two digits. Test: `tests/lmproc/test_missing_planes_and_disks.py`.

#### 682. SEmProc: a table saved as "CSV UTF-8" by a spreadsheet program ended a step with `KeyError('id')`

- Also in all earlier releases.
- Corrected: the mark in front of the first column name is skipped. The report says so when a cell was changed. A table with `;` between its columns, which such programs write in some regions, is refused with a message that says so. Test: `tests/emproc/sem/test_sem_repeated_runs.py`.

### SEmProc and vEmProc

- **206.** SEmProc, in all earlier releases: when a micrograph could not be read any more, or another file had its name, its earlier OME-TIFF, PNGs and histogram stayed under their names; a `WARNING` named them, but not the histogram. They are moved to `_superseded/` now and named in `errors.csv` (UPGRADING, entry 193).
- **300.** SEmProc, 1.1.0 to 1.4.2: with `catalog.on_calibration_mismatch: field_width` a stored field of view of any length was taken. `FOV=12.7 m`, where the micro sign was lost, gave pixels of 9.9 mm and a scale bar of 2000 mm, with the ordinary warning. A width that gives pixels outside 1 pm to 1 mm is now refused (UPGRADING, entry 190). The default setting refused such a picture already.
- **301.** SEmProc 1.4.1 and 1.4.2: `calibration_rel_diff` was 0 for every Hitachi picture whose pixel size the magnification confirmed, because the size was compared with itself. The column now holds the real difference (UPGRADING, entry 190). No pixel size and no verdict changes.
- **302.** SEmProc, in all earlier releases: after a `catalog` that did not finish, `convert`, `render`, `analyse` or `report` run alone took its tables as they were, also when they were cut short or of an earlier run. They now stop (UPGRADING, entry 191).
- **303.** SEmProc, in all earlier releases: when `catalog/metadata_long.csv` had been cut short, `convert` wrote OME-TIFFs without a part of the vendor keys, with status `ok`. Such an image is now `failed` (UPGRADING, entry 191).
- **304.** SEmProc, in all earlier releases: `render` or `analyse` without `convert`, after a source file had been replaced, showed or measured the former picture without a word. A `WARNING` now names these files (UPGRADING, entry 191).
- **305.** vEmProc, in all earlier releases: when `inventory` could not write its table, `mrc` and `truez` read the one of the run before, and listed volumes that were not there any more. They now stop (UPGRADING, entry 192).
- **306.** vEmProc `session-read` with `export_titles`, in all earlier releases: one TIFF that was open in another program stopped the export. The manifest and the TIFFs after it stayed those of the run before, which can have another voxel size. The object now has the status `ERROR` in the manifest, and the others are exported (UPGRADING, entry 192).
- **307.** vEmProc `session-read`, `morpho`, `mesh` and `traced`, in all earlier releases: when the box of an object in a session was no whole number of voxels, the number of columns, rows or slices was rounded without a word. A `WARNING` names these objects now, as `session-index` does since 1.4.2 (known issue 268; UPGRADING, entry 192).
- **308.** vEmProc `mrc`, in all earlier releases: an inventory without an MRC file gave "0 MRC files" and `ok`. The step now ends `NOT VERIFIED` (UPGRADING, entry 192).
- **309.** vEmProc and SEmProc, in all earlier releases: nothing in the output folder said that a step had failed. The manifest now holds `step_status`, and a step that ended with an error or was stopped leaves a mark in `_unfinished/` (UPGRADING, entry 192).
- **310.** SEmProc, in all earlier releases: a Hitachi micrograph that was saved as JPEG or BMP, or as a colour TIFF that holds only grey, was a `failed` item, and one whose text file names it with `FileName` (S-3600N) was left out. They are read now (UPGRADING, entry 194). A JPEG or BMP whose text file names another picture was left out without a word; `errors.csv` names it.
- **311.** SEmProc on Linux, in all earlier releases: one file name that is not UTF-8 text, also of a file that is no picture, stopped `catalog` with `UnicodeEncodeError`. The file is named now and the others are read (UPGRADING, entry 194).
- **312.** SEmProc, in all earlier releases: `PixelSize=16,60`, as a computer with a decimal comma writes it, gave no pixel size and no scale bar, with a warning. It is read where the magnification fits (UPGRADING, entry 194).
- **313.** SEmProc, in all earlier releases: a Hitachi picture that was enlarged or made smaller to the size in its text file, or replaced by another one under its name, had the status `ok` and a wrong scale bar, because the text file agrees with itself. One of 227 public pictures has a bar that is 2.2 % wrong by it. The scale that the microscope drew into the picture is measured now, and a pixel size that contradicts it is refused (UPGRADING, entry 195). What this check cannot see is said there.
- **314.** SEmProc, in all earlier releases: when the text file of a Hitachi picture, or only the header of a Zeiss picture, was changed after `catalog`, `convert` run alone wrote the pixel size and the vendor keys of the former one, with status `ok`; and an OME-TIFF with another pixel size had the same identifier. `convert` refuses such a picture now, `render` and `analyse` name it, and the identifier holds the text file (UPGRADING, entry 196).
- **315.** SEmProc: a SmartSEM header that writes "Image Pixel Size" with one digit after the point (`0.9 nm` for 0.918 nm, two public pictures of SmartSEM 5.03) contradicted its own field width by 2 %, so the picture got no size. The header holds the size with seven digits, too, as its fourth unnamed value. That value is used now, only where it rounds to the one written and agrees with the stored field width and height; the check is made with it.
- **316.** SEmProc: a SmartSEM header that holds its values without any names (eight public pictures) gave no pixel size. The fourth value is used now, where the header repeats it as its twelfth and the picture has the columns of a SmartSEM raster. Nothing in such a file confirms it: `calibration_check` is `not_checked`, with a warning.
- **317.** SEmProc `render`: on a very upright picture the scale bar was thicker than long, and on a wide, low one the label was 7 rows high. The thickness follows the shorter side now, and the label of a picture more than twice as wide as high follows its width (UPGRADING, entry 197).
- **253.** SEmProc `catalog`: the information bar of a float picture with grey values between 0 and 1 was not found, or found from its lower edge on, so its rows counted as picture in the measures. Such a picture is counted in 65,535 steps of its grey range now. A float picture that holds whole numbers only is read as before.
- **318.** SEmProc `catalog`: a TIFF without an ending, or with one such as `.tif_`, was left out without a word. It is still not read, and a warning in `catalog/errors.csv` names it.
- **319.** SEmProc `report`: the methods text did not say that the stage was tilted. Corrected in 1.4.2 already (known issue 266; UPGRADING, entry 165).
- **320.** vEmProc `mrc`: files with the endings `.rec`, `.st`, `.ali` and `.preali`, which the program IMOD gives to volumes and tilt series, were not listed. They are read when the header has the stamp of an MRC file or of IMOD (UPGRADING, entry 198). For a tilt series the column `voxel_size_note` says that Z is no distance.
- **321.** vEmProc `mrc`: the pixel size that some microscopes write a second time, into the extended header (types FEI1 and FEI2), was not read. It is compared with the one of the header now, and a `WARNING` names a file in which they contradict each other. It never replaces the size of the header, because it can be the wrong one (UPGRADING, entry 198).
- **322.** vEmProc `session-read`: a right session failed when the exchanged order of x and y fitted the picture better by chance only: an image nearly as high as wide, a region without contrast, or plain noise. Such a control says `not decisive` now (UPGRADING, entry 198). The limits are far below what a wrong order gives, and tests hold that a wrong order is still found in a noisy image.
- **323.** vEmProc `session-read`: only 8-bit images were read. A session with an image of 16 bits or 32-bit floats, the most common kinds in public sessions, ended with exit code 1 and `layout unknown` for the image; its regions and labels were read. Both types are read and exported now, unchanged; `export_manifest.csv` names the type and the stored slope and offset, which are not applied. `export-compare` takes a voxel without a value (NaN) in both for equal, and no longer explains a float export "within 0.5" (UPGRADING, entry 199).
- **324.** vEmProc, every step that reads label images: one with voxels from 2^31 on (2048 x 2048 from slice 513 on) could not be read. On grids up to 2^32 voxels the step stopped with an unclear error, on larger ones it was refused (entry 173). The layout was read off a public session and is described in `docs/emproc/vem/SESSION_FORMAT.md`, section 7 (UPGRADING, entry 199).
- **325.** SEmProc `report`, in all earlier releases: when `convert`, `render` or `analyse` had been stopped by an error, such as a full disk, a later run of `report` said "Errors and warnings: none" and could give the counts of an earlier run. It names the step now. Since 1.4.2 the report of the same run names it (known issue 264).
- **326.** The export macro for Dragonfly, in all earlier releases: when Dragonfly was closed or the disk was full while a TIFF was written, a part of the file stayed, and the next run of the macro left it as it was. `export-compare` found it (since 1.4.1). The file gets its name only when it is whole now (UPGRADING, entry 200).
- **327.** vEmProc: sessions and objects that Dragonfly 2021 and 2022 saved in the older containers `ORSZ` and `ORSD` were refused with one line. All steps read them now, with the same checks (UPGRADING, entry 201).
- **328.** vEmProc `morpho`, `mesh` and `session-read`: the names of the labels are stored in an element that has the same name as one of the measures of the labels. The one that comes last in the file was taken. In all public files that is the right one; in a file with another order the names could have been lost, or the step could have stopped. The names are looked for in their own element now.
- **329.** vEmProc `session-read` with `export_titles`, in all earlier releases: when other titles were chosen, or objects were added to or taken out of the session, the TIFFs of the run before stayed in `export_<tag>/` beside the new ones. The manifest did not list them any more, but nothing said so, and the same object could lie there twice, under two numbers. They are moved to `_superseded/` now and named in a `WARNING` (UPGRADING, entry 202).
- **370.** vEmProc, in all earlier releases: when the scale of an image was corrected in Dragonfly and that of the regions drawn on it was not, or the reverse, the session holds two voxel sizes for one volume. Each object agrees with itself, so every step called them confirmed. In a public session the regions have 12.2 nm in y and the image has 10 nm, so volumes differ by 22 % (its authors write that the image has to be stretched by 22 %). A `WARNING` names the sizes and the objects now; the thickness that a single image was given is not compared (UPGRADING, entry 250).
- **371.** vEmProc `mrc` and `truez`, in all earlier releases: signed 8-bit voxels were read as unsigned (-60 as 196) unless the program IMOD had written the file, although the minimum in the header was below 0. So the noise that `truez` measured in such a volume was wrong. Seen in two public volumes: with signed bytes the voxels have exactly the minimum, maximum and mean of the header. They are read as signed now, unless the voxels do not lie in the range that the header gives (UPGRADING, entry 251).
- **372.** SEmProc, in all earlier releases: a Zeiss micrograph that was taken with the tilt correction of the microscope on was handled like any other. The correction scans Y in smaller steps, so that a surface tilted by its angle is shown without foreshortening. The pixel size of the header then holds in X, and in Y only along such a surface: with 36 degrees, lengths in Y across the beam are 0.81 times what the pixel size gives. The catalogue has the two header fields in columns now, a `WARNING` and `errors.csv` name such micrographs, and so does the methods text. Seen in 7 micrographs of one public record, where round tops of pillars, seen at 54 degrees, are 0.69 to 0.70 times as high as wide: 0.59 without and 0.73 with the correction is expected. "Ein" and "Aus" of a German user interface are read as on and off, in the signal-mixing field too (UPGRADING, entry 252).
- **373.** vEmProc, in all earlier releases: a label image with a label number above 32767 was refused: `session-read` could not export it, and `morpho` stopped. Images of many small objects reach such numbers. Labels up to 2,147,483,647 are read now; above 65535 the exported TIFF has 32 bits (UPGRADING, entry 253).
- **374.** vEmProc `morpho`, in all earlier releases: a session that holds regions (ROIs) and no label image could not be measured, because the key `multiroi_title` was required. It can be left out now (UPGRADING, entry 253).
- **375.** vEmProc, in all earlier releases: some tables did not list what was not checked, although the documents say so. `export-compare` named objects of the session that no exported file was compared with on the screen only, ten at most, and ended with `ok`: seven of ten objects could be left out. They have a row now, and a `WARNING` counts them. In the same way: `session-read` on a damaged file, or with `label_controls: 0`; `traced`, for label images of 2 or 3 slices; `truez`, for pieces shorter than 15 slices; `morpho`, for labels that `compare_roi_to_label` does not name (UPGRADING, entry 254).
- **376.** vEmProc `session-read`, in all earlier releases: Dragonfly can keep a slope and an offset for the values of an image. The exported TIFF holds the stored values, and only two columns of `export_manifest.csv` said that there is a scale. Grey values can then differ from those that Dragonfly shows. In the three public images with such a scale that were found, the one that was compared holds the values of its source file, so the stored values stay the ones that are exported. A `WARNING` and a row of `reader_validation_*.csv` name the scale now (UPGRADING, entry 255).
- **377.** vEmProc `truez`, in all earlier releases: the step tested for pixels at 0 but not for clipped bright pixels, at 254 or 255. Where bright pixels are clipped, the noise of the slice is too low, and a change of the brightness during a run looks like a change of the noise. Slices with more than 1 % of such pixels are named in a `WARNING` now, and `noise_vs_blend.csv` gives the part for every slice (UPGRADING, entry 256).
- **378.** SEmProc `analyse`, in all earlier releases: only pixels at the largest possible value, 255, counted as saturated. Many microscopes clip white at 254 and use 255 for their lines and text: 49 of 445 public Zeiss and Hitachi pictures do. For 19 pictures with more than 1 % of clipped pixels, up to 13 %, the table said that none was saturated. The clipped areas and their edges were measured with the rest, so `noise_sigma` was too low or too high (25 % too low in a made-up picture of known noise). The clipping values are found from the grey values of each picture now (UPGRADING, entry 257). A part of the error stays: with many clipped pixels the value is still too low, 6 % at 3 % clipped and 21 % at 17 %, because the windows that are left are the quiet ones.
- **379.** vEmProc `traced`, in all earlier releases: in a session without direct evidence (a sparse undo buffer) the slice-shape detector was tested on nothing, and the step ended with `ok`; only empty numbers in the validation table showed it. In a public session with 96 regions, all 88 objects got calls in this way. The detector looks along z only, and the file does not say in which direction a person drew. A `WARNING` says both now (UPGRADING, entry 258).
- **380.** SEmProc `catalog`, in all earlier releases: a Zeiss picture that was cut and enlarged back to its first raster after saving, or replaced by such a picture, got `ok`, its old pixel size and a wrong scale bar with exit code 0, because every value that was compared comes from the header. The scale that SmartSEM draws into the information bar is measured now, and a contradiction refuses the size (UPGRADING, entry 259). Not seen: a picture without an information bar, one whose line is not found, and a change that ends near another round length (a factor of 2, 2.5, 5 or 10, for example).
- **381.** vEmProc `mrc`, in all earlier releases: a tilt series with the ending `.mrc` whose header has a grid sampling of 1 on every axis got its pixel size as `voxel_z_nm`, without a note, although Z counts images there. Pixel sizes in X and Y that differ passed without a note, too. Both are named now (UPGRADING, entry 260). Stays open: a program that bins a volume and leaves the grid sampling as it was gives a header that looks like a part of a larger volume; the size is then too small by the binning, and nothing in the file shows it.
- **382.** vEmProc, in all earlier releases: bytes in the index of a session that are no text were replaced in titles and identifiers without a word. They are named now (UPGRADING, entry 261). Stays open, because the file format has no checksum: a changed byte in an image or in the runs of a region can pass every check. Compare the SHA-256 of a copy with the original (docs/emproc/vem/SESSION_FORMAT.md, section 2).
- **383.** vEmProc `session-read`, in all earlier releases: in a label image only the number of labelled voxels was compared with a number of the file, so a run with a wrong label number, from a damaged copy for example, passed every check. The lists of runs that the session keeps for each label are read now and compared (UPGRADING, entry 262).
- **384.** vEmProc `traced`, in all earlier releases: a label image, or the state of an object before its last edit, that consists of thick pieces with wide gaps between them along z was called direct evidence, as if a person had drawn each of its slices. In a public session this happened to one label image with 132 slices. The slices must stand alone now (UPGRADING, entry 263).
- **385.** SEmProc `analyse`, in all earlier releases: the "exact histogram" of a picture of 64-bit floats wrote its values with 10 digits, so that different values could look the same. The counts were right (UPGRADING, entry 264).
- **386.** SEmProc `catalog`, in all earlier releases: a SmartSEM TIFF with an ending such as `.dat` was listed as `other` without a word. It is still not read, and a warning names it (UPGRADING, entry 264).
- **387.** SEmProc and vEmProc, in all earlier releases: a `<placeholder>` left as a name in a mapping was not refused at the start; `morpho` failed at its end (UPGRADING, entry 265).
- **388.** SEmProc, since 1.4.1: `settings_sha256` in the manifest did not hold the default values, against PROVENANCE.md, so a default value that was written out changed it (UPGRADING, entry 265).
- **389.** vEmProc `session-read`, in all earlier releases: a label with a name and without voxels was in no row of `session_objects_<tag>.csv`, and nothing said so (UPGRADING, entry 266).
- **400.** vEmProc `inventory` and `versions`, in all earlier releases: one file was counted as several copies when the configured roots lie inside each other, or when a link leads to it. `copies` and `copies_outside_backup` could then say 3 for a session that exists once. Do not delete a copy because of these numbers alone (UPGRADING, entry 267).
- **401.** SEmProc `catalog`, in all earlier releases: with sources that lie inside each other, a file was listed as a duplicate of itself, and a link to a file as its copy. The pictures were converted once and correctly (UPGRADING, entry 268).
- **402.** vEmProc `versions`, in all earlier releases: two different session files with the same name and the same number of bytes were counted as two copies of one version (UPGRADING, entry 269).
- **403.** SEmProc and vEmProc, in all earlier releases: two runs into one `work_dir` at the same time mixed their tables and pictures, and the second one could end with exit code 0. Do not start a second run before the first has ended (UPGRADING, entry 280).
- **404.** vEmProc, in all earlier releases: after a session was saved again and some steps were run, the tables of the other steps stayed beside theirs and described the earlier state without a word; so could the steps of one run when the session was saved meanwhile (UPGRADING, entry 281).
- **405.** SEmProc, in all earlier releases: after `catalog` was run alone with another setting, the OME-TIFFs and pictures of the run before kept the former pixel size and scale bar, and only the step `report` said so (UPGRADING, entry 282).
- **406.** SEmProc `analyse`, `catalog` and `render`, in all earlier releases: they needed 42, 17 and 11 bytes for each pixel, so a picture of 32,768 x 24,576 pixels, which SmartSEM can store, needed 34 GB of memory (UPGRADING, entry 283).
- **407.** SEmProc `analyse`, in all earlier releases: `stripe_index` of a picture of one grey value was up to 0.27, with a period, instead of 0, from rounding (UPGRADING, entry 284).
- **408.** vEmProc `mesh`, in all earlier releases: `stl_area_um2` had 3 decimals and the volumes 6, whatever the size, so a vesicle of 42 nm got 0.006 um2 instead of 0.00554. The verdict used the full values (UPGRADING, entry 286).
- **409.** vEmProc `morpho`, in all earlier releases: nothing marked an object that the border of the image cuts, so means over objects took parts for whole ones (UPGRADING, entry 285).
- **410.** vEmProc `morpho`, in all earlier releases: the documents said that surface areas are too large for smooth objects. For objects with a radius below about 2 voxels they are too small in cubic voxels, by 22 % at 1 voxel, and off in both directions in flat ones; the bias stays, a `WARNING` names such objects now (UPGRADING, entry 285).
- **411.** SEmProc `report`, in all earlier releases: the methods text of Zeiss pictures gave the line and the frame count although only the one of the noise-reduction mode took effect, and a dwell time of 50 or 100 ns, which SmartSEM stores at every scan speed and which is not the time per pixel, 0.45 to 258 µs in public pictures (UPGRADING, entry 287).
- **412.** SEmProc `catalog` and `report`, in all earlier releases: `I Probe = 200.0 nA`, which 10 of 25 instruments write in every picture and which is above the largest probe current in the data sheets, was taken for the probe current, in 110 of 312 public headers (UPGRADING, entry 288).
- **413.** SEmProc `catalog` and `report`, in all earlier releases: a Zeiss picture that was saved after the high voltage had been switched off got 0 kV, and `scan_rotation_deg` held the stored angle also where the scan rotation was off; a Hitachi microscope without a motor stage got the stage position 0, and a probe current of 0 pA was taken for a value (UPGRADING, entry 289).
- **414.** SEmProc `report`, in all earlier releases: the methods text did not say that a Hitachi sample was tilted, because the sidecar stores the tilt without a unit (UPGRADING, entry 290).
- **415.** SEmProc `catalog` and `report`, in all earlier releases: the landing energy of a Zeiss picture with tandem deceleration was not given, only its accelerating voltage (UPGRADING, entry 291).
- **416.** SEmProc `catalog`, in all earlier releases: a picture was refused as a colour image when the microscope software itself had drawn coloured lines or a logo into its data bar. No wrong value; the picture was missing, with an error (UPGRADING, entry 292).
- **417.** SEmProc `catalog`, in all earlier releases: a picture file with a part of zeros in the middle, as an unfinished copy leaves it, was `ok` without a word. Now a `WARNING` names most such parts; vEmProc has no such check (UPGRADING, entry 293).
- **418.** vEmProc `mrc`, in all earlier releases: a header whose voxel size is only the number of voxels of the grid was listed without a warning (UPGRADING, entry 294).
- **419.** SEmProc `catalog` and `report`, in all earlier releases: a Zeiss probe current of `0.1 pA`, which was not measured, was given in the table and in the methods text (UPGRADING, entry 295).
- **420.** SEmProc `catalog`, since the drawn scale of Zeiss pictures is measured (after 1.4.2): the rows of the picture below the data bar were searched for it, too, so that some scales were not compared (UPGRADING, entry 296).
- **421.** vEmProc `session-index`, up to 1.4.2: `session_index_classes.csv` counted references to objects, also to deleted ones, in place of the objects of the file; an object that nothing refers to, or whose identifier is not 32 digits long, was not counted (UPGRADING, entry 297).
- **422.** vEmProc `session-index` and `session-read`, up to 1.4.2: a Dragonfly file without any image, ROI or multi-ROI, such as an exported vector field, gave empty tables with "ok" and no reason (UPGRADING, entry 298).
- **423.** SEmProc `catalog`, up to 1.4.2: pictures of the Hitachi HF5000, whose text files have the first line of a scanning electron microscope but other keys, were left out with the untrue reason that the text file names no image or another one (UPGRADING, entry 299).
- **424.** SEmProc `catalog` and `report`, up to 1.4.2: for Zeiss pictures with a blank serial number the methods text said that the instrument model was not recorded, although the header names it in `DP_SEM` (UPGRADING, entry 204).
- **425.** SEmProc `catalog`, up to 1.4.2: dates with a German or French month name were not read, so that the period in the methods text left these pictures out (UPGRADING, entry 205).
- **426.** SEmProc `catalog`, up to 1.4.2: for a Hitachi microscope that writes the day before the month, dates of the first twelve days of a month were read with day and month exchanged, also where its other dates showed the order (UPGRADING, entry 206).
- **427.** SEmProc `catalog` and `report`, up to 1.4.2: beam deceleration of a Hitachi microscope (`DecelerationVoltage`) was not looked at: the methods text gave the accelerating voltage alone, and the reason for the blank landing energy was "not recorded" (UPGRADING, entry 207).
- **428.** SEmProc `catalog` and `report`, up to 1.4.2: the tilt compensation of newer Hitachi microscopes (`TiltCompensation`) was not looked at, and the reason for the blank `tilt_correction` was "not recorded"; whether the scale in Y holds with it is not known (UPGRADING, entry 208).
- **429.** `python -m improc verify`, for folders of vEmProc and SEmProc: a folder with a step that had failed ended with `OK` and exit code 0, because the files that such a step leaves match its manifest (UPGRADING, entry 209).
- **463.** SEmProc `render`, `analyse` and `report`, up to 1.4.2: a micrograph that `convert` had not seen (added later, or `convert` was stopped) was missing from all results without a message, exit code 0 (UPGRADING, entry 320).
- **464.** SEmProc, up to 1.4.2: after a change of `databar.method` or of a Hitachi text file, `report` without the steps before it described the present catalogue, and not what the pictures, measured values and OME-TIFFs hold, without a message (UPGRADING, entry 322).
- **465.** SEmProc `catalog`, up to 1.4.2: of byte-identical Hitachi pictures whose text files name another sample, voltage or date, the first was used and the others were not mentioned (UPGRADING, entry 321).
- **466.** SEmProc, up to 1.4.2: a TIFF whose picture is stored as JPEG, with loss, is converted without a note; the methods text says nothing of it (UPGRADING, entry 323).
- **467.** SEmProc `catalog`, up to 1.4.2: files that were left out (a TIFF that cannot be opened, a SmartSEM file with several images) stood in the tables only; a JPEG or BMP without its text file, and a SmartSEM TIFF with the ending `.jpg` or `.bmp`, were named nowhere (UPGRADING, entry 325).
- **468.** SEmProc, up to 1.4.2: a TIFF that is marked as turned or mirrored (tag `Orientation`) is converted without the mark and without a message, so it can look mirrored against what a viewer shows (UPGRADING, entry 324).
- **469.** vEmProc `export-compare`, up to 1.4.2: the names of the labels in the export were not compared with those that the reader finds, and the documents said that everything is compared (UPGRADING, entry 326).
- **470.** vEmProc, up to 1.4.2: an image or a region without a data record in a session of the newer form (CAIFZ) was left out of every table without a message (UPGRADING, entry 327).
- **471.** vEmProc `mrc`, up to 1.4.2: a file that is a stack of volumes by its header (space group 401 to 630) was listed as one volume without a note (UPGRADING, entry 328).
- **484.** vEmProc, the macro for Dragonfly and `export-compare`, up to 1.4.2: a second run into the same folder left TIFFs with a voxel size that had been corrected since, which `export-compare` called identical, and lost the voxel counts and mismatches of the first run (UPGRADING, entry 329).
- **485.** vEmProc `traced`, up to 1.4.2: a label image with labels on exactly one slice, or on every second slice, was in no table and in no message (UPGRADING, entry 330).
- **486.** vEmProc `truez`, up to 1.4.2: on Linux and macOS `src1` and `src2` held whole Windows paths and `source_dir` nothing; and in a volume of fewer than 100 slices a slice spacing too small by one part in the number of slices passed without a word (UPGRADING, entry 331).
- **487.** vEmProc `mrc`, up to 1.4.2: run alone after a volume was replaced, it gave size and date of the former file beside the grid of the new one (UPGRADING, entry 332).
- **490.** SEmProc, up to 1.4.2: after a change of `sources`, `exclude_globs` or a setting of `catalog` or `databar`, the later steps run without `catalog` used the former catalogue without a word, and `run_info.json` named the new settings (UPGRADING, entry 333).
- **491.** SEmProc, trials of 1.5: a catalogue of 1.4.1 was accepted by the later steps, which drew scale bars with pixel sizes that a full run refuses, and the methods text said that the new version had catalogued the files (UPGRADING, entry 333).
- **492.** SEmProc, up to 1.4.2: the methods text left out copies in a folder that also holds other pictures, and counted an annotated file and its raw file as two micrographs without a word (UPGRADING, entry 334).
- **493.** SEmProc, trials of 1.5 and in part earlier: the methods text did not count tilted pictures without a pixel size, was silent on beam deceleration without a landing energy (Zeiss), called `Vacuum=High` and `Low` (Hitachi) not recorded, and gave an upper limit of the time per pixel that could be 5 % too low (UPGRADING, entry 334).
- **494.** SEmProc, up to 1.4.2: `render` and `analyse` run after a `convert` that had failed for some micrographs did not name them and ended with 0 (UPGRADING, entry 335).
- **495.** SEmProc, up to 1.4.2: the measured values of a picture that had been removed stayed in `image_quality.csv` and in the counts of `summary.md` until `analyse` ran again, without a word (UPGRADING, entry 335).
- **496.** SEmProc, up to 1.4.2: a JPEG or BMP with the name of a TIFF was taken for a copy of it without a comparison and left out in silence, and equal pixels under two sample names got no warning (UPGRADING, entry 335).
- **497.** vEmProc, Dragonfly macro, up to 1.4.2: after an object was renamed or took another place in the list, its former TIFF stayed beside the new one, perhaps with a former voxel size, and the log did not say so (UPGRADING, entry 336).
- **498.** vEmProc `session-read` and `versions`, up to 1.4.2: a build number of five digits lost its first (12473 was given as 2473) (UPGRADING, entry 337).
- **499.** vEmProc `morpho`, up to 1.4.2: the warnings on cut and on small objects left out every class with more objects than `max_objects`, and the one on flat voxels left out regions beside a label image; the stated error for flat voxels was 22 to 28 % instead of 10 to 24 %, and the ratio of stored to decoded volumes of a single label was not given (UPGRADING, entry 338).
- **500.** vEmProc `session-read` and `morpho`, up to 1.4.2: `z_first` and `z_last` of a region that was cropped in Dragonfly count from its own first slice, and nothing said so; such objects are named now (UPGRADING, entry 338).
- **501.** vEmProc, up to 1.4.2: `traced` counted outlines that reach both ends of a slice as changed; `inventory` counted links as further files in the line "unique by name+size"; `mrc` had no note for some image stacks with the ending `.mrcs`; and `provenance --explain` did not name `step_status` (UPGRADING, entry 339).
- **504.** SEmProc, up to 1.4.2: after source files had exchanged their names, a run without `convert` left the former names in `convert/conversion.csv`, so that two samples were exchanged in that table without a word (UPGRADING, entry 360).
- **505.** SEmProc and vEmProc, trials of 1.5: a step that was refused at once marked the whole outputs of the run before as unfinished, and a catalogue was refused although its settings were only written in another way (UPGRADING, entry 361).
- **506.** vEmProc, Dragonfly macro, up to 1.4.2: an export in parts into one folder deleted the manifest rows of the parts before; in trials of 1.5 a manifest with the names of some thousand labels counted as missing (UPGRADING, entry 362).
- **507.** vEmProc `session-read`, up to 1.4.2 and in trials of 1.5: a layout control failed right sessions when a region was small or had no grey level of its own, and the table did not say which of several images was used (UPGRADING, entry 363).
- **508.** SEmProc, up to 1.4.2 and in part trials of 1.5: a pair was lost when one of its files had been copied to an earlier folder; `Vacuum=High` of a tabletop microscope was given as high vacuum and `Vacuum=1` as 1 Pa; two sentences of the methods text were wrong for pictures without a size and for copies of unreadable files; pictures taken for copies were not named; and `calibration_agreement` could pass over a mismatch (UPGRADING, entry 364).
- **540.** vEmProc, up to 1.4.2: `versions` counted session files that could not be opened as copies of each other, `inventory` listed such files as readable, links with another name counted as further files, and three small messages of `morpho`, `truez` and `export-compare` were incomplete (UPGRADING, entry 365).
- **541.** vEmProc `session-read`, up to 1.4.2: a right session could fail its layout control when a strip at an edge of the image, shading or scan lines made the exchanged order of x and y look better. No voxel was read wrongly (UPGRADING, entry 366).
- **542.** SEmProc, up to 1.4.2: after an update `report` named the new version for files that the earlier one had made; the methods text did not count pictures that `catalog` left out; a picture with mixed-up text files took its right copy with it (UPGRADING, entry 367).
- **544.** SEmProc `report`, up to 1.4.2: the methods text did not name pictures without metadata, whose text file was perhaps lost, and gave the version that ran `report` as that of all files; vEmProc `session-read`: no word when no region decided the order of x and y (UPGRADING, entry 368).

## Closed in 1.4.2

Each line names what changed; the details are under "1.4.2" in [CHANGELOG.md](CHANGELOG.md), and what a user of 1.4.1
sees and has to do is in [docs/UPGRADING.md](docs/UPGRADING.md), at the entry given. ImProc 1.4.1 calculated no pixel size and no scale bar wrongly
because of them. Images can be concerned by 265 (a long `.oir` with an incomplete copy), 267 (an archive of 1.2.0 or earlier over which a later version ran just once) and 336 (a `.czi` or `.lsm` that lost bytes among its pixels), and scale bars by 269 (two copies of a file with different pixel sizes).

- **259.** `lmproc.qc intensity-metrics`, in all earlier releases: the step kept all planes of an image in memory, with several copies. Five channels of 45 planes with 1,900 x 1,900 pixels took 3.1 to 6.4 GB for
  one image, and by default 12 images are worked on at a time. When the memory was used up, the system could end the step without a message (exit code 137 on Linux). Nothing wrong was written: the tables of such a run were missing. The step
  reads one plane at a time now and took 0.23 to 0.30 GB for the same images. All numbers are the same (entry 160).
- **260.** LmProc, in 1.3.1 to 1.4.1: when a source file was in its place and could not be read (rights, a network drive, a program that locks it), the images that an earlier run had made of it counted as done, and no message
  said that nothing had been compared. A `WARNING` names the file, the error and the images now (entry 161). After 1.4.2 this also holds for images that `--match` left out of `convert` when `report` runs with it.
- **261.** LmProc `catalog`, in all earlier releases: when `content_hashes.csv` in the work folder could not be written, because it was write-protected or open in another program, files of the same size were not compared, so a copy was
  converted beside its original. The line in `run.log` said "cannot hash" and named the source file, not the table. The files are compared all the same now, and a `WARNING` names the table (entry 162). Still open: a table that is closed for reading, too, stops a run over a finished output folder, as before,
  because the table is compared with the run manifest first.
- **262.** LmProc, in all earlier releases: other files that could not be read were passed over without a word: the conversion record of an image that the catalogue does not hold, a run manifest (without it a record that somebody
  edited is not noticed), the PNGs of an earlier run, and `original_metadata.json`, from which `render` takes the number of bits of a colour picture. The first three are named in `run.log` now, the last one in `display_ranges.csv` (entry 161).
- **263.** LmProc, words: `run.log` and `catalog_files.csv` said "Bio-Formats cannot open it" of a file that ImProc itself refuses; the reason for a `.lif` image that liffile does not have counted its occurrences from 0;
  and `python -m lmproc.tools.crosscheck_lif` ended with a traceback where Java or Bio-Formats was missing (entry 163).
- **264.** SEmProc `catalog`, `convert`, `render` and `analyse`, in all earlier releases: `errors.csv` was written after the other tables. When one of them could not be written, for example because it was open in Excel, `errors.csv` stayed that of the
  earlier run, without the files that must not be used. It is the first one now, and it names all of these files, not only the first ten (entry 164). SEmProc `report`: when a step had ended with `FAILED`, `summary.md` could still say "Errors and warnings: none". The exit code and `run.log` were right. The step and its error are listed now, unless `catalog` itself could not finish: then `report` does not run, and `summary.md` stays that of the earlier run (entry 164).
- **265.** LmProc `catalog`, in all earlier releases: a long Olympus `.oir` goes on in files `<name>_00001`, `<name>_00002` and so on, and only the `.oir` itself was compared. A copy that lacks some of these files, or has one that was cut short, counted
  as the same content, and it could be the one that was converted, in place of the whole recording, with status `ok`, exit code 0 and no message. Such an image has black rows, black planes or fewer planes. The further files are a part of the content now, so the whole recording is always converted. The other one is converted too, unless its decoded planes are the same, and a `WARNING` names both
  (entry 169). To find earlier cases: `duplicates.csv` names the pairs of `.oir` files; compare the files beside them. Still open: nothing in the first file says how many files belong to it, so an incomplete recording without a whole copy is not noticed by `catalog`. After 1.4.2 a further file that was cut
  short is refused, and the second decoder names the planes and rows that are missing in a `WARNING` (entries 63 and 64).
- **266.** SEmProc `METHODS_sem.md`: a folder that holds only copies of files in other folders was missing in the text, and nothing said that the stage had been tilted. Both are named now; no number changed (entry 165). The methods text of LmProc did not say for how many images nobody knows whether the source file is complete; it gives their number and the possible reasons now.
- **267.** LmProc `convert`, up to 1.4.1, in an archive of 1.2.0 or earlier: such a record holds no SHA-256 of the OME-TIFF, and the first run took it from the run manifest (`ACCEPTED AS DONE`) and asked nothing else. So images that the version itself calls wrong,
  for example `.lsm` with a time that is 5 hours late, projections cut at zero, or pixels in doubt, had the status `ok` after this run, and only the next one made them again. No wrong pixel size or scale bar was accepted for this reason: the first run compared the pixel size of each image with the second reading of its source file, as every run does,
  and made an image with another size again (`NOT ACCEPTED AS DONE ... its pixel size is not the one that the file states`). For a format without a second reading no run can compare it, and `convert` says so at its end. Such an `.lsm` of one plane could keep a
  placeholder for the size in Z (0.0001 fm) and for the time interval (1.0) in its OME-XML until the next run; no scale bar uses them. Shown with six public `.lsm` files: X, Y, pixels and scale bars were equal before and after.
  All questions are asked in the first run now (entry 167). Whether you are concerned: run `convert` once more; `NOT ACCEPTED AS DONE` in `run.log` names each image that is made again.
- **268.** vEmProc `session-index`: `nx`, `ny` and `nz` are the size of the box divided by the voxel size, rounded. When the box is no whole number of voxels, a `WARNING` says so now (entry 166).
- **269.** LmProc `catalog`, in all earlier releases: when two files hold the same pixels and state different pixel sizes, for example because a copy was calibrated again in the program of the microscope, one of them was converted, with its own size, and
  nothing said that the other one states another size. Which one it is rests on `duplicates:` in the configuration, and at last on the length of the path. A `WARNING` gives both sizes now, also in the column `duplicate_check` of `catalog_series.csv` and in
  `duplicates.csv` (entry 168). Shown with two copies of a public `.lif`. Which one is converted has not changed in 1.4.2. Still open in 1.4.2 and corrected after it (entry 353): for files that `catalog` does not open, because their pixel files are equal and only the header differs (relation
  `same-pixels-different-header` in `duplicates.csv`; `.vsi` and `.oif`), the sizes are not compared. After 1.4.2 both files are converted, each with its own size (entry 403).
- **336.** LmProc `convert`, in all earlier releases: a `.czi` or an uncompressed `.lsm` that had lost some bytes in the middle of its pixels could be converted with the status `ok`, and the pixels behind the gap were read from the wrong place. In a `.czi` this could happen when the bytes were missing in the last tile and only
  attachments (a small preview and others) stand behind it; in an `.lsm` when no more than 48 bytes were missing, because many of these files end with 48 bytes that are no pixels. Shown with public files from which bytes were taken on purpose; no file that lost bytes in this way is known. A copy that stops early loses its end, and that was
  found before. Such a file is refused as incomplete now ([docs/UPGRADING.md](docs/UPGRADING.md), entry 210). Entry 360 gives the tests and what is still not found.

## Closed in 1.4.1

Each line names what changed; the details are under "1.4.1" in [CHANGELOG.md](CHANGELOG.md), and what a user of 1.4.0
sees and has to do is in [docs/UPGRADING.md](docs/UPGRADING.md), at the entry given.

- **21.** vEmProc `morpho`: an entry of `object_roi_prefixes` that begins no title is a failed row of `morphometrics_comparison.csv` now, with exit code 1 (entry 119).
- **126.** Zeiss `.czi` with Bio-Formats 9.0.0, which ImProc installs only after 1.4.2 (before, only with a jar of your own, `LMPROC_BF_JAR`; the releases 8.0.0 to 8.5.0 are
  right): the scenes of some files, mostly files with an image pyramid whose scenes have different sizes, got a wrong pixel size and scale bar with the status `ok`,
  0.20 to 5.6 times the right one (102 images in 41 of 314 public files). Every scene has the size now that the file states (entry 76).
- **127.** Zeiss `.czi`, in all earlier releases: the photos of the label and of the whole slide (`..._label_image`, `..._macro_image`) got the pixel size and the scale bar of the
  scan. Their pixels are 15 to 268 times larger in the 67 public files that state it. They have no pixel size and no scale bar now (entry 76).
- **128.** Zeiss `.czi`, in all earlier releases: the calculated image of a localization microscope (PALM) got the pixel size of the camera, with the status `ok`, so its pixel size and
  scale bar were too large: 10 times in one of three public files, 2.4 times in the two others. It has the right one now (entry 76). ImProc measures no lengths or areas; those that you
  measured on such an OME-TIFF in another program are too large too (areas 100 and 5.5 times). Not concerned: the pixels of these files
  (for files with more than two images see 175 below), the image of the camera in the same file, and `.czi` files without a PALM image (none of 314 public files from other data sets has a block that is stored enlarged).
  To correct a number without a new conversion: the right pixel size is the written one times `Information|Image|SizeX` in `meta/<base>.original_metadata.json` / `size_x` in
  `catalog_series.csv`; for Y with `SizeY` and `size_y`. Only for the PALM image, and not when the file has an entry `Information|Image|SizeM`: that is a mosaic, and its size is right.
- **129.** `render` and `analyse`, in all earlier releases: on images less than 128 pixels high or wide, or more than 6 times as long as wide, the scale bar or its label could lie outside the picture, with no
  message. The label could lose its first digits, so that "0.5 µm" read "5 µm". `scale_bars.csv` had the right length (entry 77). Seen in four line scans of 512 x 1 pixels in public `.czi` files, whose PNGs had no bar although
  the table named one.
- **130.** With `render.scale_bar.allowed_mantissas` other than 1, 2 and 5, a length such as 2.5 µm had the label "2 µm". The bar and `scale_bars.csv` were right (entry 77).
- **131.** `lmproc.qc`: the bars of the contact sheets were one pixel too long (2 to 3 %), images that are not square were squeezed into a square, and the bars of all QC pictures used table 01 without a
  comparison with the OME-TIFF. A bar that was missing in the averages was not mentioned (entry 77).
- **132.** Leica `.lif`, in all earlier releases: a picture of the screen ("Snapshot") states its size in pixels (`Unit="Pixel"`) and no length. Bio-Formats took the number for micrometres and
  lost its exponent, so a picture of 1,117 pixels got 0.001 µm per pixel, with the status `ok`. The rows of a line scan are times, and got a size in µm; its scale bar, which goes by X, was right. Both
  sizes are left out now (entry 78). `render` ended with an error at such a picture when it was in colour; it gets its PNG now.
- **133.** Every format, in all earlier releases: a program that knows no pixel size often writes the resolution of a screen, 72 or 96 dots per inch, which is 352.8 or 264.6 µm per pixel. In a public
  `.ims` a picture of 1,024 pixels was 361 mm wide by it. Such a size is left out now, with the reason (entry 78), also where the file rounds it to whole pixels per metre or per centimetre.
  Print resolutions (100 to 600 dots per inch, 254 to 42.3 µm per pixel) stay, because they can be the true size of a scan. No public microscope file that was read has one.
- **134.** SEmProc, in all earlier releases: a pixel size was compared with the stored field width only. Where the file had none (every Hitachi file without `FOV`), or the picture was cropped, resized or renamed after it was saved,
  the size of the header was used with the status `ok`, and the scale bar and the `PhysicalSize` of the OME-TIFF were wrong by the factor of the change. Of two sidecars that name one image, the first in alphabetical order was used
  (exit code 1): two of 816 public micrographs had a wrong bar by it, 2.5 and 1.6 times. All other files as the microscope wrote them were right. Every size is compared with a second value now (entry 80). An image that the header calls an image of the ion beam
  (`FIB Imaging` other than `SEM`) is never confirmed: no public file shows whether the pixel size of the header holds for one.
  A Hitachi size of one of the twelve models that were measured in public files that is more than 5 % away from the field width of the instrument (127 mm / Magnification; TM3000 164 mm) is a contradiction: no pixel size, no scale bar, and the reason is named.
  In 617 of 620 public Hitachi pictures whose own bar could be read, the pixel size of the header agrees with that bar within 0.28 %. The two pictures above were wrong in 1.4.0, and in one (SU3800) the bar in the picture and the header differ by 2.3 %
  (open issue 12).
- **135.** SEmProc, in all earlier releases: after `catalog` was run again with another setting, and `convert` or `render` left out, the table, the OME-TIFF and the drawn bar could hold different sizes, with exit code 0. `render` stops
  for such a micrograph now, and `report` compares the three (entry 80).
- **255.** SEmProc, in all earlier releases: when `catalog` ended with an error, for example because one of its tables was write-protected or open in a program that locks it, such as Excel, the later steps of the run went on with the tables of the run before. When the pixel size in a source file or the setting `catalog.on_calibration_mismatch` had been corrected in between, the new pictures
  got the old, wrong scale bar. `display_ranges.csv` said `ok`; only the error on the screen, `catalog FAILED` in the last line and exit code 1 told it. Now no later step of such a run starts ([docs/UPGRADING.md](docs/UPGRADING.md), entry 157). If you have seen `catalog FAILED` together with a traceback, for example a `PermissionError` or `No space left on device`, remove the cause and run all steps again. Shown with a public Hitachi picture and a write-protected table.
- In part: **136.** vEmProc, in all earlier releases: `mrc` listed 0, a negative number or the 1 Å of a missing size as voxel size without a word; `truez` passed when header and sidecar disagreed; `traced` gave slice numbers to label frames on a grid
  that is tilted against Z; `morpho.compare_session` and `export-compare` did not compare the grids. Such sizes are left empty or named now (column `voxel_size_note`), and what cannot be placed or compared is named (entry 81). What stays open: an MRC
  header holds its size once, so a wrong but plausible size cannot be found. Compare it with the record of the acquisition. `truez` gave too large values for the milled slice spacing (median, p95, maximum) when the virtual spacing was about
  twice the milled one or more; the voxel size was right.
- **137.** Signed and floating-point images (background-subtracted, deconvolved, ratio and difference images), in all earlier releases: values below 0 were drawn as 0 in the PNGs and in the image panels of
  `analyse`, and `display_ranges.csv` gave a wrong range, with the status `ok`. One pixel without a number (NaN) made the PNG black and stopped `analyse` for the image. The OME-TIFFs and the measured numbers were right. The pictures of a
  camera or a detector hold no such values (entry 82).
- **138.** Colour-camera images of more than 8 bits, in all earlier releases: `__rgb.png` was cut at the grey value 255 and nearly white, with the status `ok`; only the column `saturated_fraction` said so. The OME-TIFFs were right (entry 83).
- **139.** `analyse`, in all earlier releases: in an intensity figure without a scale bar the image panel went from purple to yellow, on its own lowest and highest value, under the title "linear greyscale". The numbers
  were right (entry 84).
- **140.** `improc verify`, 1.2.0 to 1.4.0: the tables of an image, a session or a folder with `_log_` in the name (cells in log phase, for example), or with a name that ends in `_log`, were taken for logs of the run. A change in them was
  listed as "expected to differ", and the result was `OK`. The manifests are right, so an older archive can be checked again with this version (entry 85).
- **141.** `python -m lmproc.tools.qa_full_run`, in all earlier releases: it ended with exit code 0 and no word when a PNG that `render` had made was gone, and when nothing had confirmed the pixel size of an image. `python -m lmproc verify`
  said `VERIFIED` for an image whose size only one reading of the file gives, and for an `.ims` without a calibration that 1.4.0 or earlier had converted with a size (known issues 65 and 158). Sizes in inches or femtometres in an OME-TIFF were not
  compared by its first reader. All of these are named now (entry 86).
- **146.** Olympus `.vsi`, in all earlier releases: the pixels of a `.vsi` lie in the folder `_<name>_` beside it, one folder `stack<number>` for each image. When one of them is missing, for example after
  an incomplete copy, Bio-Formats 8.0.0 gives every later image the width, the height and the pixel size of another one, with the status `ok`: in a public slide scan without the folder of its
  overview, the 40x scan got 3.47 instead of 0.172 µm per pixel. The same holds for the small preview pictures in a `.vsi` that was copied without its folder, and for a unit other than µm. A `.vsi`
  with all of its folders was right. Now such a file is refused, and the message names the missing folders (entry 87). Folders of another image, or of another recording with the same name
  (`Image_01.vsi`), are found by their width and height, which newer `.ets` files state, or by the number of their tiles. They are not noticed when these are the same.
- **147.** Nikon `.nd2`, in all earlier releases: an image that the file calls not calibrated got 1 µm per pixel and a scale bar, and a file that NIS-Elements had written again could get the
  former pixel size in X. The first was shown on a changed copy of a public file. For the second there is a public example: a field that was recorded again with another zoom, under the same file name, got
  0.2445 instead of 0.3667 µm in X, so its scale bar was 1.5 times too long. Y was right. Of 836 public files, 275 hold former settings, and only in this one are they another pixel size. The size
  is compared now, the right one is put in, and it is left out when the image is not calibrated (entry 88). So is the distance of the planes when Bio-Formats took the time points for them, as in the
  file of entry 25 above that `nd2` and Bio-Formats cut differently. The step in Z of a recording that takes all planes of one channel, or all channels of one plane, is read from the file where Bio-Formats leaves it out (a public file, 3.18 µm).
- **148.** Olympus `.oif` and `.oib` and Zeiss `.lsm`, in all earlier releases: the rows of a line scan are times, and Bio-Formats gives them the height of a pixel in µm, which
  stood in the OME-TIFF as `PhysicalSizeY` (7 of 198 images in 191 public `.oif` and `.oib` files; none in 325 `.lsm` files). An image of one plane had a `PhysicalSizeZ` that its file does not state:
  1 µm in an `.oif` or `.oib`, 10⁻¹³ µm in an `.lsm`. Both are left out now (entry 89). The scale bar goes by X, and was right.
- **149.** `analyse`, in all earlier releases: the maps of a FLIM image that LAS X calculated with binning had a scale bar too long by the binning, 2 times for 2 x 2 (29 of 77 FLIM images of five public files;
  entry 90). The intensity figure and the PNGs were right, and so were the lifetimes.
- **150.** LmProc `convert`, in all earlier releases: when an image was converted again, its earlier PNGs, figures and combined PDF stayed in their folders until `render` and `analyse` ran again, and looked
  current. They are moved to `_superseded/` together with the earlier OME-TIFF now (entry 91).
- **152.** Olympus `.oif` and `.oib` and Zeiss `.lsm`, in all earlier releases: the time between two time points in the OME-TIFF (`TimeIncrement`) was not the time that passed.
  In all 152 time series of the public `.oif` and `.oib` files it was too long by one part in n − 1 (1 % for 100 time points, 0.25 % for 400), because Bio-Formats 8.0.0 divides the duration by n − 1, and
  the file counts it for n. In an `.lsm` it was the interval that was set: 4 to 5 % too short in 5 of 6 public time series, and 0 s in one. Images with one time point had 1 s. It is
  now the mean interval of the times of the planes, or none (entry 92). The time courses that `analyse` draws and writes were right, and so were the times of the planes, except in images of the
  reference scan of an `.oif` or `.oib`: their planes had the times 0 s, 1 s, 2 s and so on, which are only the numbers of the planes. They have none now.
  `convert` names the `.oif` and `.oib` images of an earlier version that still have a wrong interval, also when their source files are gone.
- **153.** `analyse`, in all earlier releases: of several raw FLIM images in one series, only the figures and tables of the last one were kept (entry 93). None of five public files has such a series. When two of them have the same path in the file, only the first is analysed, and `analyse` reports the other as an error.
- **155.** Imaris `.ims` of Andor Fusion (Dragonfly), in all earlier releases: the distance between the planes was too small by one part in n for n planes: 2 % for 51 planes, 10 % for 10, half for 2. The file
  states the first and the last focus position, which are n − 1 steps apart, and Bio-Formats divides by n. All 13 public stacks of Fusion that were found are so. The step that the settings in the file
  state is put in now (entry 95). X, Y and the scale bars were right.
- **156.** Imaris `.ims`, in all earlier releases: the smaller resolution levels, which are images of their own in the output, had a pixel size that was 0.1 to 1.5 % too large in X and Y, and up to 3.6 % in Z, where
  the full image has an odd number of pixels: Imaris leaves the last one out, and Bio-Formats divides the full length by the pixels that remain. Seen in 6 images of 5 public files; the pixels
  themselves show it. A level has 2, 4, 8 and so on times the size of the full image now (entry 96). The full images were right, but for one: in an `.ims` that Imaris made from a Zeiss `.lsm`, Bio-Formats
  takes a size that was rounded to three decimals (0.143 instead of 0.14282 µm, 0.13 %). It has all its digits now. 1.4.0 accepted a difference of up to 5 % between Bio-Formats and the length in an `.ims`; 0.0001 % is accepted now.
- **157.** Zeiss `.czi` with a photo of the slide or its holder, in all earlier releases: when the photo of the whole slide (`..._macro_image`) or of the label is stored in several tiles, Bio-Formats (8.0.0 to 9.0.0) can give a part
  of it only, without a message. In five public files of a Celldiscoverer 7 the photo has about 2,900 x 2,030 pixels and the image had its left 422 columns, with the status `ok`. The scans in the file are not concerned. Such a photo is
  refused now, and the scans are converted as before (entry 97). In two other public files Bio-Formats gives no image of the photo at all; `catalog` says so now. ImProc does not write the whole photo in either
  case: ZEN shows it. The sizes are compared, not the pixels; those of all eight whole photos in five public files were equal to those that another program reads.
  In 1.4.0 only, a `.czi` with a photo in 8-bit colour of at most 1,024 pixels ended the run after `convert` with a `TypeError`; that is corrected, too.
- **158.** Imaris `.ims`, in all earlier releases: a program that makes an `.ims` from pictures without a pixel size states the number of pixels as the length, so the image had 1 µm in X, Y and Z, and a scale bar.
  In 3 of 132 public files, all three with this value on all axes, no size is known. For four more, the TIFF that the microscope wrote of the same picture gives 0.61 or 1.52 µm. The size is left out now
  (entry 98). No microscope file in the public data has a true size of exactly 1 µm in X and Y: 0 of 1,357 images in 940 files, and 0 of 753 `.nd2`, 243 `.oir` and 410 `.lsm` whose metadata alone were read.
- **93**, **104.** Zeiss `.czi`, in all earlier releases: the exposure times of the channels were 1000 times too long (100 ms as 100 s) in every file of a camera whose settings hold exposure times: 239 of 805 public files, of which only
  the metadata were read. In 45 of these 239 they were also those of another track or setting (40, 50 and 40 ms as 320, 15 and 40 s). Bio-Formats 8.0.0 takes the milliseconds of the settings as seconds, and counts the tracks that were switched off too.
  The images are right. `ExposureTime` of the OME-TIFF and `exposure_s` of the tables of `analyse` are now the times that the file records for each channel (230 of the 239), or empty when it does not record one time for every plane of the
  channel, or when Bio-Formats gives none for the channel (entry 110). If you copied an exposure time of a `.czi` into an input table of `lmproc.qc`, its values per second were
  1000 times too small, or wrong by another factor: correct the table, and run its steps again.
- **105.** Olympus `.oir`, in all earlier releases: when the microscope waited between the scans of a time series, the times of the planes were too short, by any factor (0, 10, 20 and 30 s for 0, 20, 40 and 60 s in a public file; 2.2 s for 10 s in
  another one), because Bio-Formats 8.0.0 takes the time of one scan for the time between two scans. So were `time_s` of `<base>__t_profile.csv` and the time axis of that figure. The images and the bleaching ratios are right. All planes of a
  time point now have the time that the microscope wrote into the first frame of that time point (entry 110); the planes of a stack were recorded one after the other, which `DeltaT` does not show.
- **161.** Olympus `.oir`, in all earlier releases: a file that was cut short (a copy that stopped) was converted without a message, and planes were missing or black. In a public file with 20 planes, half of the file gave 10 planes, 9 of them right.
  `convert` refuses such a file now (entry 101). Of a recording that goes on in more files (`name_00001`), only the first is checked.
- **164.** LmProc, in all earlier releases: the time of a Zeiss `.lsm` was 5 hours late (a fault of Bio-Formats 8.0.0), and LmProc took it as UTC, although it is the clock of the microscope's computer. An image was filed under the next day when it was taken after 19:00 minus the offset of your
  `timezone` from UTC: after 18:00 in Berlin (17:00 in summer), 13:30 in India, 10:00 in Tokyo, 9:00 in Sydney (8:00 in summer). West of New York, one taken in the first hours of a day was filed under
  the day before: before 3:00 in Vancouver (2:00 in summer). The file does not name its clock; in all nine public records where the names of the files or their archive show it (for example Zenodo 44884, 5781661 and 6546077), it is the local time. The time and the day are those of
  the file now (entry 100). If your microscope's computer ran on UTC, the day is that of UTC, and when its clock was wrong, the day can be wrong: in a tenth public record (Zenodo 4980354), 27 of the 220 files with a
  day in their name state the evening of the day before, as a clock that is 12 hours wrong would. Compare the days with your notes.
- **165.** SEmProc, in all earlier releases: the OME-TIFF and the PNGs of a micrograph that is stored as WhiteIsZero, or with an inverted colour table, are its negative. The stored numbers are right (entry 104).
- **176.** Nikon `.nd2`, 1.2.0 to 1.4.0: wrong images with the status `ok`, when Bio-Formats 8.0.0 gives other numbers of planes, time points, positions or colour values than the file holds. Six of 467 public files: in four, a stack or a
  time series mixes planes that do not belong together (11 time points of 7 planes came as 7 images of 11 "planes"; 2 and 3 positions of 31 planes as 3 images of 20 and 5 of 18; a recording that was stopped after 810 of 920 frames as time
  series over all planes and positions). In two, 2 and 4 colour channels came as as many planes of stripes. The second decoder saw it and said `not compared`. Such an image is refused now
  (entry 113). `python -m lmproc verify` called an OME-TIFF with the same mixed stacks verified, whichever program wrote it; it refuses such a source now. In a seventh public file (Zenodo 7572182) the planes are right, but each of its 30 time points comes as an image of its own; `convert` names the time point. 1.1.0 and earlier had no second decoder for `.nd2` and gave the same images.
- **172.** SEmProc, in all earlier releases: the Zeiss field "model-NN-NN" was split at its last hyphen, so the tables and `METHODS_sem.md` gave the first two digits of the serial number to the name of the model. 32 older instruments in the
  public files are written so (365 of the 394 headers with a serial number; entry 80).
- **173.** vEmProc, in all earlier releases: Dragonfly stores the voxels of a region above voxel 4,294,967,295 of the grid in a second record, which was not read. Voxel count, volume and range of slices of such a region were too small, with exit
  code 0 (0.12 % in a public example; a region wholly above the limit was empty). Both records are read now, and a region with one record on such a grid is named. Label images on such grids are refused where the file stores the limits of its
  runs a second time (`LLBeginInt`, `LLEndInt`), because no example with such limits was at hand to test the layout (entry 81).
- **110** (what 1.4.0 left open), **174.** Zeiss `.czi`, in all earlier releases: Bio-Formats 8.0.0 gave black, empty, incomplete, cut, moved or exchanged images of rare files, and ImProc wrote them with the status `ok`. `catalog` refuses such a file now,
  with the reason (entry 111). Every block of the file is compared with the place that Bio-Formats gives it (new module `lmproc/czi_planes.py`).
  - Three of 891 public files: a line scan over Z and over time (1,920 of 2,000 planes were black: `LineScan_T80_Z25.czi`, Zenodo 10577621); a slide scan of which the file holds smaller copies only (an empty image: `13507-right-medial_CV.czi`,
    Zenodo 14824250, whose smaller levels are empty too in Bio-Formats, all but the last one); and raw data of an ApoTome, of which the image was the first of three exposures, and the other two were left out (`40_Dual.czi`, Zenodo 10708864). Of these 891 files 110 were read whole, and of the others only the lists of blocks.
  - Seen in files made for the test only: a scene of several tiles that is narrower than the smallest copy of the scene before it (black, or moved and cut); an image whose tiles are not all of one size (cut on the right or below, or with a black border); a
    file whose scenes are not numbered from 0 (names and stage positions exchanged, or one scene over another); scenes or angles as the planes of one image; tiles, or scenes, of several types of pixels; a mosaic of which some channels or time points begin
    more than a tenth of a tile beside the others, as when the recording of a round field was stopped (moved to the corner); a smaller copy over a mosaic with LZW compression; the second enlarged image of a localization microscope; colour tiles of which some
    are stored as JPEG XR and others not (red and blue exchanged); tiles with the compression of a camera (104).
  - How well the check works: in 4,741 random files that were not used to write it, it agreed with the pixels each time. It refused 2,163, and each of them had a wrong image; of the other 2,578 every image was right. Each of the faults that this set does not hold has a test of its own.
  - Not found: a file whose list of blocks is not there or not whole, because the recording broke off; planes that the file does not hold, which are black (`convert` warns of them); anything inside the stored pixels.
    Seen in random files only, and not found either: a channel that is stored as one single picture, not as tiles, a few pixels beside the other channels (it is drawn without this offset); in a file with smaller copies, a scene of one tile that is
    narrower than the tiles of the other scenes (it gets a black border).
- **175.** Zeiss `.czi`, in all earlier releases: Bio-Formats reads the calculated image of a localization microscope (PALM), which is stored enlarged, only from a file that has the mark of such a microscope and at most two images. From other files it
  gives a picture with displaced rows, and ImProc wrote it with the status `ok`. Seen in files made for the test only. Such a file is refused by `catalog` now, and `convert` names the images of an earlier version (entry 112).
- **177.** Leica `.lif`, in all earlier releases: when liffile refused the sizes of one image, as for a colour snapshot whose rows are filled up to a multiple of 4 bytes, the whole file was `unreadable` in `catalog_files.csv`, with exit code 1, and none of
  its images was converted. In two public files 13 good scans were left out so. The images are read one by one now.
  What stayed up to 1.4.2: liffile 2026.2.16 does not skip these filling bytes. Such a snapshot is `not compared` by the second decoder, or, when each row holds a multiple of 3 bytes, refused (`FAILED_VERIFICATION`) although Bio-Formats reads it rightly: one image of one
  public file (Zenodo 5895076). Export it from LAS X as TIFF.
- In part: **5** (a second reading of the pixel size for every microscope format). What stays open is above.
- **142.** LmProc, in all earlier releases: no step noticed that a source file was changed or replaced between two steps, for example when images were added to a `.lif` after `catalog`, or when `sources` was set to another folder that holds the
  same file names. Later steps then showed the earlier image under the name of the new file, or wrote the pixels of the present file under the names and channels of the earlier one, with the status `ok`. To find such images, run all steps of 1.4.1 once:
  those whose source file is another one now are named and made again. A file that was changed between `catalog` and `convert`, and not again since, cannot be found that way: compare `name` in `meta/<base>.conversion.json`, under `series_info`, with
  the column `name` of `catalog_series.csv`.
- **143.** In all earlier releases, `improc_manifest.json` could hold an absolute path, with the name of the user, in `embedded: ... skipped (...)`, when another program held a PNG, TIFF or PDF open, mostly on Windows. Look for `skipped (` before you
  share such a manifest.
- **144.** `analyse`, in all earlier releases: the lifetime images of LAS X for a FLIM z-stack were added over the planes. The lifetimes in `__flim_lasx_mapstats.csv`, `lasx_meantau`, `lasx_components`, `lasx_tauhist` and `fastflim` are too long,
  up to the number of planes, and the column `unit_check` says `mismatch`. The fits of ImProc itself are not concerned. Shown with a made image: no public `.lif` with such lifetime images was found.
- **145.** LmProc, in all earlier releases: a deconvolved file or a cellSens projection took its date, its output folder and `raw_parent` from the first raw image of the same name in the session, whatever folder that was in. cellSens calls files
  `Image_01`, `Image_02` and so on in every folder, so this happens. Compare `acq_local_date` and `raw_parent` of such rows in `catalog_series.csv` with those that `catalog` of 1.4.1 writes.
- **162.** In all earlier releases, a missing file of a `.czi` recording that ZEN had divided into several files, and a cut `.nd2` that is a TIFF inside, were not noticed: channels or rows are black, or missing. None of 453 whole public `.czi`
  is refused by the new check. Of a recording divided by its tiles (since 1.4.1, too) a missing file is refused when the files that are there show it, because a tile between theirs is in none of them; else a `WARNING` says how many tiles and
  scenes of those that the metadata state are there. A public recording of four files (Zenodo 19047136) had a black quarter without its second file. Of the 449 public files (of 1,882) that hold several tiles or scenes none is refused; four get the `WARNING`: three single
  tiles that were exported from a mosaic, and one recording of 8 of 9 tiles. Not found: a missing file that held only tiles at the end of a scene, when another scene has as many tiles as the metadata
  state, because a scene can have fewer tiles than another. This can be the last file or, when each file has an identifier of its own, another one. Count the files. What else was not found at first is known issue 240. Nothing said either that planes of a recording that was stopped within a stack are black because
  they were never recorded: 1 to 28 planes in 8 of 1,882 public `.czi`. Leave them out of measurements over time or Z.
- **163.** `python -m lmproc verify`, in all earlier releases: it did not ask whether the source file is whole. `VERIFIED` against a cut file only says that both files hold the same zeros.
- **167.** LmProc, in all earlier releases: channel names that hold a fluorophore and also a word for transmitted light (`GFP trans-Golgi`, `PH-GFP`) got the role `TL`: drawn as a grey transmitted-light picture, and in no merge by colour. So did names with a pH, which the software of Nikon writes for some dyes
  (`Alexa Fluor 660 goat anti-mouse IgG antibody/pH 7.2`, in 2 of 42 public `.nd2` files). See the column `role` of `reports/channel_table.csv`.
- **168.** `analyse`, in all earlier releases: `__rgb_histogram` of a colour-camera image with grey values above 1023 shows counts of bins that grow in width, without saying so; the bright end is too high. The tables are right. Images of 8 bits are not
  concerned.
- **169.** LmProc `render`, in all earlier releases: some changed settings under `render:` did nothing, or changed only a part of a display group, and no message said so. To find it, look in `display_ranges.csv` for members of one `display_group` with
  different `lo` or `hi`. Percentiles in the wrong order gave black PNGs.
- **170.** SEmProc, in all earlier releases. (1) `min`, `max` and `<id>__hist.csv` of a micrograph of type float32 or float64 hold whole numbers only. (2) The methods text states a lossless, verified conversion and the treatment of the data bar, whether or
  not these steps ran; it gives the dates that were read as the dates of all micrographs; and it names the vacuum mode "Variable Pressure" without the pressure. (3) Of a Hitachi TIFF with several pages only the first was converted; a Hitachi
  micrograph with some encodings of its sidecar was left out; vendor text that is not one line of key and value is in `reader_notes.csv` only. No table said so.
  What stays: folders below a source that are symbolic links are not scanned; a warning names them now. And Hitachi dates are read as month/day/year: a computer set to day/month/year writes 12/03/2023 for 12 March, which is read as 3 December. When
  another date of the same folder cannot be month/day/year, the methods text says so. Since 426 no date of such a microscope that could be read in both orders is used.
- **171.** LmProc `convert` and `render`, in all earlier releases: PNGs were missing for line scans of one or two rows (exit code 1) and for the further colour channels of an image that has several (no message), and `<base>__rgb.png` of such an image showed the highest value of all its colour channels. The tables `<base>__rgb_histogram_c1.csv` and further ones of `analyse` also held the rows of the colour channels before them. The OME-TIFF was right. Look for `size_c` above `rgb_channel_count`, with `rgb_channel_count` above 1, in `series_info` of `<base>.conversion.json`; `convert` makes these images again. The PNGs that a series had made before an error stayed without a row in a
  table.
- **193.** `python -m improc verify`, in all earlier releases: it did not notice that manifests of earlier runs were gone. After `_superseded/` was deleted, its `OK` held for the files of the last run only. In an output whose last manifest was written by 1.4.0
  or before, it still cannot notice this.
- **194.** LmProc `catalog`, in all earlier releases: an 8-bit colour image of at most 1,024 pixels on a side was taken for a small overview picture in every format, and was not converted, with exit code 0. To find them, look in `catalog_series.csv` for
  `skip:thumbnail` in the column `action` with an extension other than `.vsi` and `.czi`. One public `.lif` holds such a snapshot.
- **195.** LmProc, in all earlier releases: in a `.czi` whose Z planes, channels or time points do not run from 0, such as a part that was cut out of a longer recording, Bio-Formats gives a black plane for every number that is missing, loses the time points beyond
  the count, and gives the names of the channels to the wrong ones; the status was `ok`. `convert` names such images. Shown with files made for the test: none of 1,882 public `.czi` whose lists of planes were read has such numbers.
- **196.** LmProc, in all earlier releases: when the second decoder found another data type in an `.ims` or `.nd2` than Bio-Formats gave, no value was compared and the image passed. An `.ims` with values from -500 on came out with 65036. To find such images,
  look in `conversion_log.csv` for `not compared` with "other data types". `convert` makes them again. Shown with a file made for the test; no public file with this fault was found.
- **178.** `lmproc.qc review-select` and `review-sheets`, in all earlier releases, five faults of the blinded visual review.
  (a) When every treated image has one expected channel, the sheets of both rounds showed the green channel (the red one in images without green), also when the label is in another channel. In round 1 the control scale was that of the expected channel. With several
  expected channels the first one was shown, also when the flag came from another. A label in green was shown rightly.
  (b) In round 1 the middle panel of every reference was a grey field, and that of a treated image with a control scale was a picture. The scorer could tell the references. The pictures and the flags were right.
  (c) Images with a transmitted-light channel in table 03 were not drawn (`render error`, exit code 1).
  (d) `render_list.csv` and `render_log.csv` named the item of each code, without a warning to the scorer.
  (e) `--round 2` ended with a Python error when round 1 had fewer images scored S or A than `review.round2_n_repeats_per_score`.
  To see whether your own scores are concerned by (a), run `consolidate` again: it names the images, when `review_key_UNBLINDED.csv` and `review_key_round2_UNBLINDED.csv` lie in `<qc>/visual_review`. By hand: compare `display_channel` in these keys with
  `expected_channel` in `intensity_flags.csv`, or with `expected_channels` in table 04 where an image has no reference. The scores of these images, and `evidence_summary_posthoc` and the counts of evidence that rest on them, have to be made again. By (b) nearly every round 1 with references is concerned, and `consolidate` says so in a second `WARNING`: say with the scores that the references
  could be told from the layout, or score again. The intensity flags are not concerned.
- **179.** `lmproc.qc avg-thumbnails`, `avg-build` and `avg-summary`, in all earlier releases, eight faults of the averaged documents.
  (a) The "merge of all fluorescence channels" held the transmitted-light channel of table 03, in white, and the other channels were darker.
  (b) The documents named a microscope of a fixed type for each of the acquisition families `LASX`, `SpinSR_SD`, `SpinSR_SR` and `RGB`, whatever microscope had taken the images, and spoke of plants in every study.
  (c) Every document said that most lifetime fits are poor by chi-square, also when there was no lifetime image. The summary called all images multiphoton images.
  (d) One image with several expected channels, whose flag did not come from the first one, stopped `avg-build` for the whole study (`self-check failed`). No item was named, and no document was written.
  With two expected channels of the same colour the documents were built, but all images of the group were read in the channel of the first image, also those whose flag came from the other one, and this was not said. The median, the mean and the ratio of such a group can be too low.
  (e) The range of a group, which the method document promises, was missing.
  (f) The example images of the summary were labelled with the first expected channel, also when the flag came from another one.
  (g) The summary said that all images flagged by intensity have references excited at the same laser lines, and that every assessable treated image was reviewed by eye. Neither was checked.
  (h) `avg-summary` ended with a Python error (`number sections must be larger than 0`) when no treated image may be compared in absolute terms (all in tier D). No summary was written.
  The flags are right. The numbers of the documents that were built are right, with the exception of groups with two expected channels of the same colour, see (d): in `intensity_flags.csv` their images have different values in `expected_channel`. Your own documents are concerned by (a) when table 03 has a row whose `em_class` is not a fluorescence class, and by (b), (c) and (g) in every study: read the cover page and the first page of the summary. For (g), see the columns `reference_excitation_match` and `visual_score` of `treatment_flags.csv`. Known issue 47 had
  corrected the names of microscopes in the methods paragraph of `report` only.
- **180.** `lmproc.qc`, in all earlier releases: **words typed by hand were compared letter by letter, and a word in another case or with a space was taken for another word without a message.** `validate` did not name it either, except for (g).
  (a) `em_class` "Red" in table 03: the channel was left out of the tissue mask and of the ratios, and "not above control" could become "above control". (b) `visual_score` "s" or "S ": a bright image that was scored S became "intensity flag only (not supported by eye)".
  (c) `action` "Duplicate" in `duplicate_sets.csv`: `dup-apply` marked nothing, and the copy stayed an independent image and a reference. (d) `series_class` "Deconvolved": the image was compared with raw references. (e) `unit_role` "Independent observation": the image was missing from the counts.
  (f) `channel_map_status` "Resolved": the image became "not evaluable" in the summary. (g) An item id with a space or in another case in `control_items` ended in a Python error, or left a copy in the list of references. In `parent_item` the image was evaluated on its own.
  (h) A `<placeholder>` of the template that was left in the QC configuration was taken as a text, and a rule in `flim.reference_rules` with an unknown key or mode was taken as a rule without a lifetime.
  (i) An item id with a space or in another case in a table of visual scores: the image was "not reviewed", and a bright one became "not supported by eye". In table 03 the image had no channels. In `duplicate_sets.csv` there was a warning, but the copy was not marked, or got a parent that does not exist.
  (j) A `ch_family` such as "LasX" in place of `LASX` could get thresholds per second of exposure, which the configuration rules out for this family. A `treatment` in another case had no lifetime rule; the flag said so.
  Are your results concerned? Run `python -m lmproc.qc validate --qc <folder> --config <file>` of this version. Look also at its warning about `em_class`: a misspelt word such as "gren" cannot be told from a channel without fluorescence, so it is named and not refused. When it names no such cell and takes the configuration, they are not. When it names one, correct the cell and run the steps from `intensity-metrics` on again.
- **181.** `lmproc.qc`, in all earlier releases: **copies were counted, and some images were not.** (a) `flim-flags` counted a copy of a reference acquisition as a further reference, also when `dup-apply` had marked it. The number of references was too high, the limit was wrong, and a flag could
  change in both directions. (b) `intensity-flags` did the same when `control_items` named a reference twice, or named a copy that had been entered by hand. `dup-apply` takes copies out of that list, so studies that used it are not concerned by (b). The highest value of the references did not change; the number of references, the pixel threshold and the
  leave-one-out rates did. (c) Treated images with an empty date, session, organism, family or treatment in table 04 were missing from the summaries by date and by treatment and from the charts, also when they were bright. (d) The vendor projection of a duplicate was "not reviewed", although the original had a score. (e) An image without a
  recorded laser line (`[]` in table 03) was said to share, or not to share, the laser lines of its references. (f) `intensity-flags` ended in a Python error when every image of the study had one fluorescence channel, when no image had a usable reference, and when `control_items` named an item that is not in table 04.
  Are your results concerned? (a): look for acquisitions with `flim` = `y` and a reference class in table 04 whose `unit_role` does not start with "independent observation" and that have a `parent_item`. (b) and (c): `validate` of this version names them; for (c), compare the sum of `n_images` in `treatment_flags_summary_by_date.csv` with the number of independent treated rows
  of `treatment_flags.csv`. The flags of (c), (d) and (e) were right; only the counts and the texts were wrong.
- **182.** `lmproc.qc`, in all earlier releases: **sentences and flags that rested on nothing, or on earlier tables.** (a) `flim-flags`: when the references had nearly the same phasor, no 95 % region could be computed, and the flag said "not distinguishable from autofluorescence", "inside the 95 % prediction region", also for a very different lifetime.
  Look in `flim_shift_vs_baseline.csv` for rows with `layer` = `pulse-resolved`, `status` = `compared` and an empty `phasor_p`: the flags of these images are concerned. (b) `flim-flags all` kept the flag and the name of the fluorophore after the rule in the configuration or the published lifetime in the table was corrected. Look at studies in which one of them was changed after the last `flim-flags reference`. (c) The text said "configurations agree" where the
  references had one laser setting only and nothing was compared. The numbers were right. (d) The per-pixel phasor (`ph_px_*`) of a z-stack taken with one detector was that of its first plane. For a z-stack taken with several detectors it was not computed, and the text said that the channel is not in the maps. No lifetime, flag or figure uses these columns. (e) After `intensity-metrics` or `intensity-report` had ended with exit code 1, later steps could
  say "hard checks passed", which was the result of earlier tables; `review-sheets` and `avg-summary` did not look at the result at all. Only studies in which a step ended with exit code 1 and the later steps were run all the same are concerned. (f) `intensity-report` did not notice when rows of an image were
  missing from `per_image_channel_ratios.csv`. That happens only when the table is changed by hand. (g) Without scipy, the help of `intensity-metrics` and `flim-flags` ended in a Python error.
- **183.** LmProc, also in 1.3.1 and earlier: a wrong value in a configuration was used, or the setting was left out, and no message said so (entry 117). Five kinds are known.
  A value of the wrong type or an unknown word: `undated.action: Hold` converted the undated images, `include_classes: [Raw]` converted nothing, and a text in place of a list in `exclude_paths` could leave out every folder.
  A misspelt key inside a list: with a misspelt `start` in `constructs.windows` an image got the label of another period. The same happened when two windows had the same name, or none, and a `no_match_label`: images for which no rule matched got the `no_match_label` of the last one.
  A misspelt colour in `render.merges`: the merged picture was missing for every image, and only `png_skipped.csv` said so.
  A file in `analysis_config` that was not there or had a misspelt key: `analyse` used the default settings.
  FLIM settings: `phasor.harmonic` had no effect, the phasor was always that of the first harmonic; a `flim` block with only `display`, `max_ram_gb` or `ptu` was not read. The pixels of the OME-TIFFs were right in every case.
  Whether your own results are concerned: run 1.4.1 once with the same configuration. If it refuses a value (exit code 2), the results of that setting are concerned. After the correction, `analyse` names every image whose figures and tables were made with other settings.
  For a file in `analysis_config`, look into `<base>__analysis.json`: when `analysis_config` has a name and `analysis_config_file` is missing, the default settings were used.
- **184.** LmProc: files, images and facts were left out, and no message said so (entry 117). The converted images themselves were right.
  Also in 1.3.1 and earlier: a linked folder inside a source folder was not searched; when `output_root` was a parent of a source folder, the images of that source were taken for output; images without a date were not converted, and only a table said so;
  after a spreadsheet program had saved `sessions.csv`, the confirmed organism and description were not used, and the folders kept `Xx` and the proposed description. The same happened when the table had a second row for the session and date, without a confirmation, below the confirmed one.
  In 1.4.0; earlier releases were not tried: an `.nd2` whose end was never filled, as after a copy that stopped, could keep `catalog` busy for ever; `python -m lmproc verify` did not compare the colours of the channels, the emission wavelengths, the magnification and the date.
  Whether your own results are concerned: run `--steps catalog` with 1.4.1 and read `run.log`. It names each folder that is left out and each undated image. Folders with `Xx` in their names, for a session that you have confirmed, come from the table of dates.
  A record of `verify` that an earlier release wrote does not cover the colours, wavelengths, magnification and date: run it again when you need them.
- **185.** Figures of `analyse`, in all earlier releases (display groups since 1.2.0). (a) Bio-Formats counts the wavelengths of a Leica `.lif` wavelength scan as time points. `analyse` took them for a time course:
  `<base>__t_profile.*` and its two bleaching ratios are along the wavelengths. The same for the lines of an XTY scan. Your results are concerned when such an image has a `__t_profile` file: the field
  `liffile_dims` in `meta/<base>.conversion.json` then holds λ or Λ. (A record of 1.1.0 or earlier does not have this field: look at the image in LAS X.) Do not use these profiles and ratios. (b) Histograms of colour images: see 168. (c) The histogram of a channel that spans more than 1024 grey values had bins that grow in width, and ANALYSIS_METHODS.md said that all have one
  width. These figures are right and say "log-spaced bins"; only a legend copied from the document is wrong. (d) The image panel of a member of a display group had its own range, although its PNG had that of the group, and did not say so; and a
  change of `render.fl_percentiles` or `tl_percentiles` did not make the panels again. The colour bar beside the panel always showed the range that was used. (e) An image of 32-bit whole numbers with large values
  could not be analysed (MemoryError), and one whose values span fewer than 256 grey values had too high values in `voxels_per_grey_value`. (f) Words: "fitted Gaussian IRF" in `__flim_phasor.csv` and in the note of the
  phasor figure also for an EMG response (the column `irf_model` of `__flim_fits.csv` says which it was); "bright outliers" for an image of one value; "OME Plane DeltaT" for times from `TimeIncrement`. The numbers
  beside these words were right. (g) In `<base>__spectral_windows.*` a channel without a colour of its own was drawn in the colour of another channel, with the same detector or in a file that names no detector. Entry 118 in UPGRADING says what the next run does.
- **186.** The methods text (`METHODS_batch_conversion.md`) and `summary.json`, in all earlier releases. The text took some facts from the settings, or stated them always: (a) the gigabytes of the "verified
  OME-TIFFs" included files that failed verification; (b) the display ranges were given as percentiles also for PNGs of a display group (since 1.2.0) and of colour cameras; (c) percentiles, scale bars and the zlib level were those
  of the settings at the time of `report`, also when files had been made with others; (d) images whose analysis failed, and images held because they have no date, were not named; (e) it told of a verified conversion,
  of PNGs, of `.lif` and `.vsi` metadata and of cellSens projections when there were none. The other tables were right. You are concerned when you used this text for a run with one of these cases: run `--steps report` and compare.
- **187.** vEmProc, in all earlier releases: steps left something out, or compared nothing, and ended with `ok`.
  (a) `morpho`: a label without a stored name, and regions chosen by a prefix that share a title, had no row in `morphometrics.csv`. A comparison with a mistyped title or label was `n/a` and passed.
  (b) `mesh`: the step was `ok` whatever the numbers were. The volume of a surface with gaps or with turned triangles is no volume, and was given all the same. When two labels had the same name, the first one was taken.
  (c) `morpho`, `session-index`, `export-compare`, `traced` and `mesh`: with `--session`, the tables of a second session replaced those of the first, and most of them had no column that names the session.
  Since 1.4.1 all tables name their session, and a second session with a used tag is refused (entry 136).
  (d) `session-read`: on an image with as many columns as rows, or without an image, the order of x and y was not tested, and nothing said so. A region that fills all its slices made a right session fail. A title in `export_titles` that no object has was only printed. The TIFFs were not read back.
  A control could also fail for a right session with a bright cell in the middle of the image, in 1.4.0 with exit code 1; the numbers of the session were right (entry 137).
  (e) `export-compare`: when the export macro had been run twice into one folder, the files of the first run were not compared.
  (f) `session-index`: regions were missing in the table of classes, and objects of the same title and grid were one row without a number. A title above 200 characters was left out, and `&` was written as `&amp;`.
  (g) `mrc`: a volume in a folder called `NA` stopped the step. The table of an earlier cross-check stayed beside new headers. The cross-check said `agree` for 8-bit volumes, although the two programs read values above 127 differently (as 196 and as -60, for example). A header with the stamp of IMOD can say that its bytes are signed; that was not read.
  (h) `inventory` and `versions`: a link to a folder was passed over without a word, and one file name that is not UTF-8 text stopped the step. `versions` also stopped at a link whose target is gone. `truez`: with a margin larger than the valid region no noise was measured, and the step was `ok`. `traced`: a region on a grid of one or two slices stopped the step.
  (i) `traced`: when one interpolated slice inside an object had been erased, its two neighbours were called traced by hand (`yes`). `fraction_traced` was then too high.
  (j) `mrc`: a copy that was stopped after its full size was reserved was `complete`, although its last slices were never copied. The console did not say why a file was refused.
  (k) The tables of a step could be written into a source folder with the name of the step, such as `<work_dir>/mrc`. No source file was changed.
  The numbers that the tables did hold were right, with these exceptions: the rows of (i), the noise that `truez` measured in a volume with signed bytes, and `stl_volume_um3` and `volume_ratio_stl_over_voxels` of a surface with gaps or turned triangles, and of the wrong one of two labels with one name.
  To see whether your own results are concerned: compare the labels and regions in `morphometrics.csv` with the segmentation in Dragonfly. Look for `n/a` in the column `agree` of `morphometrics_comparison.csv`. In `mesh_vs_voxels.csv`, `stl_closed_surface` has to be `True` and the ratio near 1. In
  `export_manifest.csv`, look for `skipped (file exists)`. In `traced_slices.csv`, look for `inferred: end of labelled z-range` in rows that are not the first or last slice of an object. Or run the steps again.
- **188.** SEmProc, in all earlier releases: the read-back of the OME-TIFFs used one reader, the library that also writes them, although the README promises two. No wrong file is known. Pillow reads every file now too. A run over folders without a micrograph ended with exit code 0 and empty
  tables. To see whether an earlier run is concerned: the table of micrographs is empty.
- **189.** All arms, in all earlier releases: the records about a run promised more than they held.
  (a) `python -m improc verify` gave a changed `<image>.conversion.json`, the record of the checks of an image, as "expected to differ", with exit code 0, also when the file was empty or edited. The same was so for the `.json` files in `intensity/_cache/`. The images and tables themselves were always checked.
  (b) The hash of the configuration in a manifest is that of the one file given with `--config`. It stayed the same when the file named in `analysis_config` changed. The new field `settings_sha256` covers all settings.
  `settings_sha256` does not cover the contents of `sessions.csv`, and the manifests of `python -m lmproc verify` and of `python -m improc quickstart` do not hold it. The hash covers the options of the command line too, so a run with `--force` or with other steps has another hash than a run without.
  (c) The citation inside images and manifests had no DOI. (d) `--explain` did not name every field of the manifest.
  To see whether your own results are concerned by (a): run `python -m improc verify <folder>` of this version. It works on finished folders. For (b): `run_config.used.yaml` and the configuration files of a run say what was used; the hash alone does not.
- **197.** LmProc, in all earlier releases: an image file whose XML names an address in a network (http, https or ftp) as its document type made Java ask for this address, although README.md says that no command does so unasked. Nothing of your data was sent, but the owner of the address could see that the file was opened, when, and from which
  computer. Outputs are not affected. No public file with such a line was seen (entry 130).
  Left open: on Windows, an address of the form `file://computer/folder` is a shared folder, and Windows opens it. No setting of Java stops this.
- **198.** SEmProc `render`, in all earlier releases: a PNG that could not be written to its end stayed in `render/png/`. Its row in `display_ranges.csv` says `failed`, and the run ended with exit code 1. Run `render` again.
- **199.** `python -m lmproc.tools.check_sources --out`, 1.3.1 and 1.4.0: the table could be written beside the source files, although ImProc says that it never writes there. No source file was overwritten (entry 131).
- **200.** LmProc `catalog`, in all earlier releases: files of microscope formats that LmProc does not read (`.lof`, `.dv`, `.zvi`, `.svs` and others) were left out with exit code 0, and only `catalog_files.csv` listed them, as `other`. A confirmed row of `sessions.csv` whose folder had been renamed was not used, and no message said so (entry 132).
- **201.** docs/PROVENANCE.md, in all earlier releases: the section "Sharing outputs" named only some of the outputs that hold the paths of a run. When you have shared OME-TIFFs, PNGs or tables of ImProc, they hold the full path of each source file, and so often a user name.
- **19.** `lmproc.qc references`, 1.2.0 to 1.4.0: the time of the run stood in `references.bib`, the `*.csv.meta.json`, `register_additions.json`, `lifetime_summary.json` and `REFERENCES_NOTES.md`, also with `--identical-bytes` (entry 133).
- **208.** LmProc `convert`, in all earlier releases: an Olympus `.oif` keeps each plane in a `.tif` file of its folder. When one of them was cut short, Bio-Formats wrote zeros for the rows that it lacked, without an error, and the image got the
  status `ok`. Each `.tif` file is checked now, and the `.oif` is refused when one is incomplete ([docs/UPGRADING.md](docs/UPGRADING.md), entry 134). A `.tif` file that is missing altogether was always refused.
  In 1.3.1 and 1.4.0 the message on a `.vsi` with a cut `.ets` file did not say which of its files is cut; for an `.oif` and a `.vsi` it names the file now, and says how many others are so.
- **210.** SEmProc `report`, in all earlier releases: `METHODS_sem.md` called a pixel size "not recorded" that the file holds and SEmProc had refused, gave the landing energy of one micrograph as that of all, and named a second detector although its
  signal was not mixed in. `summary.md` counted refused sizes as missing ones. The tables were right. Compare a methods text that you used with
  `acquisition_table.csv`, or run `report` again (entry 135).
- **211.** SEmProc `catalog`, in all earlier releases: a float micrograph with a pixel that is infinite or not a number stopped with a Python error. It was not converted then and is not now; the message says why.
- **212.** vEmProc `export-compare`, in all earlier releases: a folder that `session-read` itself had written was taken for an export of Dragonfly. The reader was compared with itself, and the result was `voxel-identical`. Such files are named
  now, and the step is not verified when there are no others. You are concerned when `export_compare.export_dir` names the folder of `session-read` (entry 137).
- **213.** vEmProc `mesh`, in all earlier releases: the step stopped with "mesh box does not match the grid box in mm; unit unknown" for every label that does not reach all sides of the grid, and for a grid that was turned in Dragonfly. The message
  named the wrong reason. No table with a wrong volume came of it. A text STL, an empty STL and a label without voxels gave a Python error (entry 138).
- **214.** vEmProc `traced`, in all earlier releases: the line "objects with both direct evidence and detector call" counted titles, not objects. Two objects of one title were one. The table of the slices was right.
- **215.** vEmProc `truez`, in all earlier releases: a volume with empty slices, such as a copy that was stopped, and a volume of one slice ended with a Python error. With a sidecar whose Z falls from slice to slice `virtual_dz_nm` was negative (entry 139).
- **216.** vEmProc `morpho`, `versions` and `inventory`, in all earlier releases: `morpho` was `ok` when `compare_roi_to_label` was given without `compare_session` and nothing was compared; `versions` was `ok` when no session file had the name that
  was asked for; `inventory` was `ok` with an empty list of folders, had no row for a folder that is empty or missing, and counted the unreadable entries of `.../ab` for `.../a`, too (entry 139).
- **220.** LmProc `analyse`, in all earlier releases: `<base>__flim_fit_ch<k>.csv`, `<base>__flim_phasor_ch<k>.csv` and `<base>__rgb_histogram.csv` did not hold every value of their figure, although the documents say so of every figure. They do now ([docs/UPGRADING.md](docs/UPGRADING.md), entry 140).
- **221.** LmProc `catalog`, in all earlier releases: with `olympus_oif.enabled: false`, `.oif` files were converted all the same, and the files of their folders counted as exported TIFFs. They are left out and named now ([docs/UPGRADING.md](docs/UPGRADING.md), entry 141).
- **222.** LmProc, in all earlier releases: some checks of an output folder passed over what they could not see. (a) `--steps report` alone and `python -m lmproc.tools.qa_full_run`, run in a copy of an archive or after `output_root` was changed, looked at the
  files of the original folder and said that all was in order. (b) An OME-TIFF with another number of bytes than its record says, as after a copy that was stopped, was counted as converted by `report`. (c) `qa_full_run` ended with exit code 0 when an analysis had been refused, when a PNG
  was empty or in no table, or when `render` had failed for an image. The columns of its table were right. (d) An empty figure or table of `analyse` counted as made. All of these end with exit code 1 now (entry 142). The line of `python -m improc verify` that counts files in no manifest
  was easy to miss after `OK`: the last line says `OK for the files checked; n file(s) NOT CHECKED` now.
- **232.** Olympus `.vsi`, in all earlier releases: when the `.vsi` itself was cut short and its folders were whole, Bio-Formats 8.0.0 gave the images that it had read until the end of the file and did not say that others are
  missing. A public slide scan with four images, cut to 90 %, gave its overview only, with the status `ok` and exit code 0. In 8 of 52 shortened copies of four public files images were missing without a word. Now a `.vsi` that names a
  place behind its own end is refused as incomplete (entry 87): 45 of the 52 copies. The other 7 still give all images.
- **231.** LmProc `convert`, in all earlier releases: a recording that was stopped keeps its full size in a Leica `.lif`, and the planes that were never recorded are zeros. They were converted with the status `ok`, and nothing said that they hold no
  picture; a mean over the stack or a time course comes out too low. Since 1.4.1 one `WARNING` at the end of `convert` counts and names such images of every format, and `source_check_note` in `conversion_log.csv` says which planes hold nothing but zeros
  ([docs/UPGRADING.md](docs/UPGRADING.md), entry 145). Zeros can be real, too: the dark end of a computed stack, a channel without any signal. Of 1,066 public images of several planes 22 hold planes of zeros beside planes with a
  picture, two of them stopped Leica recordings (2 of 4 planes, Zenodo 14274136, and 3 of 63, Zenodo 8298760). What stays: an image of which every plane is zero, and a plane of which only a part was recorded, get no note.
- **223.** LmProc QC `avg-build`, in all earlier releases: two groups of one session folder could get the same file name, and the second document replaced the first, with status `ok`. This concerns treatments whose names differ only in signs or Greek letters ("dye (+)" and "dye (-)"), after 48 characters, or, on Windows and macOS, in capital letters. `avg-summary` then gave the numbers of the second group to both. You see it in `avg_build_log.csv`: two rows have the same `pdf`, or, on Windows and macOS, one that differs only in capital letters. Also, images of several sampling dates or organisms in one session folder were averaged in one document, and its cover named only the first date and organism. Now each group has its own file, and there is one document per sampling date and organism ([docs/UPGRADING.md](docs/UPGRADING.md), entry 143).
- **224.** LmProc QC `avg-build`, in all earlier releases: some numbers in the averaged documents, their CSV files and `treatment_flag_summary_ratios.csv` were wrong; the flags were right. (a) In a group with both single planes and stacks, all references were read in one way (all voxels, or the maximum projection), so their median, range and ratio were not those of the flags, and the self-check did not see it. (b) In a group in counts per second, an image without an exposure time entered with its grey value. (c) The channel ratios were not corrected for the exposure times, so a channel with a longer exposure looked brighter. (d) An image that table 04 marks as `empty` entered the median and the mean. Results of such groups are concerned. Now each reference is read as the flags compared it, each document is checked against the flags before it is written, an image without an exposure time has no value in counts per second and no channel ratio and is named on the cover, the ratios are corrected for the exposure times, and marked images are left out. Where no image of the group, or no reference, has both exposure times, the ratios are called raw grey values; where the absolute comparison is not permitted either, the cover says that they are not comparable ([docs/UPGRADING.md](docs/UPGRADING.md), entry 143).
- **225.** LmProc QC `avg-build`, in all earlier releases: a document said "Absolute intensity comparison permitted" and "matched settings" for every group of tier A, B or C, also where the flags had made no absolute comparison, for example single planes with only stacks as references (`flag_cap` is `candidate` in `intensity_flags.csv`). The document of a reference class always described the green channel, also in a study of a red label, and did not say why. Now an absolute comparison is called permitted only where the flags made it for every image of the group, else the cover gives the reason. Where a group holds single planes and stacks, it says that the medians pool both and are descriptive only. A reference class is described in the channel in which the flags compared it most often, the cover names it, and its brightness is called comparable only when all its images have the same settings and exposure time ([docs/UPGRADING.md](docs/UPGRADING.md), entry 143).
- **226.** LmProc QC `avg-build`, in all earlier releases: a FLIM image without a recorded laser line, or a reference without a `session_folder` in table 04, stopped the documents of its groups with a Python error. The lifetime page always said 80 MHz and 12.5 ns and drew its lifetime marks for 80 MHz, also with another `flim.rep_rate_mhz`; the fitted lifetimes were right. It called the baseline "same date and excitation" also for images without such a baseline. Now these documents are built, the page uses the setting, and it says how many images have no baseline of their own date and excitation ([docs/UPGRADING.md](docs/UPGRADING.md), entry 143).
- **227.** `lmproc.qc intensity-flags`, in all earlier releases: **an image that the study had marked as `not assessable: <reason>` in table 04 was used all the same.** `validate` accepted the words, but only `not converted` and `empty` were looked for. A treated image kept its flag and its evidence class and was counted.
  A reference marked in this way still set the threshold, so the flags of other images could be wrong in both directions. The averaged documents left the treated image out, and so contradicted the tables. The lifetime flags were right.
  Are your results concerned? Look in `04_control_assignment.csv` for `not assessable` or `empty` in the column `assessability`, other than `not assessable: not converted ...`. If no image has one of these words, nothing changes. An image marked as `empty` had no flag before either, but such a reference was left out only when its tissue mask had failed.
  Such images now have no flag and no evidence class, and they are no references. The same holds for their copies and derived images. The reason stands in `reason` and `references_excluded` of `intensity_flags.csv` ([docs/UPGRADING.md](docs/UPGRADING.md), entry 144).
- **228.** `lmproc.qc consolidate` and `avg-summary`, in all earlier releases: **some numbers and sentences of the summary were wrong.** The flags of the images were right. (a) Copies and derived images were counted as FLIM acquisitions, on page 1, on page 2 and in the table "FLIM flags by group". Studies are concerned that have rows with `flim` = `y` whose `independent_observation` is `False`.
  (b) The sentence on data integrity said "a pixel hash of every image found 0 sets of identical images" also when `dup-hash` had found sets that nobody had decided, or had never run. Compare it with `duplicates/duplicate_sets_raw.csv`. (c) `treatment_flags_summary_by_date.csv` had `no` in place of `none` in `control_tiers`.
  (d) Page 2 said that every lifetime was compared with a baseline of the same date, and left out two classes of flags. (e) `comparison_strength` in `flim_flags.csv` said "at most 'candidate'"; the lifetime flags have no such level. (f) Where a list was empty, the sentence broke off ("occurs in: .").
  Now only independent acquisitions are counted, and the sentence says what `dup-hash` found and which sets are not decided ([docs/UPGRADING.md](docs/UPGRADING.md), entry 144).
- **229.** `lmproc.qc`, in all earlier releases: **Python errors in place of a message.** A study without a FLIM image could not go through `flim-flags` and `consolidate`. `flim-flags` ended with `KeyError` when no acquisition had values per pixel, and in every later run with `EmptyDataError`, until `_cache_perpixel_phasor_spread.csv` was deleted by hand; it also ended with `KeyError` when no acquisition had a stored decay.
  `dup-apply` and `avg-summary` ended with `FileNotFoundError` when `duplicates/duplicate_sets.csv` was missing. `intensity-flags` ended with `KeyError: 0` when `expected_channels` named a transmitted-light channel, and `validate` had not found it. `review-sheets` printed only the number of errors. No result was wrong.
  These studies run now, or one sentence names the file, the item and the channel (entry 144).
- **230.** `lmproc.qc flim-flags`, in all earlier releases: **with another `flim.rep_rate_mhz` than 80, texts still said 80 MHz and 12.5 ns.** This concerns `phasor_definition` in `flim_baseline_groups.csv`, the first line of `flim_fluorophore_consistency.csv` and of `flim_flags_sensitivity.csv`, the names `taumax_12p5` in that table and in the names of its folders, and the axis in `flim_two_pulse_fit_qc.pdf`. The lifetimes and flags were computed with the
  configured value and were right. At 80 MHz nothing changes. The texts name the configured value now (entry 144).
- **233.** `lmproc.qc`, in 1.4.0 and before. An image whose OME-TIFF states no pixel size got a scale bar by the number that the catalogue and table 01 hold for it, for example "50000 µm" on a micrograph of a public `.ims`
  file that is not calibrated; the PNG of `render` rightly had none. In the documents of `avg-build` and `avg-summary`, the label of the bar lay outside the picture on flat images, or the bar was cut or absent, without a word (nine line
  scans in public `.oib` files). On the review sheets, the bar of a tall, narrow image was up to 7 pixels too long or too short. All three are corrected: a bar is right, or there is none and the reason is named (entry 146).
- **234.** SEmProc, in all earlier releases: some Hitachi pictures have the scale of the microscope drawn straight into the image at the bottom right, without an information bar. The box of ImProc's scale bar lay on it and covered
  some of its strokes and part of its length (142 of 816 public micrographs, from SU8000, SU8200, S-3400 and TM4000). The bar and its label were right, but the half-covered length of the microscope could be read as the label of
  ImProc's bar. The bar is at the top right in these pictures now (entry 147). In a copy that was made smaller or smoother, or saved as a JPEG of low quality, the scale of
  the microscope can still be missed: look at the lower right of such pictures.
- **237.** LmProc `analyse`, in 1.4.0 and before: in the intensity figures of images that are wider than high, for example mosaics, tile scans and the pictures of a camera with 1,388 x 1,040 pixels, the label of the scale bar could lose strokes of its digits,
  because the figure shows the picture smaller than it was drawn. Square images are not concerned. "50 µm" looked like "30 µm" in two channels of a public `.czi` mosaic of 1,178 x 486 pixels, and "200 µm" could not be read in a tile scan of 5,118 x 1,024 pixels. The bar and `scale_bar_um` in `analysis_index.csv` were
  right, and so were the PNGs of `render`. The label can be read now, or there is no bar and the reason is named. The words "no scale bar" were white on white beside or below very narrow and flat panels and on bright images;
  they can be read now. After an update `analyse` makes these figures again. An image over 1,024 pixels long with fewer rows than the factor of the panel had an empty panel, and a FLIM image of that shape no figures (entry 148).
- **238.** `lmproc.qc review-sheets`, in all earlier releases: when a new draw has fewer images than an earlier one, the last sheets of the earlier draw stay in `review/sheets/` or `review/sheets2/`, and nothing said so. Their codes mean other images,
  and those of 1.4.0 can show a wrong scale bar. The step names them now (entry 146); delete them before the scoring.
- **240.** LmProc, in all earlier releases: a `.czi` recording that ZEN had divided into several files was converted without a word when a file between the others was missing: a part of a scene is black or cut off, with the status `ok`; or time points
  are black or missing. Now such files are refused, and the reason names the missing one, when the numbers of the parts have a gap (`Exp.czi` and `Exp (2).czi`, but no `Exp (1).czi`). When each file has an identifier of its own, the tiles are looked at scene by scene: tile 4 without tile 3
  is refused, and in one file alone it gives a `WARNING`. An image that was made without a file that is there now is made again, once; before, it was taken as done. When the first file was the missing one, the images of the later files stay and are named, because the image of the whole recording has another name; the message says whether that one is there. A later file that Bio-Formats
  reads alone because of its name (`Exp (1) 63x.czi`, or `Exp (63x)(1).czi` beside `Exp (63x).czi`) gave an image with a part of the recording and the status `ok`; it is refused now. Shown with files made for the test; of 805 public files whose lists of blocks were looked at, none is refused and none gets this `WARNING`. What stays unfound is in known issue 162 (entry 149).
- **241.** Zeiss `.czi`, in all earlier releases: the times of the planes (`DeltaT`) of some time series were no times. In one of 22 public time series (Zenodo 19047136) the blocks of the file hold a placeholder (the year 1), and
  Bio-Formats gives all 180 planes -63,891,976,353.559 s (the list `TimeStamps` of this file holds the times, 2.5 s, 122.5 s, 242.6 s and so on, which Bio-Formats does not take when the blocks state one). In another (Zenodo 22090339) all planes have `NaN`: the list `TimeStamps` of the file holds it, while its blocks state the times of the planes that were projected (`AcquisitionTimes`),
  which Bio-Formats and ImProc do not read. These numbers stood in the OME-TIFF; the placeholder also stood as `time_s` and on the time axis in `<base>__t_profile.*`, and the figure was a vertical line. The time courses of a file with `NaN` were right. The images,
  the means and the bleaching ratios are right, and so is `TimeIncrement`, which such a file can state all the same (120.0158 s in the first). The planes have no times now when one of them is more than two days before the start, more than ten years after it or not a finite number, or when a time series has the same times at all time points
  (entry 150). When the start itself is a placeholder (a date in the year 1), the image went into a folder `1_01_01_...` with the status `ok`, or, with a `timezone` west of Greenwich, `catalog` ended with an `OverflowError` and no file was converted. It is held as undated now. No public file is so.
- **242.** LmProc `analyse`, in all earlier releases: Bio-Formats counts the phases of a Zeiss `.czi` (axis H, for example the exposures of structured illumination) as time points, and `analyse` took them for a time course: `<base>__t_profile.*` and its two bleaching ratios are
  along the phases. In a public file with one time point and 4 phases (Zenodo 7115828) the ratio was 0.278, and 0.0 for three channels of which only the first phase was recorded. Six of 110 public `.czi` files have several phases; analysed as time series were also 8059091 (5 phases) and
  16419509 (13 phases at 14 time points, taken for 182 time points). Do not use these profiles and ratios. Such an image has no time profile now (entry 151). In the OME-TIFF the phases are still time points: see 185 above.
- **245.** LmProc, in all earlier releases: when files were put into a folder of source files or taken out of it, the output folder of the session could get another name, because it is made of what the names of the files have in common and the organism that they give. The images that
  had stayed were converted again into the new folder, and no message said that the earlier ones, with their pictures and tables, are out of use. The same happened when a source file or its folder was renamed or moved. A `WARNING` names such images now and gives this reason, whichever version had converted them, and the table
  `earlier_images.csv` lists them with their new names and says which earlier folders can be deleted ([docs/UPGRADING.md](docs/UPGRADING.md), entry 154).
- **246.** LmProc `report`, in all earlier releases: when images had got another output folder or another name, the PNGs in the earlier folder were counted once more in the methods text and in `summary.json` (`pngs_with_scale_bar`, `pngs_without_scale_bar`, the display ranges), and stayed in `scale_bars.csv`,
  `scale_bar_missing.csv`, `display_ranges.csv` and `png_skipped.csv` of `reports/`. Only the PNGs of the images of the present catalogue are counted now ([docs/UPGRADING.md](docs/UPGRADING.md), entry 155).
- **247.** LmProc `catalog`, in all earlier releases: `sessions.csv` was written in its place. When the disk was full or the run was stopped at that moment, the table was cut short and names that a person had confirmed were lost. At nearly every place of a cut the next run took
  the rest for the whole table, and no message said so; only an empty file, and a cut inside a cell in quotation marks or inside a letter such as ä, stopped it with an error. Now the new table is written under another name and takes the place of the earlier one when it is complete. In a folder in which
  you can write the table but make or replace no file, it is still written in its place: a full disk leaves the earlier table there, unless another program takes the room at that moment, and when a run is stopped at that moment, the names are lost as before, but the next run stops and says that the table has no column names. When Zeiss
  `.lsm` images need other files beside the table, the run stops in such a folder before it changes anything ([docs/UPGRADING.md](docs/UPGRADING.md), entry 100).
- **251.** LmProc `convert` and `python -m lmproc verify`, in all earlier releases: when one file of a `.czi` recording that ZEN had divided into several was cut short, or its end was never filled, the image of the whole recording was black there, with the status `ok`, and no message named it: the check looked at the first
  file only, and Bio-Formats says nothing. This happens when the list of the blocks stands before the pixels in the file, as in 2 of 6 public `.czi` files that were looked at (neither is a divided recording), and with every file whose end was never filled. Now each file of the recording is checked, and what is found in one holds for the image of all of them: it is refused as incomplete, or marked `ends in zeros` ([docs/UPGRADING.md](docs/UPGRADING.md), entry 156). One case is left in 1.4.1 (known issue 295): when there is neither an `Exp (1).czi` nor an `Exp (2).czi` (written so: not `Exp (01).czi`, and on Linux not `Exp (1).CZI`), and each file states only its own number of tiles, time points, channels, Z planes or scenes, or none, a later file that was cut short, or never filled, within its last block is not found: its part is black, with the status `ok`. When two files have the same number (`Exp (1).czi` and `Exp(1).czi`), Bio-Formats reads one of them, but both are checked. When each of two copies of a recording has another damaged file, a third, whole copy counts as a duplicate of the two and is not converted: `duplicates.csv` names it, and `exclude_paths` leaves the damaged copies out. Shown with files made for the test.
- **256.** LmProc, in all earlier releases that compare the source files (1.3.1 and 1.4.0): when a source file had been replaced under its name, and `source_hashes.csv` in the work folder could not be written, because it was write-protected or open in a program that locks it, such as Excel, the image of the earlier file counted as done. New pictures showed it, with its scale bar, with the status `ok` and the exit code 0, and no
  message said so. That is what happens with one job (`convert.jobs: 1`, the default); with two or more, 1.4.0 made the image again, counted it as failed and ended with exit code 1. Now the files are compared all the same, the image is made again, and a `WARNING` names the table ([docs/UPGRADING.md](docs/UPGRADING.md), entry 158). To find earlier cases, run all steps again with the table closed: `NOT ACCEPTED AS DONE` names each image that is made again. Shown with public files whose copies were replaced for the test.
- **258.** LmProc, in all earlier releases: a cellSens `.vsi` can hold pictures in itself and have no `.ets` file. When it held several behind its preview, Bio-Formats made one image of them or left some out, and the status was `ok`: a picture of another width, height or kind of number became a
  scrambled channel with the pixel size and the scale bar of the first, other images and planes in Z or time became channels, or a picture was missing, and no message named it. Such a file is refused now ([docs/UPGRADING.md](docs/UPGRADING.md), entry 159). When Bio-Formats gives nothing but 8-bit colour pictures with no side above 1,024 pixels, the file is left out as before, also with a grey picture behind them: class `header_only`, a row in `missing_pixel_data.csv`, and exit code 0 beside other files. Shown with files made for the test; none of 221 public `.vsi` files is of this kind.
- **209.** LmProc `catalog`, in all earlier releases: when a copy of a `.vsi` that was cut short lay in the sources beside the whole one, both with the same folders of pixel files, the one with the shorter path was taken for both. If that was the cut
  one, no image of the whole file was converted. In `catalog_files.csv` the cut file then has the class `unreadable` (exit code 1, but no line said that a whole copy was left out) or `header_only` with the reason
  "only cellSens thumbnail readable" (exit code 0 beside other files): look for rows `duplicate` whose `canonical_copy` has one of these two classes. When the cut file has the class `raw`, compare the number of images (232).
  A cut `.vsi` alone was left out in the same way. Now a complete copy goes before an incomplete one, for images that are compared one by one, too; when the file that was chosen gives no image, the next copy takes its place; and a cut `.vsi` of which only the overview can be read is
  `unreadable`, with exit code 1 (entry 87). Shown with a file made for the test.
- **192.** LmProc, in all earlier releases: `render`, `analyse` or `report` alone, over an output of an earlier version, drew the scale bars by the pixel sizes of that version, without a word in `run.log`.
  A wrong one came back, for example "100 µm" on the photo of a whole slide, 1,595 pixels wide (known issue 127, public file). These steps stop now before they draw a bar, until `catalog` and
  `convert` have run once (entry 122). The review sheets and the averaged documents of `lmproc.qc` had the same
  fault, because table 01 and the OME-TIFF hold the same number: they draw no bar for such an image now, and say why.

## Closed in 1.4.0

Each line names what changed; the details are under "1.4.0" in [CHANGELOG.md](CHANGELOG.md), and what a user of 1.3.1
sees and has to do is in [docs/UPGRADING.md](docs/UPGRADING.md), at the entry given.

- **22.** LmProc `catalog`: an image of a `.lif` that could not be compared with its copy in another `.lif` is named in the
  tables, with the reason (`duplicates.csv`, and column `duplicate_check` of `catalog_series.csv`; entry 47).
- **23.** LmProc `analyse`: `analysis.flim.fit.source: ptu` requires a PTU export (entry 43). Without a usable one no decay
  is fitted, and each channel is in `analysis_skipped.csv` with the reason. Up to 1.3.1 the decay that LAS X stored
  was fitted in its place, and only the column `decay_source` said so.
- **28.** LmProc `catalog`: a session folder whose name is only a number has its own output folder, named by the number (entry
  48). An archive that is catalogued already keeps its folders.
- **29.** LmProc `convert`: two companion files of one name in different folders (the `frame_t_0.ets` files of a `.vsi` with
  several stacks) both enter the conversion identifier and the embedded `source_sha256` (entry 40).
- **30.** LmProc `render`: in a display group, two channels with the same name and role each have their own range (entry 39).
- **31.** LmProc `render`: PNGs that a run did not make again are moved to `png/_superseded/`, also those of a
  display-group member that cannot be rendered on the group's range (entry 37).
- **33.** LmProc `verify`: a file whose pixel data cannot be decoded is `not verified`, with a record and exit code 1 (entry
  45). Up to 1.3.1 the command ended with a traceback and without a record.
- **35.** LmProc `verify`: a single-file OME-TIFF that was renamed is compared (entry 45). It was refused as a data set of
  several files.
- **48.** LmProc `report`: the methods paragraph and `summary.json` name the versions that made the OME-TIFFs (entry 42).
- **49.** LmProc `convert`: the manifests of 1.0.0 to 1.1.0 are evidence for their series, as those of 1.2.0 are, so a re-run
  does not convert them again (entry 50).
- **50.** LmProc `qa_full_run`: series of the same name in two output folders are counted apart, and a run in which no FLIM
  acquisition has a decay ends with its tables and not with a traceback. Found in the same place: when `analyse` or
  `render` ran again for the series of one of the two folders, the rows of the other were dropped from their tables
  (`analysis_index.csv` or `scale_bars.csv`, for example; entry 46).
- **51.** LmProc `convert`: the manifest of a run that started in the second of the conversion is no evidence for a record of
  1.2.0, and with `second_decoder.enabled: false` the names of the other series of a `.lif` are not read (entry 47).
- **58.** LmProc, found while the entries above were fixed, also in 1.3.1 and earlier: a new catalogue can give an output name
  to another source file or series than before. Until `convert` ran again, `render`, `analyse`, `report` and
  `qa_full_run` took the files under that name for the new series: a PNG with the new name showed the other image, and
  the tables gave the new series as `ok`. Now a record counts only for the source file and series that it names (entry
  35). A run with `convert` before the other steps, as in the default order, was concerned only as known issues 31 and 60 say.
- **59.** LmProc `convert --force`, found in the same way: an output under the name that was not the image of the series, or
  not the file that was verified, kept its record with status `ok` when the new conversion failed. Now it is moved to
  `_superseded/` before the new conversion, as without `--force` (entry 38).
- **60.** LmProc `analyse`, found in the same way: figures of an earlier image under the same name stayed beside the new
  ones and went into the combined PDF (for example a third channel that the new image does not have), and when the
  analysis of a series ended with an error, its earlier `<base>__analysis.json` still said `ok`. Now the earlier files are
  moved to `analysis/_superseded/` first, also those that an earlier version left there and no record lists, and an error
  gives the status `FAILED` (entry 37).
- **61.** LmProc `catalog`: one series whose output paths would be longer than 250 characters stopped the whole run, and the
  length was that of a PNG with an assumed channel name of 30 characters, which many series never write. Seen on a
  workstation, also in 1.3.1 and earlier. Now the length is that of the real names, such a series is held and named, and
  the others are converted (entry 44).
- **62.** LmProc `analyse --combine` and `qa_full_run`, found by the review of the fixes above, also in 1.3.1 and earlier:
  when a series was converted again from a replaced source file and `analyse` had not run since, `--combine` made a
  combined PDF of the figures of the earlier image, with the present source on its cover, and both gave the series as
  `ok`. With two output folders that hold an image of one name, the cover page could give the pixel size, date and
  annotation of the other one. Now the planes, the pixel size and the channel names of the analysis are compared with
  those of the conversion, and a series is its folder and its name (entries 46 and 51). A record of `analyse` from 1.3.1
  or earlier holds neither the pixel size nor the channel names: the pixel size is then taken from the files beside the
  figures, and other channel names alone are not seen. The
  figures of an analysis that was stopped before its end are not combined either. A run of `analyse` without `--combine`
  was not concerned by the first point.
- **63.** LmProc, smaller points found in the same review, also in 1.3.1 and earlier: `report` ended with a `KeyError` when no
  series was to be converted; the copies of tables in `reports/` changed names that are only digits (`007` to `7`); a new
  cellSens projection failed when its parent was converted before the archive was moved (all entry 47); and after a run
  of `analyse` while an OME-TIFF was away, its rows of `analysis_index.csv` did not come back with the file (entry 36).
- **64.** LmProc `convert`, found in the same review, also in 1.3.1 and earlier: Bio-Formats 8.0.0 can give a smaller
  resolution level of an `.ims` the pixel size of the full image (entry 27 above). Such a series was converted with status
  `ok`, a pixel size that is too small by the factor of the reduction, and a wrong scale bar. Seen in one public file (Zenodo
  14235726: three smaller levels, by factors of about 2, 4 and 8). Now the pixel size of a level is compared with the length of the image that the file
  states, and `convert.on_pixel_size_mismatch` decides, by default `refuse` (entry 41).
- **65.** LmProc `convert`, found by a further review, also in 1.3.1 and earlier: the image itself of an `.ims` could have
  a wrong pixel size and scale bar with status `ok`. Bio-Formats 8.0.0 does not look at the unit of the length that the
  file states, so a file in nanometres is wrong by a factor of 1000, and an image that was never calibrated (unit `Pixel`;
  seen in one public file) got a size in micrometres; and of two images in one file, the first can get the size of the
  second. Now every series is compared with the length that the file states, in its unit, and an image whose unit is no
  length gets no pixel size (entry 41). The comparison needs h5py, and files that an earlier version
  converted do not have it: `convert` says in one `WARNING` for how many files it was not made, and what to run. `lmproc
  verify` expects the size that the file states, too (entry 45). With `convert.on_pixel_size_mismatch: vendor`, also for
  `.lif` and `.vsi`, `worked_up_images.csv` and the cover of the combined PDF gave the size of Bio-Formats, not the one
  that was written into the OME-TIFF (entry 47).
- **66.** LmProc `analyse`, found by the same review, also in 1.3.1 and earlier: when a run was stopped before its end,
  the series that it had analysed never got their rows in `analysis_index.csv`, `analysis_skipped.csv` and
  `spectral_missing.csv`, because the next run took them as done; `flim_fit_summary.csv` of `qa_full_run` lacked their
  fits. Rows of an earlier image could stay for the same reason. An archive that 1.3.1 or earlier analysed is put right
  by one run of `analyse` (when it was moved: after `catalog`), also when it holds one name in two folders, or has names
  that are only digits; if a run of 1.3.1 or earlier was ever stopped after a source file was replaced, use `--steps
  analyse --force`. A figure that is gone, or that has no row, makes `qa_full_run` end with exit code 1 and its name
  (entries 46, 51 and 52). And when `convert` was stopped between the new OME-TIFF and its record, `--combine` made a
  combined PDF of the figures of the earlier image, with status `ok` (entry 51).
- **67.** `tools/check_install.py --repo`, found by a test of the released 1.3.1 on Windows, also in earlier versions: with a
  clone whose text files have CRLF line ends, the default of Git for Windows, the seven configuration templates of a right
  installation were reported as different, and the exit code was 1. Now such line ends of the clone are taken as LF, as in
  the release, and the line says so. For 1.3.1 and earlier, make the clone with `git clone -c core.autocrlf=false`.
- **68.** `python -m improc verify` after a run of LmProc `render` or `analyse` that was stopped, found by a further review
  of the changes above. A run lists what it moved to `_superseded/` in its manifest (entry 37), and a run that was
  stopped writes none, so these files stayed MISSING. Now the next complete run of the step for the same series lists them,
  if the very file that the last manifest names lies in `_superseded/`; a file that was lost stays MISSING. Figures that a
  stopped `analyse` had already made again were CHANGED, because no manifest named them as they were; now the next run
  writes the manifest of the stopped one (known issue 75).
- **69.** LmProc `analyse`, found by the same review, also in 1.3.1 and earlier: when an OME-TIFF gives its pixel size in a
  unit that is no length (`pixel`, `reference frame`), the figures had a scale bar as if the number were in micrometres.
  `render` draws none, and now `analyse` does not either (entry 47).
- **70.** LmProc `analyse`, found by a further review, also in 1.3.1 and earlier: the cover page of a combined PDF took the
  source format, the construct and the acquisition date (and the pixel size, up to 1.3.1) from `worked_up_images.csv`.
  `report` writes that table after `analyse`, so it was that of the run before. After a source file was replaced, one run
  of all steps gave a cover with the values of the earlier file, and the next run took the PDF as done. On the first run
  the source format and the date were `not recorded`. Now all of them are those of the catalogue and of the conversion
  record (entry 47).
- **71.** LmProc `analyse` on Linux, also in 1.3.1 and earlier: the fit of a FLIM decay could wait for ever, without a message
  and with the processor idle. Its worker processes were copies (`fork`) of a process in which Java runs, and a copy that
  asks for a Java garbage collection gets no answer. It was seen once in a run of the whole program and not in 18 others;
  a small script shows it every time. No result was wrong. The workers are new interpreters now, as on Windows and macOS,
  and the fits have the same values. Workers also stayed in memory after a run was stopped, on every system; they end with
  the run now. For 1.3.1 and earlier: stop the run and its workers, and set `analysis: {flim: {fit: {n_workers: 1}}}`.
- **72.** LmProc and SEmProc on Windows without long paths, also in 1.3.1 and earlier: a PNG of LmProc `render` whose path
  has 222 to 239 characters, and a figure of `analyse` or of `lmproc.qc`, a combined PDF or a PNG of SEmProc `render`
  whose path has 222 or more, could stay without its embedded provenance record. The record is put in with a temporary
  file, whose name was 38 characters longer than that of the output, and Windows refuses a path of 260 or more. The
  console said `provenance png skipped` or `provenance pdf skipped` with a `FileNotFoundError`; `run.log` and the exit
  code said nothing. In `improc_manifest.json` the field `embedded` of such a file begins with `png: skipped` or
  `pdf: skipped`. The image or figure is right, and the manifest lists it with its SHA-256. No OME-TIFF is concerned. Now
  the temporary name does not hold that of the output, and the names of images, figures, records and run manifests are
  opened in the form that Windows accepts at any length. This also holds for the copies in `_superseded/`: with a
  `work_dir` of 195 or more characters, every run after the first ended with exit code 2 and `could not start`. (From 224
  characters on, the tables in `reports/` are still too long, and the run stops with a `FileNotFoundError`: choose a
  shorter `work_dir`.) And `improc verify` gave files with a path of 260 or more characters as `MISSING`, for example
  after a copy to a longer place. The length that `catalog` checks (known issue 61) counts the folder of `analysis.output_root`
  too. For 1.3.1 and earlier: choose an `output_root` so short that no path has more than 221 characters. To add the
  missing records with 1.4.0: LmProc `--steps render,analyse --force`, SEmProc its step `render` again,
  `lmproc.qc` the same step again.
- **73.** LmProc `convert`, found by a test on a Windows workstation, also in 1.3.1 and earlier: a series whose conversion
  ended with an error (a line `ERROR` in `run.log`, exit code 1) had no record, so the tables gave it as `NOT_RUN`, like a
  series that no run had tried, and `summary.json` did not count it as failed. When the error came after the OME-TIFF had
  its name, for example on a full disk, this file stayed in `tif/` without a record, and `render` made PNGs of it. Now such
  a series is `FAILED_NOT_CONVERTED`, with the step and the error, an OME-TIFF without a record is moved to
  `_superseded/`, and no PNG is made of an image without a record (UPGRADING, entry 53). It stays `NOT_RUN`, or has the error
  of an earlier run, when the disk is so full that this record cannot be written either; `run.log` says so. For 1.3.1 and
  earlier: use only an OME-TIFF that has a `meta/<base>.conversion.json` with the status `ok`.
- **74.** LmProc, smaller points found by the same test, also in 1.3.1 and earlier (UPGRADING, entries 47 and 53). When
  `analyse` failed for a series, the combined PDF of an earlier run stayed in `analysis_ALL/`, and nothing said so; now it is
  moved to `_superseded/` like the other figures, or named in a `WARNING` when another program holds it open. The line of
  `render` counted the scale bar of a PNG that could not be written. `qa_full_run` gave the PNGs of an archive that was moved
  as `NOT IN scale_bars.csv`, although they have a scale bar. And nothing in `run.log` told a run that was stopped with Ctrl+C
  (exit code 130) from one that ended: when Java had ended before Python, the files that were left even gave a line `ERROR`
  each. Now nothing is counted as failed then, and the last line of a run that was not stopped says that it ended, or
  `exit code 1`. Java itself could fail at the moment of Ctrl+C, so that the exit code was another one than 130 (134 on Linux
  and macOS, with a file `hs_err_pid*.log` in the current folder). Now Java leaves Ctrl+C to Python, and a run ends 5 seconds
  after it at the latest, also while Java opens a large file. On Linux and macOS, an empty file `.java_pid<number>` can stay
  in the temporary folder of the system then; it can be deleted. For 1.3.1 and earlier: no record is wrong after such an
  end, and the next run goes on.
- **75.** `python -m improc verify` after a run of LmProc that was stopped (Ctrl+C, a power cut, a process that was ended
  from outside), found by a test on a Windows workstation, also in 1.3.1 and earlier: a run writes its manifest at its
  end, and it lists only what it made itself. The next run takes the series that the stopped one had finished as done, so
  their OME-TIFFs, records and figures were in no manifest, then or later: `improc verify` never checked them, and did not
  say so. What a stopped run with `--force` had made again was CHANGED for good, with exit code 1. The files are right,
  and `convert` itself compares every OME-TIFF with the SHA-256 in its record. Now a run of `lmproc` or `lmproc.qc` notes the
  SHA-256 of the files of each series, of each table and of each cache as soon as they are finished, and of the PNGs at the end
  of `render`, and the next run in that folder writes the manifest of the stopped one from these notes (UPGRADING, entry
  54). `improc verify` gives the number of files that no manifest lists in a line `NOT CHECKED`. `qa_full_run`, whose tables
  were in no manifest, writes one.
  A run of 1.3.1 or earlier left no such notes. What it had finished before it was stopped is listed by the next run as it is
  then, when no manifest lists it, so a change in a figure, a table or a record before that run is not seen. What it had made
  again stays CHANGED. For an archive in which a run of 1.3.1 or earlier was stopped: run the same steps once with
  1.4.0, to the end, with `--force` when the stopped run had it. A series that is still CHANGED then was made again
  without `--force`, because its source file had been replaced, for example: use `--force` and `--match` for it.
- **76.** Every command on Windows whose output goes to a file or to another program (`> log.txt`, a scheduler), found by a review
  and tried on Linux with the same code page, also in 1.3.1 and earlier: a path with a letter that the code page of the
  system does not have (a Greek letter, with the code page 1252) ended the command with `UnicodeEncodeError` and exit code 1.
  LmProc stopped so at the first line that names the path: with `--jobs 2` or more, in `convert` when a source file has such a
  letter; after `catalog`, in `analyse` before the tables of `report`, or at the end when the folder of the settings or of
  the outputs has one. No image that was written is wrong, but the run did not go to its end. Now such a letter is written
  as its number (`\u0394`; UPGRADING, entry 55). For 1.3.1 and earlier: set `PYTHONUTF8=1` before the command, and run it again.
- **77.** `lmproc.qc`, found by the same review, also in 1.3.1 and earlier: a step that was stopped could leave a file that
  is cut short under its final name. The next run took it as complete, without a message, and ended with exit code 0. This
  holds for the copy of table 04 that `dup-apply` keeps (`04_control_assignment_v1_before_duplicate_resolution.csv`), from
  which it makes table 04, so rows of table 04 were lost; for the caches of `flim-flags` (`_cache_two_pulse_fits.csv`,
  `_cache_perpixel_phasor_spread.csv`) and `avg-thumbnails` (`averages/_thumbs/`); and for the documents of `references`
  (`_source_cache/`). After `intensity-metrics --force` it could be an `.npz` in `intensity/_cache/`; there the next step
  ended with an error. The time in which this could happen is short: that of writing the one file. Now all of them, and
  table 04, get their name only when they are complete, and `dup-apply` stops with exit code 1 and changes nothing when the
  copy lacks rows of table 04, when its last row is not complete, or when it was changed after the last run manifest listed
  it. It stops too when there is no copy yet and the last row of table 04 itself has too few cells and no line end (a cut
  inside its last cell cannot be told from a table without a line end), and when table 04 was changed since (84). After a
  step of 1.3.1 or earlier that was stopped, also before the first run with 1.4.0: delete the caches and
  documents named here and run the step again (`intensity-metrics` with `--force`). For `dup-apply` with 1.3.1 or earlier,
  look at the copy first. It was cut short when it has fewer rows than table 04, when its last row has fewer cells than its
  first line has names and no line end follows it, or when it is the same as table 04 up to a place inside the last row,
  where it ends. Only then move it to another folder. In every other case keep it: `dup-apply` makes table 04 from it, also
  when table 04 itself was cut short, and it holds the values that `dup-apply` replaced in table 04. That a row of table 04
  is longer is no sign: `dup-apply` can add the column `treatment_source`. If `dup-apply` ran once more after the stop,
  both can lack the same rows: `python -m lmproc.qc validate --qc <folder>` names the items that are gone, and UPGRADING,
  entry 54, says what to do.
- **78.** `lmproc`, found by the same review, also in 1.3.1 and earlier: `content_hashes.csv` and `source_hashes.csv` hold the
  SHA-256 of files that later runs do not read again. When a full disk or a power cut had left a part of a row at the end of
  one, every later `catalog` or `convert` ended with a `ValueError` or a `ParserError`, or, when the row was cut in its last
  column, took the part of the SHA-256 as the whole one. And a table in which something was changed was used as it was, and
  the manifest of the next run that added a row listed it. Now a part of a row is passed over, and a table in which something
  was changed after the last run manifest listed it is moved to `_superseded/`, with a line `WARNING`, and the files are
  hashed again. When rows were only added since, those that the manifest lists stay in use. For 1.3.1 and earlier: delete such
  a table; the next run makes it again.
- **79.** `python -m improc verify`, found by a review of the change for known issue 75, also in 1.3.1 and earlier: a file
  that was changed or damaged could be listed as right by a later manifest, and `improc verify` ended with `OK`. This
  holds for a file that something else changed after a run had made it and before that run ended, or while a run that did
  not make it went on; for a table that keeps the rows of images which a run with `--match` or `--limit` does not make
  again (`scale_bars.csv`, `analysis_index.csv` and others; UPGRADING, entry 54, names them), because a changed value was
  taken over into the new table; and for a cache of `lmproc.qc intensity-metrics` (a `.json` in `intensity/_cache/`) or
  `flim-flags` (`_cache_two_pulse_fits.csv`, `_cache_perpixel_phasor_spread.csv`) and the copy of table 04 that
  `dup-apply` keeps, whose changed value went into the tables of the step. No case is known in which this happened to real
  data; the review changed the files on purpose. A table of this kind that was cut inside a cell with quotation marks also
  ended every later run with a `ParserError`. Now a file that a run of `lmproc` or `lmproc.qc` has noted is listed as the
  run had made it. The OME-TIFFs, analysis records, PNGs, figures, combined PDFs and tables of earlier runs that `lmproc`
  does not make again keep the entry of the earlier manifest, and so do the files of a `lmproc.qc` folder that the present
  step never writes, and those that another step made in an output folder of its own inside this one (`analysis_AVG/` in a
  session folder). So each of them is CHANGED. A table that keeps rows is moved to `_superseded/`, with a line `WARNING`,
  such a cache is computed again, and `dup-apply` stops (77). What stays: some files are listed as they are at the end of
  a run when something else changes them while it goes on. In a run of the same step these are the tables that `report`
  makes, those of `qa_full_run` and most files of the steps of `lmproc.qc`; in every run of `lmproc`, the files of the
  class `run-record`, such as `<base>.conversion.json` and `source_hashes.csv`; in every run of SEmProc and vEmProc, all
  outputs. For 1.3.1 and earlier: run `improc verify` before the next run, not only after it, and make again what is
  CHANGED (`--force`). Up to 1.4.0, a changed `.json` in `intensity/_cache/` is given only as `changed run-record ... not counted`,
  with exit code 0 (since 1.4.1 it is `CHANGED`, 189): run `python -m lmproc.qc intensity-metrics` with `--force` then. The two caches of `flim-flags` are
  made again with `--refit` and `--recompute-pixel-spread`.
- **82.** LmProc, found by a review of the changes for 1.4.0, also in 1.3.1 and earlier: names that leave no
  output name, or that a table gives back as a missing value (`NA`, `None`, `null` and similar words). An image file whose
  name has no letter from A to Z and no digit (one in Greek or Chinese letters, for example), when it was the only one of
  this kind in its output folder, or a file that is called `NA`, ended `convert` with a `TypeError` in every run, and the
  images after it were not converted. With `--match` for the other images, these were converted, and `report` ended with
  the same error. Now the outputs of such a file are named `image_` and 8 characters that depend on the file name only
  (`image_NA` for `NA`), and `catalog` says so in `run.log`. All other names are as before, also those of two or more
  files of the first kind in one output folder, which are made from their paths. So when a second one comes into the
  folder, the first one is converted again under its new name, and its files under the earlier name stay. An image called
  `NA` inside a `.lif` had no spectral and no FLIM analysis: `analysis_skipped.csv` says `LIF image 'nan' occurrence 1 not
  found`, and the exit code was 0. It has them now; when 1.3.1 or earlier has analysed it, run `--steps analyse --force
  --match <file>` once. For a session folder called `NA`, what was filled into `sessions.csv` was not used, and now it is;
  when 1.3.1 or earlier ran after it was filled in, the row has lost the name of its folder: fill in the row of `NA` once
  more and delete the one without a name. For 1.3.1 and earlier: rename the file, so that its name has a letter from A to
  Z or a digit and is not one of these words, and run again.
- **84.** `lmproc.qc dup-apply`, found by a review of the changes for 1.4.0, also in 1.3.1 and earlier: the step
  makes table 04 from the copy that it kept at its first run (`04_control_assignment_v1_before_duplicate_resolution.csv`).
  What was changed in table 04 after that, a corrected treatment for example, or a whole new table 04, was lost, and no
  message said so; also when the first run had ended with an error, because it had left the copy. Now everything is read
  and computed before a file is written. And the step compares the cells of table 04 with those of the copy and of the new
  table; only the cells that no decision sets, when table 04 is as the last run of `dup-apply` made it and a manifest lists
  the copy. When something in it would be lost, it names it, changes nothing and stops with exit code 1; also when table 04
  is saved while the step runs. The message says what to do: make the change in the copy too and move the copy to
  `04_control_assignment.csv`; what a decision sets, a label that was taken from another item for example, change in
  `duplicates/duplicate_sets.csv`; when table 04 is a new one, without decisions of `dup-apply`, move the copy to another
  folder; and when you changed nothing or table 04 is damaged, move table 04 to another folder. Then run `dup-apply` again.
  A table 04 that a spreadsheet program has only saved again counts as unchanged, unless the program has written a cell in
  another form, a date for example, or the decisions were changed too. `NA`, `None` and similar words count as an empty
  cell there, as in every step. Another point of the same step: for a decision on an item that is not in table 04 it added
  a row without an `item_id`. Now a line `WARNING` names the item, and the next run takes such a row out. For 1.3.1 and
  earlier: when you changed table 04 or made it again after the first `dup-apply`, look whether the change is still there.
  Before you run `dup-apply` again after a change, do with the copy what is described here.
- **85.** `lmproc.qc`, found by a review of the changes for 1.4.0, also in 1.3.1 and earlier: a step whose
  option for a folder was shortened (`--q` for `--qc`) did its work, but wrote no run manifest and did not say so, and
  `python -m improc verify` gave the files that it had made again as CHANGED. Now every option of `lmproc.qc` has to be
  written in full: a shortened one ends the command with exit code 2, before the step starts. For 1.3.1 and earlier: write
  them in full, and run a step that ran with a shortened one again (`intensity-metrics` with `--force`, `flim-flags` with
  `--refit` and `--recompute-pixel-spread`).
- **86.** LmProc `analyse`, found by a review of what a figure rests on, also in 1.3.1 and earlier: an OME-TIFF that was
  changed or damaged after `convert` had verified it was analysed when `analyse` ran by itself (`--steps analyse`). The
  status was `ok`, and no message said that the figures and tables were those of another image. The next run with
  `convert` found the file and made it again, but the figures stayed, `already analysed`, and `python -m improc verify` was OK.
  Now `analyse` compares the size and the SHA-256 with the conversion record before it analyses an image, and for figures
  that 1.3.1 or earlier made, before it keeps them. For an image that differs, `run.log` and `analysis_skipped.csv` name
  it, nothing is made, and the exit code is 1. Figures that 1.3.1 or earlier made are made again once when `analyse` found a
  changed file beside them, or when `convert` of any version made the image more than once: because the file was changed or
  gone, or with `--force`. Until then the combined PDF and `qa_full_run` do not take them as `ok`
  (`ANALYSIS_OF_A_CHANGED_FILE`; entry 56). For an archive of 1.2.0 this holds from the first run with `convert` on, which
  writes the SHA-256 into the record. **Nothing can show it** when a good copy was put back before this version ran:
  then run `--steps analyse --force` for the image. `improc verify` finds
  a changed OME-TIFF in every version, but not figures that were made of it earlier. Not compared: figures of this version
  whose OME-TIFF was changed after they were made (they show the right image), by `qa_full_run` any OME-TIFF, and by
  `lmproc.qc` those of every step but `avg-thumbnails`; `intensity-metrics` compares its numbers with the tables of `analyse`.
- **87.** LmProc `render` and `analyse`, also in 1.3.1 and earlier: the projection of an image (`meta/<base>.proj.npz`), from
  which the PNGs, the image panels and the display ranges are made, was not compared with anything. PNGs of a changed file had
  no message, and no later run made the file again; only `improc verify` gave it as CHANGED. Now the conversion record holds
  its SHA-256: `render` and `analyse` refuse a file that differs, with exit code 1, and `convert` makes the image and its
  projection again (entry 56). For an image that 1.3.1 or earlier converted the record has no SHA-256 of it, and `render` and
  `analyse` say for how many images they could not compare. When `improc verify` gives such a file as CHANGED, run
  `--steps convert,render,analyse --force` with `--match` for it.
- **88.** `lmproc.qc avg-thumbnails`, also in 1.3.1 and earlier: an existing thumbnail (`averages/_thumbs/<item>.npz`) was kept
  also when the image had been converted again from another source file, or when its channels, their classes or the pixel size
  had been changed in the tables. `avg-build` then put the earlier picture or scale bar beside the new numbers. Now a thumbnail
  holds what it was made from and is made again when that differs; those of 1.3.1 and earlier are made again once (entry
  56). While the OME-TIFF that table 04 names is not there, a thumbnail is kept, and the step says how many. When a thumbnail has
  to be made and the OME-TIFF is not the file that `convert` verified, or its conversion record cannot be used, the step ends
  with exit code 1, and the earlier thumbnail stays and is used. For 1.3.1 and earlier: delete the folder `averages/_thumbs/`
  before the step.
- **89.** SEmProc `render` and `analyse`, run by themselves, also in 1.3.1 and earlier: as 86, an OME-TIFF that was changed
  after `convert` gave a PNG and measures with status `ok`. Now both compare it with `out_sha256` of
  `convert/conversion.csv`; a micrograph that differs has the status `failed` with the reason, and the exit code is 1 (entry
  56). A PNG and a histogram that an earlier run made stay in place until `render` and `analyse` run again. In a folder in
  which 1.3.1 or earlier ran one of them without `convert`, run all steps once: `improc verify` does not find such a PNG.
- **100.** LmProc `analyse`, also in 1.3.1 and earlier: a Leica `.lif`, Zeiss `.czi` or Evident/Olympus `.vsi` can hold values of
  12 or 14 bits in 16 bits. The file states this (`Resolution`, `ComponentBitCount`, `Camera Actual Bit Depth`), but Bio-Formats
  (8.0.0, and also 9.0.0) gives 16 bits. The saturation value was therefore 65535 instead of 4095 or 16383, and
  `<base>__intensity_stats.csv` and the figures showed no saturated voxel in an image that had some. No message said so. The pixels and all other numbers were
  right. Such images are in 13 of 95 public `.lif` files and in 37 of 314 public `.czi` files, from cameras and from confocal
  detectors; of 15 of these `.czi` files, 8 had saturated voxels that were not counted. Now the stated bits are used, unless
  the image holds a higher value (entry 70). `lmproc.qc intensity-metrics` takes the value from the table of `analyse`.
  For 1.3.1 and earlier: a channel of such an image has saturated voxels when its `max` is exactly 4095 or 16383. What stays:
  `SignificantBits` in the OME-TIFF is 16, as Bio-Formats gives it (`python -m lmproc verify` takes a file of another program that holds the stated number as right, since 1.4.1); channels with different bits in one image keep 65535, and the
  column `saturation_rule` says so; tables that an earlier version made of a `.lif` stay as they are while the `.lif` that was converted is
  not there or is damaged, and those of a `.vsi` while its saved metadata cannot be read; a `WARNING` counts them. `analyse` reads the bits from `<base>.original_metadata.json`: when that file is gone or
  damaged and Bio-Formats gives no smaller number, a `WARNING` and `saturation_rule` say that they are not known, also once for a `.lif`, `.czi` or `.nd2`
  image that 1.3.1 or earlier analysed. In public `.lsm`, `.oib`, `.oir` and `.nd2` files of 12 or 14 bits, Bio-Formats gave the right number, but for one: a
  TIFF file of NIS-Elements with the ending `.nd2` (`uiBpcSignificant` 12, given as 16), which is now treated in the same way. For an
  `.ims` no number is read: most state none, and one that Imaris made from a `.lif` can hold that of the `.lif`. For `.vsi` only
  the reading was tested, on two public files without a saturated voxel.
- **101.** LmProc `convert`, also in 1.3.1 and earlier: the dye names (`Name`) and excitation wavelengths inside the OME-TIFF of a
  confocal `.lif` could be those of another channel, or of a setting that is stored with the image and was not used for it. So an image with one
  channel could have a wrong wavelength too. A nuclear stain was named `Leica/SiR` where the file says `Leica/DAPI`. The
  status was `ok`, and no message said so. Bio-Formats gives them so (8.0.0, and also 9.0.0). It puts the dye of the setting that was
  open when the image was saved before those of the sequences, and drops a dye that comes twice. The names, roles and
  colours that LmProc itself uses, in its PNGs, figures and tables, come from another part of the file and were right, but for images that LmProc could not
  match with their entry there: those whose name has a letter beyond Latin-1 (a Greek one, a typographic apostrophe), a tab or a line
  break, and the second of two images of one name. For these, LmProc 1.3.1 and earlier took them from Bio-Formats too, so a PNG named `DAPI` can show another channel. Such images are in 1 of 95 public `.lif` files, and have no dyes. Of
  93 public `.lif` files, names were wrong in 18 and wavelengths in 37, most of them sequential scans.
  Now both are read from the setting of each channel. A name is left out where the file does not show which channel is which,
  and a wavelength also where more than one laser line was on (entry 70). In an older LAS AF file without sequences, only the
  detectors inside the scan head have a dye. An archive of an earlier version is not converted again
  by itself; a `WARNING` gives the command, and a second one names the images whose PNGs, figures and tables can show the names of other
  channels too. For 1.3.1 and earlier: look up the dyes and laser lines in LAS X, not in the OME-TIFF.
  The column `dye` of `channel_table.csv` is empty for such files, and stays so. Not compared with the file: other
  values of a channel that Bio-Formats gives from the same settings, such as detector gain and offset or filter names.
- **102.** LmProc `analyse`, also in 1.3.1 and earlier: `<base>__spectral_windows.*` of a sequential scan gave every channel the laser
  lines of the first sequence, for example 405 nm for a red dye, without a message, when the `.lif` names no sequence beside a
  channel. This is so in most files of LAS X 3 and older, and in a few images of LAS X 4. In 95 public `.lif` files it
  was so for 369 images of 28 files; 8 of these images, all in one file, are of LAS X 4. Now the sequence is that of the detector of the
  channel, and where the file does not show it (10 of the 369), no line is given and the reason is in `spectral_missing.csv` (entry 70). Such
  images are analysed again once, when the source file is there and whole. For 1.3.1 and earlier: when the channels of a sequential scan
  all have the same laser lines, look them up in LAS X.
- **107.** LmProc, Zeiss `.czi`, also in 1.3.1 and earlier: **the output could be the image of another file.** Bio-Formats goes by the
  names of the files in a folder. For `Exp (control).czi` it opens `Exp.czi` when that is there too. It reads `Exp.czi` as one image
  with every file whose name begins with `Exp (` or `Exp(` and whose last brackets hold a number: `Exp (1).czi`, `Exp(2).czi`,
  `Exp (3) 63x.czi`, also `Exp (1).czi.part`. That is right only for a recording that ZEN divided into several files. The output was
  `ok` with the pixels of the other file, or of both. Or `catalog` called the file with brackets a `duplicate` with identical pixels
  and did not convert it; it is no copy, so do not delete it for that reason. Now such files are refused: `catalog` gives them the
  class `unreadable` with the reason, and the exit code is 1 (entry 71). Parts of one recording are read as before. An exact copy is
  refused, with the files beside it, where Bio-Formats can put the tiles together wrongly or read the copy in the place of a part.
  A `WARNING` of `convert` names the images that an earlier version made in this way; they are converted again only with
  `--force`, and some have to be moved away: entry 71 gives the steps. Not found: beside an exact copy, the times of the planes can
  change places in a time series whose file states no time for each plane. 1.4.0 also refuses the parts of one recording when the first
  file lists the blocks of the others too (made files only; no public file of this kind was found); 1.4.1 reads them.
- **108.** LmProc `analyse`, in every version up to 1.3.1: **the lifetimes of a FLIM decay could be either of two solutions.** The model
  whose IRF has an exponential tail (`EMG IRF`) gives the same curve when the time of that tail and a neighbouring lifetime, as a rule the
  shortest, are exchanged. The two have other amplitudes, so `tau_amp`, `tau_int`, the headline lifetime, the tail fit and the
  calibrated phasor differ, and the quality flag can be `ok` for both. Which one was reported is a matter of rounding, so it could
  differ between two installations: one public file gave 3.43 ns in one environment and 4.17 ns in another on the same computer, with
  the same code (numpy used OpenBLAS in one and MKL in the other). Now both give 3.43 ns there. In
  a random sample of 71 images of 10 public files, 22 have a second solution that changes the headline lifetime, in 17 of them to less than
  a twentieth (about 2.4 and 0.08 ns); 1.3.1 gave the one with the shorter IRF tail for all 22 on the computer where this was tried.
  Now it is always that one, and the column `other_solution` of `<base>__flim_fits.csv` gives the other (entry 72). For 1.3.1 and
  earlier: where a row with the `irf_model` `emg`, selected or not, has a `tauirf_ns` above its `tau1_ns`, the table can have the
  other one, and another model can have been selected for that reason: analyse the image again to see.
- **109.** LmProc `analyse`, in every version up to 1.3.1: **with regions drawn in LAS X, the decay of the last region was fitted and
  called that of the whole image.** LAS X stores a decay for each region after that of the whole image. In 10 public `.lif` files with
  stored decays it was so for 68 of 241 images, in 6 files; the regions held a median of 27 % of the photons. The lifetimes, the tail
  fit, the phasor and its calibration were those of the region, and the check of the LAS X phasor maps could fail for this reason. Now
  the decay of the whole image is fitted, and `decay_source` gives the number of regions that are not (entry 72). `lmproc.qc
  flim-flags` took the wrong lifetimes over, and kept them in its caches; now it fits again when the decay is another. For 1.3.1 and
  earlier: the image is concerned when `<base>__flim_lasx_fitparams.csv` has a `region_index` other than -1. Lifetimes from a PTU export
  are not concerned.
- **110.** LmProc, Zeiss `.czi`, also in 1.3.1 and earlier: **an image could hold one tile of a mosaic, or be black.** When a file with several
  tiles in a plane holds no smaller copies of its image (pyramid), and has as many scenes as tiles in a scene (2 scenes of 2 tiles, 4 of 4),
  Bio-Formats usually keeps one tile, the last one of the last scene, and gives it as the image of the first scene; the images of the other
  scenes are black. It also keeps one tile in some files without a pyramid whose channels or Z planes do not begin at 0 or have gaps in their
  numbers, in a mosaic whose tiles have no number (axis M), and in most mosaics without a pyramid whose tiles are not all of one size and whose
  first tile is stored last in the file. The status was `ok`. The same in Bio-Formats 9.0.0. Of 805 public files one is concerned, by the last
  of these: a scene of two tiles, of which Bio-Formats gives 1002 x 856 of 1002 x 1106 pixels. Earlier versions did not accept that file either,
  because of known issue 26. The rest was found in files made for the test, and in a real file that was cut down to as many scenes as tiles; all 104
  public files with several scenes of several tiles hold a pyramid.
  Now such a file is refused: `catalog` gives it the class `unreadable` with the reason, and the exit code is 1 (entry 74). A `WARNING` of
  `convert` names the images that an earlier version made in this way, when the `.czi` is still in its place. With Bio-Formats 9.0.0, after 1.4.2,
  the same files are refused.
  Not found: such a file whose list of blocks is not there or not whole, because the recording broke off. Four more faults of Bio-Formats stayed
  open in 1.4.0; 1.4.1 refuses such files (see 110 above). The second decoder of the version after it finds them, too (entry 95).
  Nothing is lost, but the edge is empty: an image with a pyramid can be a little larger than its tiles, because Bio-Formats takes the rounded size of a
  smaller copy. This is so in 27 of the 805 public files, by at most 232 pixels and less than 1 % of the width or height. The strip on the right
  or below is black, in a colour image (RGB) white, and every recorded pixel is there.
- **111.** LmProc `convert` and `verify` after an installation with pip on Python 3.12 or later, in every version up to 1.3.1: **an image with
  a plane of more than 64 million pixels fails**, with `NotImplementedError: byte_range=RangeByteRequest(...) not supported` and exit code 1. No
  output is wrong. zarr 3.5.0, released on 23 December 2026, reads parts of a file in a way that tifffile (2026.12.12 and earlier) does not
  serve. The pip extras `bioformats` and `all` now take a zarr below 3.5. An upgrade without an extra (`pip install --upgrade improc-microscopy`)
  leaves a zarr 3.5.0 in place. In that case, and for 1.3.1 and earlier: `python -m pip install "zarr<3.5"` in that environment. The conda environments of ImProc (zarr 3.1.6) and installations with Python 3.11 are not concerned.
- **113.** LmProc `analyse`, FLIM, after an installation with pip on Python 3.12 or later, in every version up to 1.3.1: **no lifetimes are given for an image
  with a phasor of every pixel** (from a PTU export, or from the phasor maps that LAS X stored). The analysis of the image ends with
  `ImportError: cannot import name 'phasor_filter_median' from 'phasorpy.phasor'`, status `partial` and exit code 1, and `<base>__flim_fits.csv`,
  `<base>__flim_phasor.csv` and `<base>__flim_summary.json` are not written. No output is wrong. phasorpy 0.8, which needs Python 3.12, moved this
  function to another module. The pip extras `flim` and `all` now take a phasorpy below 0.8. An upgrade without an extra leaves a newer one in
  place. In that case, and for 1.3.1 and earlier: `python -m pip install "phasorpy<0.8"` in that environment, then the same run again. The conda
  environments of ImProc (phasorpy 0.7) and installations with Python 3.11 are not concerned. After 1.4.2, `lmproc.flim` finds the function in both
  places, so the extras take a newer phasorpy again.
- **114.** `python -m improc verify`, a rule that 1.4.0 keeps from 1.3.1: when a run has moved a file to `_superseded/`, because its source file could
  not be read for example, and somebody puts it back by hand, its listed content is accepted, and a changed one is CHANGED, also
  after later runs, until a run makes it again. A build of 1.4.0 before the release listed such a file as it was then, as if a stopped run had
  made it. The same rule holds after a run of 1.3.1 or earlier that was stopped: what it had made again in the place of a file that an earlier run
  had moved aside stays CHANGED. In both cases, for a file in `analysis/` or `analysis_ALL/`: `--steps analyse --force` with `--match`
  for the image (not with `--combine`, which makes the combined PDF only). For one in another folder, such as `tif/` or `meta/`: `--force` with all steps and `--match`.
- **115.** LmProc `analyse`, in every version up to 1.3.1: **after a FLIM image was fitted or analysed again in LAS X, the lifetimes and maps of
  the earlier state could stay**, with the status `ok` and without a message. Such work changes the `.lif`, but not the pixels of its images.
  `convert` noticed the changed file, and `analyse` said `already analysed`. The laser lines in `<base>__spectral_windows.*` could stay in
  the same way. Now the images of a `.lif` that was changed are analysed again (UPGRADING, entry 75), also when an earlier version left them so.
  For 1.3.1 and earlier: after any work in LAS X on images that are analysed, run all steps, and then `--steps analyse --force` with
  `--match` for the file. An image is concerned when `source_sha256` in `<base>__analysis.json` is not the SHA-256 in
  `source_used_files_sha256` of `<base>.conversion.json`.
- **116.** `lmproc.qc flim-flags`, in every version up to 1.3.1: **the fits of the decays stayed after a laser line or its power was corrected in table 03, or
  after another repetition rate, bin width or limit was set under `flim`**, without a message, so a lifetime and a flag could be wrong. Now the
  cache of the fits holds the SHA-256 of all that a fit depends on, and the decays are fitted again when it differs (UPGRADING, entry 75).
  A flag that `flim-flags reference` had given from the earlier lifetime is pending until that step runs again, and a `WARNING` says so.
  For 1.3.1 and earlier: run `flim-flags all --refit` after such a change, then `flim-flags reference` when you use it, then the steps after it.
- **117.** `lmproc.qc intensity-metrics`, in every version up to 1.3.1: **the results of an image kept the earlier emission class, exposure time and
  counts per second after a correction in table 03**, with exit code 0 and without a message. The grey values are right, unless a channel was
  given or lost a fluorescence class: then the tissue mask is another one too, and every number inside it. Now such an image is computed
  again (UPGRADING, entry 75). For 1.3.1 and earlier: run the step with `--force` after every change of table 03, then the steps after it.
- **118.** LmProc `analyse --combine`, in every version up to 1.3.1: **the cover page of a combined PDF could keep an earlier construct, organism or
  output folder**, with the status `up-to-date`, because the PDF was made again only when a figure was newer or the list of
  the figures had changed. The figures in it, the PNGs and the tables were right. Now the PDF records what its cover says of the image and is made again when
  that differs (UPGRADING, entry 75); the path of the source file and the versions on it stay those of the
  time when it was made. For 1.3.1 and earlier: run all steps, then `--steps catalog,analyse --combine --force`.
- **124.** LmProc, in every version up to 1.3.1: **in a copy of an archive, a step without `catalog` changed the files of the original**, with
  exit code 0. `catalog_series.csv` holds the full paths of the images, and only `catalog` writes them anew. So `--steps render` in the copy
  wrote the PNGs of the original again, and `improc verify` there said CHANGED. In an archive that was moved, `--combine` made nothing and said
  `no-inputs`. Now such a run stops before it does anything, with exit code 1 (UPGRADING, entry 47). For 1.3.1 and earlier: run all steps, or
  `catalog` first, in an archive that was copied or moved. `report` alone was not stopped up to 1.4.0, and its tables describe the images
  of the original, or none when it is gone; since 1.4.1 it stops, too (known issue 222).
- **125.** `lmproc.qc flim-flags`, two faults of the comparison with the published lifetimes, in every version up to 1.3.1. (1) **When untreated
  FLIM images were taken with two objectives, and with the same detector, band and laser line, the step `reference` could use the baseline of the
  other objective for a treated image.** The unmixing fraction, the residual and the flag (`lifetime consistent with fluorophore` or
  `lifetime shifted, not toward fluorophore`) could be wrong then, without a message. The lifetimes and the shift against the baseline were right.
  (2) When `sensitivity` ran after `reference`, `flag_differs_between_settings` was `True` for every treated image with a shifted lifetime, and
  `consolidate` called its flag provisional, because `reference` is not run with the alternative settings. Now the baseline is that of the same
  objective, and `sensitivity` compares the class of the shift, which every setting has (UPGRADING, entry 75). After the upgrade, run `reference`
  once more when (1) concerns you. For 1.3.1 and earlier: for (1), run `flim-flags` on tables that hold the images of one objective only; for (2),
  move `flim_fluorophore_consistency.csv` out of the output folder, then run `all`, `sensitivity` and `reference`, in this order.
- **57.** LmProc, small points of the check of source files and of `catalog`: a `.vsi` whose stack folders hold no `.ets` file
  is named; a series whose record says `ok` and whose OME-TIFF is gone is `OUTPUT_MISSING` in the tables (entry 36); a
  cellSens projection with a record from before 1.0.0; an `.oif` without its folder is `header_only` (entry 49);
  `check_sources` on one file of another kind ends with exit code 1, and an output of an incomplete file that could not be
  moved to `_superseded/` is moved by the next run (entry 47).
- In part: **5** (every series of an `.ims` is checked, in X, Y and Z; entry 41), **27** (a wrong size or pixel size of an
  `.ims` is found; entry 41), **42** (a worker process that was ended while it waited is given no file, and a note says when
  there are fewer source files than jobs), **45** (the files that a stopped conversion leaves in `tif/_staging/` are named)
  and **54** (an `.ims` that was cut short is refused, a setting refuses the files that end in zeros, and `catalog` says of a
  file that Bio-Formats cannot open that it was cut short). What stays open is under each number above.

## Closed in earlier releases

In 1.3.1 (details under "1.3.1" in [CHANGELOG.md](CHANGELOG.md); the entries given are those of
[docs/UPGRADING.md](docs/UPGRADING.md)):

- **46.** LmProc `catalog`: sources without one file that can be read end with the line `catalog FAILED: no image
  series was found` and exit code 1 (entry 31). Up to 1.3.0 the run ended in a traceback with `AttributeError`.
- **52.** LmProc `convert`: closed, with one case left as it was (entry 30) and one rare case under 57.
  - Fixed: an output that a re-run does not accept is moved to `_superseded/` before the new conversion, and its
    record has the status `FAILED_NOT_CONVERTED` until a conversion passes. When the new conversion fails,
    `conversion_log.csv` and `summary.json` give the series as failed, the line `NOT ACCEPTED AS DONE` in `run.log` gives
    the path that the file was moved to, and the exit code is 1. Up to 1.3.0 the tables gave the series as `ok`, and
    the line said that the file is moved when it was not.
  - Fixed: an output that cannot be moved, because another program holds it open, stays under its name; the tables
    give the series as failed, not as `ok`.
  - Not changed: an output of 1.2.0 or earlier whose record holds no SHA-256 and whose source file cannot be opened
    stays under its name with status `ok` in the tables. The run names it in `run.log` and ends with exit code 1, but
    no table shows whether the file was changed since it was written.
- **53.** LmProc `convert`: a file that fails a check goes to `tif/_failed/<base>.ome.tif` (entry 29). Up to 1.3.0 it
  was `tif/<base>.FAILED.ome.tif`, which is also the output name of a source called `<base>.FAILED`, so it could
  take the place of a good file. Tested with two real `.czi` files on Linux; on Windows by the unit tests only.
- **55.** LmProc `convert`: a re-run compares each source file with the SHA-256 in the record and converts a
  replaced file again (entry 28). `--force` stays necessary for a file replaced by one with the same size and the
  same time of change; it reads every source file again, so the record holds the SHA-256 of the present file.
- **56.** Eight smaller points that the last review of 1.3.1 found by reading the code (entry 34). None was seen in
  use, and none wrote wrong pixels into a file. Each is fixed and has a unit test on files built by the test.
  - An output name that the catalogue now gives to another source file or series: the output with the earlier record
    is moved to `_superseded/` before the new conversion, so the tables no longer give the new series as `ok` when
    that conversion fails or the new source file is refused as incomplete.
  - A `.vsi` of which one `.ets` file is gone and another was replaced is converted again. A series of which every
    recorded source file is gone stays done, as before.
  - Pixel files of a `.vsi` with the extension `.ETS`, or in a deeper folder of `_<stem>_`, are looked at by the check of
    source files. So are those in a folder that is a link, and those beside one that cannot be read.
  - With `--jobs`, the new output of a source called `x.FAILED` is no longer taken for the failed file that 1.3.0 left of
    `x`. What stays: while the catalogue holds a series with the output name `x.FAILED`, a failed file that 1.3.0 left
    of `x` under that name is not moved by the conversion of `x`. The conversion of `x.FAILED` moves it to
    `_superseded/`; if that series is not converted (a duplicate, or held), move the file by hand.
  - `python -m improc verify` no longer reports the failed file of a source called `x.FAILED` as MISSING when there is
    also a source called `x.FAILED.FAILED`.
  - `python -m lmproc.tools.qa_full_run` ends with its message and exit code 1, not in a traceback, when
    `scale_bars.csv` is empty or the catalogue holds only its header, and its message names every step that has to run,
    `convert` included.
- In part: **54** (a source file that is shorter than its own tables say is refused; entries 27 and 32). What stays
  open is under its number above.

In 1.3.0 (details under "1.3.0" in [CHANGELOG.md](CHANGELOG.md); the entries given are those of
[docs/UPGRADING.md](docs/UPGRADING.md)):

- **32.** LmProc `convert`: the second decode of a `.lif` pairs every tile of a tile scan with that tile scan, never
  with a later image of the same name; such tiles are recorded as `not compared` (entry 20). Checked with synthetic
  stand-ins of liffile only. TODO: a Leica file of this kind.
- **36.** The Bio-Formats jar and the JVM are taken only from the environment that runs Python, or from the files that
  `LMPROC_BF_JAR` and `LMPROC_JVM` name (entry 18; [issue 30](https://github.com/reillyperovich/ImProc/issues/30)).
- **37.** `python -m lmproc.tools.qa_full_run` takes `--match`, `--match-base` and `--limit` and then checks only the
  series that the run selected.
- **38.** A re-run of `convert` takes a series as done only when its OME-TIFF has the size and the SHA-256 that were
  recorded for it (entry 19).
- **39.** `conversion.json` is written whole, and the record of an earlier conversion is moved aside before the new
  OME-TIFF takes its name.
- **40.** `run.log`, `summary.json` and `conversion_log.csv` count the series that a second decoder compared apart
  from those that none compared (entry 23).
- **41.** The decoded-hash pass of `catalog` keeps the planes it reads at one moment within a quarter of the Java heap,
  and reads a series that still runs out of heap again alone (entry 22). What remains: a plane that does not fit the
  heap when it is read alone cannot be read; `run.log` names the series, and a larger `jvm_heap` is the remedy.
- **43.** `python -m improc verify <folder>` checks every file that any run manifest below the folder lists, against
  the newest manifest that lists it (entry 25). A failed conversion that a later run replaced is not reported as missing.
- **44.** A git commit that was read is always recorded, and the check for local changes takes no lock (entry 24).
- **47.** The tables of LmProc `report` and its methods paragraph name the format of the source files and no longer a
  microscope: up to 1.2.0 they named the Evident SpinSR, the Olympus BX53 and the Leica Stellaris 8 whatever the
  input was (entry 26). **Check every text you took from them.**
- In part: **45** (a warning, one more attempt and a message that names the Java heap). What stays open is under its
  number above.

In 1.2.0 (details under "1.2.0" in [CHANGELOG.md](CHANGELOG.md)):

- **2.** Leica LAS X image names with leading or trailing spaces: `catalog` and `analyse` use one name resolver that
  ignores them; an image or occurrence that does not exist is a row of `analysis_skipped.csv`.
- **3.** Files directly in a source folder: each is its own session, named after its stem (`own-file`), so output
  folder names of existing runs change for these files.
- **6.** `analysis.combined_dir` must be a plain folder name, and LmProc output folders inside a source folder are
  refused, with exit code 2 before anything is written.
- **9.** `lmproc.qc intensity-report` checks the four tables it read without checking; a problem is a failed hard
  check (`input_table_problems`, exit code 1).
- **10.** vEmProc `session-read`: a failed layout control ends the step with exit code 1 by default
  (`session_read.controls: enforce`; `report` keeps the behaviour of 1.1.0).
- **11.** vEmProc refuses a `work_dir` inside (or equal to) a source folder, with exit code 2.
- **13.** A run manifest that cannot be written ends the run with exit code 1 in every arm.
- **14.** Every `lmproc.qc` step writes a run manifest.
- **17.** SEmProc embeds the provenance record in its OME-TIFF and PNG outputs; vEmProc writes no PNG, PDF or
  OME-TIFF, and its TIFF exports keep the export macro's description, which the manifest shows.
- **20** (added after 1.1.0; decided by the maintainer): a SEmProc source file that cannot be read is skipped with a
  warning in `errors.csv` and does not fail the run (kinds `tiff_unreadable`, `text_unreadable`,
  `zeiss_tag_unreadable`).
- **34** (found while preparing 1.2.0, closed before it): `python -m improc verify` refuses, with exit code 2,
  a manifest whose `files` is not a non-empty list; before, `[]`, `{}` and `""` were read as listing no file and
  reported `OK` with 0 files checked.
- In part: **1** (tile scans whose channel counts are equal), **5** (one pixel size for the OME-XML and the scale
  bar), **12** (`ap_pixel_size` scaled to the stored raster). What stays open is under each number above.

In 1.1.0: entry 4. In 1.0.1: entry 16.

## Limits of the checks

- What the two read-backs of `convert` compare: every plane (SHA-256), the plane count, shape, pixel type,
  channel names and pixel sizes. Other content of the OME-TIFF (the rest of the OME-XML text, bytes of the
  TIFF structure that no reader interprets) is not compared by the read-backs. A change there after the run is
  found by re-hashing the file against the run manifest (`python -m improc verify <folder>`), which covers
  every byte. Since 1.2.0, during the run, the whole OME-XML block on disk is compared byte for byte with the text the writer was given (`ome_xml_write_check`, a check of the write, not
  a comparison with the source); both read-backs also compare the dimension order, significant bits, time
  increment and the unit of every physical size with the source; the Bio-Formats read-back counts the image file
  directories; the tifffile read-back fails on a different number of channel names. A change of the OME-XML
  after the run that alters none of the compared facts is still found only by the manifest.
- Both read-backs compare the output with the source as Bio-Formats decodes it, so a fault of that decoding
  is written and verified without notice unless another check finds it. Leica `.lif` and Nikon `.nd2` sources are
  decoded a second time, by `liffile` and `nd2` (since 1.4.0 also Imaris `.ims`, by `h5py`, and after 1.4.2
  Zeiss `.czi` and `.lsm` and Olympus `.oib` and `.oif`, by `czifile`, `tifffile` and `oiffile`, `.oir`, by ImProc's own code, and
  `.vsi`, by ImProc's own reader of its tiles and `imagecodecs`); for every other
  format the pixels rest on Bio-Formats alone. A `.lif` image whose name has a line break or a tab is not found by its name, because Bio-Formats gives
  it other characters; up to 1.4.2 the same held for a letter beyond Latin-1 (a Greek one, a typographic apostrophe; known issue 439). Its second decode is
  `not compared`, its pixel size is compared by the place of the image in the file (since 1.4.1), there is no `<base>__spectral_windows.csv` for it, and its channels have a role and a
  colour only when the file states a dye that LmProc knows. The conversion record, `spectral_missing.csv` and the column `rule` of
  `channel_table.csv` (`lif-xml-mismatch`) say so. Up to 1.4.2, when only such a letter tells it from another image of the file (`ΔrecA` and
  `recA`), it can be compared with the other one, and its conversion then fails. In 18 of 623 public `.lif` files such a letter, a typographic apostrophe, is in the
  names of 390 images, and Bio-Formats (8.0.0 to 9.0.0) gave each of them wrongly. A new name in LAS X, with Latin letters only, avoids all this.
- After 1.4.2 the decoder is Bio-Formats 9.0.0, and what is said here of 8.0.0 holds for it. Every plane of
  126 public files was compared between the two (UPGRADING, entry 61).
- Entries 25 to 27 are faults of Bio-Formats 8.0.0, the decoder that this release pins, and are outside ImProc's control: ImProc
  can find such a fault (by the second decoder, the schema check or a read error) and refuse the
  series, but it cannot decode the file correctly in its place. So are entries 103 and 106 on the metadata: no check finds
  them, and nothing corrects them. So are entries 95 to 97, 107, 110, 174 and 175: the files that they name are
  refused, or found by the second decoders after 1.4.2; a name with `GST` (entry 97) stops `catalog` before that. After 1.4.2, entries 25, 26 and 106 are fixed, and
  27 in part. What entries 93, 100, 101, 104 and 105 name is corrected from what the source file states.
- Only `convert` compares a source file with the one that was converted. `--steps analyse` without `convert` takes the laser lines, the
  detectors and the decays (FLIM) of a `.lif` from the file that lies under its path at that time, also with `--force`. After a `.lif` was replaced
  by another one, or saved again by LAS X, run all steps: since 1.4.0 `analyse` then makes the figures of its images again, also when only its
  settings or its FLIM results differ, not its pixels (115).
- Whether a source file is complete is asked only of `.lif`, `.lsm`, `.czi`, `.nd2` and `.vsi` (since 1.4.0 also `.ims`, since 1.4.1 `.oir` and `.oif`, since 1.5.0 `.oib`), and the answer rests on
  what the file says about itself (entry 54 gives the limits). `convert` asks it, of the files that `catalog` could open.
  Of a damaged file that this check does not find, and of every other format, what Bio-Formats returns is taken as the
  image.
- A pixel size given in a unit without a fixed length (`pixel`, `reference frame`) is recorded, not compared and not used for a scale bar.
- The unit tests use synthetic inputs. Validation on vendor files was done outside this repository, on the
  instruments and software versions listed in [docs/INSTRUMENTS.md](docs/INSTRUMENTS.md); other instrument
  models, software versions and acquisition modes are untested.
- The review of failure reporting before 1.1.0 read every command-line entry point and step for cases where a
  failure could end with exit code 0. For 1.2.0, these modules were read line by line for the same question:
  `lmproc/spectral.py`, `lmproc/csmip.py`, `lmproc/dedupe.py`, `lmproc/constructs.py`, `lmproc/qc/references.py`, `lmproc/qc/averages_summary.py`, `lmproc/qc/lifetime.py`,
  `emproc/vem/caifz.py`, the vEmProc `traced` step and the SEmProc readers (`emproc/sem/zeiss.py`,
  `emproc/sem/hitachi.py`); in `lmproc/flim.py` only the failure paths were read (every exception handler,
  fallback value, skipped channel and early return, and `analyse_lif_flim`), not the fitting. The findings, their
  fixes and tests are in [docs/FAILURE_REVIEW.md](docs/FAILURE_REVIEW.md); of the four not fixed then, entry 21 is closed in this release, 22 and
  23 were closed in 1.4.0, and 20 was decided (see "Closed in earlier releases"). The modules changed for 1.3.0, 1.3.1, 1.4.0 and
  1.4.1 were not read again as a whole for this question; each change has its own tests.
