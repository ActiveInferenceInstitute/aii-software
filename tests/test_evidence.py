"""Keep unresolved inputs visible without turning them into eligible pins."""

import json
import subprocess
from hashlib import sha256

import pytest
from packaging.version import Version

from aii_software.inventory import report
from aii_software.manifests import interpret
from aii_software.propose import ProposalError, propose

DIGEST = "Aa" * 32
HASH = f"--hash=sha256:{DIGEST}"
HASHED = f"Example_Pkg==2.2.0 {HASH}"
CATALOG = {"example-pkg": [Version("2.2.1")]}


def test_hashed_pin_is_an_observation_only(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "requirements.txt").write_text(f"# wheels\n{HASHED} # build\n")
    (first / "uv.lock").write_text('[[package]]\nname="example-pkg"\nversion="2.2.0"')
    (second / "requirements.txt").write_text("example-pkg==2.2.1\n")
    result = report([first, second], CATALOG, None, True)
    assert result["summary"]["file_status"] == {"parsed": 3}
    assert result["summary"]["patch_candidates"] == 0
    assert result["summary"]["uv_match"] == {}
    assert result["observed_pin_divergence"] == {}
    assert result["repositories"][0]["files"][0]["records"] == [
        {
            "line": 2,
            "kind": "hashed-pin",
            "name": "example-pkg",
            "version": "2.2.0",
            "sha256": DIGEST.lower(),
        }
    ]


def commit_manifest(root, path, data):
    file = root / path
    file.parent.mkdir(exist_ok=True)
    file.write_bytes(data)
    for args in (
        ["init", "-q"],
        ["add", path],
        ["-c", "user.name=Example", "-c", "user.email=e@example.org", "commit", "-qm", "Record"],
    ):
        subprocess.run(["git", "-C", root, *args], check=True, capture_output=True)
    return file


def test_standalone_hashed_pin_cannot_be_rewritten(tmp_path):
    data = (HASHED + "\n").encode()
    file = commit_manifest(tmp_path, "requirements.txt", data)
    with pytest.raises(ProposalError, match="only simple"):
        propose(tmp_path, file.name, "example-pkg", sha256(data).hexdigest(), CATALOG)
    assert file.read_bytes() == data


@pytest.mark.parametrize(
    "line",
    [
        HASHED[:-1],
        HASHED + "0",
        HASHED[:-1] + "g",
        HASHED + " " + HASH,
        HASHED.replace("sha256", "sha1"),
        HASHED.replace("==", ">="),
        HASHED.replace("2.2.0", "2.2.*"),
        HASHED.replace("2.2.0", "2.2.0rc1"),
        HASHED.replace("2.2.0", "02.2.0"),
        HASHED.replace("Pkg", "Pkg[extra]"),
        HASHED.replace("Pkg", "Pkg-"),
        HASHED.replace(" " + HASH, " ; os_name == 'nt' " + HASH),
        "bad \\\n" + HASHED,
        HASHED.replace(" ", " \\\n "),
    ],
)
def test_other_hash_forms_remain_partial(line):
    status, rows = interpret("requirements.txt", line.encode(), CATALOG)
    assert status == "partial"
    assert all(r["kind"] == "unsupported" and r["reason"] for r in rows)
    assert DIGEST not in json.dumps(rows)


@pytest.mark.parametrize(
    ("filename", "source", "reason"),
    [
        ("requirements.txt", "-r private.txt", "requirements-include"),
        ("requirements.txt", "--constraint=private.txt", "constraints-include"),
        ("requirements.txt", "-e ./private", "editable"),
        ("requirements.txt", "--index-url https://private", "unsupported-requirement"),
        ("pyproject.toml", '[project]\ndynamic=["dependencies"]', "dynamic"),
        ("Cargo.toml", "[workspace]", "cargo-workspace-or-target"),
        ("bun.lock", "private", "unsupported-format"),
    ],
)
def test_partial_reasons_do_not_echo_values(filename, source, reason):
    status, rows = interpret(filename, source.encode(), {})
    assert status == "partial" and rows[0]["reason"] == reason
    assert "private" not in json.dumps(rows)


def test_direct_reference_redacts_location_and_marker():
    source = b"Example_Pkg @ git+https://private@host/secret ; os_name == 'private'"
    status, rows = interpret("requirements.txt", source, CATALOG)
    assert status == "partial"
    assert rows == [
        {
            "line": 1,
            "kind": "reference",
            "name": "example-pkg",
            "conditional": True,
            "reason": "direct-reference",
        }
    ]


def test_unresolved_locks_keep_names_and_skip_version_comparisons(tmp_path):
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname="Example_Pkg"\nsource={editable="private"}\n'
        '[[package]]\nname="second"\nversion="1.0.0"'
    )
    (tmp_path / "Manifest.toml").write_text('[[deps.SuiteSparse]]\nuuid="private"')
    (tmp_path / "requirements.txt").write_text("example-pkg>=1\nsecond==1.0.0")
    result = report([tmp_path], {}, None, True)
    assert result["summary"]["file_status"] == {"parsed": 1, "partial": 2}
    assert result["summary"]["review_reasons"] == {"missing-version": 2}
    assert result["summary"]["uv_match"] == {"all": 1}
    julia, _, uv = result["repositories"][0]["files"]
    for file, name in [(julia, "SuiteSparse"), (uv, "example-pkg")]:
        assert file["records"][0] == {
            "name": name,
            "kind": "unsupported",
            "reason": "missing-version",
        }
    assert "private" not in json.dumps(result)
    assert interpret("uv.lock", b'[[package]]\nname="invalid name"', {}) == ("invalid", [])


@pytest.mark.parametrize(
    ("filename", "source", "reason"),
    [
        ("pyproject.toml", "[tool.poetry.dependencies]", "poetry-declarations"),
        (
            "pyproject.toml",
            '[dependency-groups]\ndev=[{include-group="qa"}]',
            "nonstring-requirement",
        ),
        ("lean-toolchain", "local/private", "toolchain-format"),
        ("Cargo.lock", '[[package]]\nname="local/private"\nversion="v1"', "lock-name"),
        ("Cargo.lock", '[[package]]\nname="demo"\nversion="private URL"', "lock-version"),
    ],
)
def test_unsupported_structures_keep_partial_status(filename, source, reason):
    status, rows = interpret(filename, source.encode(), {})
    assert status == "partial" and rows[0]["reason"] == reason
    assert "private" not in json.dumps(rows)


def test_git_snapshot_preserves_nested_evidence(tmp_path):
    source = (HASHED + "\n-r private/path.txt\n").encode()
    manifest = commit_manifest(tmp_path, "env/requirements-wheels.txt", source)
    manifest.write_text("other==1.0.0\n")
    result = report([tmp_path], CATALOG, None, False)
    [file] = result["repositories"][0]["files"]
    assert file["sha256"] == sha256(source).hexdigest()
    assert file["path"] == "env/requirements-wheels.txt" and file["status"] == "partial"
    assert file["records"][0]["sha256"] == DIGEST.lower()
    assert result["summary"]["review_reasons"] == {"requirements-include": 1}
    assert "private" not in json.dumps(result)
