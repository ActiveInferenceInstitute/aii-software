import json
import subprocess
import sys
from hashlib import sha256

import pytest
from packaging.markers import Marker, UndefinedComparison
from packaging.version import Version

from aii_software.catalog import runtime_profiles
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


def test_runtime_review_keeps_versions_and_resolution_profile_specific(repo, tmp_path, capsys):
    path = repo / FILE
    committed = (
        b'a==1.2.0; python_version < "3.15"\n'
        b'a==2.0.0; python_version >= "3.15" and python_full_version >= "3.15.1"\n'
        b'a==3.0.0; python_full_version >= "3.15.2"\n'
        b'a==4.0.0; python_version >= "3.15" or sys_platform == "linux"\n'
        b'a==5.0.0; extra == ""\n'
        b"a==1.2.0; python_version == python_version\n"
        b'a==1.2.0; "x" == "x"\n'
        b"missing>=1\n"
    )
    path.write_bytes(committed)
    (repo / "archive").mkdir()
    (repo / "archive" / FILE).write_bytes(committed)
    (repo / "pyproject.toml").write_text('[project]\ndependencies = ["a>10"]\n')
    commit(repo)
    revision = git(repo, "rev-parse", "HEAD")
    path.write_bytes(b"a==7.0.0\n")
    git(repo, "add", FILE)
    path.write_bytes(b"a==8.0.0\n")
    untracked = repo / "constraints.txt"
    untracked.write_bytes(b"a==9.0.0\n")
    before = git(repo, "status", "--porcelain")
    index = git(repo, "show", ":" + FILE)

    catalog = tmp_path / "snapshot.json"
    catalog.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "python": {"a": ["1.2.0", "1.2.1", "2.0.0", "2.0.1", "3.0.0", "4.0.1", "5.0.1"]},
            }
        )
    )
    assert (
        main(
            [
                "scan",
                str(repo),
                "--catalog",
                str(catalog),
                "--baseline-python",
                "3.11.9",
                "--advancement-python",
                "3.15.1",
            ]
        )
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    assert report["catalog_sha256"] == sha256(catalog.read_bytes()).hexdigest()
    assert report["runtime_review"]["profiles"] == {
        "baseline": {"python_version": "3.11", "python_full_version": "3.11.9"},
        "advancement": {"python_version": "3.15", "python_full_version": "3.15.1"},
    }
    assert set(report["runtime_review"]["consumer_checks_required"]) == {
        "resolution",
        "installation",
        "numerical-replay",
        "acceptance",
    }
    reviewed = report["repositories"][0]
    assert reviewed["commit"] == revision.decode().strip()
    assert {entry["path"] for entry in reviewed["files"]} == {
        "archive/requirements.txt",
        "pyproject.toml",
        FILE,
    }
    archive, project, source = reviewed["files"]
    assert source["sha256"] == archive["sha256"] == sha256(committed).hexdigest()
    assert "runtime_profiles" not in archive["records"][1]
    assert all("patch_candidate" not in row for row in source["records"])
    baseline, advancement, later, platform, extra, two_variables, two_literals, missing = (
        row["runtime_profiles"] for row in source["records"]
    )
    excluded = {"applicability": "excluded", "reason": "marker-false"}
    unresolved = {"applicability": "unresolved", "reason": "unknown-marker-input"}
    assert baseline["baseline"]["highest_satisfying"] == "1.2.0"
    assert baseline["baseline"]["patch_candidate"] == "1.2.1"
    assert baseline["advancement"] == advancement["baseline"] == excluded
    assert advancement["advancement"]["highest_satisfying"] == "2.0.0"
    assert advancement["advancement"]["patch_candidate"] == "2.0.1"
    assert advancement["advancement"]["resolution_required"]
    assert later == {"baseline": excluded, "advancement": excluded}
    assert platform == extra == {"baseline": unresolved, "advancement": unresolved}
    unsupported = {"applicability": "unresolved", "reason": "unsupported-marker-comparison"}
    assert two_variables == two_literals == {"baseline": unsupported, "advancement": unsupported}
    for label in ("baseline", "advancement"):
        assert missing[label] == {"applicability": "active", "reason": "not-in-catalog"}
        range_result = project["records"][0]["runtime_profiles"][label]
        assert range_result["highest_satisfying"] is None
        assert range_result["reason"] == "no-satisfying-version"

    assert path.read_bytes() == b"a==8.0.0\n"
    assert untracked.read_bytes() == b"a==9.0.0\n"
    assert git(repo, "show", ":" + FILE) == index == b"a==7.0.0\n"
    assert git(repo, "show", "HEAD:" + FILE) == committed
    assert git(repo, "rev-parse", "HEAD") == revision
    assert git(repo, "status", "--porcelain") == before


@pytest.mark.parametrize(
    "marker_source",
    [
        pytest.param('"unknown" == python_version', id="reversed-non-version"),
        pytest.param(f'python_version >= "{"9" * 4301}"', id="oversized-version-component"),
    ],
)
def test_runtime_review_keeps_manifest_after_invalid_version_marker(repo, marker_source):
    (repo / FILE).write_text(f"demo==1.2.0; {marker_source}\na==1.2.0\n")
    commit(repo)

    profiles = runtime_profiles("3.11.9", "3.15.1")
    marker = Marker(marker_source)
    expected = {}
    original_limit = sys.get_int_max_str_digits()
    try:
        sys.set_int_max_str_digits(4300)
        (source,) = scan(repo, CATALOG, profiles=profiles)["files"]
        for label, environment in profiles.items():
            try:
                applies = marker.evaluate(environment)
            except (UndefinedComparison, ValueError):
                expected[label] = {
                    "applicability": "unresolved",
                    "reason": "unsupported-marker-comparison",
                }
            else:
                assert not applies
                expected[label] = {"applicability": "excluded", "reason": "marker-false"}
    finally:
        sys.set_int_max_str_digits(original_limit)
    assert source["status"] == "parsed"
    conditional, ordinary = source["records"]
    assert (conditional["line"], conditional["name"], conditional["constraint"]) == (
        1,
        "demo",
        "==1.2.0",
    )
    assert conditional["conditional"]
    assert conditional["runtime_profiles"] == expected
    assert (ordinary["line"], ordinary["name"]) == (2, "a")
    for label in profiles:
        pin = ordinary["runtime_profiles"][label]
        assert pin["applicability"] == "active"
        assert pin["patch_candidate"] == "1.2.3"
        assert pin["resolution_required"] is True


@pytest.mark.parametrize(
    ("baseline", "advancement", "with_catalog"),
    [
        ("3.11.9", None, True),
        (None, "3.15.1", True),
        ("3.11.9", "3.15.1", False),
        ("3.11", "3.15.1", True),
        ("3.15.1", "3.11.9", True),
    ],
)
def test_runtime_review_requires_two_explicit_ordered_profiles(
    repo, tmp_path, capsys, baseline, advancement, with_catalog
):
    args = ["scan", str(repo)]
    if with_catalog:
        catalog = tmp_path / "snapshot.json"
        catalog.write_text('{"schema_version": 1, "python": {}}')
        args += ["--catalog", str(catalog)]
    if baseline is not None:
        args += ["--baseline-python", baseline]
    if advancement is not None:
        args += ["--advancement-python", advancement]
    assert main(args) == 2
    assert not capsys.readouterr().out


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
