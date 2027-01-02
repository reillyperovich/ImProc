# lmproc.qc: methods

Second-level quality control of an archive processed by `lmproc` (catalogue, OME-TIFF, per-image `analysis/`
tables). For every catalogue item it answers three questions:

1. Does the channel that should carry the stain or fluorescent protein hold more signal than the reference images
   (negative controls, untreated or unstained tissue) acquired for comparison?
2. For FLIM acquisitions: is the fitted lifetime different from the autofluorescence baseline, and is it consistent
   with a published lifetime of the expected fluorophore?
3. Per sampling date, instrument family and treatment: what do the images look like on average, and how do the images
   with evidence compare with the reference autofluorescence?

A flag is a screening statement about one image against its references. "No evidence" does not mean that a
treatment failed (section 10). Where this overview and a module header disagree, the module is authoritative.
Input tables: [INPUT_SCHEMA.md](INPUT_SCHEMA.md). Configuration: `config/lmproc/qc/qc.example.yaml`.

## 1. Unit of analysis

The unit is one independent raw acquisition. Three kinds of catalogue rows are not independent and never enter a
count, a threshold or an average: derived images (vendor maximum projections, deconvolved copies) whose parent is in
the catalogue (they inherit the flag of the parent); acquisitions whose pixel data are identical to an earlier item
(section 7); rows without a converted image or without a fluorescence channel (not evaluable). Images of one session
are fields of view of the same material on the same day: technical observations, not biological replicates; no test
of significance is computed across them.

## 2. Treatment, expected channel and references (input table 04, built by the study)

Each item carries its treatment, the expected channel (the channel of the emission class of its fluorophore, with
`secondary_channels` in which the same fluorophore also emits), a reference tier (A, B, C, A-, B-, C-, D, none;
see INPUT_SCHEMA.md) and the reference items it is compared with. Positive controls are evaluated like treated images
and are never used as references. `consolidate` additionally records whether any reference actually used was
excited with the same lines in the channels that were compared, the expected one and those of the ratios (`reference_excitation_match`); where none was, "not above control" is
uninformative. A further channel that no criterion used is not compared (since the version after 1.4.2). References without recorded lines are named there, and `reference_excitation_match_fraction` is the share of those with recorded lines.

## 3. Intensity flag (intensity-metrics, intensity-flags, intensity-report)

* **Metrics.** Every pixel of every plane of every channel is read; percentiles come from exact integer histograms.
  One tissue mask per image from the sum of all fluorescence channels (Otsu threshold on log(1 + S) after Gaussian
  smoothing, sigma = 1 pixel), so treated and reference images and all channels use the same rule.
* **Background.** The lmproc background (1st percentile of the maximum projection; 0 for photon-counting detectors; since the version after 1.4.2 the constant or the percentile that `background_method` of `analyse` names)
  for projections and single planes; the 1st percentile of all voxels for all-voxel statistics of stacks and time
  series (`*_popbg_*` columns).
* **Like with like.** Planes with planes, stacks with stacks (as projections), projections with the projections of
  reference stacks, deconvolved data only with deconvolved references.
* **Criteria.** c1: in-mask mean of the expected channel above the limit of the reference images, their 95 % prediction limit from three on and their maximum with one or two (below). c2: fraction of
  mask pixels above the 99.9th percentile of the pooled reference pixels larger than in any single reference image.
  c3: ratio of the expected channel to every other evaluable fluorescence channel above the ratio in every reference.
  A ratio to a channel that is saturated in the image itself (0.1 % of the pixels or more) is an upper limit: it can say "not above", never "above"
  (after 1.4.2, known issue 395); the flag is then at most "candidate". When the expected channel of the image itself is saturated, its signal and every ratio are lower limits: they can
  say "above", never "not above", and the flag is "not assessable" where a criterion that was not met would decide it (after 1.4.2, known issue 624).
* **Several expected channels.** The image takes the highest flag of its expected channels. When none of them is above the references or a "candidate", and one is "not assessable" because it is saturated or
  its exposure differs, so is the image (after 1.4.2, known issue 643): that channel can hold a label.
