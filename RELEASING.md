# Releasing punchcard

The package is published on PyPI as **`pypunchcard`** and imported as
`punchcard`. The `punchcard` name on PyPI is held by another (quarantined)
project.

Releases go to PyPI from GitHub Actions ([`publish.yml`](.github/workflows/publish.yml))
using [Trusted Publishing](https://docs.pypi.org/trusted-publishers/), so no
API token is needed.

## One-time setup

1. Create the GitHub repository `croese/punchcard` and push `main` to it. The
   workflows, the PyPI publisher below, and the `[project.urls]` in
   `pyproject.toml` all assume that owner and name.
2. Create accounts on [pypi.org](https://pypi.org/account/register/) and
   [test.pypi.org](https://test.pypi.org/account/register/) if you don't have
   them. They are separate sites. Both require two-factor authentication.
3. On each site, go to **Account settings → Publishing → Add a new pending
   publisher → GitHub** and enter:

   | Field             | pypi.org      | test.pypi.org |
   | ----------------- | ------------- | ------------- |
   | PyPI project name | `pypunchcard` | `pypunchcard` |
   | Owner             | `croese`      | `croese`      |
   | Repository name   | `punchcard`   | `punchcard`   |
   | Workflow name     | `publish.yml` | `publish.yml` |
   | Environment name  | `pypi`        | `testpypi`    |

   A pending publisher does **not** reserve the name. The first successful
   upload does.
4. Optional: in the GitHub repo, open **Settings → Environments → pypi** and
   add yourself as a required reviewer. Each PyPI upload then waits for your
   approval. GitHub creates the environment the first time the workflow uses
   it, or you can create it ahead of time.

## Dry run on TestPyPI

1. On GitHub, open **Actions → Publish → Run workflow** and run it on `main`.
2. Install the result in a throwaway environment:

   ```sh
   uv run --isolated --no-project \
     --index https://test.pypi.org/simple/ --index-strategy unsafe-best-match \
     --with pypunchcard python -c "import punchcard; print(punchcard.__doc__)"
   ```

TestPyPI, like PyPI, never accepts the same version twice. To repeat the dry
run, bump the version first, for example with `uv version 0.0.2rc1`.

## Before the first release meant for people to try

Pending items. Remove each one once it's done.

- **Claim the name early.** `pyproject.toml` is at `0.0.1` for this. After
  the one-time setup, release `v0.0.1`, even before milestone 1, so nobody
  else takes `pypunchcard`.

- **Optional: request `punchcard` under PEP 541.** The bare name is held by a
  quarantined project with no files. A name request at
  [github.com/pypi/support](https://github.com/pypi/support) may free it,
  usually after weeks or months. If it's granted, publishing under both names
  is possible, but keep `pypunchcard` working for existing users.

- **Delete the placeholder test.** `tests/test_package.py` only exists so CI
  has something to run. Remove it once milestone 1 adds real tests.

- **Make README links absolute.** PyPI shows `README.md` as the package page
  (`readme = "README.md"` in `pyproject.toml`), but relative links only work
  on GitHub. On PyPI they break. The README has two today: the logo
  (`logo/punchcard-logo.svg`) and `docs/design.md`. Use
  `https://raw.githubusercontent.com/croese/punchcard/main/logo/punchcard-logo.svg`
  for the image and `https://github.com/croese/punchcard/blob/main/docs/design.md`
  for the link. Linking to a release tag (`/blob/v0.1.0/...`) instead of
  `main` keeps an old release's page matching that release.

- **Update the classifier.** Change `Development Status :: 1 - Planning` to
  `3 - Alpha` once milestone 1 ships.

## Making a release

1. Bump the version with `uv version --bump patch|minor|major` (this updates
   `pyproject.toml` and `uv.lock`), then commit and push.
2. On GitHub, create a release with the tag `v<version>`, for example `v0.1.0`.
3. Publishing the release runs the workflow. It checks that the tag matches the
   version, runs the tests, builds the package and uploads it to PyPI.
