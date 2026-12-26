# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
lmproc.tools -- commands that sit outside the pipeline steps: the installation of Bio-Formats and run-level checks.

    python -m lmproc.tools.get_bioformats                               Bio-Formats into this environment, checked
    python -m lmproc.tools.qa_full_run   --config <pipeline.yaml>       post-run QA tables
    python -m lmproc.tools.crosscheck_lif --catalog <csv> --out <csv>   Bio-Formats vs liffile, per plane

Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
