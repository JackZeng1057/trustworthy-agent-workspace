"""The workspace listing (design.md 9.52): the same files, in the same order, as the
old `sorted(rglob)` walk, without walking skipped or symlinked folders."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from taw.adapters.workspace import SKIPPED_DIRS, TEXT_EXTENSIONS, Workspace


def _reference(ws: Workspace, under: str = "", limit: int = 2_000) -> list[dict[str, object]]:
    """The listing before 9.52, kept here as the definition of the right answer."""
    files: list[dict[str, object]] = []
    base = (ws.root / under).resolve()
    if base != ws.root and ws.root not in base.parents:
        return files
    # By exact name, as macOS and Linux sort paths: Windows paths compare ignoring case.
    for path in sorted(base.rglob("*"), key=lambda found: found.parts):
        if any(part in SKIPPED_DIRS for part in path.relative_to(ws.root).parts):
            continue
        if not path.is_file() or path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        if ws.root not in path.resolve().parents:
            continue
        files.append({"path": str(path.relative_to(ws.root)), "bytes": path.stat().st_size})
        if len(files) >= limit:
            break
    return files


def _link(path: Path, target: Path, folder: bool = False) -> None:
    """A symbolic link, where this system lets the test make one: Windows asks for
    Developer Mode or an administrator, so there the tree is built without them."""
    try:
        path.symlink_to(target, target_is_directory=folder)
    except OSError:
        if sys.platform != "win32":
            raise


@pytest.fixture
def tree(tmp_path: Path) -> Workspace:
    root, outside = tmp_path / "ws", tmp_path / "outside"
    names = [
        "a.py",
        "a/x.py",
        "a/b/y.md",
        "a-b/z.txt",
        "A/up.py",
        "a.py.bak",
        "b/.hidden.md",
        "node_modules/m.js",
        "pkg/node_modules/deep.js",
        ".git/config.toml",
        "dist/out.js",
        "src/dist/inner.js",
        "src/__pycache__/c.py",
        "src/main.py",
        "img.png",
        "~tilde.md",
        "_u.py",
        "9.txt",
        "中文/说明.md",
        "space dir/f.py",
    ]
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name, encoding="utf-8")
    (outside / "secret.py").parent.mkdir(parents=True)
    (outside / "secret.py").write_text("x")
    _link(root / "escape.py", outside / "secret.py")
    _link(root / "linked", outside, folder=True)
    _link(root / "inside.py", root / "a.py")
    _link(root / "loop", root, folder=True)
    _link(root / "alias", root / "a", folder=True)
    return Workspace(root)


@pytest.mark.parametrize("under", ["", "a", "src", "node_modules", "pkg", "missing", "../"])
def test_the_listing_matches_the_old_walk(tree: Workspace, under: str) -> None:
    assert tree.list_files(under) == _reference(tree, under)


@pytest.mark.parametrize("limit", [1, 3, 7])
def test_the_limit_cuts_at_the_same_file(tree: Workspace, limit: int) -> None:
    assert tree.list_files("", limit) == _reference(tree, "", limit)


def test_skipped_and_escaping_paths_stay_out(tree: Workspace) -> None:
    paths = {Path(str(f["path"])).as_posix() for f in tree.list_files()}
    assert "src/main.py" in paths
    assert "inside.py" in paths or not (tree.root / "inside.py").exists()
    assert not any(p.startswith(("node_modules", ".git", "dist", "linked", "loop")) for p in paths)
    assert "escape.py" not in paths and "pkg/node_modules/deep.js" not in paths


def test_this_repository_lists_as_before() -> None:
    ws = Workspace(Path(__file__).resolve().parents[1])
    assert ws.list_files() == _reference(ws)
