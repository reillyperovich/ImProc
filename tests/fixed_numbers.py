# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/fixed_numbers.py -- keeps the numbers of an analysis in a table of the repository and compares a new run with them (not a test
module; used by tests/lmproc/test_fixed_numbers.py and tests/emproc/test_fixed_numbers.py).

Purpose
    A change of the program, or of a package below it, must not change a published measurement without somebody seeing it. The tests that
    use this module analyse made recordings and compare every number of the result tables with the number stored beside the test. The
    stored numbers are those of the release that is named in the head of the table; a difference stops the test and names the
    table, the row, the column and both numbers.
What is stored
    One CSV line for each value: table, row, column, value. Numbers and True/False are taken from every column that holds one; text only
    from the columns named in TEXT (flags and the like), so that a better wording of a note is no difference. A cell without a value is
    stored as empty. A column that a later version adds is no difference and is stored at the next renewal; a column, row or table that is
    gone, a further row and an empty cell that has a value now are differences.
Tolerance
    Counts, and every other whole number, must be equal. Other numbers may differ by one part in 10^9 (the order in which a processor
    adds numbers), unless the test states another tolerance for a table, with its reason.
How to renew the stored numbers (only after the reason of every difference is known; name it in CHANGELOG.md)
    python tests/lmproc/test_fixed_numbers.py --renew      (environment-lmproc.yml)
    python tests/emproc/test_fixed_numbers.py --renew      (environment-emproc.yml)
    It prints every difference, analyses twice in different folders, and writes nothing if the two results differ.
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import csv
import math
import os

TEXT = {"name", "role", "colour", "population", "otsu_flag", "projection", "flag", "stability", "own_flag", "item_role", "quality", "model",
        "status", "traced", "detector_call", "evidence", "class_name", "variant", "best_model", "pixel_size_x_check"}
RTOL = 1e-9


def number(cell):
    """The number that a cell states, or None."""
    try:
        return float(cell)
    except ValueError:
        return None


def cells(table, rows, key, leave=(), may_grow=False):
    """{(table, row, column): text} of the rows (dicts of text) of one table. key: the columns whose values name a row (with the
    rows of one name counted), so that the order of the rows is of no weight; leave: columns that differ from run to run (paths, times); may_grow: a further row is no difference (a list of
    checks, to which a later version adds one)."""
    rows = [{k: "" if v is None else str(v) for k, v in r.items()} for r in rows]
    out, seen = {} if may_grow else {(table, "", "rows"): str(len(rows))}, {}
    kept = [c for c in (rows[0] if rows else {}) if c not in leave and c not in key
            and (c in TEXT and any(r[c] for r in rows) or any(number(r[c]) is not None and r[c].lower() != "nan" or r[c] in ("True", "False", "true", "false")
                                                              for r in rows))]
    for r in rows:
        name = " | ".join(r[k] for k in key)
        seen[name] = seen.get(name, 0) + 1
        name += f" #{seen[name]}" if seen[name] > 1 else ""
        for c in kept:
            out[(table, name, c)] = "" if r[c].lower() == "nan" else r[c]
    return out


def read_rows(path):
    """The rows of a CSV file as dicts of text; lines that begin with '#' are left out."""
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(line for line in fh if not line.startswith("#")))


def differences(stored, found, tolerance=()):
    """The differences as lines of text. tolerance: [(start of the table's name, start of the column's name, relative tolerance, absolute
    tolerance)], the first that fits is used."""
    lines = []
    for at, want in stored.items():
        got = found.get(at)
        if got is None:
            lines.append(f"{at}: {want!r} is gone")
            continue
        a, b = number(want), number(got)
        if a is None or b is None or not (math.isfinite(a) and math.isfinite(b)):
            same = want == got
        else:
            rel, absolute = next((t[2:] for t in tolerance if at[0].startswith(t[0]) and at[2].startswith(t[1])), (RTOL, 0.0))
            whole = a == int(a) and rel == RTOL
            same = a == b if whole else math.isclose(a, b, rel_tol=rel, abs_tol=absolute)
        if not same:
            lines.append(f"{at}: stored {want}, now {got}" + (f" (ratio {b / a:.12g})" if a and b is not None else ""))
    tables = {(t, r) for t, r, _ in stored}
    lines += [f"{(t, r)}: a row that was not there" for t, r in sorted({k[:2] for k in found} - tables) if (t, "") in tables]
    return lines


def read(path):
    """The stored numbers."""
    with open(path, encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(line for line in fh if not line.startswith("#")))
    return {tuple(r[:3]): r[3] for r in rows[1:]}


def write(path, found, version):
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(f"# Fixed numbers of the analysis, written with ImProc {version}; see tests/fixed_numbers.py. Do not change by hand.\n")
        fh.write("# Reilly Perovich, https://orcid.org/0009-0002-2767-9060\n")
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(("table", "row", "column", "value"))
        w.writerows((*k, v) for k, v in found.items())


def renew(path, measure, tolerance=()):
    """Print what differs from the stored numbers, analyse once more, and store the new ones if both analyses agree; returns the exit code."""
    from improc import __version__
    found, again = measure(), measure()
    unstable = differences(found, again) + differences(again, found)
    if unstable:
        print("Two analyses of the same recordings differ; nothing is written:", *sorted(set(unstable)), sep="\n  ")
        return 1
    if os.path.exists(path):
        old = read(path)
        print("Differences from the stored numbers:", *(differences(old, found, tolerance) or ["none"]), sep="\n  ")
        print(f"values: {len(old)} stored, {len(found)} now")
    write(path, found, __version__)
    print("wrote", path)
    return 0
