"""Load the explicitly approved candidate set. Never consult a live index."""

import json
import re
from hashlib import sha256
from pathlib import Path

from packaging.markers import Marker, UndefinedComparison
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from .source_pins import declared_pin

Catalog = dict[str, list[Version]]
RuntimeProfiles = dict[str, dict[str, str]]

# Skip entire quoted literals; a word in a literal is not a marker input.
MARKER_TOKEN = re.compile(r"""'[^']*'|"[^"]*"|([A-Za-z_][A-Za-z0-9_.]*)""")
MARKER_ITEM = re.compile(rf"{MARKER_TOKEN.pattern}|\S")
PYTHON_INPUTS = {"python_version", "python_full_version"}
MARKER_OPERATORS = {"and", "in", "not", "or"}


def runtime_profiles(baseline: str, advancement: str) -> RuntimeProfiles:
    values = {}
    versions = [Version(value) for value in (baseline, advancement)]
    for label, value, version in zip(
        ("baseline", "advancement"), (baseline, advancement), versions, strict=True
    ):
        if (
            value != str(version)
            or len(version.release) != 3
            or version.epoch
            or version.local
            or version.is_postrelease
        ):
            raise ValueError("expected a canonical full Python version")
        values[label] = {
            "python_version": f"{version.major}.{version.minor}",
            "python_full_version": value,
        }
    if versions[0] >= versions[1]:
        raise ValueError("advancement Python must be newer than baseline Python")
    return values


def _applicability(
    marker: Marker | None,
    inputs: set[str],
    unsupported_operands: bool,
    environment: dict[str, str],
) -> dict:
    if marker is not None:
        # Marker.evaluate fills omitted keys from the host, which is not a reviewed target.
        if inputs - PYTHON_INPUTS or inputs - environment.keys():
            return {"applicability": "unresolved", "reason": "unknown-marker-input"}
        if unsupported_operands:
            return {"applicability": "unresolved", "reason": "unsupported-marker-comparison"}
        try:
            applies = marker.evaluate(environment)
        except (UndefinedComparison, ValueError):
            # Version conversion can fail with InvalidVersion or a plain ValueError.
            return {"applicability": "unresolved", "reason": "unsupported-marker-comparison"}
        if not applies:
            return {"applicability": "excluded", "reason": "marker-false"}
    return {"applicability": "active"}


def unique_keys(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def load(path: Path) -> tuple[Catalog, str]:
    data = path.read_bytes()
    document = json.loads(data, object_pairs_hook=unique_keys)
    if (
        not isinstance(document, dict)
        or set(document) != {"schema_version", "python"}
        or type(document["schema_version"]) is not int
        or document["schema_version"] != 1
        or not isinstance(document["python"], dict)
    ):
        raise ValueError("invalid catalog schema")
    catalog: Catalog = {}
    for package, rows in document["python"].items():
        name = canonicalize_name(package, validate=True)
        if name in catalog or not isinstance(rows, list) or not rows:
            raise ValueError("duplicate or empty package in catalog")
        versions = set()
        for value in rows:
            if not isinstance(value, str):
                raise TypeError("version must be a string")
            v = Version(value)
            if v.is_prerelease or v.local or v in versions or str(v) != value:
                raise ValueError("expected unique canonical stable releases")
            versions.add(v)
        catalog[name] = sorted(versions)
    return catalog, sha256(data).hexdigest()


def patch_candidate(current: Version, versions: list[Version]) -> Version | None:
    """Propose only a strictly newer ordinary X.Y.Z in the same X.Y series."""
    if len(current.release) != 3 or current.epoch or str(current.base_version) != str(current):
        return None
    return max(
        (
            v
            for v in versions
            if v > current
            and len(v.release) == 3
            and not v.epoch
            and v.release[:2] == current.release[:2]
            and str(v.base_version) == str(v)
        ),
        default=None,
    )


def _marker_digest(source: str) -> str:
    # Keep quoted values distinct from syntax, even when a literal contains
    # another quote style or looks like a complete marker expression.
    items: list[str | list[str]] = []
    for match in MARKER_ITEM.finditer(source):
        token = match[0]
        items.append([token[1:-1]] if token[0] in "\"'" else token)
    return sha256(json.dumps(items, separators=(",", ":")).encode("ascii")).hexdigest()


def _catalog_fields(req: Requirement, candidates: list[Version], pin: str | None) -> dict:
    spec = req.specifier
    fields = {
        "catalog_max": str(candidates[-1]),
        "highest_satisfying": next(
            (str(v) for v in reversed(candidates) if spec.contains(v)), None
        ),
    }
    if pin is not None and not req.extras:
        patch = patch_candidate(Version(pin), candidates)
        if patch:
            fields["patch_candidate"] = str(patch)
    return fields


def describe(text: str, catalog: Catalog, profiles: RuntimeProfiles | None = None) -> dict:
    req = Requirement(text)
    name = canonicalize_name(req.name)
    if req.url:
        return {
            "kind": "reference",
            "name": name,
            "conditional": bool(req.marker),
            "reason": "direct-reference",
            **declared_pin(req.url),
        }
    spec = req.specifier
    pin = next(iter(spec)) if len(spec) == 1 else None
    exact = pin is not None and pin.operator == "==" and "*" not in pin.version
    item: dict = {
        "name": name,
        "kind": "pin" if exact else ("range" if spec else "unconstrained"),
        "constraint": str(spec),
        "conditional": bool(req.marker),
        "extras": sorted(req.extras),
    }
    marker_source = text.partition(";")[2] if req.marker is not None else ""
    if req.marker is not None:
        item["declaration_sha256"] = _marker_digest(marker_source)
    pin_version = pin.version if exact and pin is not None else None
    candidates = catalog.get(name)
    if profiles is None:
        if not req.marker and candidates:
            item.update(_catalog_fields(req, candidates, pin_version))
        return item

    # Requirement has already parsed the marker, so each comparison contributes
    # exactly two operand tokens, regardless of grouping or operator.
    operands = (
        match[1]
        for match in MARKER_TOKEN.finditer(marker_source)
        if match[1] not in MARKER_OPERATORS
    )
    inputs: set[str] = set()
    unsupported_operands = False
    for left, right in zip(operands, operands, strict=True):
        if left is not None:
            inputs.add(left)
        if right is not None:
            inputs.add(right)
        # packaging assumes exactly one variable; other forms may miscompare
        # or look up a literal as an environment key.
        unsupported_operands |= (left is None) == (right is None)

    results = item["runtime_profiles"] = {}
    active = None
    for label, environment in profiles.items():
        decision = results[label] = _applicability(
            req.marker, inputs, unsupported_operands, environment
        )
        if decision["applicability"] != "active":
            continue
        if active is None:
            if candidates:
                active = _catalog_fields(req, candidates, pin_version)
                if active["highest_satisfying"] is None:
                    active["reason"] = "no-satisfying-version"
                if "patch_candidate" in active:
                    active["resolution_required"] = True
            else:
                active = {"reason": "not-in-catalog"}
        decision.update(active)
    return item
