"""Run every ```python block in docs/example.md, in order, in one namespace.

The example doubles as documentation and as a test, so it can't drift from the code.
"""

import re
from pathlib import Path
from typing import Any

import pytest

EXAMPLE = Path(__file__).parents[1] / "docs" / "example.md"
_BLOCK = re.compile(r"^```python\n(.*?)^```$", re.DOTALL | re.MULTILINE)


def test_example_has_code() -> None:
    assert len(_BLOCK.findall(EXAMPLE.read_text(encoding="utf-8"))) >= 10


def _anchor(heading: str) -> str:
    """GitHub's heading anchor: lowercase, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def test_example_links_point_at_headings() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    anchors = [_anchor(h) for h in re.findall(r"^#+ (.+)$", text, re.MULTILINE)]
    assert len(anchors) == len(set(anchors)), "duplicate headings make ambiguous anchors"
    links = re.findall(r"\]\(#([^)]+)\)", text)
    assert links
    assert sorted(set(links) - set(anchors)) == []


def test_example_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # the example writes payments.txt, customers.psv and batch.txt
    namespace: dict[str, Any] = {"__name__": "docs_example"}
    blocks = _BLOCK.findall(EXAMPLE.read_text(encoding="utf-8"))
    for number, block in enumerate(blocks, start=1):
        exec(compile(block, f"{EXAMPLE.name} block {number}", "exec"), namespace)
