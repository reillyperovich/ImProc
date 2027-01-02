# lmproc FLIM analysis: methods

Code: `lmproc/flim.py`, called by the `analyse` step for Leica LAS X acquisitions that hold a raw TCSPC FLIM image.
Parameters: `config/lmproc/blocks/flim.yaml` (key `flim`); in a run configuration they go under `analysis.flim`.
`flim.DEFAULTS` is identical to that file (checked by `tests/lmproc/test_flim.py`) and is used for every key the run
configuration does not set; the block file is a template and is not read automatically (section 8). Every parameter
value used is written into each figure's JSON sidecar and into `<base>__flim_summary.json`. Tests:
`tests/lmproc/test_flim.py` (synthetic decays with known lifetimes). Where this text and the code disagree, the code
is authoritative.

## What the results are

**The lifetimes lmproc fits are screening estimates.** The instrument response function (IRF) is **modelled, not
measured**: a Gaussian or an exponentially modified Gaussian (EMG) whose parameters are fitted to the sample decay
itself, and no reference dye is used (section 6, item 1). Every own fit carries a **quality flag** (`quality` in
`<base>__flim_fits.csv` and in the figure: `ok`, or `poor` with the reasons: too few photons, χ²_red outside
`fit.chi2_red_range`, not converged, a lifetime at the end of its allowed range); poor fits are reported, not hidden, and every lifetime should be read with its
flag. The unit tests simulate decays with the same IRF families that the fit assumes (a Gaussian, with or without an
exponential tail), so they test the fitting code, not the IRF model. Since 1.2.0 this statement is also
written into every fit caption (JSON sidecar and analysis index), into the notes of the fits table and into
`<base>__flim_summary.json` (key `interpretation`). Calibrated lifetimes need a measured IRF or a reference dye,
which lmproc does not support yet (see `HANDOVER.md`, roadmap).

## 1. Data and what can be read

Leica Stellaris FALCON acquisitions (LAS X) are stored in `.lif` with an optional `.lifext`. Each raw TCSPC
acquisition is a liffile `LifFlimImage` named `<image>/FLIM` (dimensions `CYXH` or `ZCYXH`, H = TCSPC bins). Pulse
frequency, TCSPC bin width (`ClockPeriod`) and the number of bins are read from each file, never assumed. The FLIM
analysis results of LAS X are child images of that element.

* **Raw photons are not decoded.** LAS X stores the raw photon stream in its proprietary `LMSRAW` or `LMSCOMPRESSED`
  formats. liffile does not decode them, Leica has stated that decoding the raw FLIM data from `.lif` is not
  permitted, and lmproc does not attempt it. Per-pixel raw analysis needs a PicoQuant PTU export from LAS X FLIM/FCS
  (*Export Raw Data*). `flim.ptu.search_dirs` points lmproc at such exports (file name pattern `ptu.name_pattern`,
  reader: the optional package `ptufile`). An export that is there and cannot be read,
  for example because `ptufile` is not installed, gets a `WARNING` (known issue 458). The PTU path was run from start to end with one
  public pair of a `.lif` and its export (`ptufile` 2026.11.18, 528 bins); all other tests use made-up data. Photons in a bin
  after the end of the laser period are left out: 5 of 14,910,768 in that pair. **The stored decay and the export are not the
  same set of photons**: in that pair LAS X stored 9,602,617 photons, 36 % fewer than the export holds, and the fits with one
  lifetime gave 4.60 and 4.85 ns (both with the quality `poor`). The cause was not looked for. Do not mix the two
  sources in one comparison; `decay_source` in the tables says which one was used.
* **What LAS X stores and lmproc reads (read-only):**
  * per channel, the whole-image TCSPC decay histogram (`FlimData/LifetimeDecays/RawDataFrequency`, integer photons
    per bin; bin centres `RawDataStartTime + k·RawDataTimeStep`; `Period`), the LAS X fit model and its parameters with
    SD (`FitFlim/FitModel`), the fitted curve and residuals, and the IRF calculated by LAS X
    (`CalculatedInstrumentResponseFunctions`). LAS X stores further decays of the same channel, of single planes and of the
    regions drawn in LAS X (`StackPlaneIndex`, `RegionIndex` 0, 1, …); lmproc fits the one of the whole image (−1 in every such
    index), and `decay_source` says how many regions are not fitted. Up to 1.3.1 the last region was fitted in its place;
  * per-pixel child maps: `FlimDecayTime`, `FlimAmplitude` and `FlimIntensity` per component, `FlimMeanDecayTime`,
    `ChiSquare`, IRF shift and background, tail offset, `Fast Flim`, `Phasor Real/Imaginary/Intensity/Mask`, and the
    `Phasor Plot` image. lmproc makes nothing of `FlimIntensity` and `Phasor Mask`.
* **Parent links come from the XML element tree.** liffile's `parent_image` resolves a parent by a case-insensitive
  path match and can attach the children of one image to a differently-cased image of the same name. lmproc maps each
  child to its nearest enclosing image element with `lmproc.catalog.xml_image_parents` (exact, case-sensitive XML
  nesting; the rule the catalogue uses; unit test with a synthetic XML).
