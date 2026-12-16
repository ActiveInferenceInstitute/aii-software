# What will the installer read?

A lock records a resolution for a particular environment. An installer
reading a wheel sees the distribution's dependency declarations. A
dependency update can change those two records at different times.

## Reconstruct a release and compare a candidate

Start with the reviewed source repository, an independently obtained
published wheel and a locally built candidate. Store the two files in
separate directories even if their names are identical. Record each
wheel's expected digest from its own release or build record.

```sh
published_commit=$(git -C "$repo" rev-parse "$tag^{commit}")
aii-software wheel "$repo" "$published_wheel" --commit "$published_commit" > published.json
aii-software wheel "$repo" "$published_wheel" > changes.json
aii-software wheel "$repo" "$candidate_wheel" > candidate.json
```

Run each command independently. The middle comparison can return 1 when
the version stays constant across a dependency change. The command
refuses mismatched project names or versions with status 2. If versions
differ, compare each wheel to its own commit and review the two reports
side by side. Commit IDs must be full lowercase hexadecimal object names.
Supply the checkout root for both current and historical comparisons.
A subdirectory can have a different project with the same name and
version. Passing that subdirectory returns status 2. A linked Git worktree
is supported when the supplied directory is its root.

No command fetches missing objects or reads uncommitted manifests.

## Interpret the JSON

Match the commit and SHA-256 values for the root `pyproject.toml`, archive
and uncompressed metadata to your independent records. A matching hash
identifies the bytes examined. Authenticity requires a separate check.

| Field | Interpretation |
| --- | --- |
| `matched` | All supported rows, provided extras and Python constraints agree |
| `source_extras`, `wheel_extras` | Sorted profile names, including empty profiles |
| `source_python`, `wheel_python` | Python constraints after specifier parsing |
| `requirements[].profile` | JSON null for an unconditional base dependency or the normalized extra name |
| `requirements[].name` | Normalized dependency name |
| `source`, `wheel` within a row | Version specifier and requested package extras, or null on the absent side |
| `result` | Equal, changed, missing from the wheel or additional in the wheel |

For example, moving a dependency from the base to an extra produces a
missing row and an additional row. Updating only one copy of a dependency
in two extras produces one changed row. A profile literally named
`base` remains distinct from JSON null. Specifiers compare by normalized
text. Different expressions defining the same version range can differ.

## Scope of a match

Only static root Python projects are supported. The reader handles
unconditional requirements and simple wheel markers of the form
`extra == "name"`. It declines direct references, arbitrary equality,
environment-dependent requirements, duplicate normalized names within
a profile and dynamic declarations of the compared fields in the source project. Profiles
with the same normalized name are ambiguous. A wheel's Dynamic header may describe dependency
fields that varied during a build. The comparison uses the values that
the wheel actually declares. A dynamic identity field is rejected.
Legacy dependency headers
are unsupported. Unsupported inputs return 2 with a short diagnostic.

Use ordinary local wheel files up to 128 MiB with one stored or deflated
METADATA member up to 2 MiB. The root manifest limit is 16 MiB. The
reader checks the metadata member without extracting files, running
package code or installing dependencies. It does not validate other
archive members or prove a reproducible build. Retain separate evidence
for dependency resolution, installed behavior and release approval.

## Did the implementation change while the dependencies stayed the same?

For an ordinary Python package under `src/`, add the import name to the
comparison. Use the directory name, which may differ from the distribution
name. For example, from this project run

```sh
uv build --wheel
uv run --frozen aii-software wheel . dist/aii_software-2026.12.16-py3-none-any.whl --package aii_software
```

The comparator uses the same commit and wheel bytes as the metadata
check. It reads Git objects for the selected source directory in one
batch and hashes the uncompressed Python members in memory. Compare a
retained wheel with its original commit using `--commit`, then run again
against HEAD. A local edit has no effect until committed.

| Result | What to inspect |
| --- | --- |
| `metadata_match` true and `matched` false | Find a changed, additional or missing Python file in `modules`. |
| `metadata_match` false and all module rows equal | Check profile and Python declarations. Identical modules can acquire different dependencies. |
| `matched` true | The supported declarations and selected Python files agree. |

Each module row gives the package-relative archive path, both SHA-256
values and the result. A null digest identifies an absent side. The
command returns 1 on differences and 2 when a comparison is unavailable.
Omit `--package` to retain the original metadata-only report.

This option requires a single top-level ASCII Python package name, a
tracked `src/PACKAGE/__init__.py` and ordinary archive members under
`PACKAGE/`. It declines ambiguous casing, duplicate module paths, source
links and relocated Python library members. The limit per side is 2,048
files and 32 MiB of Python source. The command compares bytes, so even
line-ending changes matter. Compiled extensions, data, type stubs, other
packages and entry points remain outside this check. Use the project's
own installed tests for execution.
