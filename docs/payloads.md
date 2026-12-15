# Did two builds produce the same artifact?

A candidate and its merge can have the same source tree and still produce
different distribution hashes. Keep the original files in separate
directories and compare each pair locally. The tool reads the files in
memory without installing or unpacking them onto disk.

```sh
aii-software payloads first/model-1.0-py3-none-any.whl second/model-1.0-py3-none-any.whl
aii-software payloads first/model-1.0.tar.gz second/model-1.0.tar.gz
```

| Finding | Interpretation |
| --- | --- |
| `byte_identical` | SHA-256 over the original archive agrees. Keep both reported digests. |
| `same_payload` | The same named files and explicit directories have the same types, permission bits and file digests. |
| `same_order` | The sequence of member names is identical. |
| `changes.timestamps` | These members have different recorded modification times. |
| `changes.contents` | These common names differ in file data or changed between a file and a directory. |

Exit 0 requires identical archive hashes. Exit 1 returns the comparison
when those hashes differ, even if every member matches. Exit 2 indicates
invalid input or an unsupported format and produces no comparison.
Treat member names as potentially sensitive when sharing the report.

## Share counts without paths

```sh
aii-software payloads --summary first/model-1.0.tar.gz second/model-1.0.tar.gz
```

The default `aii-software/payloads-v1` report lists changed paths.
The optional `aii-software/payload-summary-v1` report replaces each
list under `changes` with its length. Counts may overlap. A file can
change both content and mode. Both views retain the original SHA-256
digests, archive formats, member counts, comparison flags and exit codes.
Check whether those digests are suitable for the intended audience.

For source archives the summary also includes `source_metadata`.

| Field | What it measures |
| --- | --- |
| `first_gzip_mtime_changed` | Whether the four time bytes in the first gzip header differ. Zero can mean an unspecified time. Other gzip headers and flags are outside this check. |
| `ownership_changes` | Common member paths whose numeric user ID, group ID, user name or group name differs. Each affected entry counts once. |
| `named_owners_before`, `named_owners_after` | Counts of entries with a nonempty stored user name or group name, including explicit directories. |

The summary omits the names and numeric IDs themselves. A name such as
`root` counts as a stored name. These counts establish neither a person's
identity nor who built the distribution. For wheels `source_metadata` is
`null`. Ownership and gzip time are outside `same_payload`. The comparison
never rewrites the inputs, and equality of all reported metadata still
leaves compression details and other headers unexamined.

## A controlled comparison

The [FEP Formal experiment](https://github.com/ActiveInferenceInstitute/fep_formal/issues/308#issuecomment-7717509379)
compared two builds with a common source timestamp. Both wheels reproduced.
The two source archives still had 43 and 9 changed member times. Replacing
the original files with normalized copies would lose evidence about the
actual build. Keep the hashes of the artifacts selected for release.

## What the comparison covers

Pass two local regular files of the same family. The suffix selects wheel
ZIP or gzip-compressed source tar. The reader compares literal names after
dropping a directory's final slash. It retains explicit directory entries.
It compares stored Unix permission bits and member modification times.
It does not resolve Unicode or filesystem aliases. Container headers,
compression choices, ownership and comments can affect the raw digest
even if all listed member properties agree. Use a separate package and
provenance check to establish identity, build inputs and installation.

Each input is limited to 128 MiB, at most 20,000 logical members and
256 MiB expanded ZIP content or uncompressed tar stream. ZIP support
covers stored and deflated entries. Tar support covers ordinary files and
directories. The reader rejects links, duplicate paths, file-as-parent
collisions, nonprinting names, backslashes, colons and empty, dot or parent
components. The checks apply to the archive readers' logical entries.
This tool is for controlled build outputs. It cannot certify an installer,
a package signature or a scientific result.

[Command tests](../tests/test_payloads.py) exercise both formats, including
changes to content, permissions, timestamps and member order.
