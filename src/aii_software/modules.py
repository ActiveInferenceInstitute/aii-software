"""Compare Python source under src/PACKAGE with its ordinary wheel paths."""

import io
import re
import stat
import zipfile
import zlib
from hashlib import sha256
from pathlib import Path

from .inventory import git

MAX_TOTAL = 32 * 1024 * 1024
MAX_FILES = 2048


def _path(path: str) -> None:
    if not path or "\\" in path or any(c in path for c in "\n\r\t\0"):
        raise ValueError
    if any(p in ("", ".", "..") for p in path.split("/")):
        raise ValueError


def _source(root: Path, commit: str, package: str) -> dict[str, str]:
    """Read the bounded set of committed blobs in one Git process."""
    records = []
    total = 0
    listing = git(root, "ls-tree", "-rlz", commit, "--", "src/" + package)
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        header, raw = entry.split(b"\t", 1)
        mode, kind, oid, length = header.split()
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise ValueError
        path = raw.decode("utf-8").removeprefix("src/")
        if not path.lower().endswith(".py"):
            continue
        _path(path)
        total += int(length)
        records.append((path, oid, int(length)))
        if total > MAX_TOTAL or len(records) > MAX_FILES:
            raise ValueError
    if not any(path == package + "/__init__.py" for path, _, _ in records):
        raise ValueError
    request = b"".join(oid + b"\n" for _, oid, _ in records)
    blobs = io.BytesIO(git(root, "cat-file", "--batch", payload=request))
    result = {}
    for path, oid, size in records:
        if blobs.readline().split() != [oid, b"blob", str(size).encode()]:
            raise ValueError
        content = blobs.read(size)
        if len(content) != size or blobs.read(1) != b"\n":
            raise ValueError
        result[path] = sha256(content).hexdigest()
    if blobs.read(1):
        raise ValueError
    return result


def _wheel(data: bytes, package: str) -> dict[str, str]:
    """Read ordinary Python members only, without unpacking the distribution."""
    hashes: dict[str, str] = {}
    total = 0
    key = package.casefold()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for item in archive.infolist():
                path = item.filename
                if item.orig_filename != path:
                    raise ValueError
                _path(path.removesuffix("/"))
                lower = path.casefold()
                if not lower.endswith(".py"):
                    continue
                if lower == key + ".py" or re.match(r"[^/]+[.]data/(purelib|platlib)/", lower):
                    raise ValueError
                if not lower.startswith(key + "/"):
                    continue
                total += item.file_size
                if (
                    not path.startswith(package + "/")
                    or path in hashes
                    or total > MAX_TOTAL
                    or len(hashes) >= MAX_FILES
                ):
                    raise ValueError
                if stat.S_IFMT(item.external_attr >> 16) not in (0, stat.S_IFREG):
                    raise ValueError
                if item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                    raise ValueError
                hashes[path] = sha256(archive.read(item)).hexdigest()
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as error:
        raise ValueError from error
    return hashes


def compare_modules(root: Path, commit: str, data: bytes, package: str) -> list[dict]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", package):
        raise ValueError
    source = _source(root, commit, package)
    installed = _wheel(data, package)
    paths = source.keys() | installed.keys()
    if len(paths) != len({p.casefold() for p in paths}):
        raise ValueError
    rows = []
    for path in sorted(paths):
        left, right = source.get(path), installed.get(path)
        if left is None:
            state = "additional"
        elif right is None:
            state = "missing"
        else:
            state = "equal" if left == right else "changed"
        rows.append({"path": path, "source_sha256": left, "wheel_sha256": right, "result": state})
    return rows
