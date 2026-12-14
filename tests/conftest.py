"""Write manifests into temporary checkouts for tests of committed evidence."""

import subprocess

import pytest


@pytest.fixture
def commit_manifest(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", tmp_path, *args], check=True, capture_output=True)

    git("init", "-q")

    def commit(path, data):
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
        git("add", path)
        git(
            "-c",
            "user.name=Example",
            "-c",
            "user.email=e@example.org",
            "-c",
            "commit.gpgSign=false",
            "commit",
            "-qm",
            "Record",
        )
        return file

    return commit
