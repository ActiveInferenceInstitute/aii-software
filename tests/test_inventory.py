import json
from hashlib import sha256
from pathlib import Path

import pytest
from packaging.version import Version

from aii_software.catalog import load
from aii_software.cli import main
from aii_software.inventory import report
from aii_software.manifests import ecosystem, interpret

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def test_fixture_cli(capsys):
    catalog = EXAMPLES / "catalog.json"
    assert main(["scan", "--files", "--catalog", str(catalog), str(EXAMPLES / "toy")]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["catalog_sha256"] == sha256(catalog.read_bytes()).hexdigest()
    repo = result["repositories"][0]
    assert repo["commit"] is None
    spec, requirement = repo["files"]
    assert spec["records"][0]["highest_satisfying"] == "2.0.1"
    assert spec["records"][1]["conditional"] is True
    assert "catalog_max" not in spec["records"][1]
    assert requirement["records"][0]["patch_candidate"] == "2.0.1"
    assert result["summary"]["patch_candidates"] == 1


@pytest.mark.parametrize(
    "bad_json",
    [
        '{"schema_version":1,"python":{"foo":["1"],"Foo":["1"]}}',
        '{"schema_version":1,"python":{"bar":["2.0.2.dev1"]}}',
        '{"schema_version":1,"python":{"bar":["2.0.2+local"]}}',
        '{"schema_version":1,"python":{"bar":["1.2","1.2.0"]}}',
        '{"schema_version":1,"python":{"bar":[2]}}',
        '{"schema_version":1,"python":{"bar":[]}}',
        '{"schema_version":true,"python":{}}',
        '{"schema_version":1,"python":{},"python":{}}',
    ],
)
def test_reject_bad_catalog(tmp_path, bad_json):
    path = tmp_path / "snapshot.json"
    path.write_text(bad_json)
    with pytest.raises((ValueError, TypeError)):
        load(path)


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("Manifest.toml", '[[deps.Foo]]\nversion = "1.2"', "Foo"),
        ("Project.toml", '[deps]\nFoo = "abc"', "Foo"),
        ("lake-manifest.json", '{"packages":[{"name":"mathlib","rev":"abcd"}]}', "mathlib"),
        ("lean-toolchain", "leanprover/lean4:v4.18.1", "lean4"),
        ("package-lock.json", '{"packages":{"node_modules/a":{"version":"1.0.1"}}}', "a"),
        ("package.json", '{"dependencies":{"@tool/a":"^2.0"}}', "@tool/a"),
        ("Cargo.lock", '[[package]]\nname = "rand"\nversion="1.2"', "rand"),
        ("Cargo.toml", '[dependencies]\nrand = "1.2"', "rand"),
        ("poetry.lock", '[[package]]\nname = "x_y"\nversion = "1"', "x-y"),
    ],
)
def test_manifest_adapters(path, text, expected):
    status, rows = interpret(path, text.encode(), {})
    assert status == "parsed"
    assert rows[0]["name"] == expected


def test_prefixed_requirements_and_constraints_files_are_read():
    for path in ("dev-requirements.txt", "test-requirements.in", "build.constraints.txt"):
        status, rows = interpret(path, b"foo==1.2.3\n", {})
        assert status == "parsed"
        assert rows[0]["name"] == "foo"
    # An ordinary text file is still not a Python manifest.
    assert ecosystem("notes.txt") is None


def test_prefix_only_requirements_file_is_inventoried(tmp_path):
    (tmp_path / "dev-requirements.txt").write_text("foo==1.2.3\n")
    result = report([tmp_path], {}, None, True)
    assert result["summary"]["repositories_without_manifests"] == 0
    (file,) = result["repositories"][0]["files"]
    assert file["path"] == "dev-requirements.txt"
    assert file["records"][0]["name"] == "foo"


def test_references_and_unsupported_inputs_are_explicit():
    content = b"""
# skip
Project @ https://token@invalid.example/source
--extra-index-url https://token@invalid.example
-r other.txt
Foo==2.1.0 \\
   --hash=sha256:1234
bar==3.0.* # wildcard
"""
    status, rows = interpret("requirements-dev.txt", content, {})
    assert status == "partial"
    assert [row["kind"] for row in rows] == ["reference", *(["unsupported"] * 4), "range"]
    assert "token" not in json.dumps(rows)
    assert interpret("package.json", b"{", {}) == ("invalid", [])
    assert interpret("package.json", b'{"dependencies": []}', {}) == ("invalid", [])
    assert interpret("bun.lock", b"", {})[0] == "partial"
    assert interpret("pyproject.toml", b'[project]\ndynamic = ["dependencies"]', {})[0] == "partial"


def test_virtual_environment_lock_comparison(tmp_path):
    (tmp_path / "requirements.txt").write_text('A>=1\nA==1\na<1\na==2; python_version >= "3.11"\n')
    (tmp_path / "uv.lock").write_text(
        '[[package]]\nname = "a"\nversion = "1"\n[[package]]\nname = "A"\nversion="2"'
    )
    (tmp_path / "Cargo.lock").symlink_to(tmp_path / "requirements.txt")
    result = report([tmp_path], {}, None, True)
    assert result["summary"]["uv_match"] == {"all": 1, "some": 1, "none": 1}
    assert result["summary"]["file_status"] == {"parsed": 2, "nonregular": 1}


def test_divergent_pins_are_observations_independent_of_catalog(tmp_path):
    roots = [tmp_path / "one", tmp_path / "two"]
    for root, value in zip(roots, ["1.0.0", "1.0.1"], strict=True):
        root.mkdir()
        (root / "constraints.txt").write_text(
            f'Foo.bar=={value}\nOther=={value}; python_version == "3.11"\n'
        )
    result = report(roots, {}, None, True)
    assert result["observed_pin_divergence"] == {"foo-bar": {"1.0.0": ["one"], "1.0.1": ["two"]}}
    assert result["summary"]["patch_candidates"] == 0
    assert result == report(roots[::-1], {}, None, True)
    with pytest.raises(ValueError, match="unique"):
        report([*roots, roots[0]], {}, None, True)


def test_extras_are_ineligible():
    status, records = interpret(
        "requirements.txt", b"foo[test]==1.2.0", {"foo": [Version("1.2.1")]}
    )
    assert status == "parsed"
    assert records[0]["highest_satisfying"] is None
    assert "patch_candidate" not in records[0]
