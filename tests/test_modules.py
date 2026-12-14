"""A distribution name and version cannot identify a particular implementation."""

import json
import stat
import subprocess
import zipfile

import pytest

from aii_software.cli import main

SOURCE = b'[project]\nname="distribution"\nversion="1.0"\n'
HEADER = "Metadata-Version: 2.4\nName: distribution\nVersion: 1.0\n\n"
FILES = {"sample/__init__.py": b"raise AssertionError", "sample/logic.py": b"score = 4"}


def trial(root, members, symlink=False):
    artifact = root / "distribution-1.0-py3-none-any.whl"
    with zipfile.ZipFile(artifact, "w", compression=zipfile.ZIP_DEFLATED) as wheel:
        wheel.writestr("distribution-1.0.dist-info/METADATA", HEADER)
        for name, content in members.items():
            if symlink and name == "sample/logic.py":
                link = zipfile.ZipInfo(name)
                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                wheel.writestr(link, content)
            else:
                wheel.writestr(name, content)
    return ["wheel", str(root), str(artifact)]


@pytest.fixture
def sources(commit_manifest):
    commit_manifest("pyproject.toml", SOURCE)
    for name, content in FILES.items():
        commit_manifest("src/" + name, content)
    return commit_manifest


def test_unmodified_metadata_can_hide_changed_module(sources, tmp_path, capsys):
    args = trial(tmp_path, FILES)
    old = subprocess.check_output(["git", "-C", tmp_path, "rev-parse", "HEAD"], text=True).strip()
    file = sources("src/sample/logic.py", b"score = 5")
    file.write_bytes(FILES["sample/logic.py"])
    assert main(args) == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["matched"] and "modules" not in meta
    args += ["--package", "sample"]
    assert main(args) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["wheel_sha256"] == meta["wheel_sha256"]
    assert not result["matched"] and result["metadata_match"]
    assert [row["result"] for row in result["modules"]] == ["equal", "changed"]
    assert main(args + ["--commit", old]) == 0
    assert json.loads(capsys.readouterr().out)["matched"]


def test_missing_and_added_modules(sources, tmp_path, capsys):
    args = trial(tmp_path, {"sample/extra.py": b"TOKEN", "other/__init__.py": b""})
    assert main(args + ["--package", "sample"]) == 1
    out = capsys.readouterr().out
    assert "TOKEN" not in out
    assert [r["result"] for r in json.loads(out)["modules"]] == ["missing", "additional", "missing"]


@pytest.mark.parametrize(
    "bad", ["another", "/sample", "sample.lib", "Sample", "../sample", "sample/", ""]
)
def test_wrong_or_absent_source_package(sources, tmp_path, capsys, bad):
    assert main(trial(tmp_path, FILES) + ["--package", bad]) == 2
    assert not capsys.readouterr().out


@pytest.mark.parametrize(
    "path",
    [
        "sample/../foreign.py",
        "sample//bad.py",
        "sample/Logic.py",
        "sample.py",
        "distribution-1.0.data/purelib/sample/other.py",
    ],
)
def test_ambiguous_layout(sources, tmp_path, capsys, path):
    assert main(trial(tmp_path, {**FILES, path: b""}) + ["--package", "sample"]) == 2
    assert not capsys.readouterr().out


def test_symlink_and_duplicate_entries_refused(sources, tmp_path):
    assert main(trial(tmp_path, FILES, True) + ["--package", "sample"]) == 2
    args = trial(tmp_path, FILES)
    with zipfile.ZipFile(args[2], "a") as archive, pytest.warns(UserWarning):
        archive.writestr("sample/logic.py", b"score = 4")
    assert main(args + ["--package", "sample"]) == 2


def test_byte_limit_applies_to_both_sides(sources, tmp_path, monkeypatch):
    monkeypatch.setattr("aii_software.modules.MAX_TOTAL", 1)
    assert main(trial(tmp_path, FILES) + ["--package", "sample"]) == 2


def test_wheel_bytes_are_bounded_independently(sources, tmp_path, monkeypatch):
    monkeypatch.setattr("aii_software.modules.MAX_TOTAL", 100)
    args = trial(tmp_path, {**FILES, "sample/large.py": b"x" * 100})
    assert main(args + ["--package", "sample"]) == 2


def test_metadata_disagreement_still_blocks_matching_modules(sources, tmp_path, capsys):
    sources("pyproject.toml", SOURCE + b'dependencies=["example>=1"]\n')
    args = trial(tmp_path, FILES)
    assert main(args + ["--package", "sample"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert not result["metadata_match"] and not result["matched"]
    assert all(row["result"] == "equal" for row in result["modules"])
