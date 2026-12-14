"""Build a portable TAW: one zip with its own Python inside, for people who have none.

    uv run python scripts/build_portable.py              # this machine's platform
    uv run python scripts/build_portable.py linux-x64    # or several, or `all`
    # -> build/portable/taw-<version>-<platform>.zip

Unzip it anywhere and run `taw/taw` (the terminal) or `taw/taw serve` (the web page).
The zip holds a standalone CPython (python-build-standalone), the versions pinned in
uv.lock and TAW itself, with the `all` extra. Any platform below can be built from
macOS or Linux; a build is started before zipping only where it can run here.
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
# platform: (uv's CPython key, wheel platform, oldest macOS faiss-cpu has wheels for, extras)
TARGETS = {
    "macos-arm64": ("macos-aarch64-none", "aarch64-apple-darwin", "14.0", "all"),
    # No `mcp` on Intel Macs: it needs cryptography, which ships no Intel Mac wheels since
    # 49.0, and the last that did (48.0.1) has known advisories.
    "macos-x64": ("macos-x86_64-none", "x86_64-apple-darwin", "15.0", "cli,web"),
    "linux-x64": ("linux-x86_64-gnu", "x86_64-manylinux_2_28", "", "all"),
    "linux-arm64": ("linux-aarch64-gnu", "aarch64-manylinux_2_28", "", "all"),
}
NO_MCP = """Not in this build: MCP servers (outside tools). Everything else is here. For MCP,
install TAW with Python instead: see the guide below.

"""
NEEDS = {
    "macos": "macOS {macos} or later.",
    "linux": "Linux with glibc 2.28 or later (Ubuntu 20.04+, Debian 10+, RHEL 8+).",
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
Needs {needs}

  ./taw                 the terminal chat (run it inside your project folder)
  ./taw serve           the web page, then open http://127.0.0.1:8000
  ./taw provider add    connect a model first

To run `taw` from anywhere, link it onto your PATH:

  ln -s "$PWD/taw" /usr/local/bin/taw

{gatekeeper}{no_mcp}Guide and source: https://github.com/JackZeng1057/trustworthy-agent-workspace
"""

GATEKEEPER = """macOS: this build is not signed by Apple. If macOS says it "cannot be
verified", allow it once (this only clears the download mark on this folder):

  xattr -dr com.apple.quarantine .

"""


def run(*command: str | Path, env: dict[str, str] | None = None) -> str:
    print("+", " ".join(str(part) for part in command), flush=True)
    done = subprocess.run(  # noqa: S603  (fixed tools, paths this script made)
        command, check=True, capture_output=True, text=True, cwd=ROOT, env=env
    )
    return done.stdout.strip()


def host_platform() -> str:
    system = {"Darwin": "macos", "Linux": "linux"}.get(platform.system(), "other")
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "AMD64": "x64"}
    return f"{system}-{machine.get(platform.machine(), platform.machine())}"


def runs_here(name: str) -> bool:
    """Apple silicon also runs Intel builds, through Rosetta."""
    host = host_platform()
    return name == host or (host == "macos-arm64" and name == "macos-x64")


def version() -> str:
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(data["project"]["version"])


def python_url(name: str) -> str:
    """The standalone CPython uv would pick for that platform (python-build-standalone)."""
    key = TARGETS[name][0]
    every = ("--only-downloads", "--show-urls", "--all-platforms", "--all-arches")
    found = json.loads(run(UV, "python", "list", PYTHON, *every, "--output-format", "json"))
    for entry in found:
        if entry["key"] == f"cpython-{entry['version']}-{key}":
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
        # Linux builds carry a terminfo copy whose names differ only by case, which a macOS
        # disk cannot hold; their ncurses also reads the system's own, so leave it out.
        kept = [member for member in tar if "/share/terminfo" not in member.name]
        tar.extractall(work, members=kept, filter="data")  # unpacks into work/python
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


def build_wheel(work: Path) -> tuple[Path, Path]:
    """TAW's wheel and its source, both from the last commit."""
    source = committed_source(work)
    run(UV, "build", source, "--wheel", "--out-dir", work / "wheel")
    return next((work / "wheel").glob("taw-*.whl")), source


def pinned(source: Path, extras: str, work: Path) -> Path:
    """The versions uv.lock pins for these extras, with hashes."""
    pins = work / "requirements.txt"
    chosen = [part for extra in extras.split(",") for part in ("--extra", extra)]
    run(UV, "--directory", source, "export", "--frozen", "--no-dev", *chosen,
        "--no-emit-project", "--no-header", "--output-file", pins)  # fmt: skip
    return pins