* **Other exposure time (tiers A-, B-, C-, and every ratio of images with different exposures).** The comparison is in counts per second. The noise of the
  camera does not grow with the time, so a picture without any light has more "counts per second" the shorter its exposure is. Since the version after 1.4.2
  a reference is therefore divided by the shorter of the two exposures (for the other channel of a ratio: the longer), so that an image is above it only when
  it is above in counts and in counts per second (known issue 393). An image that is above the references per second of their own exposures, but by less than the
  factor between the exposures, is "not assessable": it may hold a label or not, and only a stronger one could be shown. `reason` states the factor. With equal
  exposures nothing changes.
* **Decision.** "above control" = c1 and c2 and c3 with matched settings. Where no other fluorescence channel can be compared,
  there is no c3: c1 and c2 decide alone, and the reason says "ratio not evaluable". "candidate" = c3 met but absolute evidence
  absent, not permitted by the tier, or met only on exposure-normalised signal. "not above control" = c3 evaluated and
  not met (also when c1 and c2 are met; such images are "borderline"). "not assessable" with a stated reason otherwise.
* **How high the limit is.** From three references on, the image mean (c1) must lie above the one-sided 95 % prediction limit of the references, computed from the
  logarithms of their means (column `c1_limit`): 5 % of the images without label do so by chance, whatever the number of references, when image means are log-normal. This is the mean over many studies, for images of the same kind as the references:
  in one study, whose images share their references, it can be 0 or 20 %, and it is higher when all references come from one specimen or day and the images from another (section 5 of
  `INTENSITY_METHODS.md`). With one or two references the
  limit is their maximum, which an unlabelled image exceeds with probability 1/(n + 1) (50 %, 33 %), and the flag is at most "candidate". The column `c1_probability_by_chance` holds the
  number for each image. An image with several expected channels takes the highest flag of them, so it is that of at least one channel: 9.75 % for two channels of 5 % that vary independently. c2 and c3 use the control maximum, so the ratio of an unlabelled image is above that of its n references in 1 of n + 1 images, and such an image is a
  "candidate": of images without label about 21 % of the images with 3 references and about 14 % with 5 (1 of n + 1, less the 3 to 4 % that are "above control"). A "candidate" is an image to look at, not a result. Up to 1.4.2 c1 did too, with any number of references (known issue 391); the column `alt_bound_control_maximum` shows the
  flag under that rule. With `intensity.min_references_above_control` a study asks for more than three references for "above control". A reference that is named twice is one reference,
  and a copy of another usable reference of the list, or an image derived from it, is not counted (since 1.4.1; `references_excluded`).
  A reference that table 04 marks as not assessable is not used either (since 1.4.1).
* **Checks.** Leave-one-out evaluation of every reference against the other references of its group (it shows which one stands out; it is no
  false-flag rate, because the images tested set the limits), evaluation of positive controls, and re-evaluation under alternative definitions
  (`stability`). Full definitions: `INTENSITY_METHODS.md`, written by intensity-report into `<qc>/intensity`.
* **Verification.** intensity-metrics compares the raw statistics it recomputes with those in lmproc's
  `__intensity_stats.csv`. A percentile that `analysis.intensity.table_percentiles` leaves out, and a channel without a row there, are not compared, and no message says so. A mismatch, a row that cannot be compared, or an item of which nothing was compared makes
  it end with exit code 1, and intensity-report stops on the same conditions (hard checks `verification_n_mismatch`,
  `verification_rows_not_compared`, `verification_n_items_compared`). intensity-report also checks the four tables
  it does not use for numbers (`thresholds_ratio.csv`, `per_image_channel_ratios.csv`, `sensitivity.csv`,
  `reference_leave_one_out.csv`): readable, required columns present, row keys matching the tables they come from
  (`thresholds.csv`, `per_image_channel_metrics.csv`, `intensity_flags.csv`, the catalogue), and not empty where
  those tables say they hold rows (hard check `input_table_problems`, one line per table on the error stream).
  consolidate, review-select, review-sheets, avg-thumbnails, avg-build and avg-summary refuse intensity tables whose
  `qa_checks.json` lists a failed hard check. Since 1.4.1 they refuse them also when intensity-metrics recorded a failed
  comparison in `verification_summary.json`, and when `intensity_flags.csv` or `per_image_channel_metrics.csv` is not
  the table that intensity-report checked (`checked_tables` in `qa_checks.json`). They refuse flags that were made before a cell of table 03 or 04 changed that decides them
  (`inputs_of_flags.csv` beside the flags; INPUT_SCHEMA.md). Since the version after 1.4.2 they, and intensity-flags and intensity-report, also refuse measurements of an OME-TIFF that was
  replaced since or is not the one that table 04 names, measurements made with another name, class or exposure in table 03, a marked copy whose pixels are not those of its original, flags made from other measurements, and the tables of an intensity-metrics that did not end. The per-item cache is reused
  only while the OME-TIFF and the lmproc statistics file are unchanged (path, size, modification time) and, since 1.4.0, while the name,
  the emission class and the exposure time of every fluorescence channel in table 03 are those that it was made with.