* **Units are verified, not assumed.** float16 children carry an `F16` attachment `FactorF32ToF16`; the LAS X internal
  value is `f16 / factor` (factor 1e9 for time quantities, i.e. stored in ns, internal SI seconds). Each child is
  compared with the XML statistics (`Minimum`/`Maximum`, SI) of the same `UniqueIdentifier` (`unit_check`, relative
  tolerance `lasx.unit_check_rtol`); the photon-weighted mean of `Fast Flim` is checked against `FastFlimImage/Mean`
  (within 5 %). The result is written to
  `<base>__flim_lasx_mapstats.csv` and the sidecars. For a z-stack the smallest and largest value of all its planes
  are compared (up to 1.4.2 the sum over the planes for `FlimAmplitude`, which gave `mismatch`; [KNOWN_ISSUES.md](../../KNOWN_ISSUES.md), entry 254).
* **Pixel size.** Scale bars use the OME `PhysicalSizeX` of the converted series (argument `um_per_px`), else the
  acquisition's `RawData/VoxelSizeX`; the source is recorded. The maps of LAS X can have fewer pixels than the series
  (calculated with binning), each then f × f pixels of the image. Many state their own size in the file, others only
  pixel indices or a field of 1 m as "metres". A map with the pixels of the series, or of a part of it, has the pixel
  size of the series; a map with 1/f as many in both directions has f times that size, and only when the file states this
  size for a map of that shape. The sidecar gives the pixel size used and f. When there is no size, when the shapes do not
  fit or when the sizes differ by more than 1 % (and the 1.5 pixels that a field from edge to edge can differ), no bar is
  drawn and the reason is in the notes. Up to version 1.4.0 a map with fewer pixels had a bar f times too long
  (known issue 149).
* **Several FLIM images in one series.** The files of each are named `<base>__<name of the FLIM image>__flim_...`; with one
  FLIM image, the usual case, they are named `<base>__flim_...`. When several have the same name in the `.lif`, only
  the first
  one is analysed, and `analyse` reports each of the others as an error. When the analysis of one failed or was
  stopped, its `flim_summary.json` says
  `"status": "begun"` and nothing else but the name, and the next `analyse` replaces it.

## 2. LAS X results (section A of the module)

These are reported as LAS X results, never as lmproc fits. Convention checked on every acquisition:
`FlimMeanDecayTime` is compared with the amplitude-weighted mean Σaᵢτᵢ/Σaᵢ of the stored fit parameters (relative
difference per channel in `<base>__flim_lasx_fitparams.csv`). The relation `FlimIntensity_i = aᵢτᵢ/Δt` is not
checked. A channel whose fit LAS X never made (no parameter is valid and there is no χ²) holds start values, and gets no mean lifetime (since 1.5; known issue 564). When LAS X fixed the
lifetimes from the whole-image fit and fitted only amplitudes per pixel, the per-pixel `FlimDecayTime i` maps are
constant; in `lasx_components` a map whose range (maximum − minimum) is at most 0.1 % of its maximum is titled
"constant map".
A lifetime map whose two colour limits (section 5) are equal is displayed centred on its value ± 1 %. `Fast Flim` is
the photon mean arrival time relative to the LAS X offset
(`FastFlimImage/IntensityOffset`) and is labelled *fast FLIM / mean arrival time, not a fitted lifetime*. The LAS X
`Phasor Plot` child is rendered as stored (a plot: no scale bar; `lasx.render_phasor_plot`).

Figures per channel: `lasx_meantau` (photon-weighted lifetime map and histogram), `lasx_components` (τᵢ maps with
brightness = photons; amplitude maps), `lasx_tauhist`, `lasx_fitqc` (χ², IRF shift, IRF background, tail offset),
`fastflim`. Per acquisition: `lasx_phasorplot`, `lasx_fitparams.csv`, `lasx_mapstats.csv`. Map statistics and
histograms use pixels with at least `lasx.min_photons_per_pixel` photons (`lasx.hist_bins` bins), weighted by their photons, also those of the amplitude maps (known issue 431); the maps themselves
are not masked.

When the LAS X images have a Z axis, each figure shows one map of all planes: photons (`Phasor Intensity`, `Intensity`,
`FlimIntensity`) and amplitudes are added; every other quantity (lifetimes, `Fast Flim`, phasors, χ²) is the mean of the
planes, weighted by the photons of the pixel in each plane, without the planes in which LAS X did not fit the pixel. The notes of the
figure give the number of planes. Up to version 1.4.0 all of them were added, so 5 planes of 2.4 ns gave 12 ns (known issue 144).

## 3. Decay-curve fits (section B)

