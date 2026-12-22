"""Compile a trusted checkout offline and isolate Cargo's hard-linked artifact."""

import os
import subprocess
import sys
from .storage import ROOT, checked, private_dir, write_private


def _library_path():
    name = {"win32": "atlas_stats.dll", "darwin": "libatlas_stats.dylib"}.get(
        sys.platform, "libatlas_stats.so"
    )
    return checked(ROOT / "native/target/local" / name, ROOT)


def build():
    dest = _library_path()
    target = ROOT / "native/target"
    subprocess.run(
        [
            "cargo",
            "build",
            "--release",
            "--offline",
            "--locked",
            "--target-dir",
            str(target),
        ],
        cwd=ROOT / "native",
        check=True,
    )
    private_dir(dest.parent)
    write_private(dest, (target / "release" / dest.name).read_bytes())
    if os.name == "posix":
        dest.chmod(0o700)


if __name__ == "__main__":
    build()
