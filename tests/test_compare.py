"""Read historical evidence without changing checkouts or accepting incomplete reports."""

import json
import subprocess
from hashlib import sha256

import pytest

from aii_software.cli import main


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args]).decode().strip()


def head(root):
    return git(root, "rev-parse", "HEAD")


def compare(root, previous, capsys, expected=0, *more):
    assert main(["compare", str(root), "--before", previous, *more]) == expected
    capture = capsys.readouterr()
    assert not capture.err
    return json.loads(capture.out)


def test_two_nested_copies_and_staged_edits(commit_manifest, tmp_path, capsys, monkeypatch):
    path = "examples/vfe/package-lock.json"
    first = {
        "node_modules/x": {"version": "1.0.0"},
        "node_modules/a/node_modules/x": {"version": "1.0.0"},
    }
    commit_manifest(path, json.dumps({"packages": first}).encode())
    prev = head(tmp_path)
    new = b'{"packages":{"node_modules/x":{"version":"1.0.0"}}}'
    file = commit_manifest(path, new)
    current = head(tmp_path)
    result = compare(tmp_path, prev, capsys)
    (row,) = result["changes"]
    assert row["path"] == path and row["change"] == "modified"
    assert row["after"]["sha256"] == sha256(new).hexdigest()
    assert row["removed"] == [
        {"count": 1, "record": {"kind": "locked", "name": "x", "version": "1.0.0"}}
    ]
    assert row["added"] == []
    commit_manifest("requirements.txt", b"package==3\n")
    file.write_bytes(b"secret")
    git(tmp_path, "add", path)
    file.write_bytes(b"local")
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "nonexistent"))
    assert compare(tmp_path, prev, capsys, 0, "--after", current) == result
    assert file.read_bytes() == b"local"


def test_unchanged_coordinates_and_relocated_locks(commit_manifest, tmp_path, capsys):
    first = (
        b'{"packages":{"node_modules/x":{"version":"1.0.0","resolved":"https://private.example"}}}'
    )
    file = commit_manifest("package-lock.json", first)
    old = head(tmp_path)
    commit_manifest("package-lock.json", first.replace(b"private", b"other"))
    pair = compare(tmp_path, old, capsys)
    assert "private" not in json.dumps(pair) and "other.example" not in json.dumps(pair)
    (row,) = pair["changes"]
    assert row["change"] == "modified" and not row["added"] and not row["removed"]
    git(tmp_path, "rm", file.name)
    commit_manifest("app/package-lock.json", first)
    rows = compare(tmp_path, old, capsys)["changes"]
    assert [(r["path"], r["change"]) for r in rows] == [
        ("app/package-lock.json", "added"),
        ("package-lock.json", "removed"),
    ]


def test_partial_or_empty_inventory_never_reports_complete(commit_manifest, tmp_path, capsys):
    commit_manifest("README.md", b"no manifest")
    empty = head(tmp_path)
    assert not compare(tmp_path, empty, capsys, 1)["complete"]
    commit_manifest("package.json", b'{"private.example":}')
    bad = head(tmp_path)
    result = compare(tmp_path, bad, capsys, 1)
    assert result["changes"] == [] and not result["complete"]
    assert result["before"]["unresolved"][0]["path"] == "package.json"
    commit_manifest("package.json", b'{"name":"fine"}')
    assert not compare(tmp_path, bad, capsys, 1)["complete"]
    assert compare(tmp_path, head(tmp_path), capsys)["complete"]


def test_lock_only_change_also_changes_derived_observations(commit_manifest, tmp_path, capsys):
    commit_manifest("requirements.txt", b"some-dep==2\n")
    lock = b'[[package]]\nname="some-dep"\nversion="2"\n'
    commit_manifest("uv.lock", lock)
    old = head(tmp_path)
    commit_manifest("uv.lock", lock.replace(b'"2"', b'"3"'))
    req, uv = compare(tmp_path, old, capsys)["changes"]
    assert req["change"] == "derived" and req["before"] == req["after"]
    assert req["removed"][0]["record"]["uv_match"] == "all"
    assert req["added"][0]["record"]["uv_match"] == "none"
    assert uv["change"] == "modified"


@pytest.mark.parametrize("revision", ["", "main", "HEAD", "0" * 7, "0" * 40, "0" * 64, "--help"])
def test_bad_revision_gets_no_report(commit_manifest, tmp_path, capsys, revision):
    commit_manifest("requirements.txt", b"package==1\n")
    assert main(["compare", str(tmp_path), "--before=" + revision]) == 2
    assert not capsys.readouterr().out


def test_nested_checkout_is_not_a_repository(commit_manifest, tmp_path, capsys):
    commit_manifest("app/requirements.txt", b"x==2\n")
    assert main(["compare", str(tmp_path / "app"), "--before", head(tmp_path)]) == 2
    assert not capsys.readouterr().out