Memory (since 1.4.2): `intensity-metrics` reads one plane at a time. It counts the pixels of each grey value and finds the exact median from such counts, so no pixel is left out and every number is the one of 1.4.1. An image with a need of more
than about 1 GB is named with it before it is read. The need goes up with the number of pixels of a plane and of channels, not with the number of planes, and `--workers` images (12 by default) are worked on at the same time.

## 4. Lifetime flag (flim-flags)

* **Pulse-resolved re-fit.** The whole-image decay histograms stored by lmproc are re-fitted per detection band and
  per excitation pulse (80 MHz source, 12.5 ns period; acquisitions with two interleaved lines contain two pulses per
  period). Each pulse gives a model phasor (g, s) and an intensity-weighted mean lifetime. Values from fewer than
  10,000 photons, from a component at a fit bound that has more than 2 % of the photons, or from a minor pulse (photon share below 10 %) are excluded or
  compared only with the identical configuration. A fit with a reduced chi-square outside 0.8 to 1.5 (`flim.chi2_ok`) is used all the same,
  and `value_caveat` names it. The fits are kept in `_cache_two_pulse_fits.csv`. Since 1.4.0 the column
  `p2_inputs_sha256` holds the SHA-256 of all that a fit depends on (the decay, the laser lines and their power, and of the settings under `flim`
  the repetition rate, the bin width, the longest lifetime, and the first value and the limits of the delay), and all decays are fitted again when one of them differs. A channel without a recorded excitation line (table 03 `excitation`
  missing, empty, or not a JSON list of `{"nm": ...}`, or no row of table 03 for the detector) is not assessable: its
  pulses are not attributed to a laser line. The per-pixel phasor (`ph_px_*`) is taken over all planes of a z-stack
  (`ph_px_planes`; up to 1.4.0 only over the first plane when one detector was used). Per-pixel phasor maps that cannot be read are reported (`ph_px_error`)
  and make flim-flags end with exit code 1.
* **Baseline.** Reference acquisitions grouped by detection band, excitation line and objective. Order of choice:
  same date and excitation configuration; same date, other configuration of the same line if the configurations agree (where
  the references of the date have one configuration only, nothing can be tested, and `baseline_match` says so);
  other dates pooled only if the dates agree (permutation tests on phasor and lifetime: exact up to 50,000 splits, otherwise 20,000 seeded Monte Carlo draws); otherwise every
  date-specific baseline separately, and a value counts as shifted only if it lies outside every one. Groups with
  fewer than three usable reference acquisitions are never used. Two groups for which the test could not give p below `flim.alpha`, whatever
  their values, count as not tested and are not pooled: with the default of 0.05 these are three references and three, where p is 0.1 or more
  (known issue 338). "Agree" says that no difference was found, not that there is none: in made-up groups that differ by twice the spread within a group, the
  test found nothing in about 60 % of the cases with 3 and 4 references, 48 % with 4 and 4, 20 % with 5 and 5 and 3 % with 8 and 8
  (`tools/pooling_rule_power.py`). A copy of a reference is not counted (since 1.4.1).
* **Shift.** "Shifted beyond baseline dispersion" = the phasor lies outside the 95 % prediction region of the
  baseline (Mahalanobis distance with the small-n Hotelling correction). Where the phasors of the baseline are identical or lie on
  a line there is no such region, and the value is "not assessable". The lifetime z-score is reported beside it.
  A leave-one-out test of the references gives the empirical rate at which unlabelled tissue is called shifted in one comparison. An image with several combinations of detector
  and excitation is flagged when one of them is outside, so its rate is higher: about 10 % for two and 18 % for four (known issue 397, which also names the effect of references of one other day).
