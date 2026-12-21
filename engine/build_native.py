"""Compile a trusted checkout offline and isolate Cargo's hard-linked artifact."""

import os
import subprocess
from .native_stats import library_path
from .storage import ROOT, private_dir, write_private


def build():
    dest = library_path()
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
