"""Deterministic checks of a final answer: output checks and citation checks (design.md 5.11).

Ported from TAW's `outputChecks` (verifiable output) and `citation-validator.ts`.
Nothing here calls a model, runs code or evaluates a pattern from the task: the
output checks are exact substring, character count and JSON keys; a citation is
`path:start-end` (or `path#Lstart-Lend`, `path 第 start-end 行`) checked against
the workspace file and against what this task actually read.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CitationProblem = Literal[
    "missing_file", "out_of_range", "quote_mismatch", "not_read", "unread_file"
]
# Certainly wrong: worth one correction round. `not_read` may come from an earlier turn;
# `unread_file` cannot: no line of the file was shown and no earlier turn names it (9.70).
HARD_PROBLEMS = frozenset({"missing_file", "out_of_range", "quote_mismatch", "unread_file"})
MAX_CITATIONS = 50
MIN_QUOTE_CHARS = 4

_URL = re.compile(r"https?://\S+|www\.\S+")
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_NOT_PATH = r"\s`'\"()\[\]<>{}:：，,。；;|*、（）【】《》「」“”‘’！？!?"
_PATH = rf"(?P<path>[^{_NOT_PATH}]+\.(?P<ext>[A-Za-z][A-Za-z0-9]{{0,7}}))"
_SPAN = r"(?P<start>\d{1,7})(?:\s*[-–~至到]\s*L?(?P<end>\d{1,7}))?"
_SPAN2 = _SPAN.replace("start", "s2").replace("end", "e2")
_CITATION = re.compile(rf"{_PATH}(?:(?::|#L){_SPAN}|`?\s*第\s*{_SPAN2}\s*行)")
_QUOTE = re.compile(r"「([^」]{4,300})」|“([^”]{4,300})”|\"([^\"\n]{4,300})\"")


class OutputChecks(BaseModel):
    """What the final answer must satisfy; checked exactly, never by a model."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    contains: tuple[str, ...] = Field(default=(), max_length=10)
    min_chars: int | None = Field(default=None, ge=1, le=100_000)
    # Set: the answer must be one JSON object with at least these top-level keys.
    json_keys: tuple[str, ...] | None = Field(default=None, max_length=30)

    def describe(self) -> str:
        """One line for the model's task contract."""
        parts = [f"contain {json.dumps(text, ensure_ascii=False)}" for text in self.contains]
        if self.min_chars:
            parts.append(f"be at least {self.min_chars} characters")
        if self.json_keys is not None:
            parts.append(f"be one JSON object with keys {', '.join(self.json_keys) or '(any)'}")
        return "The final answer must " + "; ".join(parts) + "."


def check_output(answer: str, checks: OutputChecks) -> list[str]:
    """What the answer misses, in words the model and the person can act on."""
    failures = [
        f"does not contain {json.dumps(text, ensure_ascii=False)}"
        for text in checks.contains
        if text not in answer
    ]
    if checks.min_chars and len(answer.strip()) < checks.min_chars:
        failures.append(f"has {len(answer.strip())} characters, needs {checks.min_chars}")
    if checks.json_keys is not None:
        failures += _json_failures(answer, checks.json_keys)
    return failures


