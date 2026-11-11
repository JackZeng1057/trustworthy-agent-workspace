"""Read-only workspace access with root isolation (agent.md 7)."""

from __future__ import annotations

from pathlib import Path

from taw_py.domain.tools import ToolFailure

TEXT_EXTENSIONS = frozenset(
    {".md", ".txt", ".log", ".csv", ".json", ".yaml", ".yml", ".toml", ".py", ".ts", ".js",
     ".tsx", ".vue", ".html", ".css", ".sql", ".sh", ".ini", ".cfg", ".xml", ".rst"}
)  # fmt: skip
MAX_FILES = 2_000
COUNT_SAMPLE = 20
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
        if not candidate.is_file():
            raise ToolFailure(f"Not a file in the workspace: {relative_path}")
        return candidate

    def list_files(self) -> list[dict[str, object]]:
        files: list[dict[str, object]] = []
        for path in sorted(self.root.rglob("*")):
            if any(part in SKIPPED_DIRS for part in path.relative_to(self.root).parts):
                continue
            if not path.is_file() or path.suffix.lower() not in TEXT_EXTENSIONS:
                continue
            resolved = path.resolve()
            if self.root not in resolved.parents:
                continue
            files.append({"path": str(path.relative_to(self.root)), "bytes": path.stat().st_size})
            if len(files) >= MAX_FILES:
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
            "content": "\n".join(lines[start - 1 : last]),
        }