def test_unavailable_git_objects_keep_other_files_visible(
    tmp_path, commit_manifest, monkeypatch, capsys
):
    from aii_software import inventory

    commit_manifest("requirements.txt", b"package==1\n")
    commit_manifest("package-lock.json", b'{"packages":{}}')
    old = head(tmp_path)
    commit_manifest("package-lock.json", b'{"packages":{"node_modules/y":{"version":"1.2.3"}}}')
    real = inventory.git

    def git_listing(root, *args):
        value = real(root, *args)
        if args == ("ls-tree", "-rlz", old):
            meta, path = value.split(b"\t", 1)
            assert path.startswith(b"package-lock.json")
            return meta.rsplit(b" ", 1)[0] + b" BAD\t" + path
        return value

    monkeypatch.setattr(inventory, "git", git_listing)
    result = compare(tmp_path, old, capsys, 1)
    assert result["before"]["unresolved"] == [
        {"path": "package-lock.json", "status": "unavailable"}
    ]
    assert result["before"]["files"] == 2
    (delta,) = result["changes"]
    assert delta["before"]["sha256"] is None
    assert delta["added"] is None and delta["removed"] is None


def test_fixture_has_no_historical_revision(tmp_path):
    from aii_software.inventory import scan

    with pytest.raises(ValueError):
        scan(tmp_path, {}, True, revision="a" * 40)


def test_unchanged_partial_file_and_removal_are_not_clean(commit_manifest, tmp_path, capsys):
    commit_manifest("requirements.txt", b"-r other.txt\n")
    old = head(tmp_path)
    assert compare(tmp_path, old, capsys, 1)["changes"] == []
    git(tmp_path, "rm", "requirements.txt")
    commit_manifest("pyproject.toml", b"[project]\ndependencies=[]\n")
    result = compare(tmp_path, old, capsys, 1)
    assert result["before"]["unresolved"][0]["status"] == "partial"
    removed = result["changes"][-1]
    assert removed["change"] == "removed" and removed["removed"] is None


@pytest.mark.parametrize(
    ("path", "old", "new", "scope", "name"),
    [
        (
            "package.json",
            '{"devDependencies":{"@org/view":"^1"}}',
            '{"devDependencies":{"@org/view":"^2"}}',
            "devDependencies",
            "@org/view",
        ),
        (
            "Cargo.toml",
            '[dev-dependencies]\nhelper="1"',
            "[dev-dependencies]\nhelper={workspace=true}",
            "dev-dependencies",
            "helper",
        ),
        ("Project.toml", '[compat]\njulia="1.10"', '[compat]\njulia="1.11"', "compat", "julia"),
        ("Project.toml", '[deps]\nModel="uuid-a"', '[deps]\nModel="uuid-b"', "deps", "Model"),
    ],
)
def test_declaration_value_changes(commit_manifest, tmp_path, capsys, path, old, new, scope, name):
    commit_manifest(path, old.encode())
    previous = head(tmp_path)
    commit_manifest(path, new.encode())
    (change,) = compare(tmp_path, previous, capsys)["changes"]
    (before,) = change["removed"]
    (after,) = change["added"]
    for entry in (before, after):
        assert entry["count"] == 1
        row = entry["record"]
        assert (row["name"], row["scope"], row["kind"]) == (name, scope, "declaration")
        assert len(row["declaration_sha256"]) == 64
    assert before != after


@pytest.mark.parametrize(
    ("path", "template"),
    [
        ("requirements.txt", b"engine==2; %s\n"),
        ("pyproject.toml", b'[project]\ndependencies=["""engine==2; %s"""]\n'),
    ],
)
def test_python_marker_changes(commit_manifest, tmp_path, capsys, path, template):
    commit_manifest(path, template % b'python_version < "3.12"')
    original = head(tmp_path)
    commit_manifest(path, template % b"python_version  <  '3.12'")
    reformatted = head(tmp_path)
    (formatting,) = compare(tmp_path, original, capsys)["changes"]
    assert formatting["change"] == "modified"
    assert formatting["added"] == formatting["removed"] == []

    commit_manifest(path, template % b"python_version  <  '3.13'")
    (change,) = compare(tmp_path, reformatted, capsys)["changes"]
    assert change["path"] == path and change["change"] == "modified"
    (before,) = change["removed"]
    (after,) = change["added"]
    for entry in (before, after):
        assert entry["count"] == 1
        row = entry["record"]
        assert row["name"] == "engine" and row["kind"] == "pin"
        assert row["constraint"] == "==2" and row["conditional"] is True
        assert len(row["declaration_sha256"]) == 64
    assert before["record"]["declaration_sha256"] != after["record"]["declaration_sha256"]
    rendered = json.dumps(change)
    assert all(value not in rendered for value in ("python_version", "3.12", "3.13"))


def test_marker_literal_does_not_become_an_alternative(commit_manifest, tmp_path, capsys):
    commit_manifest("requirements.txt", b"""engine; os_name == 'posix" or os_name == "nt'\n""")
    previous = head(tmp_path)
    commit_manifest("requirements.txt", b'engine; os_name == "posix" or os_name == "nt"\n')
    (change,) = compare(tmp_path, previous, capsys)["changes"]
    (before,) = change["removed"]
    (after,) = change["added"]
    assert before["record"]["declaration_sha256"] != after["record"]["declaration_sha256"]
    assert "posix" not in json.dumps(change)


def test_cargo_reorder_keeps_value_digest(commit_manifest, tmp_path, capsys):
    commit_manifest("Cargo.toml", b'[dependencies]\nx={features=["a","b"],version="1"}')
    previous = head(tmp_path)
    commit_manifest("Cargo.toml", b'[dependencies.x]\nversion="1"\nfeatures=["a","b"]')
    (change,) = compare(tmp_path, previous, capsys)["changes"]
    assert change["change"] == "modified"
    assert change["added"] == change["removed"] == []
