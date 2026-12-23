"""Real temporary commits and inert wheel headers, including stale published metadata."""

import json
import subprocess
import zipfile
from hashlib import sha256

import pytest

from aii_software.cli import main

PROJECT = b"""[project]
name="A_Demo"
version="1.0"
requires-python=">=3.11,<4"
dependencies=["Example[fast_io]>=2.0,<4"]
[project.optional-dependencies]
test_tools=["Utility>=3"]
all=["Utility>=3"]
empty=[]
"""
HEADERS = b"""Metadata-Version: 2.4
Name: a-demo
Version: 1.0
Requires-Python: <4,>=3.11
Provides-Extra: all
Provides-Extra: test-tools
Provides-Extra: empty
Requires-Dist: example[fast-io]<4,>=2.0
Requires-Dist: utility>=3; extra == "test-tools"
Requires-Dist: utility>=3; extra == "all"

Requires-Dist: description-only
"""


def wheel(root, headers=HEADERS, duplicate=False):
    path = root / "a_demo-1.0-py3-none-any.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("a_demo-1.0.dist-info/METADATA", headers)
        archive.writestr("code.py", "raise AssertionError")
        if duplicate:
            archive.writestr("other-1.dist-info/METADATA", headers)
    return path


def test_head_and_immutable_commit(commit_manifest, tmp_path, capsys):
    manifest = commit_manifest("pyproject.toml", PROJECT)
    artifact = wheel(tmp_path)
    args = ["wheel", str(tmp_path), str(artifact)]
    manifest.write_text("uncommitted")
    assert main(args) == 0
    matched = json.loads(capsys.readouterr().out)
    assert matched["matched"] and len(matched["requirements"]) == 3
    assert matched["source_sha256"] == sha256(PROJECT).hexdigest()
    assert matched["wheel_sha256"] == sha256(artifact.read_bytes()).hexdigest()
    assert matched["metadata_sha256"] == sha256(HEADERS).hexdigest()
    assert (
        matched["commit"]
        == subprocess.check_output(["git", "-C", tmp_path, "rev-parse", "HEAD"], text=True).strip()
    )
    commit_manifest("pyproject.toml", PROJECT.replace(b"Utility>=3", b"Utility>=4"))
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    assert not report["matched"]
    assert {x["profile"] for x in report["requirements"] if x["result"] == "changed"} == {
        "all",
        "test-tools",
    }
    assert main(args + ["--commit", matched["commit"]]) == 0
    assert json.loads(capsys.readouterr().out) == matched
    assert main(args + ["--commit", "main"]) == 2


def test_missing_additional_and_empty_extra(commit_manifest, tmp_path, capsys):
    commit_manifest("pyproject.toml", PROJECT)
    data = (
        HEADERS.replace(b"Provides-Extra: empty\n", b"")
        .replace(b"example[fast-io]", b"different")
        .replace(b">=3.11", b">=3.12")
    )
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path, data))]) == 1
    r = json.loads(capsys.readouterr().out)
    assert {x["result"] for x in r["requirements"]} == {"missing", "additional", "equal"}
    assert not r["extras_match"] and not r["python_match"]


@pytest.mark.parametrize(
    "headers",
    [
        HEADERS.replace(b"utility>=3", b"utility @ https://private.invalid/TOKEN "),
        HEADERS.replace(b"extra ==", b"sys_platform =="),
        HEADERS.replace(b"utility>=3", b"utility===TOKEN"),
        HEADERS.replace(b'"test-tools"', b'"all"'),
        HEADERS.replace(b'"all"', b'"undeclared"'),
        HEADERS.replace(b"Name: a-demo", b"Name: other"),
        HEADERS.replace(b"Version: 1.0", b"Version: 9"),
        HEADERS.replace(b"Version: 1.0", b"Version: 1.0\nVersion: 1.0"),
        HEADERS.replace(b"Provides-Extra: empty", b"Provides-Extra: test_tools"),
        HEADERS.replace(b"Name:", b"TOKEN\nName:"),
    ],
)
def test_reject_bad_metadata(commit_manifest, tmp_path, capsys, headers):
    commit_manifest("pyproject.toml", PROJECT)
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path, headers))]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "TOKEN" not in captured.err and str(tmp_path) not in captured.err


@pytest.mark.parametrize(
    "project",
    [
        PROJECT.replace(b"dependencies=", b'dynamic=["dependencies"]\ndependencies='),
        PROJECT.replace(b"Example[fast_io]>=2.0,<4", b"example; python_version > '3.11'"),
        PROJECT.replace(b"Utility>=3", b"utility @ https://private.invalid/TOKEN"),
        PROJECT.replace(b"empty=[]", b"test-tools=[]"),
        PROJECT.replace(b"empty=[]", b'empty="other"'),
        b"[project]\nversion=5",
    ],
)
def test_reject_ambiguous_source(commit_manifest, tmp_path, capsys, project):
    commit_manifest("pyproject.toml", project)
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path))]) == 2
    assert "TOKEN" not in capsys.readouterr().err


