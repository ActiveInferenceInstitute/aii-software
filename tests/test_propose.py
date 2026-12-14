import json
import subprocess
from hashlib import sha256

import pytest
from packaging.version import Version

from aii_software.cli import main
from aii_software.inventory import scan
from aii_software.propose import ProposalError, propose

CATALOG = {"a": [Version(x) for x in ["1.1.8", "1.2.1", "1.2.3", "1.3.0", "2.0.0"]]}
FILE = "requirements.txt"


def git(root, *args, stdin=None):
    return subprocess.check_output(
        ["git", "-C", str(root), "-c", "core.hooksPath=/dev/null", *args], input=stdin
    )


def commit(root):
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Example",
        "-c",
        "user.email=example@example.org",
        "commit",
        "--no-gpg-sign",
        "-qm",
        "Example inputs",
    )


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "example"
    root.mkdir()
    git(root, "init", "-q")
    (root / FILE).write_bytes(b"A==1.2.0\nb==1.1.1\n")
    commit(root)
    return root


def digest(root):
    return sha256((root / FILE).read_bytes()).hexdigest()


def test_verified_diff_never_writes(repo, tmp_path, capsys):
    expected = digest(repo)
    catalog = tmp_path / "snapshot.json"
    catalog.write_text(json.dumps({"schema_version": 1, "python": {"a": ["1.2.3", "1.3.0"]}}))
    assert (
        main(
            [
                "propose",
                str(repo),
                "--catalog",
                str(catalog),
                "--path",
                FILE,
                "--package",
                "a",
                "--sha256",
                expected,
            ]
        )
        == 0
    )
    patch = capsys.readouterr().out
    assert "-A==1.2.0\n+A==1.2.3" in patch
    git(repo, "apply", "--check", "-", stdin=patch.encode())
    assert digest(repo) == expected
    assert not git(repo, "status", "--porcelain")


def test_inventory_uses_tracked_commit_and_not_evidence_for_candidates(repo):
    archive = repo / "archive"
    archive.mkdir()
    (archive / FILE).write_text("a==1.2.0\n")
    (repo / "uv.lock").symlink_to(FILE)
    commit(repo)
    old = digest(repo)
    (repo / FILE).write_text("A==1.2.2\n")
    (repo / "Cargo.toml").write_text("ignored")
    result = scan(repo, CATALOG)
    assert result["commit"] == git(repo, "rev-parse", "HEAD").decode().strip()
    evidence, source, symlink = result["files"]
    assert source["sha256"] == old
    assert symlink["status"] == "nonregular"
    assert source["records"][0]["patch_candidate"] == "1.2.3"
    assert "patch_candidate" not in evidence["records"][0]
    with pytest.raises(ProposalError):
        propose(repo, "archive/requirements.txt", "A", old, CATALOG)
    with pytest.raises(ProposalError):
        propose(repo, FILE, "A", old, CATALOG)


@pytest.mark.parametrize(
    "other",
    [
        "a==1.2.3\n",
        "a[extra]==1.2.0\n",
        "a==1.2.0\r\n",
        "a==1.2.0",
        "A==1.2.0\na==1.2.1\n",
        "a==1.2.0\n-r more.txt\n",
        "a==1.2.0; sys_platform == 'darwin'\n",
        "a~=1.2.0\n",
        "a==1.1.9\n",
        "a==1.2.0rc1\n",
        "b==1.2.0\n",
    ],
)
def test_ambiguous_or_ineligible_pin_refused(repo, other):
    (repo / FILE).write_bytes(other.encode())
    commit(repo)
    with pytest.raises(ProposalError):
        propose(repo, FILE, "A", digest(repo), CATALOG)


def test_stale_inputs_refused(repo):
    with pytest.raises(ProposalError):
        propose(repo, FILE, "a", "0" * 64, CATALOG)
    old = (repo / FILE).read_bytes()
    (repo / FILE).write_text("A==1.2.1\n")
    git(repo, "add", FILE)
    (repo / FILE).write_bytes(old)
    with pytest.raises(ProposalError):
        propose(repo, FILE, "a", digest(repo), CATALOG)
    (repo / "uv.lock").write_text("")
    commit(repo)
    with pytest.raises(ProposalError, match="other Python"):
        propose(repo, FILE, "a", digest(repo), CATALOG)


def test_new_competing_input_blocks_even_when_untracked_or_only_staged(repo):
    (repo / "uv.lock").write_bytes(b"")
    with pytest.raises(ProposalError, match="other Python"):
        propose(repo, FILE, "a", digest(repo), CATALOG)
    git(repo, "add", "uv.lock")
    (repo / "uv.lock").unlink()
    with pytest.raises(ProposalError, match="other Python"):
        propose(repo, FILE, "a", digest(repo), CATALOG)


def test_source_data_does_not_leak_from_cli_errors(repo, tmp_path, capsys):
    catalog = tmp_path / "catalog.json"
    catalog.write_text('{"schema_version":1,"python":{"a":["sensitive-input"]}}')
    assert main(["scan", "--catalog", str(catalog), str(repo)]) == 2
    captured = capsys.readouterr()
    assert not captured.out and "sensitive-input" not in captured.err
    catalog.write_text('{"schema_version":1,"python":{"a":["1.2.1"]}}')
    assert (
        main(
            [
                "propose",
                str(repo),
                "--catalog",
                str(catalog),
                "--package",
                "a",
                "--path",
                FILE,
                "--sha256",
                "0" * 64,
            ]
        )
        == 2
    )
    captured = capsys.readouterr()
    assert not captured.out and "stale digest" in captured.err