**Histogram.** Source (`fit.source`): `auto` = a PTU export if one is found, else the whole-image decay stored by LAS
X; `ptu` = require a PTU export: without a usable one no decay fit and no phasor is made of the summed decay, and each
channel is listed in `analysis_skipped.csv` with the reason (up to 1.3.1 the stored decay was fitted in its place);
`lasx_stored_decay` = always the stored decay. Raw per-pixel source: the sum over the
pixels (per z-plane) with at least `fit.mask_min_photons_per_pixel` photons (the unmasked total is also reported),
streamed in row bands within `max_ram_gb`, and all planes of a stack are added. An export has frames and no Z axis. Its frames are added
before a pixel is compared with the mask, unless the `.lif` image has as many Z planes as the export has frames, which are then taken for these planes
(since 1.5; before, each frame was masked by itself, and dim pixels of a repeated scan were missing in the decay: known issue 563). `fit.z_mode` = `per_z` does nothing else than
`sum_all_z`, and `analyse` says so (known issue 364). Stored-decay source: the whole-image decay per channel, which includes every pixel within the LAS X intensity
thresholds as stored; no lmproc mask can be applied. `fit.fit_window_ns` restricts the fit to a part of the TCSPC
window (`null` = all bins). It holds for this fit only: the tail fit has a window of its own, and the phasor always uses all bins.
The window has to begin before the peak of the decay. Without the rising edge the fit cannot find the start of the decay, and
the lifetime can be wrong by far (made-up decay of 3.0 ns with its peak at 2.1 ns: 4.1 ns with a window of 2.5 to 10 ns and 0.24 ns
with 3 to 10 ns, with a χ²_red of 777 and 3,943, so the quality is **poor**).

**Model.** Expected photons in bin k (centre t_k, width Δ, times in ns):

μ_k = Σᵢ aᵢ ∫_bin k [P(t; t₀, τᵢ) + r·P(t; t₁, τᵢ)] dt + b

aᵢ is the amplitude of component i in photons per ns at t = t₀ (photons of component i per period = aᵢτᵢ, with a
satellite term aᵢτᵢ(1 + r)). P is the
response of a unit-height exponential exp(−t/τ) to a periodic train (period T = 1/f) of IRF pulses. Two IRF models are
fitted (`fit.irf_models`):

* **gaussian**: unit-area Gaussian with centre t₀ and s.d. σ, both fitted:
  P_G(t; τ) = Σ_{n ≥ −1} EMG(t − t₀ + nT; τ, σ),
  EMG(x; τ, σ) = ½·exp(σ²/2τ² − x/τ)·erfc((σ/τ − x/σ)/√2),
  computed with `erfcx` where its argument is positive. The pulses n ≥ N, with N = max(2, ⌈1 + (σ²/τ + 6√2σ)/T⌉) so
  that the Gaussian has fully passed (x + NT ≥ σ²/τ + 6√2σ), are summed in closed form,
  exp(σ²/2τ² − (x + NT)/τ)/(1 − e^{−T/τ}). This is the incomplete-decay (pile-up from earlier pulses) correction
  1/(1 − e^{−T/τ}) with the IRF wrapped circularly over the period; n = −1 wraps the leading edge of the next pulse.
* **emg**: the Gaussian convolved with a unit-area one-sided exponential tail exp(−t/τ_IRF)/τ_IRF (τ_IRF fitted; the
  diffusion tail of hybrid detectors). From exp(−t/τ) ⊛ exp(−t/a)/a = τ/(τ − a)·[exp(−t/τ) − exp(−t/a)] (t ≥ 0),
  P_E(t; τ) = τ/(τ − τ_IRF)·[P_G(t; τ) − P_G(t; τ_IRF)], exact, with the same periodic wrap. τ = τ_IRF is handled by
  a relative offset of 1e-4 of τ_IRF. Unit test: agreement with a numerical convolution within a relative tolerance of
  1e-4.

  **Two solutions with one curve.** With cᵢ = aᵢτᵢ/(τᵢ − τ_IRF) this model is Σᵢ cᵢ·[P_G(t; τᵢ) − P_G(t; τ_IRF)], a sum of
  n + 1 exponentials whose coefficients add up to zero; which of them is the tail of the IRF is a name only. Amplitudes above
  zero are possible for two names, neighbours in time: as a rule τ_IRF is the shortest or the second shortest. Both have the same curve,
  NLL, AIC and BIC, so no decay can tell them apart; Σaᵢτᵢ and τ_int + τ_IRF are the same too, but the aᵢ, τ_amp, τ_int, the FWHM
  of the IRF, the window of the tail fit and the calibrated phasor are not. lmproc takes the one with the
  shorter IRF tail, and names the other in the column `other_solution` of `<base>__flim_fits.csv` (empty when the
  bounds of the fit allow only one, as when the lifetime to exchange is above the upper bound of τ_IRF). Up to 1.3.1 it was the one in
  which the search ended, which rounding can decide, so two installations could report different lifetimes. Only a measured IRF can
  settle it.

Bin integrals use `fit.bin_nodes`-point Gauss–Legendre quadrature, so the model is compared with counts per bin, not
point samples. Bins that LAS X did not record at the end of the period are absent from the likelihood. b is a constant
background in photons per bin, ≥ 0 (`fit.background`).

