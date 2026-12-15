"""Check the declaration without displaying private installation details."""

import json
from hashlib import sha256

import pytest

from aii_software.manifests import interpret


@pytest.mark.parametrize(
    ("file", "body", "value"),
    [
        ("package.json", '{"dependencies":{"tool":"file:../secret"}}', "file:../secret"),
        (
            "Cargo.toml",
            '[dependencies]\ntool={git="https://secret", features=["a"]}',
            {"git": "https://secret", "features": ["a"]},
        ),
        ("Project.toml", '[compat]\ntool=["1","2"]', ["1", "2"]),
    ],
)
def test_declaration_digest(file, body, value):
    status, rows = interpret(file, body.encode(), {})
    assert status == "parsed"
    (row,) = rows
    assert "secret" not in str(rows)
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert row["declaration_sha256"] == sha256(canonical.encode()).hexdigest()


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("package.json", '{"dependencies":{"x":null}}'),
        ("package.json", '{"dependencies":{"x":{"version":"1"}}}'),
        ("Cargo.toml", "[dependencies]\nx=7"),
        ("Cargo.toml", "[dependencies]\nx={version=2026-01-01}"),
        ("Project.toml", "[compat]\nx=[1,2]"),
        ("Project.toml", "[deps]\nx=[]"),
        ("Project.toml", "[compat]\nx=[]"),
    ],
)
def test_malformed_values_are_unresolved(path, body):
    assert interpret(path, body.encode(), {}) == ("invalid", [])
