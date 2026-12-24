"""What each portable TAW folder holds, per platform: used by build_portable.py.

The folder is `taw/` with `python/` (a standalone CPython with TAW installed), a
launcher (`taw` on macOS and Linux, `taw.cmd` on Windows), README.txt and LICENSE.
"""

from __future__ import annotations

import shutil
from pathlib import Path

# platform: (uv's CPython key, wheel platform, oldest macOS faiss-cpu has wheels for, extras)
TARGETS = {
    "macos-arm64": ("macos-aarch64-none", "aarch64-apple-darwin", "14.0", "all"),
    # No `mcp` on Intel Macs: it needs cryptography, which ships no Intel Mac wheels since
    # 49.0, and the last that did (48.0.1) has known advisories.
    "macos-x64": ("macos-x86_64-none", "x86_64-apple-darwin", "15.0", "cli,web"),
    "linux-x64": ("linux-x86_64-gnu", "x86_64-manylinux_2_28", "", "all"),
    "linux-arm64": ("linux-aarch64-gnu", "aarch64-manylinux_2_28", "", "all"),
    "windows-x64": ("windows-x86_64-none", "x86_64-pc-windows-msvc", "", "all"),
}
NEEDS = {
    "macos": "macOS {macos} or later.",
    "linux": "Linux with glibc 2.28 or later (Ubuntu 20.04+, Debian 10+, RHEL 8+).",
    "windows": "64-bit Windows 10 or 11 (on Arm: Windows 11, which runs x64 programs).",
}
# Parts of the standard library TAW never uses: the GUI toolkit, its demos and tests.
PRUNE = ("idlelib", "tkinter", "turtledemo", "test", "ensurepip", "lib2to3")
START = "import sys; from taw.cli import main; sys.exit(main())"

LAUNCHER = f"""#!/bin/sh
# Starts TAW with the Python in this folder. Works from a link on PATH too.
here=$(dirname "$(realpath "$0")")
exec "$here/python/bin/python3" -I -c '{START}' "$@"
"""
# -X utf8: files and pipes in UTF-8 whatever the Windows code page is.
LAUNCHER_CMD = f"""@echo off
rem Starts TAW with the Python in this folder.
"%~dp0python\\python.exe" -I -X utf8 -c "{START}" %*
"""

README = """TAW {version} for {platform}, with its own Python: nothing else to install.
Needs {needs}

{usage}
{notes}Guide and source: https://github.com/JackZeng1057/trustworthy-agent-workspace
"""
USAGE = """  ./taw                 the terminal chat (run it inside your project folder)
  ./taw serve           the web page, then open http://127.0.0.1:8000
  ./taw provider add    connect a model first

To run `taw` from anywhere, link it onto your PATH:

  ln -s "$PWD/taw" /usr/local/bin/taw
"""
USAGE_WINDOWS = """In Command Prompt or PowerShell, inside this folder (PowerShell: .\\taw):

  taw                   the terminal chat (run it inside your project folder)
  taw serve             the web page, then open http://127.0.0.1:8000
  taw provider add      connect a model first

To run `taw` from anywhere, add this folder to your PATH (Settings > System > About >
Advanced system settings > Environment Variables).
"""
GATEKEEPER = """macOS: this build is not signed by Apple. If macOS says it "cannot be
verified", allow it once (this only clears the download mark on this folder):

  xattr -dr com.apple.quarantine .

"""
SMARTSCREEN = """Windows: this build is not signed. If Windows blocks it, right-click the zip
before unzipping, choose Properties, tick Unblock, then unzip again.

"""
NO_MCP = """Not in this build: MCP servers (outside tools). Everything else is here. For MCP,
install TAW with Python instead: see the guide below.

"""


def system(name: str) -> str:
    return name.split("-", maxsplit=1)[0]


def stdlib(home: Path) -> Path:
    """The standard library: `Lib` on Windows, `lib/python3.x` elsewhere."""
    # By its exact name: a macOS disk ignores case and would take `lib` for `Lib`.
    if "Lib" in {path.name for path in home.iterdir()}:
        return home / "Lib"
    return next(home.glob("lib/python3.*"))


def python_exe(home: Path) -> Path:
    windows = home / "python.exe"
    return windows if windows.exists() else home / "bin" / "python3"


def prune(home: Path) -> None:
    """Drop the GUI toolkit and the commands pip wrote, which name this machine's paths."""
    lib = stdlib(home)
    for name in PRUNE:
        shutil.rmtree(lib / name, ignore_errors=True)
    for pattern in ("lib/libtcl*", "lib/libtk*", "lib/tcl*", "lib/tk*", "lib/itcl*", "tcl",
                    "DLLs/_tkinter.pyd", "DLLs/tcl*.dll", "DLLs/tk*.dll"):  # fmt: skip
        for path in home.glob(pattern):
            shutil.rmtree(path) if path.is_dir() else path.unlink()
    shutil.rmtree(home / "Scripts", ignore_errors=True)  # pip.exe and the like on Windows
    if (home / "bin").is_dir():
        for path in (home / "bin").iterdir():
            if not path.name.startswith("python3") or path.name.endswith("-config"):
                path.unlink()
    for path in lib.glob("site-packages/*.dist-info/direct_url.json"):
        path.unlink()


def write_folder(folder: Path, name: str, version: str, license_file: Path) -> None:
    kind = system(name)
    if kind == "windows":
        (folder / "taw.cmd").write_text(LAUNCHER_CMD, encoding="utf-8", newline="\r\n")
    else:
        (folder / "taw").write_text(LAUNCHER, encoding="utf-8")
        (folder / "taw").chmod(0o755)
    notes = {"macos": GATEKEEPER, "windows": SMARTSCREEN}.get(kind, "")
    notes += "" if TARGETS[name][3] == "all" else NO_MCP
    text = README.format(
        version=version,
        platform=name,
        needs=NEEDS[kind].format(macos=TARGETS[name][2]),
        usage=USAGE_WINDOWS if kind == "windows" else USAGE,
        notes=notes,
    )
    newline = "\r\n" if kind == "windows" else "\n"
    (folder / "README.txt").write_text(text, encoding="utf-8", newline=newline)
    shutil.copy2(license_file, folder / "LICENSE")
