"""Narrow diff generator for plain standalone pins. Writes nothing."""

import difflib
import re
from hashlib import sha256
from pathlib import Path

from packaging.utils import canonicalize_name
from packaging.version import Version

from .catalog import Catalog, patch_candidate
from .inventory import MAX_BYTES, git
from .manifests import REQUIREMENTS


class ProposalError(ValueError):
    """An actionable refusal safe to print without echoing source data."""


PIN = re.compile(r"([A-Za-z0-9_.-]+)==((?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*))\n")


def competing(name: str) -> bool:
    lowered = name.casefold()
    return bool(REQUIREMENTS.fullmatch(lowered)) or lowered in {
        "uv.lock",
        "pyproject.toml",
        "poetry.lock",
        "pipfile",
        "pipfile.lock",
        "setup.cfg",
        "setup.py",
        "pylock.toml",
        "pdm.lock",
        "environment.yml",
        "environment.yaml",
    }


def check_sources(root: Path, commit: str, path: str) -> None:
    names = {file.name for file in root.iterdir()}
    for entries in (
        git(root, "ls-tree", "-z", commit),
        git(root, "ls-files", "--stage", "-z"),
    ):
        tracked = False
        for entry in entries.split(b"\0"):
            if not entry:
                continue
            metadata, filename = entry.split(b"\t", 1)
            name = filename.decode()
            names.add(name)
            if name == path:
                if not metadata.startswith(b"100644 "):
                    raise ProposalError("expected regular tracked file")
                tracked = True
        if not tracked:
            raise ProposalError("expected tracked file")
    if any(name != path and competing(name) for name in names):
        raise ProposalError("other Python inputs require native update review")


def propose(root: Path, path: str, package: str, digest: str, catalog: Catalog) -> str:
    """Return a unified diff for an unchanged, committed root pin file."""
    root = root.resolve(strict=True)
    if path != "requirements.txt" or git(root, "rev-parse", "--show-prefix").strip():
        raise ProposalError("requires standalone requirements.txt at checkout root")
    commit = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    check_sources(root, commit, path)
    file = root / path
    if (
        file.is_symlink()
        or not file.is_file()
        or file.stat().st_mode & 0o111
        or file.stat().st_size > MAX_BYTES
    ):
        raise ProposalError("file unavailable")
    data = file.read_bytes()
    if (
        sha256(data).hexdigest() != digest
        or git(root, "cat-file", "blob", f"{commit}:{path}") != data
        or git(root, "cat-file", "blob", f":{path}") != data
    ):
        raise ProposalError("stale digest or uncommitted edits")
    wanted = canonicalize_name(package, validate=True)
    lines = data.decode("ascii").splitlines(keepends=True)
    updated = lines.copy()
    seen = set()
    for index, line in enumerate(lines):
        if line == "\n":
            continue
        match = PIN.fullmatch(line)
        if not match:
            raise ProposalError("only simple LF-terminated pins are supported")
        name, version = match.groups()
        normalized = canonicalize_name(name, validate=True)
        if normalized in seen:
            raise ProposalError("duplicate pin")
        seen.add(normalized)
        if normalized == wanted:
            candidate = patch_candidate(Version(version), catalog.get(wanted, []))
            if not candidate:
                raise ProposalError("no eligible patch in catalog")
            updated[index] = f"{name}=={candidate}\n"
    if wanted not in seen:
        raise ProposalError("package absent")
    return "".join(difflib.unified_diff(lines, updated, f"a/{path}", f"b/{path}"))
