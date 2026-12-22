# Dependency management

How pdf2wiki selects, obtains, tracks, and updates its third-party dependencies.

## Selection

Dependencies are kept deliberately minimal. pdf2wiki has only two runtime dependencies —
[`pymupdf`](https://pypi.org/project/PyMuPDF/) (PDF parsing) and [`requests`](https://pypi.org/project/requests/)
(the mineru.net cloud API) — and prefers the Python standard library wherever practical. A new dependency is
added only when it removes materially more complexity than it introduces, is actively maintained, and carries
an OSI-approved license compatible with the project's AGPL-3.0-or-later. MinerU, the conversion engine, is
driven as an external subprocess rather than imported, so it is not a Python dependency.

## Obtaining and pinning

Runtime dependencies are declared in [`pyproject.toml`](../../pyproject.toml) under `[project].dependencies`
with conservative version ranges (for example `pymupdf>=1.24,<2`). They are resolved and installed from
[PyPI](https://pypi.org) by `uv` (or `pip`). A user who installs pdf2wiki gets compatible versions from these
ranges. The lower limit of a range is a version with no known vulnerability.

The committed `uv.lock` pins the exact version and the hash of every package for development, CI and the
release build. It has no effect on a user. CI sets `UV_LOCKED`, so it stops when the lock file does not
agree with `pyproject.toml`. After you change a dependency, run `uv lock` and commit the result. Do the same
after you change the version of pdf2wiki, because the lock file records it too.

The build backend (`hatchling`) is in the `build` group, so `uv.lock` pins it too. `scripts/build-dist`
builds with these pins and refuses a file with another hash. CI and the release workflow both use it. Thus a
new version of the backend cannot get into a release without a commit in this repository.

## Tracking and updating

- **[Dependabot](../../.github/dependabot.yml)** updates `pyproject.toml` and `uv.lock` with pull requests, raises
  **security alerts**, and — with automated security fixes enabled — opens fix PRs when a dependency has a known
  vulnerability.
- **GitHub Actions** used in CI are **pinned to commit SHAs** and bumped by Dependabot.
- **[OpenSSF Scorecard](../../.github/workflows/scorecard.yml)** continuously scores the project's supply-chain
  posture.
- **License compliance** is enforced in CI with `reuse lint` ([REUSE](https://reuse.software/) 3.3), so a file
  or dependency with an incompatible license is caught.

Every dependency change flows through the normal review path: a pull request that must pass CI (tests on
Python 3.11–3.13, ruff, mypy, reuse lint) before it can be merged.
