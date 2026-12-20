# emproc: electron-microscopy arm of ImProc

`emproc` holds two sub-arms, each a subpackage with its own command line, configuration template,
documentation and tests:

| Sub-arm | Package | Command | Documentation | Tests |
|---|---|---|---|---|
| **vEmProc**: volume EM (FIB-SEM slice and view; MRC volumes, Dragonfly sessions, STL meshes) | `emproc/vem/` | `python -m emproc.vem` | [vem/README.md](vem/README.md), [docs/emproc/vem/](../docs/emproc/vem/WORKFLOW.md) | `tests/emproc/vem/` |
| **SEmProc**: two-dimensional scanning EM (Zeiss SmartSEM TIFF, Hitachi SU images with `[SemImageFile]` sidecars) | `emproc/sem/` | `python -m emproc.sem` | [docs/emproc/sem/](../docs/emproc/sem/README.md) | `tests/emproc/sem/` |

```bat
:: list the sub-arms and whether each is installed
python -m emproc --arms
:: the steps of vEmProc, then of SEmProc
python -m emproc.vem --list-steps
python -m emproc.sem --list-steps
:: every emproc test, from the repository root
python -m unittest discover -s tests/emproc -t .
```

`emproc/__init__.py` defines only the version shared by the sub-arms (`__version__`, also as `version`) and
imports neither sub-arm.
`python -m emproc` without `--arms` is a deprecated alias of `python -m emproc.vem`, with the same options, output and
exit code; it prints one deprecation line on stderr first.

Environment: `environment-emproc.yml` (pinned) and `environment-emproc.lock.txt` (exact list), at the repository root.

Credit: Reilly Perovich (https://orcid.org/0009-0002-2767-9060).
