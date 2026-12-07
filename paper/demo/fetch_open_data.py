# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Fetch the public files of the open-data demonstration and check every one against its SHA-256.

Purpose : lay out the read-only source trees that run_open_data_demo.py works on. Each file comes from a public git
          repository at the commit fixed in open_data_sources.json; a file whose SHA-256 differs from the table
          stops the script, so the demonstration cannot run on other bytes than the manuscript reports.
Inputs  : open_data_sources.json (next to this script); network access to the listed repositories; git.
Outputs : <data>/lm/..., <data>/ptu/..., <data>/sem/..., <data>/vem/..., <data>/reference/...  the files;
          <data>/open_data_files.csv   one row per file: source, commit, path, licence, bytes, sha256.
Fixed   : the commits and hashes in open_data_sources.json. Nothing else.
Run     : python paper/demo/fetch_open_data.py --data <new folder OUTSIDE the clone>
          (about 250 MB; needs no conda environment, only Python 3.9 or later and git)
Credit  : Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


def sha256(path, chunk=1 << 24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                return h.hexdigest()
            h.update(b)


def git(*args, cwd=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def fetch_source(src, cache):
    """Blob-less clone at the fixed commit, then check out only the listed paths."""
    work = cache / src["key"]
    if not (work / ".git").is_dir():
        work.mkdir(parents=True, exist_ok=True)
        git("init", "-q", cwd=work)
        git("remote", "add", "origin", src["git"], cwd=work)
    git("fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", src["commit"], cwd=work)
    git("checkout", "-q", src["commit"], "--", *[f["path"] for f in src["files"]], cwd=work)
    return work


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data", required=True, help="new folder outside the clone that receives the files")
    a = ap.parse_args(argv)
    data = Path(a.data).resolve()
    if data == REPO or REPO in data.parents:
        raise SystemExit("refused: --data must be outside the repository")
    table = json.loads((HERE / "open_data_sources.json").read_text(encoding="utf-8"))
    rows = []
    for src in table["sources"]:
        work = fetch_source(src, data / "_git")
        for f in src["files"]:
            got = sha256(work / f["path"])
            if got != f["sha256"]:
                raise SystemExit(f"refused: {src['key']}:{f['path']} has SHA-256 {got}, the table says {f['sha256']}")
            dest = data / f["to"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(work / f["path"], dest)
            members = [(f["to"], dest)]
            if "unzip_to" in f:
                out = data / f["unzip_to"]
                out.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(dest) as z:
                    for name, want in f["members"].items():
                        (out / name).write_bytes(z.read(name))
                        if sha256(out / name) != want:
                            raise SystemExit(f"refused: {name} in {f['path']} does not have the SHA-256 of the table")
                members = [(f"{f['unzip_to']}/{n}", out / n) for n in f["members"]]
            for rel, p in members:
                rows.append({"source": src["key"], "git": src["git"], "commit": src["commit"], "path_in_source": f["path"],
                             "file": rel, "licence": src["licence"], "bytes": p.stat().st_size, "sha256": sha256(p)})
    with open(data / "open_data_files.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} files checked against open_data_sources.json and written under {data}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
