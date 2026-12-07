"""Packaging rules from the design: no runtime dependencies and no extras (§1, §11)."""

import tomllib
from pathlib import Path

PYPROJECT = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8"))


def test_no_runtime_dependencies() -> None:
    assert PYPROJECT["project"]["dependencies"] == []


def test_no_extras() -> None:
    # Pydantic is a dev-only dependency, for the docs; punchcard has no adapter extra.
    assert "optional-dependencies" not in PYPROJECT["project"]
    assert any(dep.startswith("pydantic") for dep in PYPROJECT["dependency-groups"]["dev"])


def test_published_and_imported_names() -> None:
    assert PYPROJECT["project"]["name"] == "pypunchcard"
    assert PYPROJECT["tool"]["uv"]["build-backend"]["module-name"] == "punchcard"
