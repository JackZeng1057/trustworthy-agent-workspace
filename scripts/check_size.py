"""Code size gate (design.md 8.2): files <= 300 lines, functions <= 50 lines.

Python is checked for both; the web page's TypeScript and Vue sources (`web/src`,
design.md 5.24) for file length. Stylesheets and the built bundle in
src/taw/web/static/ are exempt, as the project rules allow for generated code.

Exceptions must be listed in ALLOWED with the reason, and can only go down.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

MAX_FILE_LINES = 300
MAX_FUNCTION_LINES = 50
ROOTS = ("src", "scripts")
ALLOWED: dict[str, tuple[int, str]] = {}


def check(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    problems: list[str] = []
    lines = source.count("\n")
    limit = ALLOWED.get(path.as_posix(), (MAX_FILE_LINES, ""))[0]
    if lines > limit:
        problems.append(f"{path}: {lines} lines (limit {limit})")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            length = (node.end_lineno or node.lineno) - node.lineno + 1
            if length > MAX_FUNCTION_LINES:
                problems.append(
                    f"{path}:{node.lineno} {node.name}() is {length} lines "
                    f"(limit {MAX_FUNCTION_LINES})"
                )
    return problems


def check_length(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").count("\n")
    return [f"{path}: {lines} lines (limit {MAX_FILE_LINES})"] if lines > MAX_FILE_LINES else []


def main() -> int:
    problems = [
        problem
        for root in ROOTS
        for path in sorted(Path(root).rglob("*.py"))
        for problem in check(path)
    ]
    for pattern in ("*.ts", "*.vue"):
        for path in sorted(Path("web/src").rglob(pattern)):
            problems += check_length(path)
    for problem in problems:
        print(problem)
    print(f"size check: {'FAILED' if problems else 'ok'} ({len(problems)} problems)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
