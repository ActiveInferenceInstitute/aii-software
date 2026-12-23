"""Format adapters. Unsupported entries must remain visible in reports."""

import json
import re
import tomllib
from collections.abc import Callable, Iterator
from hashlib import sha256
from pathlib import PurePosixPath

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from .catalog import Catalog, RuntimeProfiles, describe, describe_profiled, unique_keys
from .containers import COMPOSE, DOCKER, compose, dockerfile
from .source_pins import locked_pin

# One manifest record: a kind plus the fields that belong to that kind.
Record = dict[str, object]

FORMATS = {
    "pyproject.toml": "python",
    "uv.lock": "python",
    "poetry.lock": "python",
    "package.json": "node",
    "package-lock.json": "node",
    "pnpm-lock.yaml": "node",
    "yarn.lock": "node",
    "bun.lock": "node",
    "Cargo.lock": "rust",
    "Cargo.toml": "rust",
    "Project.toml": "julia",
    "Manifest.toml": "julia",
    "lean-toolchain": "lean",
    "lake-manifest.json": "lean",
}
REQUIREMENTS = re.compile(
    r"(?:[\w.-]+[-_.])?(?:requirements|constraints)(?:[-_.][\w.-]+)?\.(?:txt|in)"
)
IDENTIFIER = re.compile(r"(?:@[\w.-]+/)?[\w.-]+")
TAG = re.compile(r"[\w.+!~-]+")
# One ordinary release and one digest on the same physical line. No options or markers.
PART = r"(?:0|[1-9][0-9]*)"
HASHED_PIN = re.compile(
    r"([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)=="
    rf"({PART}\.{PART}\.{PART})[ \t]+--hash=sha256:([a-fA-F0-9]{{64}})"
)
DIRECTIVES = {
    "-r": "requirements-include",
    "--requirement": "requirements-include",
    "-c": "constraints-include",
    "--constraint": "constraints-include",
    "-e": "editable",
    "--editable": "editable",
}


def ecosystem(path: str) -> str | None:
    basename = PurePosixPath(path).name
    if DOCKER.fullmatch(basename) or COMPOSE.fullmatch(basename):
        return "container"
    return "python" if REQUIREMENTS.fullmatch(basename) else FORMATS.get(basename)


def requirements_entry(line: str, requirement: Callable[[str], dict]) -> dict:
    """Recognize whole-line evidence without stripping resolver options to obtain a pin."""
    if match := HASHED_PIN.fullmatch(line):
        name, version, digest = match.groups()
        return {
            "kind": "hashed-pin",
            "name": canonicalize_name(name, validate=True),
            "version": version,
            "sha256": digest.lower(),
        }
    directive = line.split(maxsplit=1)[0].partition("=")[0]
    if directive in DIRECTIVES:
        return {"kind": "unsupported", "reason": DIRECTIVES[directive]}
    return requirement(line)


def declarations(data: dict, requirement: Callable[[str], dict]) -> Iterator[Record]:
    project = data.get("project", {})
    if "dependencies" in project.get("dynamic", []) or "optional-dependencies" in project.get(
        "dynamic", []
    ):
        yield {"kind": "dynamic", "reason": "dynamic"}
    if "poetry" in data.get("tool", {}) and "dependencies" in data["tool"]["poetry"]:
        yield {"kind": "unsupported", "scope": "tool.poetry", "reason": "poetry-declarations"}
    groups = [
        ("project", project.get("dependencies", [])),
        ("build", data.get("build-system", {}).get("requires", [])),
        *[("optional." + k, v) for k, v in project.get("optional-dependencies", {}).items()],
        *[("group." + k, v) for k, v in data.get("dependency-groups", {}).items()],
    ]
    for scope, entries in groups:
        if not isinstance(entries, list):
            raise TypeError("malformed dependency group")
        for index, text in enumerate(entries):
            record = (
                requirement(text)
                if isinstance(text, str)
                else {"kind": "unsupported", "reason": "nonstring-requirement"}
            )
            yield {"scope": scope, "index": index, **record}


def locked(name: str, version: str | None) -> Record:
    if not IDENTIFIER.fullmatch(name):
        return {"kind": "unsupported", "reason": "lock-name"}
    if version is None:
        return {"kind": "unsupported", "reason": "missing-version", "name": name}
    if not TAG.fullmatch(version):
        return {"kind": "unsupported", "reason": "lock-version"}
    return {"kind": "locked", "name": name, "version": version}