def install_taw(python_home: Path, name: str, wheel: Path, pins: Path) -> None:
    """Wheels for the target platform, installed straight into its site-packages."""
    _, wheel_platform, macos, _ = TARGETS[name]
    site = next(python_home.glob("lib/python3.*")) / "site-packages"
    env = {**os.environ, "MACOSX_DEPLOYMENT_TARGET": macos} if macos else None
    into = ("--target", site, "--python-platform", wheel_platform, "--python-version", PYTHON,
            "--only-binary", ":all:")  # fmt: skip
    run(UV, "pip", "install", *into, "--require-hashes", "--requirement", pins, env=env)
    run(UV, "pip", "install", *into, "--no-deps", wheel, env=env)
    shutil.rmtree(site / "bin", ignore_errors=True)  # commands pip wrote; ./taw replaces them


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


def compile_and_check(folder: Path) -> None:
    """Precompile for a quick start, then make sure nothing names the build machine.

    Compiled files depend only on the Python version, so this machine's 3.13 makes them.
    """
    lib = folder / "python" / "lib"
    for cache in lib.rglob("__pycache__"):  # also the ones the smoke test just wrote
        shutil.rmtree(cache)
    python = (
        sys.executable if sys.version_info[:2] == (3, 13) else run(UV, "python", "find", PYTHON)
    )
    run(python, "-I", "-m", "compileall", "-q", "-f", "-j0", "-s", lib, lib)
    leaks = [str(ROOT).encode(), str(Path.home()).encode()]
    for path in folder.rglob("*"):
        if path.is_file() and not path.is_symlink() and any(m in path.read_bytes() for m in leaks):
            sys.exit(f"build_portable: {path} still names this machine's folders")


def write_folder(folder: Path, name: str) -> None:
    launcher = folder / "taw"
    launcher.write_text(LAUNCHER, encoding="utf-8")
    launcher.chmod(0o755)
    system = name.split("-", maxsplit=1)[0]
    note = GATEKEEPER if system == "macos" else ""
    needs = NEEDS[system].format(macos=TARGETS[name][2])
    no_mcp = "" if TARGETS[name][3] == "all" else NO_MCP
    text = README.format(
        version=version(), platform=name, needs=needs, gatekeeper=note, no_mcp=no_mcp
    )
    (folder / "README.txt").write_text(text, encoding="utf-8")
    for extra in ("LICENSE",):
        shutil.copy2(ROOT / extra, folder / extra)


def smoke(folder: Path, name: str) -> None:
    """The finished folder must start on its own before it is zipped."""
    said = run(folder / "taw", "version")
    if version() not in said:
        sys.exit(f"build_portable: `taw version` said {said!r}")
    parts = "faiss, fastapi, prompt_toolkit" + (", mcp" if TARGETS[name][3] == "all" else "")
    run(folder / "python" / "bin" / "python3", "-I", "-c", f"import {parts}")


def build(name: str, wheel: Path, source: Path) -> Path:
    stem = f"taw-{version()}-{name}"
    work = OUT / f"{stem}.work"
    shutil.rmtree(work, ignore_errors=True)
    folder = work / "taw"
    folder.mkdir(parents=True)
    copy_python(folder / "python", work, name)
    install_taw(folder / "python", name, wheel, pinned(source, TARGETS[name][3], work))
    prune(folder / "python")
    write_folder(folder, name)
    if runs_here(name):
        smoke(folder, name)
    else:
        print(f"! {name} cannot run here: start it on {name} before shipping", flush=True)
    compile_and_check(folder)
    archive = OUT / f"{stem}.zip"
    archive.unlink(missing_ok=True)
    zip_tool = shutil.which("zip") or sys.exit("build_portable: needs the `zip` tool")
    subprocess.run([zip_tool, "-qry", archive, "taw"], check=True, cwd=work)  # noqa: S603  (keeps links, modes)
    print(f"built {archive.relative_to(ROOT)} ({archive.stat().st_size / 1e6:.0f} MB)", flush=True)
    return archive


def main(argv: list[str]) -> int:
    names = list(TARGETS) if argv == ["all"] else argv or [host_platform()]
    unknown = [name for name in names if name not in TARGETS]
    if unknown:
        sys.exit(f"build_portable: unknown platform {unknown}; choose from {list(TARGETS)} or all")
    shared = OUT / "shared.work"
    shutil.rmtree(shared, ignore_errors=True)
    shared.mkdir(parents=True)
    wheel, source = build_wheel(shared)
    for name in names:
        build(name, wheel, source)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
