"""Corroborate source declarations without exposing locations or installing packages."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from packaging.version import Version

from aii_software.inventory import report
from aii_software.manifests import interpret
from aii_software.propose import ProposalError, propose

REV = "a" * 40
DIGEST = "b" * 64
ORIGIN = "https://private.example/team/engine.git"
WHEEL = "https://private.example/wheels/engine-1.0.0-py3-none-any.whl"
GIT_REQ = f"git+{ORIGIN}@{REV}"
WHEEL_REQ = f"{WHEEL}#sha256={DIGEST}"
GIT_LOCK = f'source={{git="{ORIGIN}?rev={REV}#{REV}"}}'
WHEEL_LOCK = f'source={{url="{WHEEL}"}}\nwheels=[{{url="{WHEEL}",hash="sha256:{DIGEST}"}}]'
PACKAGE = '[[package]]\nname="ENGINE"\nversion="1.0.0"\n'


def scan(tmp_path: Path, reference: str, sources: list[str]):
    (tmp_path / "requirements.txt").write_text(f"engine @ {reference}\n")
    (tmp_path / "uv.lock").write_text("".join(PACKAGE + src + "\n" for src in sources))
    doc = report([tmp_path], {"engine": [Version("1.0.1")]}, None, True)
    for secret in ("private", "password", "token", REV, DIGEST, "_source_pin"):
        assert secret not in json.dumps(doc)
    assert doc["summary"]["uv_match"] == {}
    assert doc["summary"]["patch_candidates"] == 0
    assert not doc["observed_pin_divergence"]
    file, _ = doc["repositories"][0]["files"]
    assert file["status"] == "partial"
    [row] = file["records"]
    assert row["kind"] == "reference" and row["reason"] == "direct-reference"
    assert "catalog_max" not in row and "uv_versions" not in row
    assert doc["summary"]["uv_source_match"] == {row["uv_source_match"]: 1}
    return row


@pytest.mark.parametrize(
    ("reference", "source", "kind"),
    [(GIT_REQ, GIT_LOCK, "git"), (WHEEL_REQ, WHEEL_LOCK, "wheel")],
)
def test_origin_and_content_both_matter(tmp_path, reference, source, kind):
    row = scan(tmp_path, reference, [source])
    assert row["source_kind"] == kind
    assert row["uv_source_match"] == "match"
    assert (
        scan(tmp_path, reference, [source.replace("team/", "other/").replace("wheels/", "src/")])[
            "uv_source_match"
        ]
        == "mismatch"
    )
    changed = source.replace(REV, "c" * 40).replace(DIGEST, "d" * 64)
    assert scan(tmp_path, reference, [changed])["uv_source_match"] == "mismatch"
    assert scan(tmp_path, reference, [source, changed])["uv_source_match"] == "ambiguous"
    assert scan(tmp_path, reference, [source, source])["uv_source_match"] == "ambiguous"


@pytest.mark.parametrize(
    ("reference", "lock"),
    [
        (GIT_REQ[:-1], GIT_LOCK),
        (GIT_REQ + "a", GIT_LOCK),
        (GIT_REQ.replace(REV, "main"), GIT_LOCK),
        (GIT_REQ.replace("https://", "https://token:password@"), GIT_LOCK),
        (GIT_REQ + "#subdirectory=private", GIT_LOCK),
        (GIT_REQ + " ; os_name == 'private'", GIT_LOCK),
        (GIT_REQ, GIT_LOCK.replace("?rev=", "?tag=")),
        (GIT_REQ, GIT_LOCK.replace("#" + REV, "#" + "e" * 40)),
        (GIT_REQ, GIT_LOCK.replace("https://", "https://token@")),
        (GIT_REQ, GIT_LOCK.replace("}", ',registry="private"}')),
        (WHEEL_REQ, WHEEL_LOCK.replace("sha256:", "md5:")),
        (WHEEL_REQ, WHEEL_LOCK.replace("wheels/", "other/", 1)),
        (WHEEL_REQ, WHEEL_LOCK.replace("wheels=[", 'wheels=[{url="private"},')),
        (WHEEL_REQ + "&token=private", WHEEL_LOCK),
        (WHEEL_REQ.replace(".whl", ".tar.gz"), WHEEL_LOCK),
        (WHEEL_REQ, 'source={registry="private"}'),
        (GIT_REQ, GIT_LOCK + '\nresolution-markers=["private"]'),
        (WHEEL_REQ, WHEEL_LOCK + '\nsdist={url="private"}'),
        (GIT_REQ, "source=[]"),
        (GIT_REQ, "source={git=17}"),
        (WHEEL_REQ, WHEEL_LOCK.replace('hash="sha256:', 'other="sha256:')),
        (WHEEL_REQ.replace("wheels/", "../"), WHEEL_LOCK.replace("wheels/", "../")),
    ],
)
def test_insufficient_evidence_never_gives_a_verdict(tmp_path, reference, lock):
    assert scan(tmp_path, reference, [lock])["uv_source_match"] == "unavailable"


def test_git_source_is_selected_at_the_same_committed_path(tmp_path, commit_manifest):
    file = commit_manifest("requirements.txt", f"engine @ {GIT_REQ}\n".encode())
    sub = tmp_path / "nested"
    sub.mkdir()
    commit_manifest("nested/uv.lock", (PACKAGE + GIT_LOCK).encode())
    commit_manifest(
        "nested/pyproject.toml",
        f'[project]\ndependencies=["engine @ {GIT_REQ}"]'.encode(),
    )
    file.write_text("other==2.0.0")
    (sub / "uv.lock").write_text("bad edit")
    doc = report([tmp_path], {}, None, False)
    assert doc["summary"]["uv_source_match"] == {"unavailable": 1, "match": 1}
    nested, lock, root = doc["repositories"][0]["files"]
    assert nested["records"][0]["uv_source_match"] == "match"
    assert root["records"][0]["uv_source_match"] == "unavailable"
    assert lock["records"][0] == {"kind": "locked", "name": "engine", "version": "1.0.0"}


def test_poetry_rows_do_not_supply_uv_source_evidence():
    status, records = interpret("poetry.lock", (PACKAGE + GIT_LOCK).encode(), {})
    assert status == "parsed"
    assert records == [{"kind": "locked", "name": "engine", "version": "1.0.0"}]


@pytest.mark.parametrize("reference", [GIT_REQ, WHEEL_REQ])
def test_standalone_direct_source_cannot_be_rewritten(tmp_path, commit_manifest, reference):
    data = f"engine @ {reference}\n".encode()
    file = commit_manifest("requirements.txt", data)
    with pytest.raises(ProposalError, match="only simple"):
        propose(
            tmp_path, file.name, "engine", sha256(data).hexdigest(), {"engine": [Version("1.0.1")]}
        )
    assert file.read_bytes() == data


def test_source_comparison_stays_separate_from_version_comparison(tmp_path):
    (tmp_path / "requirements.txt").write_text(
        f"engine @ {GIT_REQ.replace(REV, REV.upper())}\nengine>=1\n"
    )
    (tmp_path / "uv.lock").write_text(PACKAGE + GIT_LOCK)
    doc = report([tmp_path], {}, None, True)
    assert doc["summary"]["uv_source_match"] == {"match": 1}
    assert doc["summary"]["uv_match"] == {"all": 1}
    (tmp_path / "uv.lock").write_text(PACKAGE + GIT_LOCK + '\n[[package]]\nname="engine"')
    doc = report([tmp_path], {}, None, True)
    assert doc["summary"]["uv_source_match"] == {"ambiguous": 1}
