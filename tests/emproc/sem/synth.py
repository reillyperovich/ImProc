# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""
tests/emproc/sem/synth.py -- kept for code that loads this file by path; the generator itself is in the package.

Purpose
    The synthetic SEM micrographs moved into the package in 1.2.0 (emproc/sem/synthetic.py, plan package 20), so
    that `python -m improc quickstart` runs from an installed package. The tests import emproc.sem.synthetic; this
    file re-exports its public names for older callers (for example paper/demo scripts run against a clone).
Credit: Reilly Perovich, https://orcid.org/0009-0002-2767-9060
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[3]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from emproc.sem.synthetic import *  # noqa: E402,F401,F403  (every public name of the generator)
