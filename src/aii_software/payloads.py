"""Read two local build artifacts without extracting files or loading package code."""

import gzip
import io
import stat
import tarfile
import zipfile
import zlib
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from .wheel import MAX_WHEEL_BYTES

MAX_ARCHIVE = MAX_WHEEL_BYTES
MAX_EXPANDED = 256 * 1024 * 1024
MAX_MEMBERS = 20_000


@dataclass(frozen=True)
class Member:
    directory: bool
    mode: int
    timestamp: str
    digest: str | None
    ownership: tuple[int, int, str, str] | None = None

    @property
    def named_owner(self) -> bool:
        return bool(self.ownership and (self.ownership[2] or self.ownership[3]))


def _add(members: dict[str, Member], name: str, entry: Member) -> None:
    if entry.directory:
        name = name.removesuffix("/")
    if (
        len(members) >= MAX_MEMBERS
        or name in members
        or any(part in ("", ".", "..") for part in name.split("/"))
        or "\\" in name
        or ":" in name
        or not name.isprintable()
    ):
        raise ValueError
    members[name] = entry


def _wheel(data: bytes) -> dict[str, Member]:
    members: dict[str, Member] = {}
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for info in archive.infolist():
            total += info.file_size
            mode = info.external_attr >> 16
            directory = info.is_dir()
            if (
                total > MAX_EXPANDED
                or info.orig_filename != info.filename
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or info.flag_bits & 1
                or stat.S_IFMT(mode) not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or (directory and info.file_size)
            ):
                raise ValueError
            content = archive.read(info)
            if len(content) != info.file_size:
                raise ValueError
            digest = None if directory else sha256(content).hexdigest()
            _add(
                members,
                info.filename,
                Member(directory, stat.S_IMODE(mode), str(info.date_time), digest),
            )
    return members


def _source(data: bytes) -> dict[str, Member]:
    members: dict[str, Member] = {}
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as zipped:
        raw = zipped.read(MAX_EXPANDED + 1)
    if len(raw) > MAX_EXPANDED:
        raise ValueError
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for item in archive:
            if (
                item.size < 0
                or item.sparse is not None
                or item.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE)
                or (item.isdir() and item.size)
            ):
                raise ValueError
            digest = None
            if item.isfile():
                stream = archive.extractfile(item)
                if stream is None:
                    raise ValueError
                with stream:
                    digest = sha256(stream.read()).hexdigest()
            stamp = str(item.pax_headers.get("mtime", item.mtime))
            _add(
                members,
                item.name,
                Member(
                    item.isdir(),
                    stat.S_IMODE(item.mode),
                    stamp,
                    digest,
                    (item.uid, item.gid, item.uname, item.gname),
                ),
            )
        # A second tar stream would otherwise silently disappear from the inventory.
        if any(memoryview(raw)[archive.offset :]):
            raise ValueError
    return members


def _read(path: Path) -> tuple[dict, dict[str, Member], bytes | None]:
    if path.is_symlink() or not path.is_file():
        raise ValueError
    with path.open("rb") as f:
        data = f.read(MAX_ARCHIVE + 1)
    if len(data) > MAX_ARCHIVE:
        raise ValueError
    try:
        if path.name.endswith(".whl"):
            kind, members = "wheel", _wheel(data)
        elif path.name.endswith(".tar.gz"):
            kind, members = "source", _source(data)
        else:
            raise ValueError
    except (
        zipfile.BadZipFile,
        tarfile.TarError,
        RuntimeError,
        EOFError,
        zlib.error,
        OverflowError,
    ) as exc:
        raise ValueError from exc
    if not any(not m.directory for m in members.values()):
        raise ValueError
    # Reject a file used as a parent, independent of member order.
    for name in members:
        parent = name.rpartition("/")[0]
        while parent:
            if parent in members and not members[parent].directory:
                raise ValueError
            parent = parent.rpartition("/")[0]
    # Compare the first gzip header only. Tar member times are separate.
    gzip_mtime = data[4:8] if kind == "source" else None
    return (
        {"format": kind, "sha256": sha256(data).hexdigest(), "members": len(members)},
        members,
        gzip_mtime,
    )


def compare_payloads(before: Path, after: Path, *, summary: bool = False) -> dict:
    """Compare archive identity separately from the selected logical member properties."""
    a, left, first = _read(before)
    b, right, second = _read(after)
    if a["format"] != b["format"]:
        raise ValueError
    both = sorted(left.keys() & right.keys())
    changes = {
        "added": sorted(right.keys() - left.keys()),
        "removed": sorted(left.keys() - right.keys()),
        "contents": [k for k in both if left[k].digest != right[k].digest],
        "types": [k for k in both if left[k].directory != right[k].directory],
        "modes": [k for k in both if left[k].mode != right[k].mode],
        "timestamps": [k for k in both if left[k].timestamp != right[k].timestamp],
    }
    result: dict = {
        "schema": "aii-software/payloads-v1",
        "before": a,
        "after": b,
        "byte_identical": a["sha256"] == b["sha256"],
        "same_order": list(left) == list(right),
        "same_payload": not any(v for k, v in changes.items() if k != "timestamps"),
        "changes": changes,
    }

    if summary:
        result["schema"] = "aii-software/payload-summary-v1"
        result["changes"] = {key: len(entries) for key, entries in changes.items()}
        result["source_metadata"] = None
        if first is not None:
            result["source_metadata"] = {
                "first_gzip_mtime_changed": first != second,
                "ownership_changes": sum(left[k].ownership != right[k].ownership for k in both),
                "named_owners_before": sum(m.named_owner for m in left.values()),
                "named_owners_after": sum(m.named_owner for m in right.values()),
            }
    return result
