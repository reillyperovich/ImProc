#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tools/pooling_rule_power.py -- what the pooling test of `python -m lmproc.qc flim-flags` can and cannot find out for small groups.

Why      flim-flags pools two groups of references (two days, or two laser settings of one day) when a permutation test finds no
         difference between them, in the phasor and in the mean lifetime. With few references such a test finds little, and with
         three and three it can never find anything: 20 ways to divide six values, of which two (the one at hand and its mirror
         image) are as extreme as the most extreme one, so p is never below 2/20 = 0.1.
Table 1  the smallest p that the test can give, for 2 to 8 references in each group, and what each rule does with it
Table 2  made-up references with a known difference: how often each rule pools them
             before    pooled when p >= alpha in both tests, with 3 or more references in each group
             now       the same, and only when the test could have given p < alpha (lmproc.qc.lifetime.smallest_p)
Model    lifetime  ~ Normal(2 ns + shift, SD 0.05 ns); phasor = that of a single exponential of this lifetime at 80 MHz, plus
         Normal(0, 0.003) in G and in S. The shift is given in SD of the lifetime. Real groups can differ in other ways.
Check    the statistics are computed for all divisions at once here; the first five data sets of each cell also go through
         permutation_test() of the program, and the run stops when a p differs.
Inputs   none. Outputs: two CSV files in --out, and the tables on the screen. The same seed gives the same files.
Run      python tools/pooling_rule_power.py --out <folder outside the clone> [--repeats 2000] [--seed 20261230]
         (repository root, lmproc environment; less than a minute)
Credit   Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import itertools
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lmproc.qc import lifetime  # noqa: E402

TAU, SD, NOISE = 2.0, 0.05, 0.003
SHIFTS = (0, 1, 2, 3, 5, 10, 20)
PAIRS = ((3, 3), (3, 4), (3, 5), (3, 8), (4, 4), (4, 5), (5, 5), (6, 6), (8, 8))
CHECKED = 5


def divisions(na, nb):
    """One row for each way to choose na of na + nb values."""
    chosen = np.array(list(itertools.combinations(range(na + nb), na)))
    m = np.zeros((len(chosen), na + nb))
    np.put_along_axis(m, chosen, 1.0, axis=1)
    return m


def p_values(tau, gs, m, na, nb):
    """(p of the lifetime, p of the phasor); the first division is the one at hand."""
    def share(s):
        s = np.nan_to_num(s, nan=-1.0)
        return float(np.mean(s >= s[0] - 1e-12))
    o = 1.0 - m
    x = tau - tau.mean()
    ma, mb = m @ x / na, o @ x / nb
    va, vb = (m @ x**2 - na * ma**2) / (na - 1), (o @ x**2 - nb * mb**2) / (nb - 1)
    t = np.abs(ma - mb) / np.sqrt(va / na + vb / nb)
    y = gs - gs.mean(axis=0)
    a, b = m @ y / na, o @ y / nb
    c = [((m @ (y[:, i] * y[:, j]) - na * a[:, i] * a[:, j]) + (o @ (y[:, i] * y[:, j]) - nb * b[:, i] * b[:, j])) / (na + nb - 2)
         for i, j in ((0, 0), (0, 1), (1, 1))]
    d = a - b
    t2 = na * nb / (na + nb) * (d[:, 0]**2 * c[2] - 2 * d[:, 0] * d[:, 1] * c[1] + d[:, 1]**2 * c[0]) / (c[0] * c[2] - c[1]**2)
    return share(t), share(t2)


def smallest(alpha):
    rows = []
    for na, nb in itertools.combinations_with_replacement(range(2, 9), 2):
        # by trial, too: groups as far apart as can be
        far = np.r_[np.arange(na) * 1e-3, 1e3 + np.arange(nb) ** 1.5 * 1e-3]
        p = lifetime.smallest_p(na, nb)
        seen = lifetime.permutation_test(far[:na], far[na:])["p"]
        if not math.isclose(p, seen):
            sys.exit(f"{na} and {nb}: smallest p {p}, but {seen} in the trial")
        few = min(na, nb) < lifetime.MIN_N_BASELINE
        rows.append(dict(n_a=na, n_b=nb, divisions=math.comb(na + nb, na), smallest_p=round(p, 5),
                         before="never pooled (fewer than 3)" if few else "tested" if p < alpha else "ALWAYS pooled",
                         now="never pooled (fewer than 3)" if few else "tested" if p < alpha else "never pooled (the test cannot reject)"))
    return pd.DataFrame(rows)


def simulate(repeats, seed, alpha):
    rows = []
    for (na, nb), shift in itertools.product(PAIRS, SHIFTS):
        rng = np.random.default_rng([seed, na, nb, shift])                           # each cell can be made again alone
        m, agree = divisions(na, nb), 0
        for k in range(repeats):
            tau = TAU + SD * rng.standard_normal(na + nb)
            tau[na:] += shift * SD
            gs = np.array([lifetime.phasor_of_tau(t) for t in tau]) + NOISE * rng.standard_normal((na + nb, 2))
            p = p_values(tau, gs, m, na, nb)
            if k < CHECKED and math.comb(na + nb, na) <= 1000:
                want = [lifetime.permutation_test(v[:na], v[na:])["p"] for v in (tau, gs)]
                if not np.allclose(p, want, atol=1e-12):
                    sys.exit(f"{na} and {nb}, shift {shift}: {p} here, {want} in the program")
            agree += min(p) >= alpha
        rows.append(dict(n_a=na, n_b=nb, shift_sd=shift, repeats=repeats, pooled_before=agree / repeats,
                         pooled_now=agree / repeats if lifetime.smallest_p(na, nb) < alpha else 0.0))
    return pd.DataFrame(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repeats", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261230)
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    first, second = smallest(lifetime.ALPHA), simulate(a.repeats, a.seed, lifetime.ALPHA)
    first.to_csv(out / "smallest_p.csv", index=False, lineterminator="\n")
    second.to_csv(out / "pooled.csv", index=False, lineterminator="\n")
    print(first.to_string(index=False))
    for column in ("pooled_before", "pooled_now"):
        print(f"\n{column}: share of the made-up data sets that are pooled, by the shift in SD")
        print(second.pivot(index=["n_a", "n_b"], columns="shift_sd", values=column).to_string(float_format="{:.3f}".format))
    return 0


if __name__ == "__main__":
    sys.exit(main())
