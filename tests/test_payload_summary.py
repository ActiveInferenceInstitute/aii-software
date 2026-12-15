"""Share build comparisons without disclosing member paths or ownership values."""

import gzip
import io
import json
import tarfile
import zipfile
from hashlib import sha256

import pytest

from aii_software.cli import main
from aii_software.payloads import compare_payloads


def source(
    path,
    *,
    owner="private-builder",
    group="private-group",
    uid=0,
    moment=123,
    payload=b"x",
    file_time="11.125",
):
    with (
        path.open("wb") as out,
        gzip.GzipFile(filename="", fileobj=out, mode="wb", mtime=moment) as gz,
        tarfile.open(fileobj=gz, mode="w|", format=tarfile.PAX_FORMAT) as archive,
    ):
        for name in ["private-dir", "private-dir/private-file"]:
            entry = tarfile.TarInfo(name)
            entry.pax_headers["mtime"] = file_time
            entry.uname = owner
            entry.gname = group
            entry.uid = uid
            if "/" in name:
                entry.size = len(payload)
                archive.addfile(entry, io.BytesIO(payload))
            else:
                entry.type = tarfile.DIRTYPE
                archive.addfile(entry)
    return path


def report(a, b, capsys, expected=1):
    assert main(["payloads", "--summary", str(a), str(b)]) == expected
    output = capsys.readouterr()
    assert "private" not in output.err + output.out and str(a.parent) not in output.out
    if expected == 2:
        assert not output.out
        return
    result = json.loads(output.out)
    assert not output.err
    assert result["schema"] == "aii-software/payload-summary-v1"
    assert result["before"]["sha256"] == sha256(a.read_bytes()).hexdigest()
    assert result["after"]["sha256"] == sha256(b.read_bytes()).hexdigest()
    return result


def test_source_summary_separates_header_from_payload_and_ownership(tmp_path, capsys):
    a = source(tmp_path / "private-a.tar.gz")
    b = source(tmp_path / "private-b.tar.gz", moment=456)
    raw = compare_payloads(a, b)
    assert raw["schema"] == "aii-software/payloads-v1"
    assert "source_metadata" not in raw and all(
        isinstance(x, list) for x in raw["changes"].values()
    )
    x = report(a, b, capsys)
    assert x["same_payload"] and x["same_order"] and not x["byte_identical"]
    assert not any(x["changes"].values())
    assert x["source_metadata"] == {
        "first_gzip_mtime_changed": True,
        "ownership_changes": 0,
        "named_owners_before": 2,
        "named_owners_after": 2,
    }
    c = source(tmp_path / "private-c.tar.gz", owner="private-next", file_time="11.12500001")
    x = report(a, c, capsys)
    assert x["same_payload"] and x["changes"]["timestamps"] == 2
    assert x["source_metadata"]["ownership_changes"] == 2
    assert not x["source_metadata"]["first_gzip_mtime_changed"]
    assert report(a, a, capsys, 0)["byte_identical"]


@pytest.mark.parametrize("family", ["tar.gz", "whl"])
def test_changed_payload_cannot_be_summarized_as_unchanged(tmp_path, family, capsys):
    a, b = [tmp_path / f"private-{n}.{family}" for n in ("a", "b")]
    for path, value in [(a, b"private-one"), (b, b"private-two")]:
        if family == "whl":
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("private-module", value)
                if path == b:
                    z.writestr("private-new", b"new")
        else:
            source(path, payload=value)
    x = report(a, b, capsys)
    assert not x["same_payload"] and x["changes"]["contents"] == 1
    assert x["changes"]["added"] == int(family == "whl")
    assert (x["source_metadata"] is None) == (family == "whl")
    b.write_bytes(b"private-invalid")
    report(a, b, capsys, 2)


def test_numeric_only_ownership_and_group_label(tmp_path, capsys):
    left = source(tmp_path / "a.tar.gz", owner="", group="", uid=918273)
    right = source(tmp_path / "b.tar.gz", owner="", group="", uid=910273)
    x = report(left, right, capsys)
    assert x["same_payload"] and not any(x["changes"].values())
    assert x["source_metadata"] == {
        "first_gzip_mtime_changed": False,
        "ownership_changes": 2,
        "named_owners_before": 0,
        "named_owners_after": 0,
    }
    assert all(number not in json.dumps(x["source_metadata"]) for number in ("918273", "910273"))
    group_only = source(tmp_path / "c.tar.gz", owner="", uid=910273)
    y = report(right, group_only, capsys)
    assert y["source_metadata"]["named_owners_before"] == 0
    assert y["source_metadata"]["named_owners_after"] == 2
    assert y["source_metadata"]["ownership_changes"] == 2