**Satellite term.** The optional term (r, t₁: its own amplitude ratio and position, the same IRF shape and decay)
describes a secondary excitation peak that can appear in non-descanned decays several ns after the main pulse.
`detect_satellite` accepts bin k as a satellite peak when all of the following hold: k lies at least
`fit.satellite_min_delay_ns` after the main peak; k is the maximum within ±3 bins; and the rise y_k − y_{k−3} exceeds
`fit.satellite_z` × √max(y_{k−3}, 1), `fit.satellite_min_rel_height` × the main peak and
`fit.satellite_min_local_jump` × max(y_{k−3}, 1). The largest such rise is used. `fit.satellite`: `auto` fits every
model without the term and, when a peak is detected, also with it; `on` always fits both (seeded at the detected peak,
else 8 ns after the main peak with r = 0.01); `off` never fits it. The cause of such a peak is not determined by the
fit. When a satellite term is selected, the figure note (also stored per channel in the summary JSON) gives t₁, t₁ − t₀
and r, followed by an interpretation built only from the excitation lines recorded active in the acquisition's own LAS X
settings (`recorded_laser_lines`: `LaserLineSetting` with `IntensityDev` > 0 in the main and every sequential
`ATLConfocalSettingDefinition`; also written to the summary as `recorded_laser_lines`). Two or more recorded lines: a
possible cause, marked as not established, that pulses of a second recorded line arrive with a time offset, naming the lines and their
intensities. One recorded line: a note that the recorded settings do not support a second-laser explanation. None: a note
that no active line is recorded. Nothing about the laser is assumed from the instrument.

**Estimator.** Poisson maximum likelihood (`fit.estimator: poisson_mle`, the only estimator implemented),
NLL = Σ (μ_k − y_k ln μ_k + ln y_k!). The aᵢ and b enter linearly: for fixed non-linear parameters
(τᵢ, t₀, σ[, τ_IRF][, r, t₁]) the NLL is convex in them and is minimised exactly (non-negative Poisson regression:
Neyman-weighted NNLS start, then projected Newton steps). The resulting profile NLL is minimised over the non-linear
parameters by L-BFGS-B from a deterministic set of τ seeds, the best start is polished by Nelder–Mead, and all
parameters are then refined jointly by Levenberg–Marquardt / Fisher scoring (at most `fit.max_iter` iterations for each
run of L-BFGS-B and of the joint refinement, 300 × the number of non-linear parameters for Nelder–Mead; the
refinement stops when the NLL decrease is below `fit.rel_tol` × |NLL|). Components are ordered by lifetime.

τ seeds: τ̄ is the background-corrected mean arrival time after the decay peak, limited to
[2 × lower τ bound, upper τ bound / 2]. One component: τ̄, 0.3τ̄ and 3τ̄. n components: a log-spaced grid of
max(`fit.n_starts`, n + 1) values from max(2 × lower bound, τ̄/10) to min(upper bound / 2, 10τ̄); every combination of
n grid values is a start, evenly thinned (deterministically) to at most `fit.max_starts`. t₀ and σ are seeded from the
centroid and s.d. of the IRF calculated by LAS X when it is stored (`fit.t0_seed`), else from the steepest rise of the
decay (the largest difference of two neighbouring bins) and `fit.sigma_seed_ns`; τ_IRF from `fit.tau_irf_seed_ns`. Since 1.5 the
steepest rise is checked, because it can be noise when the lifetime is about as long as the laser period (known issue 531): where the mean of
0.5 ns rises most at another place, by more than 4 bins and more than 3 × `fit.sigma_seed_ns`, all starts are repeated from
there, and such a start is taken only when its NLL is lower by more than 0.01. The background seed is the median of the bins more
than 5 × max(σ, bin width) before the t₀ seed (the 2nd percentile of all bins when fewer than three such bins
exist), at least 0.5 photons per bin. Candidates run in parallel processes, new interpreters on every platform
(`fit.n_workers`; results are identical to a serial run).

**Tail fit (no reconvolution).** For comparison, 1 to 3 exponentials and a background (`fit.tail_models`) are fitted by
the same Poisson maximum-likelihood procedure, without the joint refinement at its end, to the bins from the data
peak + `fit.tail_start_fwhm` × the FWHM of the
selected fit's IRF to `fit.tail_end_ns` (`null` = the last bin); the window is recorded. Model:
μ_k = Σᵢ aᵢ ∫ [E(t; t₀, τᵢ) + r·E(t; t₁, τᵢ)] dt + b, with E(t; t_o, τ) = exp(−((t − t_o) mod T)/τ)/(1 − e^{−T/τ})
(periodic correction kept). t₀ and, if the selected fit has one, the satellite (r, t₁) are fixed to the selected
reconvolution fit, and bins in [t₁ − e₀·FWHM, t₁ + e₁·FWHM] are excluded ((e₀, e₁) =
`fit.tail_satellite_exclusion_fwhm`). The tail fit does not use the IRF shape, so it is insensitive to IRF-model error
but loses the information in the rising edge (short components are poorly determined). Since 1.5 its quality is `poor` when a refused tail model fits clearly better, as for the
reconvolution fit (known issue 616).

**Uncertainties.** Cov = (Jᵀ diag(1/μ) J)⁻¹ (inverse Fisher information; J = Jacobian of μ by central differences) at
the optimum; statistical SE = √diag (columns `<x>_se`). Every quantity is also reported with a systematics-aware SE
`<x>_se_sys` = SE × √χ²_red when χ²_red > 1 (= SE otherwise), a standard inflation that treats model error as extra
variance; it is not a substitute for a correct model and is not configurable. Derived quantities, with SE by the delta
method: fractional amplitudes αᵢ = aᵢ/Σa, intensity fractions fᵢ = aᵢτᵢ/Σaτ, τ_amp = Σαᵢτᵢ, τ_int = Σaᵢτᵢ²/Σaᵢτᵢ.

