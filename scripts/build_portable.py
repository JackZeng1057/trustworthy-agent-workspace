"""Build a portable TAW: one zip with its own Python inside, for people who have none.

    uv run python scripts/build_portable.py   # -> build/portable/taw-<version>-<os>.zip

Unzip it anywhere and run `taw/taw` (the terminal) or `taw/taw serve` (the web page).
The zip holds a standalone CPython from uv, the versions pinned in uv.lock and TAW
itself, with the `all` extra. It is built for the machine it runs on: macOS and
Linux here; another platform needs its own run on that platform.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "portable"
PYTHON = "3.13"
UV = os.environ.get("UV", "uv")
RELEASES = "https://github.com/astral-sh/python-build-standalone/releases/download/{tag}/{file}"
UV_NAMES = {
    "macos": ("macos", "none"),
    "linux": ("linux", "gnu"),
    "arm64": "aarch64",
    "x64": "x86_64",
}
# Parts of the standard library TAW never uses: the GUI toolkit, its demos and tests.
PRUNE = ("idlelib", "tkinter", "turtledemo", "test", "ensurepip", "lib2to3")

LAUNCHER = """#!/bin/sh
# Starts TAW with the Python in this folder. Works from a link on PATH too.
here=$(dirname "$(realpath "$0")")
exec "$here/python/bin/python3" -I -c \\
  'import sys; from taw.cli import main; sys.exit(main())' "$@"
"""

README = """TAW {version} for {platform}, with its own Python: nothing else to install.

  ./taw                 the terminal chat (run it inside your project folder)
  ./taw serve           the web page, then open http://127.0.0.1:8000
  ./taw provider add    connect a model first

To run `taw` from anywhere, link it onto your PATH:

  ln -s "$PWD/taw" /usr/local/bin/taw

{gatekeeper}Guide and source: https://github.com/JackZeng1057/trustworthy-agent-workspace
"""

GATEKEEPER = """macOS: this build is not signed by Apple. If macOS says it "cannot be
verified", allow it once (this only clears the download mark on this folder):

  xattr -dr com.apple.quarantine .

"""


def run(*command: str | Path) -> str:
    print("+", " ".join(str(part) for part in command), flush=True)
    done = subprocess.run(  # noqa: S603  (fixed tools, paths this script made)
        command, check=True, capture_output=True, text=True, cwd=ROOT
    )
    return done.stdout.strip()


def platform_name() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}.get(platform.system())
    if system is None:
        sys.exit(f"build_portable: {platform.system()} is not supported yet")
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "AMD64": "x64"}
    return f"{system}-{machine.get(platform.machine(), platform.machine())}"


def version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def python_url(name: str) -> str:
    """The standalone CPython uv would pick for this machine (python-build-standalone)."""
    system, machine = name.split("-")
    os_name, libc = UV_NAMES[system]
    found = json.loads(run(UV, "python", "list", PYTHON, "--only-downloads", "--show-urls",
                           "--output-format", "json"))  # fmt: skip
    for entry in found:
        if entry["key"] == f"cpython-{entry['version']}-{os_name}-{UV_NAMES[machine]}-{libc}":
            return str(entry["url"])
    sys.exit(f"build_portable: uv offers no CPython {PYTHON} for {name}")


def fetch(url: str) -> bytes:
    print("+ fetch", url, flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "taw-build-portable"})  # noqa: S310
    with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310  (https, fixed host)
        return bytes(response.read())


def copy_python(target: Path, work: Path, name: str) -> Path:
    """Unpack upstream's archive as it is, checked against upstream's own checksums.

    Not `uv python install`: that writes the build folder's path into the copy.
    """
    url = python_url(name)
    filename = urllib.parse.unquote(url.rsplit("/", 1)[1])
    tag = url.rsplit("/", 2)[1]
    archive = fetch(RELEASES.format(tag=tag, file=urllib.parse.quote(filename)))
    listed = fetch(RELEASES.format(tag=tag, file="SHA256SUMS")).decode().splitlines()
    sums = dict(line.split()[::-1] for line in listed)
    if hashlib.sha256(archive).hexdigest() != sums.get(filename):
        sys.exit(f"build_portable: checksum mismatch for {filename}")
    saved = work / filename
    saved.write_bytes(archive)
    with tarfile.open(saved) as tar:
        tar.extractall(work, filter="data")  # unpacks into work/python
    (work / "python").rename(target)
    for marker in target.glob("lib/python*/EXTERNALLY-MANAGED"):
        marker.unlink()
    return target / "bin" / "python3"


def committed_source(work: Path) -> Path:
    """The last commit, never the working tree: unfinished edits stay out of the zip."""
    source = work / "source"
    source.mkdir()
    tar_bytes = subprocess.run(  # noqa: S603  (fixed git command)
        [shutil.which("git") or "git", "archive", "--format=tar", "HEAD"],
        check=True, capture_output=True, cwd=ROOT,
    ).stdout  # fmt: skip
    (work / "source.tar").write_bytes(tar_bytes)
    with tarfile.open(work / "source.tar") as tar:
        tar.extractall(source, filter="data")
    print("+ source:", run("git", "log", "-1", "--format=%h %s"), flush=True)
    return source


def install_taw(python: Path, work: Path) -> None:
    """TAW's own wheel plus exactly the versions uv.lock pins, hashes checked."""
    source = committed_source(work)
    wheel_dir = work / "wheel"
    run(UV, "build", source, "--wheel", "--out-dir", wheel_dir)
    pins = work / "requirements.txt"
    run(UV, "--directory", source, "export", "--frozen", "--no-dev", "--extra", "all",
        "--no-emit-project", "--no-header", "--output-file", pins)  # fmt: skip
    run(UV, "pip", "install", "--python", python, "--break-system-packages",
        "--require-hashes", "--requirement", pins)  # fmt: skip
    wheel = next(wheel_dir.glob("taw-*.whl"))
    run(UV, "pip", "install", "--python", python, "--break-system-packages", "--no-deps", wheel)


