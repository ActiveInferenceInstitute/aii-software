"""Keep build-stage identities and service roles distinct from package candidates."""

import hashlib
import json
import os
import subprocess

import pytest

from aii_software.inventory import report, scan
from aii_software.manifests import ecosystem, interpret

SHA = "a" * 64


def test_committed_files_only(tmp_path, commit_manifest):
    data = b"FROM hub.private:5000/secret/app:2 AS base\nFROM BASE as final\n"
    path = commit_manifest("server/Dockerfile", data)
    path.write_bytes(b"FROM replacement\n")
    commit_manifest("service/compose.yaml", b"services: {api: {image: api:1, build: .}}")
    head = subprocess.check_output(["git", "-C", tmp_path, "rev-parse", "HEAD"], text=True).strip()
    result = report([tmp_path], {}, None, False)
    (repo,) = result["repositories"]
    assert repo["commit"] == head
    base, compose = repo["files"]
    assert base["sha256"] == hashlib.sha256(data).hexdigest()
    assert base["path"] == "server/Dockerfile"
    assert base["records"][0]["form"] == "tag"
    assert base["records"][1]["stage_line"] == 1
    assert [item["role"] for item in compose["records"]] == ["image", "build"]
    assert result["observed_pin_divergence"] == {}
    assert result["summary"]["patch_candidates"] == 0
    assert "secret" not in json.dumps(result)


@pytest.mark.parametrize(
    "name",
    [
        "Dockerfile",
        "Dockerfile.dev",
        "test.Dockerfile",
        "compose.yml",
        "docker-compose.yaml",
        "docker-compose.ci.yml",
        "compose.override.yaml",
    ],
)
def test_exact_filename_patterns(name):
    assert ecosystem("nested/" + name) == "container"


def test_docker_stages_and_digests():
    text = f"""# FROM ignored
FROM --platform=$BUILDPLATFORM registry:4000/team/base:latest@sha256:{SHA} AS build
FROM build AS runtime
FROM scratch
FROM python
FROM registry:4000/team/app@sha256:{SHA}
FROM other:3
"""
    status, rows = interpret("Dockerfile", text.encode(), {})
    assert status == "parsed"
    assert [r["form"] for r in rows] == [
        "tag-digest",
        "stage",
        "scratch",
        "untagged",
        "digest",
        "tag",
    ]
    assert rows[0]["image_sha256"] == SHA
    assert rows[1]["stage_line"] == 2
    assert rows[4]["line"] == 6
    assert all(r["role"] == "base" for r in rows)
    assert "registry" not in json.dumps(rows)


@pytest.mark.parametrize(
    "text",
    [
        "FROM x \\\n AS base\nFROM base",
        "FROM x AS alias\nFROM y as ALIAS",
        "FROM base@sha256:bad",
        "FROM base # not a permitted alias",
        "FROM user:password@private/image:1",
        "RUN cat <<EOT\nFROM injected\nEOT",
        "# escape=`\nRUN echo `\nFROM injected",
    ],
)
def test_ambiguous_docker(text):
    status, rows = interpret("Dockerfile", text.encode(), {})
    assert status == "partial"
    assert rows[-1]["kind"] == "unsupported"
    assert "password" not in json.dumps(rows)


def test_no_pseudo_instructions_in_continuation():
    status, rows = interpret(
        "Dockerfile", b"FROM x\nRUN echo \\\n# comment\nFROM fake\nFROM x:5\n", {}
    )
    assert status == "parsed"
    assert [r["line"] for r in rows] == [1, 5]


def test_interpolated_no_expansion(monkeypatch):
    monkeypatch.setenv("KEY", "private-image")
    for name, data in (
        ("Dockerfile", b"ARG KEY\nFROM ${KEY:-private}:2"),
        ("compose.yaml", b"services:\n  worker:\n    image: ${KEY:-private}:2"),
    ):
        status, rows = interpret(name, data, {})
        assert status == "partial" and rows[0]["kind"] == "dynamic"
        assert rows[0]["form"] == "interpolated"
        assert "private" not in json.dumps(rows)
        assert os.environ["KEY"] == "private-image"


