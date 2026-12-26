# Contributing

## Development setup

```bash
uv sync            # install runtime + dev dependencies into .venv
uv run pytest      # run the test suite
```

Please make sure tests pass and add tests for any behaviour change.

## Publishing to PyPI

Releases are published with [uv](https://docs.astral.sh/uv/) and, preferably,
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/) (OIDC), so no
long-lived API tokens are stored anywhere.

### One-time setup

1. Create accounts on [PyPI](https://pypi.org) and [TestPyPI](https://test.pypi.org), and enable 2FA on both.
2. Register the project as a **pending publisher** on each site
   (_Account settings → Publishing → Add a new pending publisher_):
   - PyPI project name: `sgqrgen`
   - Owner / repository: `jakelime` / `sgqr-generator`
   - Workflow name: `publish.yml`
   - Environment name: `pypi` (use `testpypi` on TestPyPI)
3. In GitHub, create the environments `pypi` and `testpypi`
   (_Settings → Environments_). Add a required reviewer to `pypi` so a human
   approves every real release.
4. Add the workflow from [Automated release](#automated-release-recommended) at `.github/workflows/publish.yml`.

### Release checklist

1. **Pick a version** following [Semantic Versioning](https://semver.org/)
   (`MAJOR.MINOR.PATCH`). Breaking API changes bump `MAJOR` (or `MINOR` while `0.x`).
   PyPI never allows re-uploading a version, even after deletion.
2. **Bump the version** in `pyproject.toml`:

   ```bash
   uv version --bump patch     # or minor / major, or: uv version 0.3.0
   ```

3. **Update docs** (`README.md`, and a changelog entry if you keep one).
4. **Verify locally**:

   ```bash
   uv sync
   uv run pytest
   rm -rf dist/
   uv build                    # creates sdist + wheel in dist/
   uvx twine check dist/*      # validates metadata and README rendering
   ```

5. **Commit and merge** the version bump to `main` via pull request.
6. **Tag and push** (the tag must match the version):

   ```bash
   VERSION='0.3.0'
   git switch main && git pull
   git tag -a $VERSION -m "Release $VERSION"
   git push origin $VERSION
   ```

7. **Create a GitHub Release** from the tag. This triggers the publish workflow.
8. **Verify**: install from PyPI in a clean environment.

   ```bash
   uv run --no-project --with sgqrgen==0.3.0 python -c "import sgqrgen; print(sgqrgen)"
   ```

### Automated release (recommended)

`.github/workflows/publish.yml`:

```yaml
name: Publish

on:
  release:
    types: [published]

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync
      - run: uv run pytest
      - run: uv build
      - uses: actions/upload-artifact@v4
        with:
          name: dist
          path: dist/

  publish-testpypi:
    needs: build
    runs-on: ubuntu-latest
    environment: testpypi
    permissions:
      id-token: write # required for Trusted Publishing
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: dist
          path: dist/
      - uses: astral-sh/setup-uv@v5
      - run: uv publish --publish-url https://test.pypi.org/legacy/ --trusted-publishing always

  publish-pypi:
    needs: publish-testpypi
    runs-on: ubuntu-latest
    environment: pypi # protected: requires manual approval
    permissions:
      id-token: write
    steps:
      - uses: actions/download-artifact@v4
        with:
          name: dist
          path: dist/
      - uses: astral-sh/setup-uv@v5
      - run: uv publish --trusted-publishing always
```

Tests run before building, the artifact is built once and the same files go to
TestPyPI and then PyPI, and the PyPI job waits for approval.

### Manual release (fallback)

Only use this if automation is unavailable. Use a **project-scoped API token**
(PyPI → _Account settings → API tokens_), never your password, and never commit it.

```bash
# Dry run against TestPyPI first
export TEST_PYPI_TOKEN="your-token-here"

uv publish --publish-url https://test.pypi.org/legacy/ --token "$TEST_PYPI_TOKEN"

# Real release
uv publish --token "$PYPI_TOKEN"
```

Check the TestPyPI upload installs correctly:

```bash
uv run --no-project --index https://test.pypi.org/simple/ \
  --extra-index-url https://pypi.org/simple/ \
  --with sgqrgen python -c "import sgqrgen"
```

### Best practices

- Never publish from a dirty working tree; always build from a tagged commit.
- Always `rm -rf dist/` before building so stale artifacts are not uploaded.
- Test on TestPyPI before PyPI; versions cannot be reused.
- Prefer Trusted Publishing over tokens; if you use tokens, scope them to the project and rotate them.
- Mistake in a release? **Yank** it on PyPI and publish a new patch version rather than trying to replace files.
- Keep `[project.urls]` and classifiers (e.g. supported Python versions) in `pyproject.toml` accurate.