def prune(python_home: Path) -> None:
    stdlib = next(python_home.glob("lib/python3.*"))
    for name in PRUNE:
        shutil.rmtree(stdlib / name, ignore_errors=True)
    for pattern in ("libtcl*", "libtk*", "tcl*", "tk*", "itcl*"):  # the GUI toolkit
        for path in (python_home / "lib").glob(pattern):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    # Commands pip wrote carry this machine's path in their first line; ./taw replaces them.
    for path in (python_home / "bin").iterdir():
        if not path.name.startswith("python3") or path.name.endswith("-config"):
            path.unlink()
    for path in stdlib.glob("site-packages/*.dist-info/direct_url.json"):
        path.unlink()


def compile_and_check(python: Path, folder: Path) -> None:
    """Precompile for a quick start, then make sure nothing names the build machine."""
    lib = folder / "python" / "lib"
    for cache in lib.rglob("__pycache__"):  # also the ones the smoke test just wrote
        shutil.rmtree(cache)
    run(python, "-I", "-m", "compileall", "-q", "-f", "-j0", "-s", lib, lib)
    leaks = [str(ROOT).encode(), str(Path.home()).encode()]
    for path in folder.rglob("*"):
        if path.is_file() and not path.is_symlink() and any(m in path.read_bytes() for m in leaks):
            sys.exit(f"build_portable: {path} still names this machine's folders")


def write_folder(folder: Path, name: str) -> None:
    launcher = folder / "taw"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)
    note = GATEKEEPER if name.startswith("macos") else ""
    text = README.format(version=version(), platform=name, gatekeeper=note)
    (folder / "README.txt").write_text(text, encoding="utf-8")
    for extra in ("LICENSE",):
        shutil.copy2(ROOT / extra, folder / extra)


def smoke(folder: Path) -> None:
    """The finished folder must start on its own before it is zipped."""
    said = run(folder / "taw", "version")
    if version() not in said:
        sys.exit(f"build_portable: `taw version` said {said!r}")
    run(folder / "python" / "bin" / "python3", "-I", "-c", "import fastapi, mcp, prompt_toolkit")


def main() -> int:
    name = platform_name()
    stem = f"taw-{version()}-{name}"
    work = OUT / f"{stem}.work"
    shutil.rmtree(work, ignore_errors=True)
    folder = work / "taw"
    folder.mkdir(parents=True)
    python = copy_python(folder / "python", work, name)
    install_taw(python, work)
    prune(folder / "python")
    write_folder(folder, name)
    smoke(folder)
    compile_and_check(python, folder)
    archive = OUT / f"{stem}.zip"
    archive.unlink(missing_ok=True)
    zip_tool = shutil.which("zip") or sys.exit("build_portable: needs the `zip` tool")
    subprocess.run([zip_tool, "-qry", archive, "taw"], check=True, cwd=work)  # noqa: S603  (keeps links, modes)
    print(f"built {archive.relative_to(ROOT)} ({archive.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