* **Fluorophore consistency.** A shifted value is tested for a shift toward the published lifetime of the expected
  fluorophore (`lmproc/qc/references/reference_lifetimes.csv`, rules `flim.reference_rules`). For a published value of the dye itself (mode `direct`) three points are tested: the value
  and the two ends of its range. A lifetime between two of them can therefore be called "not toward fluorophore" when the range is wide and the
  references scatter little (known issue 478): compare such an image with the range yourself. For a substitute the whole range is tested. Where no published value
  exists the test is not run, or is run against a substitute that is labelled low-confidence. `flim-flags all` does not run this
  comparison: when the lifetime, the baseline, the treatment, the rule or the published value is another one than at the last
  `flim-flags reference`, the flag is "pending" until that step is run again.
* **Flags.** "lifetime consistent with fluorophore", "lifetime shifted, not toward fluorophore" (or the substitute
  wording), "not distinguishable from autofluorescence", "not assessable" with the reason. Cross-date comparisons are
  marked in `comparison_strength`; a flag is provisional when the class of its shift changes under the alternative
  settings (`sensitivity`). The comparison with the published lifetime is made with the reported setting only.
* **No FLIM image.** When no row of table 04 has `flim` = y, flim-flags writes its tables without rows and says so. The step can also be left
  out: consolidate then writes these tables. Tables that hold the lifetimes of an earlier run are not replaced by empty ones: the step says so and
  ends with exit code 1 (since 1.4.1).
* **Instrument.** Written for the Leica Stellaris 8 DIVE (HyD NDD 1-3, fixed 1045-nm line and tunable line). A decay belongs to the detector that `analyse` names beside its channel. An image with two lines beside 1045 nm has no assessable lifetime, and an image with another bin width or pulse rate than `flim.tcspc_bin_ns` and `flim.rep_rate_mhz` stops the step.

## 5. Blinded visual review (review-select, review-sheets)

Each selected image receives a random code. Round-1 sheets show the expected channel auto-scaled, the same channel on
the control scale (white = twice the pooled reference 99.9th percentile) and a merge; round 2 shows the channel and the
merge of the fluorescence channels. An image so narrow or flat that nothing could be seen (a line scan) is stretched in
that direction, and its scale bar says "(X)": it holds along X only. The bar stands in the lower right corner of the square
panel, so beside or below an image that is not square, and on the image when it is
square or nearly so. No item number, treatment, flag or date is printed; references are mixed in, as far as there are any left in round 2. The expected
channel is the one that the intensity flag rests on: of several expected channels, the one that gave the flag. A reference is
shown in the channel in which the intensity flags compared it, on the control scale of that comparison, so that its row
looks like that of a treated image; a reference that no image was compared with shows its green channel (else red, else the
first fluorescence channel) and has no control scale. An image that is not compared in absolute values (tier D, or no reference of the same kind, plane or stack) has no control scale either. review-select says how
many references and other images have none, and warns when the middle panel lets the scorer tell the two apart.
(Until 1.4.0 no reference had a control scale, and a label that is not green could be shown in the green channel;
consolidate names the images whose stored key says so.) Rubric: S clear structured signal; S? possible signal; A
autofluorescence-like; N none; U unassessable; a one-line note with every score. Only S counts as visual evidence.
Selection rules and seeds: module header of `lmproc/qc/review_select.py`. Give the scorer the folder of the sheets only. The
UNBLINDED key alone joins the codes and the items, and the scorer must not open it before the scores are saved. Round 2
repeats as many images of a score as there are when round 1 has fewer than `review.round2_n_repeats_per_score`, and says so.
Only treated images are repeated. Round 2 takes references that round 1 did not have: with 30 references or fewer (`review.round1_n_references`) there is none left,
and a `WARNING` says that every image of round 2 is a treated one.
The number of scorers and who they are must be reported with the results.

## 6. Consolidation and evidence classes (consolidate)

