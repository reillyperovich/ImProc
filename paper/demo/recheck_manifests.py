# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Re-check every run manifest under an output folder, current and superseded, with the clone's own function.

Purpose : a run that is started again in the same folder moves the manifest of the earlier run to _superseded/.
          This script asks improc.provenance.verify_manifest of the clone under test about every manifest it finds
          and counts, separately for current and superseded manifests, the files listed, reported missing and
          reported changed. A file that a later command rewrote is correctly reported as changed for the earlier
          manifest; a file reported missing although it is on disk is a defect of the check.
Inputs  : --repo  a clone of ImProc (the version under test);  --folder  an output folder of a finished run
Outputs : --json <file OUTSIDE the clone>   {"current": {...}, "superseded": {...}, "manifests": [...]}
Fixed   : nothing; no random choice. The folder is only read.
Run     : python paper/demo/recheck_manifests.py --repo <clone> --folder <run output folder> --json <file>
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import json
import sys
from pathlib import Path


def recheck(folder, verify):
    """Counts per group for every *improc_manifest.json under folder; verify = verify_manifest of the clone."""
    rows = []
    for m in sorted(Path(folder).rglob("*improc_manifest.json")):
        problems = verify(m)
        rows.append({"manifest": m.relative_to(folder).as_posix(), "group": "superseded" if "_superseded" in m.parts else "current",
                     "files_listed": json.loads(m.read_text(encoding="utf-8"))["n_files"],
                     "reported_missing": sum(p.endswith(": missing") for p in problems),
                     "reported_changed": sum(p.endswith(": changed") for p in problems)})
    out = {"manifests": rows}
    for g in ("current", "superseded"):
        sel = [r for r in rows if r["group"] == g]
        out[g] = {"manifests": len(sel), **{k: sum(r[k] for r in sel) for k in ("files_listed", "reported_missing", "reported_changed")}}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--folder", required=True)
    ap.add_argument("--json", required=True)
    a = ap.parse_args(argv)
    repo, dst = Path(a.repo).resolve(), Path(a.json).resolve()
    if dst == repo or repo in dst.parents:
        raise SystemExit("refused: --json must be outside the clone")
    sys.path.insert(0, str(repo))
    from improc import __version__, provenance as pv
    res = {"improc_version": __version__, **recheck(Path(a.folder).resolve(), pv.verify_manifest)}
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("improc_version", "current", "superseded")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
