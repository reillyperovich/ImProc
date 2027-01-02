# Denoising evaluation protocol

Status: a general protocol, written before any method was run with it. A study that adopts it fixes the numbers in sections 3 and 4
(crops, segments, sites) and its own answers to section 8 in its own repository, before running any candidate, and records
later changes with the reason. vEmProc (`emproc.vem`) does not yet contain the steps that execute this protocol (see `HANDOVER.md`).

## 1. Question

Which preprocessing gives the best segmentation of a noisy slice-and-view electron-microscopy volume: no denoising, a classical filter,
or a self-supervised network? Denoising is a means; the deciding measure is segmentation accuracy (section 4, M5).

## 2. Why the usual image-quality scores are not used

No noise-free image of this sample exists, so PSNR and SSIM against a clean reference cannot be computed and are not reported.
Scores that need no reference are used instead, each with a stated weakness.

## 3. Data and candidates

- Input: the physical slices of the acquisition, registered, **before** any resampling onto a regular depth grid. A resampled
  volume blends neighbouring physical slices, so its noise level changes from slice to slice and neighbouring slices share noise;
  the step `truez` of vEmProc measures the noise level of each slice of a given stack and compares it with the blend weights. It does
  not measure the correlation between slices.
- Candidates: (a) none; (b) Gaussian, sigma tuned; (c) non-local means; (d) BM3D per slice; (e) BM4D; (f) the CLAHE + mean-shift
  preprocessing already used for the existing segmentation, if any; (g) Noise2Void / N2V2; (h) Noise2Noise trained on adjacent physical slice pairs.
- Evaluation crops: 24 crops of 512 x 512 pixels x 32 physical slices, drawn with a recorded seed, stratified by content
  (one stratum per structure class of the study, plus membrane-rich regions) and by noise regime. Crops are
  fixed and hashed before any candidate is run. Networks are trained on slices outside the evaluation crops and outside the
  gold-standard blocks, with a guard band of 64 pixels and 8 slices.
- Parameters of classical filters are tuned on 6 separate tuning crops, never on the evaluation crops.

## 4. Measures

| ID | Measure | How | Known weakness |
|---|---|---|---|
| M1 | Resolution | Fourier ring correlation between two independently processed images of nearly the same structure: slice k and slice k+1, each denoised without access to the other. Threshold 1/7; report the spatial frequency in 1/nm. Three-dimensional candidates (BM4D) are run on odd and even slices separately so the two halves stay independent. | Adjacent slices are about 4 nm apart, so real structure change lowers the correlation for every candidate alike; values are comparable between candidates, not absolute resolutions. |
| M2 | Residual structure | Residual = input - output. (a) Autocorrelation of the residual at lags 1-5 pixels in x and y, compared with the autocorrelation of the raw signal in featureless resin (scanning-detector noise is not white, so resin, not zero, is the reference). (b) Correlation of the residual with the gradient magnitude of a strongly smoothed image; should be near zero. (c) Mean residual as a function of local intensity; should be flat. | Detects removed structure only where it is spatially organised. |
| M3 | Noise reduction | Standard deviation in featureless resin before and after. | Says nothing about structure. |
| M4 | Membrane preservation | On 60 membrane segments marked on the raw image before any candidate is run (10 per content class): width at half depth of the mean profile across the membrane, and contrast-to-noise ratio across it. | Marking is manual; the marker is blind to candidates because marking precedes them. |
| M5 | Segmentation accuracy (primary) | Same network, same training budget and seeds, trained on each candidate's output; scored on densely annotated gold-standard blocks with metrics fixed in advance. | Depends on the segmentation model chosen; three seeds per candidate. |
| M6 | Invented structure | (a) Fraction of denoised features with no support in either neighbouring slice, at fixed detection settings. (b) Blinded expert rating at 30 pre-listed difficult sites (thin ER, appressed membranes, vesicles), candidates presented in random order. | Expert time; inter-rater agreement is reported. |

## 5. Decision rule

1. A candidate is excluded if it fails a guardrail: M2(b) correlation above 0.05 in absolute value, or more invented structure (M6)
   than the undenoised image at the 95 % level.
2. Among the rest, candidates are ranked by M5. M4 is secondary; M1 is exploratory (section 9). Both are reported for every candidate.
3. At most two candidates plus the undenoised image go forward to segmentation. If no candidate beats the undenoised image on M5
   (95 % interval of the paired difference excludes zero), the pipeline uses the undenoised image and says so.

## 6. Statistics

- The unit of analysis is the crop (M1-M4) or the gold-standard block (M5), not the pixel.
- Paired differences against the undenoised image, with block-bootstrap 95 % intervals (10,000 resamples over crops or blocks).
- Holm correction over candidates for the primary measure M5 only; secondary measures are descriptive.
- All seeds, software versions and parameter files are stored with the results.

## 7. What will not be claimed

- No absolute resolution figure from M1.
- No claim that a denoised image is closer to the truth than the raw image, only that it supports segmentation better or not.
- Results hold for the acquisition tested; transfer to other acquisitions is tested separately.

## 8. Points each study must settle before running

1. Are the candidate list and the numbers of crops, segments and sites acceptable?
2. Who rates M6(b)?
3. Is featureless resin present inside the imaged field for M2 and M3?

## 9. Literature basis