**Goodness of fit and model choice.** Pearson χ² = Σ(y − μ)²/μ, χ²_red = χ²/(n − k); weighted residuals
(y − μ)/√μ are plotted for the selected fit and the selected tail fit. Deviance, AIC = 2k + 2·NLL,
AICc = AIC + 2k(k + 1)/(n − k − 1) and BIC = k ln n + 2·NLL are reported for every candidate. Candidates:
`fit.irf_models` × `fit.models` × the satellite options above. A candidate is *valid* if it converged; no τ, σ or τ_IRF
lies within `fit.bound_rtol` (relative) of a bound (an EMG fit whose τ_IRF runs to its lower bound has collapsed to the
nested Gaussian model and is reported invalid, `at bound: tauirf_ns`); for two or more components every
αᵢ/SE(αᵢ) ≥ `fit.min_amplitude_z`, where a standard error that cannot be calculated does not pass (after 1.4.2, known issue 437); and every ratio τᵢ₊₁/τᵢ ≥ `fit.min_tau_ratio`. Among valid candidates ordered by the
number of free parameters k, a candidate with more parameters replaces the current choice only if it lowers the
criterion by at least `fit.delta_criterion_min`; candidates with equal k compete on the criterion alone. The reported
model uses `fit.criterion` (AIC); the BIC choice is reported alongside (`selected_bic`). When a candidate that is not valid
has a criterion lower than that of the selected one by `fit.delta_criterion_min` or more, the decay holds more than the
selected model says, and its lifetimes can be far off although χ²_red is near 1: `selection_reason`, the caption and a
`WARNING` of `run.log` name that candidate, its τ_amp and τ_int, and why it is not valid (after 1.4.2, known issue 438).
The fit is then **poor**, with the reason `a refused model fits clearly better`. When no candidate is valid, the one with the lowest AIC is shown with the words `not valid,
lowest AIC` and `[NO VALID MODEL]`, no row has `selected` True, and `run.log` has a `WARNING` (known issue 459);
`flim_fit_summary.csv` (section 7) then has no lifetime of a reconvolution fit. Fits with fewer than
`fit.min_photons` photons, with χ²_red outside `fit.chi2_red_range`, not converged, with a lifetime at a bound, or with an
error of the headline lifetime (`<x>_se_sys`) above `fit.max_relative_se` of it are flagged **poor** in the CSV and the
figure; they are reported, not hidden. The photons are counted with the background, and a decay without any signal is
fitted well by a flat curve: only its error shows that the lifetime means nothing.

**Sub-bin rule.** Any fitted component with τᵢ < `fit.sub_bin_factor` × the TCSPC bin width is not resolved by the
histogram. The fit is then flagged `resolution_flag = unresolved (sub-bin)`, τ_int is its headline lifetime, and τ_amp
is still reported but marked `tau_amp_status = unstable` (a sub-bin, IRF-like component can dominate the amplitudes
while carrying few photons, so τ_amp follows it while τ_int does not). Otherwise the headline is
`fit.headline_default` (τ_amp). Both are always reported. Every candidate and every tail fit is listed in
`<base>__flim_fits.csv` with τᵢ, aᵢ, αᵢ, τ_amp, τ_int (both SEs), χ²_red, AIC, BIC and the photon count.

## 4. Phasor (section C)

g + is = Σ_k (y_k − b) e^{iωt_k} / Σ_k (y_k − b), ω = 2πf, harmonic `phasor.harmonic` (1), computed by phasorpy
`phasor_from_signal(axis=H, sample_phase=ωt_k)` at the bin-centre phases, also when `fit.fit_window_ns` restricts the fit (known
issue 444). The calibration below is exact only when the bins fill the laser period; the size of the error is in known issue 597.
b is the fitted background of the selected fit when `phasor.subtract_background_summed` is true (summed decay
only; per-pixel phasors are not background-subtracted).

**Calibration without a reference dye** (`phasor.calibration`). For an IRF-convolved periodic decay the phasor is the
product of the IRF phasor and the decay phasor. lmproc divides by the phasor of the IRF of the *selected* fit
(Gaussian or EMG, including the satellite term) passed through the identical binning (phase φ_IRF,
modulation m_IRF): rotate by −φ_IRF and scale by 1/m_IRF (phasorpy `phasor_transform`). The product holds for a whole
period only, so the IRF is taken in all bins too. The analytic values are
reported alongside, without the satellite term: φ = ωt₀ and m = exp(−ω²σ²/2) for the Gaussian IRF; for the EMG IRF,
φ = ωt₀ + arctan(ωτ_IRF) and m = exp(−ω²σ²/2)/√(1 + ω²τ_IRF²). Apparent lifetimes: τ_φ = S/(ωG), τ_m = √(1/(G² + S²) − 1)/ω (phasorpy
`phasor_to_apparent_lifetime`). They are labelled *apparent / phasor-derived*; the fitted values of section 3 are the
reported lifetimes.

