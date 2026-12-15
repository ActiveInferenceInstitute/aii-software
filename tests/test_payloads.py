"""Check a pair of archives without relying on the build tool that produced them."""

import io
import json
import stat
import tarfile
import zipfile
from hashlib import sha256

import pytest

from aii_software import payloads
from aii_software.cli import main

MEMBERS = [("pkg/x", b"one", 0o644), ("pkg/y", b"two", 0o755)]


def make(root, suffix, members=MEMBERS, second=0):
    root.mkdir(exist_ok=True)
    path = root / ("pkg-1.0-py3-none-any.whl" if suffix == "wheel" else "pkg-1.0.tar.gz")
    if suffix == "wheel":
        with zipfile.ZipFile(path, "w") as z:
            for key, raw, mode in members:
                i = zipfile.ZipInfo(key, (2026, 1, 1, 1, 1, second))
                i.external_attr = (stat.S_IFREG | mode) << 16
                z.writestr(i, raw)
    else:
        with tarfile.open(path, "w:gz") as t:
            for key, raw, mode in members:
                m = tarfile.TarInfo(key)
                m.mode = mode
                m.mtime = second
                m.size = len(raw)
                t.addfile(m, io.BytesIO(raw))
    return path


@pytest.fixture(params=["wheel", "source"])
def kind(request):
    return request.param


def invoke(a, b, code, capsys):
    assert main(["payloads", str(a), str(b)]) == code
    output = capsys.readouterr()
    assert str(a.parent) not in output.out + output.err
    if code == 2:
        assert not output.out and "private" not in output.err
        return None
    return json.loads(output.out)


def test_identity_and_time(tmp_path, kind, capsys):
    a = make(tmp_path / "a", kind)
    b = make(tmp_path / "b", kind, second=6)
    raw = a.read_bytes()
    assert invoke(a, a, 0, capsys)["byte_identical"]
    report = invoke(a, b, 1, capsys)
    assert report["before"]["sha256"] == sha256(raw).hexdigest()
    assert report["after"]["sha256"] == sha256(b.read_bytes()).hexdigest()
    assert report["same_payload"] and report["same_order"] and not report["byte_identical"]
    assert report["changes"]["timestamps"] == ["pkg/x", "pkg/y"]
    assert a.read_bytes() == raw
    assert sorted(a.parent.iterdir()) == [a]


def test_order_is_distinct(tmp_path, kind):
    a = make(tmp_path / "a", kind)
    b = make(tmp_path / "b", kind, MEMBERS[::-1])
    r = payloads.compare_payloads(a, b)
    assert r["same_payload"] and not r["same_order"] and not any(r["changes"].values())


def test_contents_mode_and_membership(tmp_path, kind):
    a = make(tmp_path / "a", kind)
    b = make(tmp_path / "b", kind, [("pkg/x", b"different", 0o755), ("extra", b"new", 0o644)])
    r = payloads.compare_payloads(a, b)
    assert not r["same_payload"]
    assert r["changes"] == {
        "added": ["extra"],
        "removed": ["pkg/y"],
        "contents": ["pkg/x"],
        "modes": ["pkg/x"],
        "types": [],
        "timestamps": [],
    }
    assert "different" not in json.dumps(r)


@pytest.mark.parametrize(
    "key", ["../private", "/private", "x/./private", "x//private", "x\\private", "C:/private"]
)
def test_reject_ambiguous_path(tmp_path, key, kind, capsys):
    a = make(tmp_path, kind, [(key, b"private", 0o644)])
    invoke(a, a, 2, capsys)


def test_duplicate(tmp_path, kind, capsys):
    if kind == "wheel":
        with pytest.warns(UserWarning):
            a = make(tmp_path, kind, MEMBERS * 2)
    else:
        a = make(tmp_path, kind, MEMBERS * 2)
    invoke(a, a, 2, capsys)


def test_links(tmp_path, kind, capsys):
    a = make(tmp_path, kind)
    if kind == "wheel":
        with zipfile.ZipFile(a, "w") as z:
            i = zipfile.ZipInfo("private")
            i.external_attr = (stat.S_IFLNK | 0o755) << 16
            z.writestr(i, "other")
    else:
        with tarfile.open(a, "w:gz") as t:
            m = tarfile.TarInfo("private")
            m.type = tarfile.SYMTYPE
            m.linkname = "other"
            t.addfile(m)
    invoke(a, a, 2, capsys)


def test_bad_or_empty(tmp_path, kind, capsys):
    a = make(tmp_path, kind, [])
    invoke(a, a, 2, capsys)
    a.write_bytes(b"private")
    invoke(a, a, 2, capsys)


def test_limits(tmp_path, kind, capsys, monkeypatch):
    a = make(tmp_path, kind)
    for key in ["MAX_MEMBERS", "MAX_EXPANDED", "MAX_ARCHIVE"]:
        with monkeypatch.context() as ctx:
            ctx.setattr(payloads, key, 1)
            invoke(a, a, 2, capsys)


def test_mixed(tmp_path, capsys):
    invoke(make(tmp_path, "wheel"), make(tmp_path, "source"), 2, capsys)
    unknown = tmp_path / "private.txt"
    unknown.write_bytes(b"private")
    invoke(unknown, unknown, 2, capsys)


def test_parent_conflict_and_symlink_to_archive(tmp_path, kind, capsys):
    a = make(tmp_path, kind, [*MEMBERS, ("pkg", b"private", 0o644)])
    invoke(a, a, 2, capsys)
    b = make(tmp_path / "b", kind)
    linked = tmp_path / ("other" + b.name)
    linked.symlink_to(b)
    invoke(b, linked, 2, capsys)


def test_concatenated_tar(tmp_path, capsys):
    first = make(tmp_path / "a", "source")
    second = make(tmp_path / "b", "source")
    first.write_bytes(first.read_bytes() + second.read_bytes())
    invoke(first, second, 2, capsys)


def test_detect_type_change(tmp_path, kind):
    a = make(tmp_path / "a", kind, [("pkg", b"", 0o755), ("other", b"data", 0o644)])
    b = make(tmp_path / "b", kind)
    if kind == "wheel":
        with zipfile.ZipFile(b, "w") as z:
            i = zipfile.ZipInfo("pkg/")
            i.external_attr = (stat.S_IFDIR | 0o755) << 16
            z.writestr(i, b"")
            z.writestr("other", b"data")
    else:
        with tarfile.open(b, "w:gz") as t:
            folder = tarfile.TarInfo("pkg")
            folder.type = tarfile.DIRTYPE
            folder.mode = 0o755
            t.addfile(folder)
            other = tarfile.TarInfo("other")
            other.size = 4
            t.addfile(other, io.BytesIO(b"data"))
    report = payloads.compare_payloads(a, b)
    assert report["changes"]["types"] == ["pkg"]
    assert not report["same_payload"]
