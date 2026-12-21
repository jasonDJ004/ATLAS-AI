"""Private files for one trusted workspace per user."""
import os
import stat
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def checked(path, root=None):
    path = Path(path).absolute()
    if root is not None:
        root = Path(root).absolute()
        if not path.is_relative_to(root):
            raise ValueError("Outside project")
    if ".." in path.parts or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("Unsafe file path")
    if path.exists():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected an unlinked regular file")
    return path


def private_dir(path):
    path = Path(path).absolute()
    checked(path / ".atlas-check")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        path.chmod(0o700)


def write_private(path, content):
    """Replace atomically in the same directory. Supports UTF-8 and PNG bytes."""
    path = checked(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content.encode("utf-8") if isinstance(content, str) else content)
            stream.flush()
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def ensure_private(path, default=""):
    path = checked(path)
    if not path.exists():
        write_private(path, default)
    elif os.name == "posix":
        path.chmod(0o600)
    return path


def local_csv(source):
    if "://" in str(source) or str(source).startswith(("//", "\\\\")):
        raise ValueError("Only local CSV files are accepted")
    path = checked(source)
    if path.suffix.lower() != ".csv" or path.stat().st_size > 10_000_000:
        raise ValueError("Expected a CSV up to 10 MB")
    return path