**Per-pixel phasors.** From raw histograms when a raw source exists. Otherwise the LAS X per-pixel
`Phasor Real/Imaginary` maps are used, after a frame check: their photon-weighted mean (weights `Phasor Intensity`,
photons per pixel) must equal the raw (uncalibrated) phasor of the stored whole-image decay within a distance of
`phasor.frame_check_tol` (frame `raw`). lmproc then applies its own IRF calibration. If the check fails (frame
`undetermined`), no per-pixel phasor is reported and the reason is recorded. Median filter: `lmproc.flim.median_of_lit`, `phasor.median_size` ×
`phasor.median_size`, `phasor.median_repeat` repetition(s). A pixel without photons has no phasor and is left out of the median (up to 1.4.2 it counted as (0, 0),
known issue 369). Where every pixel has photons this is the filter `phasor_filter_median` of phasorpy, which was used up to 1.4.2; threshold ≥ `phasor.min_photons_per_pixel` photons after
filtering (phasorpy `phasor_threshold`). Outputs: photon-weighted 2-D phasor histogram (`phasor.hist_bins` bins) with
the universal semicircle, the summed-decay phasor (+) and the fitted τᵢ positions (o); τ_φ and τ_m maps with scale
bars; their photon-weighted histograms; `<base>__flim_phasor.csv`.

## 5. Display rules

Lifetime maps: colour linear between the photon-weighted percentiles `display.tau_percentiles` of the pixels with at
least `lasx.min_photons_per_pixel` photons (`phasor.min_photons_per_pixel` for the maps of τ_φ and τ_m); brightness
linear in photons from 0 to the `display.intensity_percentile`
percentile, clipped; no gamma or other non-linear adjustment. Panels are block-binned so that the longer side is at
most `display.max_px`, but by no more than the number of pixels of the shorter side (photons summed, lifetimes
photon-weighted), stated in each sidecar; scale bars by
`lmproc/scalebar.py` with the binning factor. Colour maps `display.tau_cmap` (viridis) and `display.map_cmap` (magma),
perceptually uniform and colour-blind safe. PNG at `display.dpi` and vector PDF; font sizes `display.font_sizes`
(base, legend, tick, pt); Author metadata "Reilly Perovich, ORCID 0009-0002-2767-9060". Every number of a plotted
curve or histogram is in a CSV
beside the figure; the JSON sidecar holds the source identity (SHA-256 of `<absolute lif path>::<image path>`, size,
modification time), the parameters, the software versions and the git tree id of `lmproc/`.

## 6. Assumptions and limitations

1. **No measured IRF and no reference dye.** The IRF is modelled (Gaussian or EMG, parameters fitted to the sample
   decay itself), not measured, so the IRF and short lifetimes are partly degenerate and the results are screening
   estimates (see "What the results are" above). With 10⁶ photons or more in a decay, residual
   model error, not counting noise, can dominate χ²_red, and fits are then flagged poor. The phasor calibration
   inherits the same assumption.
2. **No per-pixel raw analysis from `.lif` alone** (raw photon formats not decoded): decay fits are whole-image per
   channel with the LAS X thresholds as stored; no lmproc intensity mask; no per-z fits of `ZCYXH` stacks (decays
   of single planes that LAS X stored are not fitted). Per-pixel phasors then come from the LAS X raw-frame phasor maps.
3. **LAS X model settings are known only as far as the XML stores them** (model name, number of components, fit
   window, parameter types, χ²). The LAS X weighting, IRF model and optimiser are not documented in the file, so LAS X
   and lmproc values are not expected to agree exactly.
4. Multiphoton non-descanned channels can contain second-harmonic generation and scattered excitation (zero
   lifetime, IRF-shaped), and biological samples contain autofluorescent compounds; the exponential components are
   empirical descriptors, not assignments to fluorophores.
5. Dead time and pile-up of several photons per pulse are not modelled (LAS X stores photons-per-pulse histograms,
   which can be checked).
6. The module reads Leica LAS X FLIM data only.

### What the default fit finds in made-up decays

20 decays for each row, made without lmproc: 128 bins, 12.5 ns, Poisson noise, 50,000 photons for one and two lifetimes and 500,000 for three, a small background. They were fitted with the default
settings. The IRF of the decays is a Gaussian (σ = 0.06 ns), the same with an exponential tail (0.15 ns), or none of the models of the fit: the Gaussian with 5 % of its light in a second peak 0.6 ns later.
The columns give the fits with the quality `ok`, and of these the error of the lifetimes (median and range) and how often τ ± 1.96 SE holds the true value.

| Lifetimes (ns), share of the photons | IRF | `ok` | right number of lifetimes | error of τ_amp | held | error of τ_int | held |
|---|---|---|---|---|---|---|---|
| 2.0 | Gaussian | 19 | 20 | −0.2 % (−1.4 to 0.9) | 18 | the same | 18 |
| 2.0 | with a tail | 19 | 20 | −0.2 % (−1.6 to 0.9) | 18 | the same | 18 |
| 2.0 | second peak | 19 | 20 | 1.7 % (−0.1 to 2.7) | 4 | the same | 4 |
| 0.5 and 2.5, 40 and 60 % | Gaussian | 19 | 20 | −0.8 % (−2.9 to 2.2) | 18 | 0.0 % (−1.7 to 1.8) | 19 |
| 0.5 and 2.5, 40 and 60 % | with a tail | 19 | 20 | 0.6 % (−6.2 to 5.6) | 19 | 0.6 % (−2.2 to 1.7) | 19 |
| 0.5 and 2.5, 40 and 60 % | second peak | 19 | 20 | 10.2 % (7.3 to 11.9) | **0** | 2.6 % (0.7 to 4.4) | 14 |
| 0.2, 1.0 and 3.5, 25, 35 and 40 % | Gaussian | 18 | 20 | −0.5 % (−1.4 to 1.2) | 18 | −0.1 % (−3.2 to 0.7) | 17 |
| 0.2, 1.0 and 3.5, 25, 35 and 40 % | with a tail | 12 | 20 | 3.3 % (−11.8 to 16.0) | 10 | −0.2 % (−1.6 to 1.5) | 11 |
| 0.2, 1.0 and 3.5, 25, 35 and 40 % | second peak | 0 | 20 | | | | |

