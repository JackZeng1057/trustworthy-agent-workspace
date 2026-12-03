"""Exact sums and counts over a CSV/TSV file, like `count_lines` for text (design.md 9.39).

Adding up hundreds of rows in its head made the model think for thousands of tokens and
sometimes miss (the M11 `sum` task: 8,000 output tokens). The tool does the arithmetic;
the model only says which column and which rows. Offered only when the workspace has a
table file, so other tasks do not carry its definition.
"""

from __future__ import annotations

import csv
import io
import statistics
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from taw.domain.tools import ToolFailure, ToolManifest
from taw.tools.catalog import RegisteredTool, ToolCatalog, ToolContext

AGGREGATE_TABLE = "aggregate_table"
TABLE_SUFFIXES = (".csv", ".tsv")
SAMPLE = 20
_DESCRIPTION = (
    "Exactly sum, count, average, min or max a column of a CSV/TSV file over the rows whose "
    "columns equal given values. Prefer it to adding up rows by reading."
)


class AggregateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, description="Relative to the workspace root")
    op: Literal["sum", "count", "mean", "min", "max"]
    column: str = Field(default="", description="Numeric column; not needed for count")
    where: dict[str, str] = Field(
        default={}, description="column -> exact cell value; all must match"
    )


def _number(cell: str) -> float | None:
    text = cell.strip().replace(",", "").replace("_", "")
    try:
        return float(text)
    except ValueError:
        return None


def aggregate(text: str, path: str, args: AggregateInput) -> dict[str, Any]:
    dialect = "excel-tab" if path.lower().endswith(".tsv") else "excel"
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        raise ToolFailure(f"{path} is empty")
    header = [name.strip() for name in rows[0]]
    unknown = [c for c in (*args.where, *([args.column] if args.column else [])) if c not in header]
    if unknown:
        raise ToolFailure(f"Unknown column(s) {unknown}; the columns are {header}")
    if args.op != "count" and not args.column:
        raise ToolFailure(f"op {args.op} needs a column")
    keys = [(header.index(c), v.strip()) for c, v in args.where.items()]
    at = header.index(args.column) if args.column else -1
    matched: list[int] = []  # file line numbers (the header is line 1)
    values: list[float] = []
    skipped = 0
    for number, row in enumerate(rows[1:], start=2):
        if not all(i < len(row) and row[i].strip() == v for i, v in keys):
            continue
        matched.append(number)
        if args.column:
            value = _number(row[at]) if at < len(row) else None
            if value is None:
                skipped += 1
            else:
                values.append(value)
    return {
        "path": path,
        "op": args.op,
        "column": args.column,
        "where": args.where,
        "value": _apply(args.op, values, len(matched)),
        "matching_rows": len(matched),
        "non_numeric_skipped": skipped,
        "total_rows": len(rows) - 1,
        "first_line_numbers": matched[:SAMPLE],
        "last_line_number": matched[-1] if matched else None,
    }


def _apply(op: str, values: list[float], count: int) -> float | int | None:
    if op == "count":
        return count
    if not values:
        return None
    pick: dict[str, Callable[[list[float]], float]] = {
        "sum": sum,
        "mean": statistics.fmean,
        "min": min,
        "max": max,
    }
    result = pick[op](values)
    return int(result) if float(result).is_integer() else round(result, 6)


def _handle(args: AggregateInput, context: ToolContext) -> Any:
    if context.workspace is None:
        raise ToolFailure("This task has no workspace")
    if not args.path.lower().endswith(TABLE_SUFFIXES):
        raise ToolFailure("aggregate_table reads .csv and .tsv files")
    text = "\n".join(context.workspace.lines(args.path))
    return aggregate(text, args.path, args)


def has_tables(files: list[dict[str, object]]) -> bool:
    return any(str(f["path"]).lower().endswith(TABLE_SUFFIXES) for f in files)


def register_table_tool(catalog: ToolCatalog) -> None:
    manifest = ToolManifest(name=AGGREGATE_TABLE, description=_DESCRIPTION)
    catalog.register(RegisteredTool(manifest, AggregateInput, _handle))
