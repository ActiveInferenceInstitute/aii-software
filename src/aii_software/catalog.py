"""Load the explicitly approved candidate set. Never consult a live index."""

import json
from hashlib import sha256
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from .source_pins import declared_pin

Catalog = dict[str, list[Version]]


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


def describe(req: Requirement, catalog: Catalog) -> dict:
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
    if req.marker or name not in catalog:
        return item
    candidates = catalog[name]
    item["catalog_max"] = str(candidates[-1])
    compatible = [v for v in candidates if spec.contains(v)]
    item["highest_satisfying"] = str(compatible[-1]) if compatible else None
    if exact and pin is not None and not req.extras:
        patch = patch_candidate(Version(pin.version), candidates)
        if patch:
            item["patch_candidate"] = str(patch)
    return item