`treatment_flags.csv` has one row per catalogue item. Evidence classes are descriptive and defined after unblinding:
intensity and visual evidence (score S and an intensity flag "above control" / "candidate", or c1 and c2 met without
c3); visual evidence only (S without those); intensity flag only (flag without S); not assessable (no intensity flag was
possible, and the image has no score or the score U); no evidence of signal above autofluorescence (every other image, also one
without a usable reference that has the score S?, A or N). The role of an image (treated, reference, positive control) is the one of `intensity_flags.csv`. The score of an
image that was replaced after the review is not used (the key holds the SHA-256 of the image that was drawn). A reference is called "reference image", and an image whose expected channel is not resolved
"not evaluable". An image that table 04 marks as not assessable (`assessability`), and its copies and derived
images, are "not assessable", whatever their score. The pre-specified intensity flag stays the primary column. Where the keys of the
visual review lie in `<qc>/visual_review`, consolidate names the images that were scored on another channel than the one of their flag
(column `visual_basis`), and says so when the middle
panels of round 1 let the scorer tell references and other images apart.

## 7. Duplicate acquisitions (dup-hash, dup-apply)

dup-hash computes the SHA-1 of the pixel array (with shape and data type) of every OME-TIFF and lists sets of identical
images. An item whose OME-TIFF is named in table 01 but is missing or unreadable has no hash and is absent from
duplicate detection; dup-hash lists such items and ends with exit code 1. The study decides per set which member is kept (duplicates/duplicate_sets.csv; not needed when there is no set); dup-apply marks every other
member as a copy of the kept one. In every reference list the kept one takes its place when it is a reference of the same class and not in the list yet; otherwise the copy is taken out. It works
always starting from the copy that it keeps of the
untouched table 04, so it can be repeated. When that copy has fewer rows than table 04, is not complete or was
changed after dup-apply had made it, dup-apply changes no file and ends with exit code 1. So it does when table 04
was changed or made again after dup-apply, because the change is not in the copy; the message names the cells. It stops also when the hashes of dup-hash say that an item and its `keep_item`
have different pixels, or when two items are copies of each other, and it names sets without a decision. To change
table 04 after dup-apply, make the change in the copy, move the copy to 04_control_assignment.csv and run dup-apply
again; what a decision sets (parent_item, unit_role, the labels of a relabelled item with treatment_source, and n_control
where a duplicate was taken out of control_items) is changed in duplicates/duplicate_sets.csv. For a whole new table 04,
move the copy to another folder first. A decision on an item that is not in table 04 is left out, and a warning names the
item.

## 8. Averaged analysis per group (avg-thumbnails, avg-build)

One PDF and one CSV per sampling date x organism x instrument family x treatment, and per reference class (since 1.4.1 also
where one session folder holds several dates or organisms). Where two groups of a session would get the same file name, each
name has a short code, and the cover has the full name. The parts of a document are: cover, representative
images with calibrated scale bars (table 01 and the OME-TIFF have to agree within 1 %; since 1.4.1 the OME-TIFF has to state a
size, and an image that an earlier version converted needs a catalogue of 1.4.1 or later that confirms its size, else the image
says "no scale bar" and the console and `avg_build_log.csv` name it, with the reason or with the file that holds it (`averages/_thumbs/_log.csv`); the review sheets do the same, and their
log is `render_log.csv`; where bar and label do not fit into a flat or narrow picture they stand below it, in black), signal in the expected channel against the references (absolute only where the flags
compared every image of the group so: tier A, B or C, a reference of the same kind, plane or stack, and the same settings of the channel), emission and Z profiles, lifetimes (FLIM only), images with evidence by class, item table. Only independent
acquisitions are averaged; references are exactly the images the intensity flags used, read in the channel and in the voxel
population (all voxels, or the maximum projection) in which the flags compared them. A document describes one channel, the one that most flags of the group rest on. The document of a
reference class describes the channel in which the flags compared these references most often; without a comparison it is green, or else the first channel. An image whose flag
rests on another of several expected channels, also one of the same emission class, is named on the cover and has no value on
the signal pages. Values in counts per second need the exposure time: an image without one has no such value and is named on the cover. The channel
ratios are corrected for the exposure times, as in criterion c3 (section 3); an image without one of the two times has no ratio and is named on the cover. Where no image of the group, or no reference, has both times, the page and the CSV call the ratios raw grey values; where the absolute comparison is not permitted either, the cover says that they are not comparable. The medians of a group
that holds single planes and stacks pool both and are called descriptive only. The brightness of reference images is called comparable only when their settings (`sig_strict`) and exposure times are equal. Channels without
fluorescence are in no picture. Names of instruments come from table 04 (`instrument`) and from `averages.family_names`; the
share of poor lifetime fits is counted from the table of the fits. An image that was scored by eye on
another channel than that of its flag (`visual_basis`, section 6) is named on the cover and in the summary. The centre of a group is the
median with the range, and a bootstrap interval over images (4000 resamples, percentile 2.5 to 97.5) is given for means
and ratios of medians (from 3 images on, for a ratio also 3 references; suppressed when the reference median is close to zero). For few images the interval of a mean is too narrow: it held the true mean in 72 % of made-up groups of 3 images, 79 % with 5 and 88 % with 10 (known issue 399). Random numbers are seeded per group
(`averages.seed` plus a CRC-32 of the group name). `verify_against_flags()` stops the step if a plotted value differs
from the value the flag was computed from, and each document is checked again before it is written (a document that differs is an ERROR group). This compares the signal of each image and the maximum of the references; the channel ratios are drawn from `per_image_channel_ratios.csv` as they stand there; a geometric layout check is recorded per page.