def test_build_and_image_kept_separately():
    text = f"""services:
  private:
    image: 'api:2@sha256:{SHA}' # comment
    build:
      context: /private
      args: {{PASSWORD: hidden}}
  second:
    build: ./private
  last: {{image: 'localhost:5000/team/app'}}
"""
    status, rows = interpret("compose.yaml", text.encode(), {})
    assert status == "parsed"
    assert [(r["role"], r["service"], r["line"]) for r in rows] == [
        ("image", 1, 3),
        ("build", 1, 4),
        ("build", 2, 8),
        ("image", 3, 9),
    ]
    assert rows[0]["form"] == "tag-digest" and rows[-1]["form"] == "untagged"
    assert not any(
        word in json.dumps(rows) for word in ("private", "PASSWORD", "hidden", "localhost")
    )


@pytest.mark.parametrize(
    "data",
    [
        b"services: [",
        b"services: {a: {image: x, image: y}}",
        b"services: {a: {image: x}, a: {build: .}}",
        b"services: {}\nservices: {}",
        b"services: {a: {build: {args: {k: x, k: y}}}}",
        b"services: {a: {image: x}}\n---\nservices: {}",
        b"services: bad",
        b"services: {a: {image: !!python/object/apply:os.system [bad]}}",
    ],
)
def test_invalid_yaml(data):
    assert interpret("compose.yml", data, {}) == ("invalid", [])


@pytest.mark.parametrize(
    "data",
    [
        b"include: /private\nservices: {api: {image: x}}",
        b"services: {api: {image: [private]}}",
        b"services: {api: {extends: private, build: .}}",
        b"services: {api: {image: 'https://user:private@registry/thing'}}",
        b"services: {api: {build: []}}",
        b"services: {api: {}}",
        b"x-foo: &a {image: private}\nservices: {api: {<<: *a}}",
        b"services: {api: {image: 'registry/private@sha256:short'}}",
    ],
)
def test_ambiguous_service_redacts(data):
    status, rows = interpret("docker-compose.yml", data, {})
    assert status == "partial" and any(r["kind"] == "unsupported" for r in rows)
    assert "private" not in json.dumps(rows)


def test_container_symlink_and_limit(tmp_path, monkeypatch):
    monkeypatch.setattr("aii_software.inventory.MAX_BYTES", 4)
    (tmp_path / "Dockerfile").write_bytes(b"FROM x")
    (tmp_path / "compose.yml").symlink_to(tmp_path / "Dockerfile")
    assert [f["status"] for f in scan(tmp_path, {}, True)["files"]] == ["oversized", "nonregular"]


@pytest.mark.parametrize(
    "file",
    ["compose.yml.txt", "notDockerfile", "docker-compose.yml.in", "Dockerfile~", "Dockerfiles"],
)
def test_nonmanifest_names(file):
    assert ecosystem(file) is None


@pytest.mark.parametrize(
    "content",
    [
        b"services: {api: {image: null}}",
        b"services: {api: {image: ~}}",
        b"services: {api: {build: false}}",
        b"services: {api: {image: ''}}",
        b"services: {api: {image: x..y/base}}",
        b"services: {api: {image: 'bad-/base'}}",
        b"services: {api: {image: 'host:123/base@sha256:123'}}",
    ],
)
def test_ambiguous_values_are_not_identified(content):
    status, rows = interpret("compose.yaml", content, {})
    assert status == "partial" and rows[0]["kind"] == "unsupported"
    assert "reference_sha256" not in rows[0]


def test_alias_and_event_limit_do_not_expand_source():
    text = b"services: {api: {image: &tag private}, other: {image: *tag}}"
    status, records = interpret("compose.yml", text, {})
    assert status == "partial" and records[0]["reason"] == "compose-alias"
    content = b"x-items:\n" + b"  - a\n" * 20001 + b"services: {api: {image: x}}"
    status, records = interpret("compose.yml", content, {})
    assert status == "partial" and records[0]["reason"] == "compose-budget"


def test_no_literal_from_and_no_services():
    assert interpret("Dockerfile", b"# no FROM", {})[1][0]["reason"] == "docker-no-base"
    assert (
        interpret("compose.yml", b"include: private", {})[1][-1]["reason"] == "compose-no-services"
    )


def test_literal_tag_changes_only_the_comparison_key():
    data = b"FROM image:1\nFROM image:2\nFROM image:1\n"
    status, rows = interpret("Dockerfile", data, {})
    assert status == "parsed" and len(rows) == 3
    a, b, c = (row["reference_sha256"] for row in rows)
    assert a == c and a != b
    assert "image_sha256" not in rows[0]
