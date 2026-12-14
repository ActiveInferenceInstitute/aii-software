"""Compare a narrow subset of direct sources without retaining their locations."""

import re
from hashlib import sha256

# Exact ASCII paths only. Reject credentials, queries, escapes and dot segments.
ORIGIN = r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+"
COMMIT = r"([0-9a-fA-F]{40})"
DIGEST = r"([0-9a-fA-F]{64})"
GIT_REQUEST = re.compile(rf"git\+({ORIGIN})@{COMMIT}")
GIT_LOCK = re.compile(rf"({ORIGIN})\?rev={COMMIT}#{COMMIT}")
WHEEL_URL = re.compile(rf"{ORIGIN}\.whl")
WHEEL_REQUEST = re.compile(rf"({WHEEL_URL.pattern})#sha256={DIGEST}")
WHEEL_HASH = re.compile(rf"sha256:{DIGEST}")
Pin = tuple[str, str]


def _pin(kind: str, url: str, content: str) -> dict[str, Pin]:
    """A temporary comparison key. Only the kind and comparison outcome are reported."""
    key = sha256(f"{url}\0{content.lower()}".encode("ascii")).hexdigest()
    return {"_source_pin": (kind, key)}


def declared_pin(url: str) -> dict[str, Pin]:
    if match := GIT_REQUEST.fullmatch(url):
        return _pin("git", match[1], match[2])
    if match := WHEEL_REQUEST.fullmatch(url):
        return _pin("wheel", match[1], match[2])
    return {}


def locked_pin(package: dict) -> dict[str, Pin]:
    if {"marker", "markers", "resolution-markers", "sdist"}.intersection(package):
        return {}
    source = package.get("source")
    if not isinstance(source, dict) or len(source) != 1:
        return {}
    git = source.get("git")
    if isinstance(git, str):
        match = GIT_LOCK.fullmatch(git)
        if match and match[2].lower() == match[3].lower():
            return _pin("git", match[1], match[2])
        return {}
    url = source.get("url")
    wheels = package.get("wheels")
    if (
        isinstance(url, str)
        and WHEEL_URL.fullmatch(url)
        and isinstance(wheels, list)
        and len(wheels) == 1
        and isinstance(wheels[0], dict)
        and wheels[0].get("url") == url
    ):
        digest = wheels[0].get("hash")
        if isinstance(digest, str) and (match := WHEEL_HASH.fullmatch(digest)):
            return _pin("wheel", url, match[1])
    return {}


def source_match(declared: Pin | None, candidates: list[Pin | None]) -> str:
    if not declared or not candidates:
        return "unavailable"
    if len(candidates) > 1:
        return "ambiguous"
    if candidates[0] is None:
        return "unavailable"
    return "match" if declared == candidates[0] else "mismatch"