def _json_failures(answer: str, keys: tuple[str, ...]) -> list[str]:
    text = answer.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*\n(.*)\n```", text, re.DOTALL)
    try:
        value = json.loads(fenced.group(1) if fenced else text)
    except ValueError:
        return ["is not valid JSON"]
    if not isinstance(value, dict):
        return ["is JSON but not an object"]
    return [f"JSON object lacks key {json.dumps(k)}" for k in keys if k not in value]


@dataclass(frozen=True)
class Citation:
    path: str
    start: int
    end: int
    # Quoted text on the same line of the answer, which must appear in the cited lines.
    quotes: tuple[str, ...] = ()

    @property
    def label(self) -> str:
        return f"{self.path}:{self.start}" + (f"-{self.end}" if self.end != self.start else "")


def parse_citations(answer: str, extensions: frozenset[str]) -> list[Citation]:
    """Citations of workspace files in the answer, in order, without repeats.

    Only file types the workspace tools can read count, so host names and other
    dotted words are not mistaken for citations.
    """
    found: dict[tuple[str, int, int], Citation] = {}
    in_code = False
    for line in _URL.sub(" ", answer).splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        matches = [m for m in _CITATION.finditer(line) if f".{m['ext'].lower()}" in extensions]
        # A quote is tied to a citation only when the line has just that one. Strings inside
        # code (`...` or a fenced block) are code the answer shows or proposes, not quotes of
        # the file: in coding tasks they made correct answers fail (design.md 9.39).
        prose = "" if in_code else _CODE_SPAN.sub(" ", line)
        quotes = tuple(next(g for g in q.groups() if g) for q in _QUOTE.finditer(prose))
        for match in matches:
            start = int(match["start"] or match["s2"])
            end = int(match["end"] or match["e2"] or start)
            path = match["path"].removeprefix("./")
            tied = quotes if len(matches) == 1 else ()
            found.setdefault((path, start, end), Citation(path, start, end, tied))
    return list(found.values())[:MAX_CITATIONS]


@dataclass
class Seen:
    """Lines of each file this task was shown: path -> ranges (end None = to the end)."""

    ranges: dict[str, list[tuple[int, int | None]]] = field(default_factory=dict)

    def add(self, path: str, start: int, end: int | None) -> None:
        self.ranges.setdefault(path.removeprefix("./"), []).append((start, end))

    def covers(self, citation: Citation) -> bool:
        """Every cited line was shown: touching one line of a long range is not reading it."""
        upto = citation.start - 1  # the cited lines shown so far run to here
        for start, end in sorted(self.ranges.get(citation.path, []), key=lambda span: span[0]):
            if start > upto + 1:
                break
            if end is None:
                return True
            upto = max(upto, end)
            if upto >= citation.end:
                return True
        return upto >= citation.end


@dataclass(frozen=True)
class CitationResult:
    citation: Citation
    problem: CitationProblem | None = None
    detail: str = ""


def check_citations(
    citations: list[Citation], read_lines: Callable[[str], list[str] | None], seen: Seen
) -> list[CitationResult]:
    """Check each citation; `read_lines` returns a workspace file's lines, None if absent."""
    results = []
    for written in citations:
        citation, lines = _resolve(written, read_lines)
        if lines is None:
            results.append(
                CitationResult(citation, "missing_file", "no such file in the workspace")
            )
        elif citation.start < 1 or citation.end < citation.start or citation.end > len(lines):
            results.append(
                CitationResult(citation, "out_of_range", f"the file has {len(lines)} lines")
            )
        elif not _quotes_found(citation, lines):
            results.append(
                CitationResult(
                    citation,
                    "quote_mismatch",
                    "the quoted text is not in those lines" + _found_at(citation, lines),
                )
            )
        elif not seen.covers(citation):
            results.append(CitationResult(citation, "not_read", "this task did not read them"))
        else:
            results.append(CitationResult(citation))
    return results


def _resolve(
    citation: Citation, read_lines: Callable[[str], list[str] | None]
) -> tuple[Citation, list[str] | None]:
    """Chinese runs into a file name without a space ("见设计说明.md"): try dropping the
    leading non-ASCII characters one at a time until a workspace file matches."""
    path = citation.path
    for cut in range(len(path)):
        if cut and path[cut - 1].isascii():
            break
        lines = read_lines(path[cut:])
        if lines is not None:
            return replace(citation, path=path[cut:]), lines
    return citation, None


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _quotes_found(citation: Citation, lines: list[str]) -> bool:
    """Quoted text beside a citation must appear in the cited lines (whitespace ignored);
    with several quotes on the line, one is enough."""
    if not citation.quotes:
        return True
    cited = _squash("".join(lines[citation.start - 1 : citation.end]))
    return any(_squash(_unnumbered(quote)) in cited for quote in citation.quotes)


def _unnumbered(quote: str) -> str:
    """A quote copied from a read with its `number<TAB>` (design.md 9.40) still counts."""
    return re.sub(r"(?m)^\s*\d+\t", "", quote)


def _found_at(citation: Citation, lines: list[str]) -> str:
    """Where the quote really is, so the model can fix the lines without reading again:
    miscounted lines were the most common send-back in the code benchmark (design.md 9.40)."""
    for quote in citation.quotes:
        wanted = _squash(_unnumbered(quote))
        hits = [n for n, line in enumerate(lines, 1) if wanted and wanted in _squash(line)]
        if hits:
            shown = ", ".join(map(str, hits[:3])) + (" …" if len(hits) > 3 else "")
            return f" (it is on line {shown})"
    return " (no single line of the file has it)"


def never_opened(results: list[CitationResult], seen: Seen, earlier: str) -> list[CitationResult]:
    """`not_read` citations of a file this task showed no line of and no earlier turn of the
    conversation names: the model cannot have seen it, so the claim is made up (9.70)."""
    return [
        replace(r, problem="unread_file", detail="this task never opened this file")
        if r.problem == "not_read"
        and r.citation.path not in seen.ranges
        and r.citation.path not in earlier
        else r
        for r in results
    ]
