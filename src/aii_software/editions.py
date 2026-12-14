"""Compare two revisions of the same checkout using the offline inventory."""

import json
from collections import Counter
from pathlib import Path

from .inventory import scan


def _observations(file: dict | None) -> Counter[str]:
    # The same package and version may occur at multiple depths in a single lock.
    return (
        Counter(json.dumps(row, sort_keys=True) for row in file["records"]) if file else Counter()
    )


def _rows(items: Counter[str]) -> list[dict]:
    return [{"count": items[key], "record": json.loads(key)} for key in sorted(items)]


def _identity(file: dict | None) -> dict | None:
    return {key: file[key] for key in ("sha256", "status", "ecosystem")} if file else None


def _coverage(repo: dict) -> dict:
    return {
        "commit": repo["commit"],
        "files": len(repo["files"]),
        "unresolved": [
            {"path": f["path"], "status": f["status"]}
            for f in repo["files"]
            if f["status"] != "parsed"
        ],
    }


def compare_editions(root: Path, before: str, after: str | None = None) -> dict:
    """Inspect each immutable tree and distinguish source changes from derived lock checks."""
    old = scan(root, {}, revision=before)
    new = scan(root, {}, revision=after)
    left, right = ({f["path"]: f for f in repo["files"]} for repo in (old, new))
    changes = []
    for path in sorted(left.keys() | right.keys()):
        previous, current = left.get(path), right.get(path)
        prior, following = _identity(previous), _identity(current)
        a, b = _observations(previous), _observations(current)
        if prior == following and a == b:
            continue
        if prior is None:
            change = "added"
        elif following is None:
            change = "removed"
        elif prior == following:
            change = "derived"
        else:
            change = "modified"
        comparable = all(item is None or item["status"] == "parsed" for item in (previous, current))
        changes.append(
            {
                "path": path,
                "change": change,
                "before": prior,
                "after": following,
                "removed": _rows(a - b) if comparable else None,
                "added": _rows(b - a) if comparable else None,
            }
        )
    initial, final = _coverage(old), _coverage(new)
    return {
        "schema": "aii-software/edition-comparison-v1",
        "repository": old["repository"],
        "before": initial,
        "after": final,
        "complete": all(side["files"] and not side["unresolved"] for side in (initial, final)),
        "changes": changes,
    }