def test_reject_ambiguous_or_unreadable_wheel(commit_manifest, tmp_path, capsys):
    commit_manifest("pyproject.toml", PROJECT)
    artifact = wheel(tmp_path, duplicate=True)
    args = ["wheel", str(tmp_path), str(artifact)]
    assert main(args) == 2
    artifact.write_bytes(b"TOKEN")
    assert main(args) == 2
    artifact.unlink()
    artifact.symlink_to(tmp_path / "pyproject.toml")
    assert main(args) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "TOKEN" not in captured.err


def test_literal_base_is_a_distinct_extra(commit_manifest, tmp_path, capsys):
    project = PROJECT.replace(b"empty=[]", b'base=["example>=3"]')
    commit_manifest("pyproject.toml", project)
    headers = HEADERS.replace(
        b"Provides-Extra: empty",
        b"Provides-Extra: base\nRequires-Dist: example>=3; extra == 'base'",
    )
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path, headers))]) == 0
    report = json.loads(capsys.readouterr().out)
    assert {r["profile"] for r in report["requirements"] if r["name"] == "example"} == {
        None,
        "base",
    }


@pytest.mark.parametrize("limit", ["MAX_METADATA_BYTES", "MAX_WHEEL_BYTES", "MAX_BYTES"])
def test_input_limits(commit_manifest, tmp_path, capsys, monkeypatch, limit):
    commit_manifest("pyproject.toml", PROJECT)
    monkeypatch.setattr("aii_software.wheel." + limit, 8)
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path))]) == 2
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("pinned", [False, True])
def test_nested_manifest_cannot_replace_root(commit_manifest, tmp_path, capsys, pinned):
    commit_manifest("pyproject.toml", PROJECT.replace(b"Utility>=3", b"Utility>=4"))
    commit_manifest("lib/pyproject.toml", PROJECT)
    artifact = wheel(tmp_path)
    revision = subprocess.check_output(
        ["git", "-C", tmp_path, "rev-parse", "HEAD"], text=True
    ).strip()
    args = [str(artifact)]
    if pinned:
        args += ["--commit", revision]
    assert main(["wheel", str(tmp_path), *args]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["commit"] == revision
    assert not report["matched"]
    assert main(["wheel", str(tmp_path / "lib"), *args]) == 2
    assert capsys.readouterr().out == ""


def test_metadata_directory_and_nested_paths_are_not_checkouts(commit_manifest, tmp_path):
    from aii_software.inventory import checkout_root

    commit_manifest("lib/pyproject.toml", PROJECT)
    assert checkout_root(tmp_path)
    assert not checkout_root(tmp_path / "lib")
    assert not checkout_root(tmp_path / ".git")


@pytest.mark.parametrize("field", ["Version", "Name", "metadata-version"])
def test_dynamic_wheel_identity_refused(commit_manifest, tmp_path, capsys, field):
    commit_manifest("pyproject.toml", PROJECT)
    data = HEADERS.replace(b"Name:", b"Dynamic: " + field.encode() + b"\nName:")
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path, data))]) == 2
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("field", ["Requires-Dist", "Requires-Python", "Provides-Extra"])
def test_compare_final_wheel_fields_even_if_builds_may_vary(
    commit_manifest, tmp_path, capsys, field
):
    commit_manifest("pyproject.toml", PROJECT)
    data = HEADERS.replace(b"Name:", b"Dynamic: " + field.encode() + b"\nName:")
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path, data))]) == 0
    data = data.replace(b"utility>=3", b"utility>=2")
    assert main(["wheel", str(tmp_path), str(wheel(tmp_path, data))]) == 1


def test_dotted_distribution_name_accepts_normalized_dist_info(tmp_path):
    """packaging accepts `my.pkg-1.0`; its dist-info directory is `my_pkg-1.0`."""
    from aii_software.wheel import metadata

    artifact = tmp_path / "my.pkg-1.0-py3-none-any.whl"
    headers = b"Metadata-Version: 2.4\nName: my-pkg\nVersion: 1.0\n"
    with zipfile.ZipFile(artifact, "w") as archive:
        archive.writestr("my_pkg-1.0.dist-info/METADATA", headers)

    data, returned = metadata(artifact, {"name": "my.pkg", "version": "1.0"})

    assert returned == headers
    assert data == artifact.read_bytes()