How each element was checked: "text" = the passage was read in the full text during this check; "record" = the bibliographic record
was confirmed by exact title and the content is cited from general knowledge of the paper, not re-read here. The registry is Crossref
unless the row says otherwise: the 17 references cited with a DOI were confirmed in Crossref; Lehtinen et al. 2018 has no Crossref record and was confirmed in arXiv.

| Protocol element | What the literature supports | Source | Check | Departure from the source |
|---|---|---|---|---|
| Train self-supervised denoisers on physical slices, not the resampled volume | Noise2Void assumes the noise is pixel-wise independent given the signal, and the authors show that structured noise breaks it | Krull et al. 2019, doi:10.1109/cvpr.2019.00223 (arXiv:1811.10980) | text | None. The step `truez` tests per stack whether the noise level follows the blend weights; the dependence between neighbouring resampled slices follows from the shared physical slice and is not measured |
| Candidate (h): train on neighbouring slices | Noise2Stack extends Noise2Noise to stacks by learning from spatially neighbouring planes (shown on MRI and multiplane light microscopy; the same idea is cited there for cryo-EM tomograms split into even and odd planes) | Papkov et al. 2021, doi:10.1007/978-3-030-88552-6_10; Noise2Noise: Lehtinen et al. 2018, arXiv:1803.04189; Buchholz et al. 2019, doi:10.1109/isbi.2019.8759519 | text (Papkov); record in Crossref (Buchholz); record in arXiv only, not in Crossref (Lehtinen) | Slice spacing in slice-and-view data is irregular, so pairs are restricted to neighbours closer than a spacing limit fixed on the tuning crops; not tested in the source |
| Candidates (g): Noise2Void / N2V2 | Blind-spot training on single noisy images; N2V2 changes sampling and architecture to remove checkerboard artefacts | Krull et al. 2019, doi:10.1109/cvpr.2019.00223; Höck et al. 2023, doi:10.1007/978-3-031-25069-9_33 | text (Krull), record (Höck) | None |
| New candidate (i), conditional: structured-noise blind spot | Masking along the direction of noise correlation when noise is not pixel-independent | Broaddus et al. 2020, doi:10.1109/isbi45749.2020.9098336 | record | Used only if the resin autocorrelation (M2a) shows line-correlated noise |
| Candidates (d), (e): BM3D, BM4D | Collaborative transform-domain filtering in 2D and 3D | Dabov et al. 2007, doi:10.1109/tip.2007.901238; Maggioni et al. 2013, doi:10.1109/tip.2012.2210725 | record | None |
| Classical filters as baselines for volume EM | Gaussian, non-local means, BM3D and others compared on SBF-SEM / FIB-SEM data; denoising is described as a trade-off between noise reduction and sharpness | Roels et al. 2020, doi:10.1038/s41467-020-14529-0 | text | We do not use their plugin |
| M5 as the deciding measure | Denoising of volume EM judged by its effect on segmentation (Dice against a ground-truth segmentation) | Roels et al. 2020, doi:10.1038/s41467-020-14529-0 | text | We compare more candidates and add confidence intervals |
| M1: Fourier ring correlation, threshold 1/7 | FRC needs two images of the same region with independent noise; the 1/7 threshold is the one used there, taken from single-particle cryo-EM | Koho et al. 2019, doi:10.1038/s41467-019-11024-z; Nieuwenhuizen et al. 2013, doi:10.1038/nmeth.2448; Banterle et al. 2013, doi:10.1016/j.jsb.2013.05.004; Rosenthal & Henderson 2003, doi:10.1016/j.jmb.2003.07.013 | text (Koho), record (others) | **Departure:** our two images are neighbouring slices, not the same region. No source for this use was found in this check, so M1 is exploratory and never decides anything. Fixed thresholds are disputed (van Heel & Schatz 2005, doi:10.1016/j.jsb.2005.05.009, record), so full curves are reported |
| M1: why single-image FRC is not used | The one-image FRC was calibrated against the two-image FRC at the 1/7 threshold only | Koho et al. 2019, doi:10.1038/s41467-019-11024-z | text | Not applicable to denoised images, whose pixel halves share noise (our reasoning) |
| M2: residual inspection | "Method noise": the difference between an image and its denoised version should look like noise | Buades et al. 2005, doi:10.1137/040616024 | record | The resin reference and the 0.05 guardrail are our own choices |
| M6: guardrail against invented structure | Learned restoration can produce plausible but false detail; tools should be validated on the user's own data | Belthangady & Royer 2019, doi:10.1038/s41592-019-0458-z; Laine et al. 2021, doi:10.1038/s41592-021-01284-3; Weigert et al. 2018, doi:10.1038/s41592-018-0216-7 | record | The neighbour-support test and the site list are our own design |
| Holm correction | Sequentially rejective multiple testing | Holm 1979, Scand. J. Statist. 6:65-70 | not verified (no DOI found in Crossref) | None |

Not grounded in literature (design choices to be judged on their merits): the numbers of crops (24), membrane segments (60) and
expert sites (30), the guard band, the 0.05 threshold in the decision rule, and the adjacent-slice form of M1.

How this section was checked: the bibliographic records were confirmed in Crossref or arXiv as stated per row; "text" rows were
read in the full text; "record" rows are cited from general knowledge of the paper.

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
