# Publishing ImProc on PyPI and conda-forge

For maintainers. How a release of ImProc reaches the Python Package Index (PyPI) and conda-forge, what is
checked on the way, and the one-time set-up both need. Users install with the commands in
[INSTALL.md](INSTALL.md).

| Index | Name | Built from | Who uploads |
|---|---|---|---|
| PyPI | [`improc-microscopy`](https://pypi.org/project/improc-microscopy/) | the release tag, by [`.github/workflows/publish.yml`](../.github/workflows/publish.yml) | GitHub Actions with Trusted Publishing, after a maintainer approves the run |
| TestPyPI | [`improc-microscopy`](https://test.pypi.org/project/improc-microscopy/) | any ref, by the same workflow | GitHub Actions with Trusted Publishing, started by hand |
| conda-forge | `improc-microscopy` | the source archive on PyPI | conda-forge's build servers, from the recipe in the feedstock `conda-forge/improc-microscopy-feedstock` |

The PyPI name `improc` belongs to an unrelated project. The import names (`lmproc`, `emproc`, `improc`) are the
same in every distribution.

## What the workflow checks before anything is uploaded

The job "build" of `publish.yml` runs on Linux with Python 3.12 and stops the run at the first failure:

1. For PyPI, the ref must be the tag `v<version>`, where `<version>` is the version in `pyproject.toml`, and
   the tag on GitHub must name the commit that was checked out.
2. `python -m build` (fixed version) writes one source archive and one wheel; the wheel is built from the
   source archive, as conda-forge will build it. `SOURCE_DATE_EPOCH` is the commit time, so the wheel is
   byte-identical when it is rebuilt from the same commit with the same setuptools. The source archive has the
   same content each time, but setuptools gives its entries the build time.
3. `twine check --strict`: the metadata, and README.md as PyPI will render it.
4. The wheel installs with `[all]` into a new virtual environment, `pip check` finds no conflict, and
   `tools/check_install.py --repo` passes from outside the clone (every command of INSTALL.md "Check the
   installation", the templates byte-identical to the tag).
5. Every test suite passes with the dependencies that pip resolved from the wheel's metadata, and with the
   Bio-Formats that `python -m lmproc.tools.get_bioformats` fetches and the Java that `environment-lmproc.yml` names, which pip does not install. The pinned conda
   environments are tested separately on Windows and on Linux by `tests.yml`.

A pull request that changes the version in `pyproject.toml`, or the workflow, runs the same job, without any
upload. Merge a release only when it has passed: a tag cannot be corrected afterwards.

The SHA-256 of both files is written to the run summary, and the files are kept as the artifact `dist` for
90 days. The upload jobs only download that artifact: what was checked is what is uploaded. Each upload also
carries signed attestations (PEP 740) that tie the files to this repository and this workflow; PyPI shows them
on each file's page.

## One-time set-up

Trusted Publishing means that PyPI accepts uploads from this repository's workflow without any password or API
token: nothing secret is stored in GitHub. PyPI and TestPyPI are separate sites with separate accounts.

1. **Accounts.** An account on [pypi.org](https://pypi.org/account/register/) and one on
   [test.pypi.org](https://test.pypi.org/account/register/), each with two-factor authentication and a verified
   e-mail address.
2. **Trusted publisher on PyPI.** Signed in to PyPI, open
   [Your account -> Publishing](https://pypi.org/manage/account/publishing/) and add a pending publisher under
   "GitHub":

   | Field | Value |
   |---|---|
   | PyPI Project Name | `improc-microscopy` |
   | Owner | `reillyperovich` |
   | Repository name | `ImProc` |
   | Workflow name | `publish.yml` |
   | Environment name | `pypi` |

   The first successful upload creates the project and turns the pending publisher into its trusted
   publisher.
3. **Trusted publisher on TestPyPI.** The same form at
   [test.pypi.org -> Publishing](https://test.pypi.org/manage/account/publishing/), with the environment name
   `testpypi`.
4. **GitHub environments.** In this repository, Settings -> Environments:
   * `pypi`: under "Deployment protection rules" tick **Required reviewers** and add the maintainer, so that no
     upload to PyPI starts before that person approves the waiting run; under "Deployment branches and tags"
     choose "Selected branches and tags" and add the branch `main` and the tag pattern `v*`.
   * `testpypi`: no rule is needed.

## Publishing a release

### A version that is already tagged (for example `v1.1.0`)

1. Actions -> "publish" -> "Run workflow", branch `main`, ref `v1.1.0`, index `testpypi`.
2. When the run is green, check the page <https://test.pypi.org/project/improc-microscopy/> and an installation
   from TestPyPI in a new environment (the dependencies come from PyPI):

   ```bat
   python -m venv tpi
   tpi\Scripts\python -m pip install --index-url https://test.pypi.org/simple/ --extra-index-url https://pypi.org/simple/ "improc-microscopy[all]==1.1.0"
   tpi\Scripts\python <clone>\tools\check_install.py --expect-version 1.1.0
   ```

3. Run the workflow again with ref `v1.1.0` and index `pypi`, and approve the waiting job "upload to PyPI"
   (the run page shows "Review deployments").

### A new version

1. Merge the release commit. It carries the version in `pyproject.toml`, `lmproc`, `lmproc.qc`, `emproc`, `improc`, CITATION.cff and
   CHANGELOG.md; in the links of README.md and `pyproject.toml`; in the commands and sentences of README.md, INSTALL.md and
   `pyproject.toml` that say which version to install or to cite; and at the head of the READMEs and handovers of the arms.
   `python -m unittest discover -s tests/tools -t .` fails where one of these places names another version (CHANGELOG.md is not tested).
2. Optional dry run: the workflow by hand with ref `main` and index `testpypi`. TestPyPI, like PyPI, accepts
   each version only once.
3. Create the tag `v<version>` and publish the GitHub release (not as a pre-release). Publishing the release
   starts `publish.yml`, which builds from the tag and then waits for the approval of the job "upload to PyPI".
4. Approve it when the job "build and check" is green.

### After an upload

* Compare the SHA-256 on PyPI ("Download files" -> "view hashes") with the run summary.
* `python -m pip install "improc-microscopy[all]==<version>"` in a new environment, then
  `tools/check_install.py --expect-version <version>`.
* PyPI never accepts a second upload of the same file name, even after a deletion. A mistake is corrected
  with a new version; a broken version can be "yanked" on PyPI, which hides it from new installations without
  deleting it.

## conda-forge

conda-forge builds its package from the source archive on PyPI, so a version reaches conda-forge only after
it is on PyPI.

* **First submission.** A recipe (`recipes/improc-microscopy/recipe.yaml`) goes to
  [conda-forge/staged-recipes](https://github.com/conda-forge/staged-recipes) as a pull request from a fork.
  After the conda-forge reviewers merge it, the feedstock `conda-forge/improc-microscopy-feedstock` is created
  with the recipe maintainers as its maintainers.
* **Later versions.** A few hours after a new version appears on PyPI, the conda-forge bot opens a pull request
  in the feedstock that updates the version and the SHA-256. A maintainer checks that the dependencies in the
  recipe still match `pyproject.toml` and merges it when the builds pass.
* **What the conda-forge package does not contain.** Bio-Formats is not on conda-forge (bioconda has older releases, in
  `bftools`, and a conda-forge package cannot depend on another channel). The conda-forge package therefore installs the
  core like `pip install improc-microscopy`; the extras and Java are installed alongside it, and
  `python -m lmproc.tools.get_bioformats` fetches Bio-Formats, as INSTALL.md shows. The pinned environment files remain the
  route for full functionality.
* **A new lowest version of Python.** `requires-python` in `pyproject.toml` is 3.12 after 1.4.2: the recipe must say so too.

Credit: Reilly J. Perovich, https://orcid.org/0009-0002-2767-9060