## 9. Cross-date summary (avg-summary)

`treatment_flag_summary.pdf`: answer and limits, workflow model, evidence by organism and treatment, by sampling date,
example images, per-image fold over the image's own reference maximum, lifetime references and FLIM flags, open items,
index of the group documents; every number is computed from the tables at run time. Groups that avg-build did not
build (status ERROR, or skipped for want of an assessable independent image) are named on page 1 and at the top of the
index page; since 1.2.0 an ERROR group makes avg-summary end with exit code 1 after the report is written
(1.1.0 left such groups out of the report without a word and ended with 0). The step is refused when the rows of a group
in the tables are not those from which avg-build made its document (`made_of` in `avg_build_log.csv`, a SHA-256).

## 10. Limits that travel with every result

* "No evidence" is not evidence of absence: expression below autofluorescence, a reference set of one or two images,
  references from another date, or references taken with other excitation lines all lead to "no evidence".
* The sensitivity of the intensity rule is established only by positive controls acquired with the same settings and
  excitation lines as the references.
* "candidate" can be chance: the ratio of an image without label is above that of its n references in about 1 of n + 1 images. The cover of each averaged document and page 1 of the summary say so for
  the number of references at hand.
* The leave-one-out table of the intensity flags is no specificity: the images tested are those that set the limits, and of two references one always meets criterion c1 (known issue 392).
  A rate of false flags needs images without label that are not among the references.
* Tier C and D comparisons cross sampling dates: material age, tissue and day-to-day instrument state are confounded
  with treatment.
* Lifetime flags rest on whole-image decays; a lifetime match is supporting evidence only.

## 11. Parameters

| parameter | value | where |
|---|---|---|
| tissue-mask smoothing | Gaussian, sigma = 1 pixel; Otsu on log(1 + S), 256 bins | `intensity_metrics.py` |
| background percentile | 1st percentile (0 for photon counting) | `intensity_metrics.py` |
| pixel-level threshold | 99.9th percentile of pooled reference mask pixels | `intensity_flags.py` |
| reference excluded as saturated | at least 0.1 % of analysed pixels saturated in the matched channel | `intensity_flags.py` |
| laser repetition period (FLIM) | 12.5 ns (80 MHz), `flim.rep_rate_mhz` | `lifetime.py` |
| review sample seeds | `review.seed_round1`, `review.seed_round2` (required) | `review_select.py` |
| group seed | `averages.seed` + CRC-32 of the group name (required) | `averages_build.py` |
| permutation Monte Carlo seed | `flim.rng_seed` (required) | `lifetime.py` |
| bootstrap | 4000 resamples over images, percentile interval | `averages_build.py` |
| thumbnail size | area-averaged, one factor for both axes, shorter side about 256 px | `averages_thumbnails.py` |

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
