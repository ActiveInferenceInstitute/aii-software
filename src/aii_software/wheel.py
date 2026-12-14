"""Compare a single wheel with the static dependency declarations of a committed project."""

import io
import re
import stat
import tomllib
import zipfile
import zlib
from dataclasses import dataclass, field
from email.parser import BytesHeaderParser
from hashlib import sha256
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

from .inventory import MAX_BYTES, checkout_root, git
from .modules import compare_modules

MAX_WHEEL_BYTES = 128 * 1024 * 1024
MAX_METADATA_BYTES = 2 * 1024 * 1024


def name(value: str) -> str:
    if not isinstance(value, str):
        raise TypeError
    return canonicalize_name(value, validate=True)


def versions(spec: str) -> str:
    if not isinstance(spec, str) or "===" in spec:
        raise ValueError
    return str(SpecifierSet(spec))


@dataclass
class Declarations:
    python: str
    profiles: set[str] = field(default_factory=set)
    rows: dict[tuple[str, str], dict] = field(default_factory=dict)

    def profile(self, label: str) -> str:
        key = name(label)
        if key in self.profiles:
            raise ValueError
        self.profiles.add(key)
        return key

    def add(self, text: str, profile: str = "", *, wheel: bool = False) -> None:
        if not isinstance(text, str):
            raise TypeError
        req = Requirement(text)
        if req.url:
            raise ValueError
        if req.marker is not None:
            match = re.fullmatch(r'extra == "([^"]+)"', str(req.marker))
            if not wheel or not match:
                raise ValueError
            profile = name(match[1])
            if profile not in self.profiles:
                raise ValueError
        key = (profile, name(req.name))
        if key in self.rows:
            raise ValueError
        self.rows[key] = {
            "specifier": versions(str(req.specifier)),
            "extras": sorted(name(x) for x in req.extras),
        }


def source(root: Path, commit: str) -> tuple[bytes, dict]:
    entry = git(root, "ls-tree", "-l", commit, "--", "pyproject.toml").split()
    if len(entry) != 5 or entry[0] not in (b"100644", b"100755") or int(entry[3]) > MAX_BYTES:
        raise ValueError
    raw = git(root, "cat-file", "blob", entry[2].decode("ascii"))
    project = tomllib.loads(raw.decode("utf-8")).get("project")
    if not isinstance(project, dict) or not {"name", "version"} <= project.keys():
        raise ValueError
    return raw, project


def expected(project: dict) -> Declarations:
    dynamic = project.get("dynamic", [])
    if not isinstance(dynamic, list) or set(dynamic) & {
        "name",
        "version",
        "dependencies",
        "optional-dependencies",
        "requires-python",
    }:
        raise ValueError
    base = project.get("dependencies", [])
    groups = project.get("optional-dependencies", {})
    if not isinstance(base, list) or not isinstance(groups, dict):
        raise TypeError
    result = Declarations(versions(project.get("requires-python", "")))
    for text in base:
        result.add(text)
    for label, values in groups.items():
        if not isinstance(values, list):
            raise TypeError
        profile = result.profile(label)
        for text in values:
            result.add(text, profile)
    return result


def metadata(wheel: Path, project: dict) -> tuple[bytes, bytes]:
    if wheel.is_symlink() or not wheel.is_file():
        raise ValueError
    pkg, version, _, _ = parse_wheel_filename(wheel.name)
    if pkg != name(project["name"]) or version != Version(project["version"]):
        raise ValueError
    with wheel.open("rb") as fp:
        data = fp.read(MAX_WHEEL_BYTES + 1)
    if len(data) > MAX_WHEEL_BYTES:
        raise ValueError
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [x for x in archive.infolist() if x.filename.endswith(".dist-info/METADATA")]
            if len(entries) != 1 or entries[0].file_size > MAX_METADATA_BYTES:
                raise ValueError
            if stat.S_ISLNK(entries[0].external_attr >> 16):
                raise ValueError
            dist, ver = wheel.name.split("-")[:2]
            if entries[0].filename != f"{dist}-{ver}.dist-info/METADATA":
                raise ValueError
            if entries[0].compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError
            return data, archive.read(entries[0])
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as error:
        raise ValueError from error


def observed(raw: bytes, project: dict) -> Declarations:
    msg = BytesHeaderParser().parsebytes(raw)
    if msg.defects or any(
        len(msg.get_all(k, [])) != 1 for k in ("Name", "Version", "Metadata-Version")
    ):
        raise ValueError
    if name(str(msg["Name"])) != name(project["name"]) or Version(str(msg["Version"])) != Version(
        project["version"]
    ):
        raise ValueError
    if not re.fullmatch(r"2[.][0-9]+", str(msg["Metadata-Version"])) or msg.get_all("Requires"):
        raise ValueError
    for field_name in msg.get_all("Dynamic", []):
        label = str(field_name).strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9-]*", label) or label in {
            "name",
            "version",
            "metadata-version",
        }:
            raise ValueError
    if len(msg.get_all("Requires-Python", [])) > 1:
        raise ValueError
    result = Declarations(versions(str(msg.get("Requires-Python", ""))))
    for label in msg.get_all("Provides-Extra", []):
        result.profile(str(label))
    for line in msg.get_all("Requires-Dist", []):
        result.add(str(line), wheel=True)
    return result


def compare_wheel(
    root: Path, wheel: Path, revision: str | None = None, *, package: str | None = None
) -> dict:
    root = root.resolve(strict=True)
    if not checkout_root(root):
        raise ValueError("expected checkout root")
    if revision is not None and not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", revision):
        raise ValueError
    commit = (
        git(root, "rev-parse", "--verify", (revision or "HEAD") + "^{commit}")
        .decode("ascii")
        .strip()
    )
    if revision and commit != revision:
        raise ValueError
    raw, project = source(root, commit)
    declared = expected(project)
    data, headers = metadata(wheel, project)
    packaged = observed(headers, project)
    rows = []
    for key in sorted(declared.rows.keys() | packaged.rows.keys()):
        left, right = declared.rows.get(key), packaged.rows.get(key)
        if left is None:
            state = "additional"
        elif right is None:
            state = "missing"
        else:
            state = "equal" if left == right else "changed"
        rows.append(
            {
                "profile": key[0] or None,
                "name": key[1],
                "source": left,
                "wheel": right,
                "result": state,
            }
        )
    report: dict = {
        "schema_version": 1,
        "commit": commit,
        "project": name(project["name"]),
        "version": project["version"],
        "source_sha256": sha256(raw).hexdigest(),
        "wheel_sha256": sha256(data).hexdigest(),
        "metadata_sha256": sha256(headers).hexdigest(),
        "source_extras": sorted(declared.profiles),
        "wheel_extras": sorted(packaged.profiles),
        "extras_match": declared.profiles == packaged.profiles,
        "source_python": declared.python,
        "wheel_python": packaged.python,
        "python_match": declared.python == packaged.python,
        "requirements": rows,
        "matched": declared == packaged,
    }

    if package is not None:
        modules = compare_modules(root, commit, data, package)
        report.update(package=package, metadata_match=report["matched"], modules=modules)
        report["matched"] = report["metadata_match"] and all(
            row["result"] == "equal" for row in modules
        )
    return report