So for one lifetime, and for lifetimes that lie as far apart as in this table, the lifetimes and their errors are right when the real IRF has the shape that the fit assumes. They are not for lifetimes that lie closer: for 2 and 4 ns (half of the decay each, 5 · 10⁴ photons) and for 1, 2.5 and 6 ns (5 · 10⁵ photons) the fit found too few or wrong lifetimes in made-up decays with exactly the assumed IRF. All 14 such fits were `ok`; τ_int was 9 to 16 % too short in them, with an error of 1 to 2 %. An error is that of the model that was selected, not of the choice of the model. When the IRF has another shape, a fit can be `ok` although τ_amp is 10 % off, far outside its standard error: the error counts the
noise and not the shape of the IRF. τ_int suffers less from a wrong IRF. Compare images of one instrument and setting with each other, and quote an absolute lifetime only with a measured IRF or a reference dye.

## 7. Outputs

Per FLIM acquisition and channel, in `<session folder>/analysis/` (prefix `<base>__`): the LAS X figures of section 2,
`flim_fit_ch<k>` (selected reconvolution fit, selected tail fit, residuals), `flim_fits.csv` (every candidate; column
`other_solution`: section 3, "Two solutions with one curve"),
`flim_phasor*` figures and `flim_phasor.csv`, `flim_lasx_fitparams.csv`, `flim_lasx_mapstats.csv`, and
`flim_summary.json` (parameters, selections, sources). A channel without a stored decay gets a row with the reason in
`<work_dir>/reports/analysis_skipped.csv`. After a run, `python -m lmproc.tools.qa_full_run --config <pipeline.yaml>`
writes `reports/flim_fit_summary.csv` (one row per acquisition × channel × fit type that has a selected fit, with
quality, resolution flag and
headline lifetime ± both SEs).

## 8. Parameters

Values are the defaults of `flim.DEFAULTS` (identical to `config/lmproc/blocks/flim.yaml`). To change one for a run,
set it in the run configuration under `analysis.flim` (for example `analysis: {flim: {fit: {n_workers: 1}}}`); keys
that are not set keep these values. Sub-blocks are merged one level deep.

