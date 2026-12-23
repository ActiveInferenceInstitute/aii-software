"""Scan a specific tree per checkout without loading its project or runtime."""

import os
import re
import subprocess
from collections import Counter, defaultdict
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path, PurePosixPath

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from .catalog import Catalog, RuntimeProfiles
from .manifests import ecosystem, interpret
from .source_pins import Pin, source_match

MAX_BYTES = 16 * 1024 * 1024


def git(root: Path, *args: str, payload: bytes | None = None) -> bytes:
    env = {key: val for key, val in os.environ.items() if not key.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1")
    return subprocess.check_output(
        ["git", "-C", str(root), *args], stderr=subprocess.PIPE, env=env, timeout=60, input=payload
    )


def checkout_root(root: Path) -> bool:
    """Distinguish worktree roots from nested paths and Git metadata directories."""
    return git(root, "rev-parse", "--is-inside-work-tree", "--show-prefix").splitlines() == [
        b"true",
        b"",
    ]


def resolve_commit(root: Path, revision: str | None) -> str:
    """Require a complete, canonical commit identity for historical comparisons."""
    if not checkout_root(root):
        raise ValueError("expected checkout root")
    if revision is not None and not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", revision):
        raise ValueError
    commit = (
        git(root, "rev-parse", "--verify", (revision or "HEAD") + "^{commit}")
        .decode("ascii")
        .strip()
    )
    if revision is not None and commit != revision:
        raise ValueError
    return commit


def tree(root: Path, commit: str) -> Iterator[tuple[str, str | None, bytes | None]]:
    for entry in git(root, "ls-tree", "-rlz", commit).split(b"\0"):
        if not entry:
            continue
        metadata, path = entry.split(b"\t", 1)
        mode, _, oid, size = metadata.split()
        name = path.decode("utf-8")
        if not ecosystem(name):
            continue
        if mode not in (b"100644", b"100755"):
            yield name, "nonregular", None
        elif size == b"BAD":
            # Git could list the tree but had no local size for this object.
            yield name, "unavailable", None
        elif int(size) > MAX_BYTES:
            yield name, "oversized", None
        else:
            yield name, None, git(root, "cat-file", "blob", oid.decode("ascii"))


def fixture(root: Path) -> Iterator[tuple[str, str | None, bytes | None]]:
    """For supplied top-level example files, without Git provenance."""
    for path in sorted(root.iterdir()):
        if not ecosystem(path.name):
            continue
        if path.is_symlink() or not path.is_file():
            yield path.name, "nonregular", None
        elif path.stat().st_size > MAX_BYTES:
            yield path.name, "oversized", None
        else:
            yield path.name, None, path.read_bytes()


def compare(files: list[dict]) -> None:
    """Consume temporary source keys, keeping duplicate lock rows visible to the comparison."""
    pins: dict[tuple[PurePosixPath, str], list[Pin | None]] = defaultdict(list)
    by_folder: dict[PurePosixPath, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for file in files:
        path = PurePosixPath(file["path"])
        if path.name == "uv.lock":
            for item in file["records"]:
                if "name" in item:
                    pins[path.parent, item["name"]].append(item.pop("_source_pin", None))
                if item["kind"] == "locked":
                    by_folder[path.parent][item["name"]].add(item["version"])
    for file in files:
        folder = PurePosixPath(file["path"]).parent
        for item in file["records"]:
            if item["kind"] == "reference":
                pin = item.pop("_source_pin", None)
                if pin:
                    item["source_kind"] = pin[0]
                item["uv_source_match"] = source_match(
                    None if item["conditional"] else pin, pins.get((folder, item["name"]), [])
                )
                continue
            if item["kind"] not in {"pin", "range", "unconstrained"}:
                continue
            versions = by_folder[folder][item["name"]]
            if not versions or item["conditional"]:
                continue
            spec = SpecifierSet(item["constraint"])
            match = [spec.contains(Version(v), prereleases=True) for v in versions]
            item["uv_versions"] = sorted(versions, key=lambda v: (Version(v), v))
            item["uv_match"] = "all" if all(match) else ("some" if any(match) else "none")


def scan(
    root: Path,
    catalog: Catalog,
    files: bool = False,
    *,
    revision: str | None = None,
    profiles: RuntimeProfiles | None = None,
) -> dict:
    root = root.resolve(strict=True)
    if files:
        if revision is not None:
            raise ValueError("fixtures have no commit")
        commit = None
        contents = fixture(root)
    else:
        commit = resolve_commit(root, revision)
        contents = tree(root, commit)
    manifests = []
    for path, status, data in contents:
        at_root = "/" not in path
        status, records = (
            (status, [])
            if data is None
            else interpret(
                path, data, catalog if at_root else {}, profiles=profiles if at_root else None
            )
        )
        manifests.append(
            {
                "path": path,
                "sha256": sha256(data).hexdigest() if data is not None else None,
                "status": status,
                "ecosystem": ecosystem(path),
                "records": records,
            }
        )
    compare(manifests)
    return {"repository": root.name, "commit": commit, "files": manifests}


def divergence(repositories: list[dict]) -> dict:
    """Summarize unconditional direct pins from repository roots only."""
    groups: dict[str, dict[Version, set[str]]] = defaultdict(lambda: defaultdict(set))
    for repo in repositories:
        for manifest in repo["files"]:
            if "/" in manifest["path"]:
                continue
            for item in manifest["records"]:
                if item["kind"] == "pin" and not item["conditional"]:
                    groups[item["name"]][Version(item["constraint"][2:])].add(repo["repository"])
    return {
        package: {str(v): sorted(versions[v]) for v in sorted(versions)}
        for package, versions in sorted(groups.items())
        if len(versions) > 1 and len(set().union(*versions.values())) > 1
    }


def report(
    roots: list[Path],
    catalog: Catalog,
    digest: str | None,
    files: bool,
    *,
    profiles: RuntimeProfiles | None = None,
) -> dict:
    repositories = sorted(
        (scan(root, catalog, files, profiles=profiles) for root in roots),
        key=lambda r: r["repository"],
    )
    if len({repo["repository"] for repo in repositories}) != len(repositories):
        raise ValueError("repository names must be unique")
    manifests = [file for repo in repositories for file in repo["files"]]
    records = [record for file in manifests for record in file["records"]]
    return {
        "schema_version": 1,
        "catalog_sha256": digest,
        **(
            {
                "runtime_review": {
                    "profiles": profiles,
                    "consumer_checks_required": [
                        "resolution",
                        "installation",
                        "numerical-replay",
                        "acceptance",
                    ],
                }
            }
            if profiles is not None
            else {}
        ),
        "observed_pin_divergence": divergence(repositories),
        "repositories": repositories,
        "summary": {
            "repositories": len(repositories),
            "repositories_without_manifests": sum(not repo["files"] for repo in repositories),
            "files": len(manifests),
            "file_status": dict(Counter(file["status"] for file in manifests)),
            "ecosystems": dict(Counter(file["ecosystem"] for file in manifests)),
            "records": len(records),
            "kinds": dict(Counter(item["kind"] for item in records)),
            "review_reasons": dict(Counter(item["reason"] for item in records if "reason" in item)),
            "patch_candidates": sum("patch_candidate" in item for item in records),
            "uv_source_match": dict(
                Counter(item["uv_source_match"] for item in records if item["kind"] == "reference")
            ),
            "uv_match": dict(Counter(item["uv_match"] for item in records if "uv_match" in item)),
        },
    }
