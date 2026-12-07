"""The documentation is tested: its code runs, its links resolve, the reference is complete.

Every ```python block of README.md, docs/example.md and docs/reference.md runs, in
order, in one namespace per file, so the docs can't drift from the code.
"""

import dataclasses
import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from punchcard import Delimited, Field, Fixed, FormatError, MultiRecord, RawLine, Record

ROOT = Path(__file__).parents[1]
README = ROOT / "README.md"
EXAMPLE = ROOT / "docs" / "example.md"
REFERENCE = ROOT / "docs" / "reference.md"
DOCS = [README, EXAMPLE, REFERENCE]

# A README link to the repo on GitHub, which PyPI can show (relative links break there).
_GITHUB = re.compile(
    r"https://(?:github\.com/croese/punchcard/blob|raw\.githubusercontent\.com/croese/punchcard)"
    r"/main/([^)#\"\s]+)(?:#([^)\"\s]+))?"
)


def blocks(path: Path, language: str = "python") -> list[str]:
    pattern = re.compile(rf"^```{language}\n(.*?)^```$", re.DOTALL | re.MULTILINE)
    return pattern.findall(path.read_text(encoding="utf-8"))


# -- the code runs ---------------------------------------------------------------------


def run(path: Path) -> dict[str, Any]:
    namespace: dict[str, Any] = {"__name__": f"docs_{path.stem}"}
    for number, block in enumerate(blocks(path), start=1):
        exec(compile(block, f"{path.name} block {number}", "exec"), namespace)
    return namespace


def test_example_has_code() -> None:
    assert len(blocks(EXAMPLE)) >= 10


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_docs_run(path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)  # the examples write files such as payments.txt
    run(path)


def test_readme_shows_the_file_its_code_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    run(README)
    [shown] = blocks(README, "text")
    assert (tmp_path / "payroll.ach").read_text(encoding="utf-8") == shown
    assert {len(line) for line in shown.splitlines()} == {94}


# -- links resolve ---------------------------------------------------------------------


def _anchor(heading: str) -> str:
    """GitHub's heading anchor: lowercase, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def without_code_blocks(text: str) -> str:
    return re.sub(r"^```.*?^```$", "", text, flags=re.S | re.M)


def prose(path: Path) -> str:
    """The file's text without code, where ``](`` isn't a link."""
    text = without_code_blocks(path.read_text(encoding="utf-8"))
    return re.sub(r"`[^`\n]*`", "", text)


def anchors(path: Path) -> list[str]:
    text = without_code_blocks(path.read_text(encoding="utf-8"))
    return [_anchor(h) for h in re.findall(r"^#+ (.+)$", text, re.MULTILINE)]


@pytest.mark.parametrize("path", DOCS, ids=lambda p: p.name)
def test_headings_are_unique(path: Path) -> None:
    found = anchors(path)
    assert len(found) == len(set(found)), "duplicate headings make ambiguous anchors"


@pytest.mark.parametrize("path", [EXAMPLE, REFERENCE], ids=lambda p: p.name)
def test_links_point_at_files_and_headings(path: Path) -> None:
    links = re.findall(r"\]\(([^)]+)\)", prose(path))
    assert links
    for link in links:
        target, _, anchor = link.partition("#")
        assert "://" not in target, f"{link}: link within the repo with a relative path"
        file = path.parent / target if target else path
        assert file.is_file(), f"{link}: no such file"
        if anchor:
            assert anchor in anchors(file), f"{link}: no such heading"


def test_readme_links_are_absolute_and_resolve() -> None:
    # PyPI shows the README as the package page, where relative links don't work.
    text = prose(README)
    assert not re.findall(r"\]\((?!https://)([^)]+)\)", text)
    assert not re.findall(r'src="(?!https://)', text)
    found = _GITHUB.findall(text)
    assert len(found) >= 4  # the logo and three documents
    for target, anchor in found:
        assert (ROOT / target).is_file(), f"{target}: no such file"
        if anchor:
            assert anchor in anchors(ROOT / target), f"{target}#{anchor}: no such heading"


# -- the reference lists every option --------------------------------------------------


def sections(path: Path) -> dict[str, str]:
    """``## Heading`` -> its text, up to the next ``##`` heading."""
    parts = re.split(r"^## (.+)$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def parameters(func: Callable[..., Any]) -> list[str]:
    return [name for name in inspect.signature(func).parameters if name not in ("self", "cls")]


def names(cls: type) -> list[str]:
    return [f.name for f in dataclasses.fields(cls)]


_ERROR_ATTRIBUTES = ["reason", "line_no", "field", "columns", "column_index", "raw"]

DOCUMENTED: dict[str, list[str]] = {
    "Records": [*parameters(Record.parse), "schema_of", "record_type", "layout", "gaps()"],
    "Field options": names(Field),
    "Fixed layout": names(Fixed),
    "Delimited layout": names(Delimited),
    "Reading": [*parameters(Record.read), "errors", "records", "close()"],
    "Writing": parameters(Record.write),
    "MultiRecord": [
        *parameters(MultiRecord.__init__),
        *parameters(MultiRecord.read),
        *parameters(MultiRecord.write),
        *names(RawLine),
    ],
    "Errors": [*_ERROR_ATTRIBUTES, "record_type", *parameters(FormatError.with_context)],
}


@pytest.mark.parametrize("section", DOCUMENTED)
def test_reference_lists_every_option(section: str) -> None:
    text = sections(REFERENCE)[section]
    # Named in code: `name` itself, or inside a signature such as `read(source, *, ...)`.
    code = " ".join(re.findall(r"`([^`\n]+)`", without_code_blocks(text)))
    missing = [n for n in DOCUMENTED[section] if not re.search(rf"(?<![\w.]){re.escape(n)}", code)]
    assert missing == []


def test_reference_covers_every_signed_style() -> None:
    from punchcard.converters import SIGNED

    text = sections(REFERENCE)["Field options"]
    assert [style for style in SIGNED if f'`"{style}"`' not in text] == []