| Key (under `flim`) | Default | Meaning |
|---|---|---|
| `max_ram_gb` | `8.0` | RAM budget (GB) for streaming raw per-pixel histograms and reading large LAS X child images |
| `display.max_px` | `1024` | longer side of image panels after block binning (px) |
| `display.intensity_percentile` | `99.5` | upper end of the linear photon brightness scale (percentile) |
| `display.tau_percentiles` | `[2.0, 98.0]` | photon-weighted percentiles that bound the lifetime colour scale |
| `display.tau_cmap` | `viridis` | colour map of lifetime maps |
| `display.map_cmap` | `magma` | colour map of amplitude, chi-square and QC maps and of the phasor histogram |
| `display.dpi` | `300` | PNG resolution (dpi); PDFs are vector |
| `display.font_sizes` | `[8, 7, 6]` | base, legend and tick font sizes (pt) |
| `lasx.min_photons_per_pixel` | `10` | pixels with fewer photons are left out of map statistics, histograms and colour ranges |
| `lasx.hist_bins` | `100` | bins of the LAS X map histograms |
| `lasx.unit_check_rtol` | `0.02` | relative tolerance of the unit check against the XML statistics |
| `lasx.render_phasor_plot` | `true` | render the LAS X Phasor Plot child as stored |
| `fit.source` | `auto` | decay source: auto, ptu or lasx_stored_decay |
| `fit.models` | `[1, 2, 3]` | numbers of exponential components fitted |
| `fit.satellite` | `auto` | satellite term: auto, on or off |
| `fit.satellite_min_rel_height` | `0.001` | satellite rise must exceed this × the main peak |
| `fit.satellite_min_local_jump` | `0.3` | satellite rise must exceed this × the value 3 bins earlier |
| `fit.satellite_min_delay_ns` | `1.5` | satellite searched only this long after the main peak (ns) |
| `fit.satellite_z` | `5.0` | satellite rise must exceed this × √(counts 3 bins earlier) |
| `fit.irf_models` | `[gaussian, emg]` | IRF models fitted |
| `fit.tau_irf_seed_ns` | `0.1` | seed of the EMG tail τ_IRF (ns) |
| `fit.tau_irf_bounds_ns` | `[0.003, 2.0]` | bounds of τ_IRF (ns) |
| `fit.n_workers` | `6` | parallel processes for the candidate fits (results do not depend on it) |
| `fit.tail_models` | `[1, 2, 3]` | numbers of components of the tail fits |
| `fit.tail_start_fwhm` | `5.0` | tail window starts this many IRF FWHM after the data peak |
| `fit.tail_end_ns` | `null` | end of the tail window (ns); null = last bin |
| `fit.tail_satellite_exclusion_fwhm` | `[3.0, 5.0]` | (e₀, e₁): bins in [t₁ − e₀·FWHM, t₁ + e₁·FWHM] excluded from the tail fit |
| `fit.t0_seed` | `lasx_calculated_irf` | t₀/σ seed: lasx_calculated_irf (else steepest rise) |
| `fit.sigma_seed_ns` | `0.08` | σ seed when no LAS X IRF is stored (ns) |
| `fit.sigma_bounds_ns` | `[0.005, 1.0]` | bounds of the IRF s.d. σ (ns) |
| `fit.tau_bounds_ns` | `[0.01, 50.0]` | bounds of every τᵢ (ns) |
| `fit.background` | `true` | fit a constant background b ≥ 0 (photons per bin) |
| `fit.bin_nodes` | `4` | Gauss–Legendre nodes per TCSPC bin |
| `fit.fit_window_ns` | `null` | [start, end] of the fitted TCSPC window (ns); null = all bins |
| `fit.estimator` | `poisson_mle` | poisson_mle (the only estimator implemented) |
| `fit.n_starts` | `6` | size of the log-spaced τ seed grid |
| `fit.max_starts` | `10` | maximum number of seed combinations (evenly thinned) |
| `fit.max_iter` | `400` | iterations per run of L-BFGS-B and of the joint refinement (not of Nelder–Mead) |
| `fit.rel_tol` | `1e-09` | LM stop: NLL decrease < rel_tol × |NLL| |
| `fit.criterion` | `aic` | model-selection criterion: aic, bic or aicc |
| `fit.delta_criterion_min` | `10.0` | a model with more parameters must lower the criterion by at least this |
| `fit.min_amplitude_z` | `2.0` | αᵢ/SE(αᵢ) must be at least this (two or more components) |
| `fit.min_tau_ratio` | `1.15` | τᵢ₊₁/τᵢ must be at least this |
| `fit.bound_rtol` | `0.01` | τ, σ or τ_IRF within this relative distance of a bound makes a fit invalid |
| `fit.min_photons` | `10000` | fewer photons in the decay: quality poor |
| `fit.max_relative_se` | `0.2` | the error of the headline lifetime (`<x>_se_sys`) is a larger share of it, or is not known: quality poor; `null`: not asked |
| `fit.chi2_red_range` | `[0.8, 1.5]` | χ²_red outside this range: quality poor |
| `fit.sub_bin_factor` | `0.5` | τᵢ below this × the bin width: unresolved (sub-bin) |
| `fit.headline_default` | `tau_amp` | headline lifetime when no component is sub-bin |
| `fit.mask_min_photons_per_pixel` | `20` | raw per-pixel source: photons per pixel and z-plane needed to enter the summed decay |
| `fit.z_mode` | `sum_all_z` | raw per-pixel source: the planes are added. `per_z` is accepted and does the same |
| `phasor.harmonic` | `1` | harmonic of the laser repetition frequency; 1 is the only value, another one is refused (up to 1.4.0 it was accepted and had no effect) |
| `phasor.median_size` | `3` | median filter size (pixels, square) |
| `phasor.median_repeat` | `1` | median filter repetitions |
| `phasor.min_photons_per_pixel` | `20` | photon threshold after filtering |
| `phasor.subtract_background_summed` | `true` | subtract the fitted background from the summed decay before its phasor |
| `phasor.calibration` | `fitted_gaussian_irf` | calibration by the phasor of the fitted IRF of the selected fit (no reference dye) |
| `phasor.frame_check_tol` | `0.01` | tolerance of the LAS X phasor frame check (phasor distance) |
| `phasor.hist_bins` | `256` | bins per axis of the 2-D phasor histogram |
| `ptu.search_dirs` | `[]` | folders searched read-only for PTU exports (up to 1.4.0 a `flim` block with none of `fit`, `phasor` and `lasx` was not read) |
| `ptu.name_pattern` | `{image_path_safe}.ptu` | PTU file name pattern ({image_path_safe}, {lif_stem}) |

## References

- O'Connor DV, Phillips D (1984) Time-correlated Single Photon Counting. Academic Press, London.
  doi:10.1016/B978-0-12-524140-3.X5001-1
- Becker W (2005) Advanced Time-Correlated Single Photon Counting Techniques. Springer, Berlin.
  doi:10.1007/3-540-28882-1
- Digman MA, Caiolfa VR, Zamai M, Gratton E (2008) The phasor approach to fluorescence lifetime imaging analysis.
  Biophys J 94:L14–L16. doi:10.1529/biophysj.107.120154
- Akaike H (1974) A new look at the statistical model identification. IEEE Trans Autom Control 19:716–723.
  doi:10.1109/TAC.1974.1100705
- Schwarz G (1978) Estimating the dimension of a model. Ann Stat 6:461–464. doi:10.1214/aos/1176344136

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