def named_declarations(
    data: dict, groups: tuple[str, ...], *, cargo: bool = False
) -> Iterator[Record]:
    """Fingerprint the parsed value, without emitting a URL, path or registry."""
    for scope in groups:
        mapping = data.get(scope, {})
        if not isinstance(mapping, dict):
            raise TypeError("expected a dependency table")
        for name, value in mapping.items():
            if not IDENTIFIER.fullmatch(name):
                raise ValueError("invalid dependency name")
            if cargo and isinstance(value, dict):
                # Cargo tables also carry flags, features, aliases and workspace inheritance.
                if not value or not all(
                    isinstance(item, (str, bool))
                    or (isinstance(item, list) and all(isinstance(v, str) for v in item))
                    for item in value.values()
                ):
                    raise ValueError("invalid Cargo dependency table")
            elif scope == "compat" and isinstance(value, list):
                if not value or not all(isinstance(item, str) for item in value):
                    raise ValueError("invalid compatibility list")
            elif not isinstance(value, str):
                raise TypeError("expected a requirement string")
            encoded = json.dumps(
                value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
            yield {
                "kind": "declaration",
                "name": name,
                "scope": scope,
                "declaration_sha256": sha256(encoded).hexdigest(),
            }


def parse(basename: str, content: str, requirement: Callable[[str], dict]) -> Iterator[Record]:
    if DOCKER.fullmatch(basename):
        yield from dockerfile(content)
    elif COMPOSE.fullmatch(basename):
        yield from compose(content)
    elif REQUIREMENTS.fullmatch(basename):
        continuation = False
        for line, text in enumerate(content.splitlines(), 1):
            cleaned = re.split(r"\s+#", text.strip(), maxsplit=1)[0]
            if not cleaned or cleaned.startswith("#"):
                continue
            skip = continuation or cleaned.endswith("\\")
            continuation = cleaned.endswith("\\")
            record = (
                {"kind": "unsupported", "reason": "continuation"}
                if skip
                else requirements_entry(cleaned, requirement)
            )
            yield {"line": line, **record}
    elif basename == "pyproject.toml":
        yield from declarations(tomllib.loads(content), requirement)
    elif basename in ("uv.lock", "poetry.lock", "Cargo.lock"):
        for package in tomllib.loads(content)["package"]:
            name = package["name"]
            if basename != "Cargo.lock":
                name = canonicalize_name(name, validate=True)
                if package.get("version"):
                    Version(package["version"])
            record = locked(name, package.get("version"))
            if basename == "uv.lock" and record["kind"] == "locked":
                record.update(locked_pin(package))
            yield record
    elif basename == "Cargo.toml":
        data = tomllib.loads(content)
        yield from named_declarations(
            data, ("dependencies", "dev-dependencies", "build-dependencies"), cargo=True
        )
        if "workspace" in data or "target" in data:
            yield {"kind": "unsupported", "reason": "cargo-workspace-or-target"}
    elif basename == "package.json":
        data = json.loads(content, object_pairs_hook=unique_keys)
        yield from named_declarations(
            data, ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies")
        )
    elif basename == "package-lock.json":
        data = json.loads(content, object_pairs_hook=unique_keys)
        for key, item in data["packages"].items():
            if key:
                yield locked(
                    item.get("name") or key.split("node_modules/")[-1], item.get("version")
                )
    elif basename == "Project.toml":
        yield from named_declarations(tomllib.loads(content), ("deps", "compat"))
    elif basename == "Manifest.toml":
        for name, packages in tomllib.loads(content)["deps"].items():
            for package in packages:
                yield locked(name, package.get("version"))
    elif basename == "lake-manifest.json":
        data = json.loads(content, object_pairs_hook=unique_keys)
        for package in data["packages"]:
            yield locked(package["name"], package.get("rev"))
    elif basename == "lean-toolchain":
        match = re.fullmatch(r"leanprover/lean4:([\w.+-]+)", content.strip())
        if match:
            yield locked("lean4", match[1])
        else:
            yield {"kind": "unsupported", "reason": "toolchain-format"}
    else:
        yield {"kind": "unsupported", "reason": "unsupported-format"}


def interpret(
    path: str, data: bytes, catalog: Catalog, *, profiles: RuntimeProfiles | None = None
) -> tuple[str, list[dict]]:
    def requirement(text: str) -> dict:
        try:
            if profiles is not None:
                return describe_profiled(text, catalog, profiles)
            return describe(Requirement(text), catalog)
        except InvalidRequirement:
            return {"kind": "unsupported", "reason": "unsupported-requirement"}

    try:
        records = list(parse(PurePosixPath(path).name, data.decode("utf-8-sig"), requirement))
    except (TypeError, AttributeError, KeyError, ValueError, RecursionError):
        return "invalid", []
    partial = any(item["kind"] in {"dynamic", "unsupported", "reference"} for item in records)
    return ("partial" if partial else "parsed"), records
