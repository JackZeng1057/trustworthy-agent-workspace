"""Read-only workspace access with root isolation (design.md 7)."""

from __future__ import annotations

import difflib
import os
from collections.abc import Iterator
from pathlib import Path

from taw.domain.tools import ToolFailure

TEXT_EXTENSIONS = frozenset(
    {
        ".md",
        ".txt",
        ".log",
        ".csv",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".py",
        ".ts",
        ".js",
        ".tsx",
        ".vue",
        ".html",
        ".css",
        ".sql",
        ".sh",
        ".ini",
        ".cfg",
        ".xml",
        ".rst",
    }
)
MAX_FILES = 2_000
WALK_FILES = 20_000  # one directory's listing: names only, so a large repository fits
COUNT_SAMPLE = 20
DIR_HIT_FILES = 20  # files shown for a directory search
DIR_HIT_LINES = 5  # line numbers shown per file there
SUGGESTIONS = 3  # paths offered for a file that is not there
SKIPPED_DIRS = frozenset({".git", "node_modules", ".venv", "__pycache__", "dist"})


class Workspace:
    """A directory the task may read; paths outside it are refused."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError(f"Workspace is not a directory: {self.root}")

    def resolve(self, relative_path: str) -> Path:
        """Resolve inside the root; symlinks that escape it are refused."""
        candidate = (self.root / relative_path).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise ToolFailure(f"Path is outside the workspace: {relative_path}")
        if candidate.is_dir():  # a cheap hint: the model meant a folder as a file
            raise ToolFailure(
                f"{relative_path} is a directory, not a file: list it with "
                "list_workspace_files or search it with count_lines"
            )
        if not candidate.is_file():
            raise ToolFailure(f"Not a file in the workspace: {relative_path}")
        return candidate

    def did_you_mean(self, relative_path: str) -> str:
        """Files the model may have meant by a path that is not there: the same file name
        elsewhere, else the closest paths. Run only after a failed read or count (it walks
        the workspace): a guessed path like tests/inheritance_regress/tests.py for
        tests/model_inheritance_regress/tests.py cost a call each time (design.md 9.42)."""
        wanted = relative_path.strip().lstrip("/").removeprefix("./")
        paths = [str(f["path"]) for f in self.files_under("")]
        name = wanted.rsplit("/", 1)[-1]
        same = [p for p in paths if p.rsplit("/", 1)[-1] == name]
        found = same if 0 < len(same) <= SUGGESTIONS else []
        found = found or difflib.get_close_matches(wanted, paths, n=SUGGESTIONS, cutoff=0.75)
        return f" Did you mean: {', '.join(found)}?" if found else ""

    def list_files(self, under: str = "", limit: int = MAX_FILES) -> list[dict[str, object]]:
        """Text files below `under` (the root by default), sorted, at most `limit`."""
        return [{"path": path, "bytes": stat.st_size} for path, stat in self._listed(under, limit)]

    def text_file_stats(self, limit: int = MAX_FILES) -> dict[str, tuple[int, int]]:
        """Every listed text file's (size, mtime_ns), from the walk itself: the search index
        compares these and opens only what changed, instead of checking each file again
        (about two thirds of a search on 1,442 files, 2026-12-02)."""
        return {path: (stat.st_size, stat.st_mtime_ns) for path, stat in self._listed("", limit)}

    def _listed(self, under: str, limit: int) -> list[tuple[str, os.stat_result]]:
        files: list[tuple[str, os.stat_result]] = []
        base = (self.root / under).resolve()
        if base != self.root and self.root not in base.parents:
            return files
        if any(part in SKIPPED_DIRS for part in base.relative_to(self.root).parts):
            return files
        for entry in _walk_sorted(base):
            path = Path(entry.path)
            if path.suffix.lower() not in TEXT_EXTENSIONS or not entry.is_file():
                continue
            # Only a symlink can lead out: folders reached here are real, below a resolved base.
            if entry.is_symlink() and self.root not in path.resolve().parents:
                continue
            files.append((str(path.relative_to(self.root)), entry.stat()))  # follows a symlink
            if len(files) >= limit:
                break
        return files

    def _text_lines(self, relative_path: str) -> list[str]:
        path = self.resolve(relative_path)
        if path.suffix.lower() not in TEXT_EXTENSIONS:
            raise ToolFailure(f"Not a supported text file: {relative_path}")
        return path.read_text(encoding="utf-8", errors="replace").splitlines()

    def lines(self, relative_path: str) -> list[str]:
        """Every line of a text file in the workspace (for checking citations)."""
        return self._text_lines(relative_path)

    def count_lines(self, relative_path: str, needle: str, ignore_case: bool) -> dict[str, object]:
        """Lines containing `needle` as a literal substring: an exact count, not a reading."""
        lines = self._text_lines(relative_path)
        wanted = needle.casefold() if ignore_case else needle
        numbers = [
            number
            for number, line in enumerate(lines, start=1)
            if wanted in (line.casefold() if ignore_case else line)
        ]
        return {
            "path": relative_path,
            "contains": needle,
            "ignore_case": ignore_case,
            "matching_lines": len(numbers),
            "total_lines": len(lines),
            "first_line_numbers": numbers[:COUNT_SAMPLE],
            "last_line_number": numbers[-1] if numbers else None,
            "samples": [lines[n - 1][:200] for n in numbers[:3]],
        }

    def is_dir(self, relative_path: str) -> bool:
        try:
            return (self.root / self.relative_dir(relative_path)).is_dir()
        except ToolFailure:
            return False

    def relative_dir(self, directory: str) -> str:
        """`directory` (relative or absolute) as a path relative to the root; "" for the root."""
        candidate = (self.root / directory.strip()).resolve()
        outside = candidate != self.root and self.root not in candidate.parents
        if outside and directory.strip().startswith("/"):  # "/tests" meant from the root
            candidate = (self.root / directory.strip().lstrip("/")).resolve()
            outside = candidate != self.root and self.root not in candidate.parents
        if outside:
            raise ToolFailure(f"Path is outside the workspace: {directory}")
        relative = candidate.relative_to(self.root).as_posix()
        return "" if relative == "." else relative

    def files_under(self, directory: str) -> list[dict[str, object]]:
        """The text files below `directory` ("" or "." for all of them), walked there itself:
        filtering `list_files` lost every file past its first 2,000, all of django's
        `tests/` on SWE-bench (design.md 9.40). At most WALK_FILES of them."""
        return self.list_files(self.relative_dir(directory), WALK_FILES)

    def count_under(self, directory: str, needle: str, ignore_case: bool) -> dict[str, object]:
        """`count_lines` over every text file below a directory: a literal grep (design.md 9.40).

        On SWE-bench the model kept calling `count_lines` on directories, which failed."""
        wanted = needle.casefold() if ignore_case else needle
        hits: list[dict[str, object]] = []
        files = self.files_under(directory)
        for item in files:
            lines = self._text_lines(str(item["path"]))
            numbers = [
                n
                for n, line in enumerate(lines, start=1)
                if wanted in (line.casefold() if ignore_case else line)
            ]
            if numbers:
                hits.append(
                    {
                        "path": item["path"],
                        "matching_lines": len(numbers),
                        "line_numbers": numbers[:DIR_HIT_LINES],
                        "first": lines[numbers[0] - 1].strip()[:160],
                    }
                )
        shown = hits[:DIR_HIT_FILES]
        result: dict[str, object] = {
            "path": directory,
            "contains": needle,
            "ignore_case": ignore_case,
            "matching_lines": sum(int(str(h["matching_lines"])) for h in hits),
            "matching_files": len(hits),
            "files": shown,
        }
        if len(files) >= WALK_FILES:  # a partial count must not read as the whole one
            result["note"] = f"Only the first {WALK_FILES} files were searched; give a deeper path."
        return result

    def read_lines(self, relative_path: str, start: int, end: int | None) -> dict[str, object]:
        """Lines `start`..`end` (1-based, inclusive) plus the file's total line count."""
        lines = self._text_lines(relative_path)
        last = len(lines) if end is None else min(end, len(lines))
        if start < 1 or last < start - 1:
            raise ToolFailure(f"Invalid line range {start}-{end} for {len(lines)} lines")
        return {
            "path": relative_path,
            "start_line": start,
            "end_line": last,
            "total_lines": len(lines),
            "content": "\n".join(
                f"{n}\t{line}" for n, line in enumerate(lines[start - 1 : last], start)
            ),
        }


def _walk_sorted(base: Path) -> Iterator[os.DirEntry[str]]:
    """Every entry below `base` in `sorted(base.rglob("*"))` order (by exact name, so in
    the same order on Windows, whose paths sort ignoring case), without walking into
    SKIPPED_DIRS or symlinked folders, and lazily, so a caller that stops at its limit
    stops the walk. Listing all of django's .git first cost 0.36 s a search (design.md 9.52)."""
    stack: list[Iterator[os.DirEntry[str]]] = [_entries(base)]
    while stack:
        entry = next(stack[-1], None)
        if entry is None:
            stack.pop()
            continue
        if entry.name in SKIPPED_DIRS:
            continue
        yield entry
        if entry.is_dir(follow_symlinks=False):
            stack.append(_entries(Path(entry.path)))


def _entries(directory: Path) -> Iterator[os.DirEntry[str]]:
    try:
        with os.scandir(directory) as found:
            entries = sorted(found, key=lambda e: e.name)
    except OSError:  # unreadable or gone: rglob skipped it too
        return iter(())
    return iter(entries)
