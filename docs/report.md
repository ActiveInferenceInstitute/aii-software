# Reading a version inventory

`aii-software scan` emits a single JSON document to standard output. Version 1
has five standard fields and adds `runtime_review` when comparing Python
profiles.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer format version, currently 1 |
| `catalog_sha256` | SHA-256 of the original catalog bytes, or null |
| `repositories` | Explicit checkout names, commit IDs and manifest records |
| `observed_pin_divergence` | Package → observed version → sorted repository names for distinct root pins across at least two projects |
| `summary` | Counts by file status, ecosystem, record kind, review reason, patch candidate and comparable lock outcome |

Repository names come from directory basenames. Duplicate names fail the
request. Use locally available Git checkouts that you trust. Each checkout
is read at one commit via Git tree and blob operations. The command does not
follow tracked symlinks or traverse submodules. `--files` reads top-level
files from explicit local fixture directories without a revision claim.

## Supported inputs

| Ecosystem | Inputs and scope |
| --- | --- |
| Python | `pyproject.toml` project, optional, build and dependency groups. Requirements and constraints files ending in `.txt` or `.in`. Package names and versions from `uv.lock` and `poetry.lock`. |
| Node | `package.json` direct, development, peer and optional declarations. Modern `package-lock.json` package entries. Bun, pnpm and Yarn locks are identified only. |
| Lean | Lean 4 toolchain tag and Lake package revisions. |
| Julia | Dependency identifiers and compatibility declarations from `Project.toml` and package versions from modern `Manifest.toml`. |
| Containers | [Dockerfile bases and Compose service declarations](#trace-a-container-declaration). The scan is local and reads committed files at any depth. |
| Rust | Direct, build and development declarations in `Cargo.toml` and versions in `Cargo.lock`. Target and workspace sections need manual review. |

Every recognized file has a repository-relative `path`, `ecosystem`, byte
`sha256`, `status` and `records`. A file marked `parsed` was read within the
adapter's documented scope. `partial` signals unsupported entries, dynamic
metadata or references. `invalid` signals an adapter failure. `unavailable` records a file whose size Git
could not obtain locally, including absent objects in partial clones.
`oversized`, `nonregular` and `unavailable` have no digest or records. The size limit is 16 MiB per file.
For a historical comparison, see [the edition report](editions.md).
Other file formats are outside coverage. A repository without a recognized
manifest still appears in the inventory.

Python rows preserve a one-based line number or a group and zero-based list
index. Python package names are normalized. Project names, paths, labels
and package metadata can be private. Review them before sharing.

## Read a hashed requirement

A `hashed-pin` records one declared artifact digest on a single line in a
requirements or constraints file. The accepted subset is a bare package
name, an exact three-part decimal release without leading zeroes, whitespace
and exactly one `--hash=sha256:` option with 64 hexadecimal digits. An
ordinary trailing comment is allowed. For example, this synthetic entry

```text
Example_Pkg==2.2.0 --hash=sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
```

produces a record named `example-pkg` with `version` equal to `2.2.0`. The
record's `sha256` stores the declared digest in lowercase. The file's
`sha256` separately identifies the scanned bytes. Obtaining and checking
the actual artifact requires independent verification. The scanner cannot
determine whether it is a wheel or a source distribution.

Multiline hashes, multiple digests, extras, markers and other options on a
hashed requirement remain partial. Hashed pins stay outside ordinary pin
divergence, catalog matching, lock comparisons and patch generation. A
version change would require a new review of the paired artifact digest.

## Check a direct source

For a named Python direct reference, inspect the row's `uv_source_match`
and the counts in `summary.uv_source_match`. The scanner uses a `uv.lock`
in the same directory and compares normalized package names. Where a
declaration has a recognized pin, `source_kind` identifies one of two forms.

| Kind | Declaration | Required lock evidence |
| --- | --- | --- |
| `git` | `git+https://host/path@COMMIT` with a 40-digit hexadecimal commit | `source.git` has the same HTTPS URL, with both `?rev=COMMIT` and `#COMMIT` in agreement |
| `wheel` | `https://host/path.whl#sha256=DIGEST` with 64 hexadecimal digits | `source.url` matches the only wheel URL and its `hash` uses `sha256:DIGEST` |

A `match` requires both the exact source URL and the content identifier to
agree. Hexadecimal case is ignored. A single comparable row with a different
origin, kind or content gives `mismatch`. Multiple same-name lock rows
give `ambiguous` even when their versions agree. Markers, unpinned or
unsupported declarations, absent locks and insufficient evidence in a single
row give `unavailable`. A lock row with resolution markers or an additional
source distribution also requires manual review. Only simple ASCII paths are supported. Credentials,
ports, subdirectory selectors and additional query parameters are excluded.

For example, a reference to an exact commit in one fork and a lock for
the same commit in another fork give `mismatch`. Review the committed
manifest and its adjacent lock together before updating either.

The report omits direct source URLs, revisions, wheel digests and temporary
comparison keys. The file digest remains available for locating the exact
input. All direct references stay partial and outside version comparisons,
catalog suggestions and generated patches. Agreement checks metadata only.
It cannot establish that a remote object is available or that downloaded
bytes, provenance or runtime behavior have been verified.

## Follow partial records

`summary.review_reasons` counts **records**. A partial file can contribute
more than one reason. Use a row's `reason` and location to inspect the
committed source. Files marked `invalid`, `nonregular` or `oversized` have
no records and must be checked separately via `summary.file_status`.

| Reason | Evidence and follow-up |
| --- | --- |
| `direct-reference` | A named Python source reference preserves the normalized name and whether a marker is present. Inspect the [source comparison](#check-a-direct-source), native revision and conditions. |
| `missing-version` | The lock row retains a recognized package name. The version remains unknown. |
| `requirements-include`, `constraints-include`, `editable` | Inspect the target in the original environment. The scanner never follows these directives. |
| `continuation`, `unsupported-requirement` | Reconstruct the complete input using the native installer. |
| `dynamic`, `nonstring-requirement`, `poetry-declarations` | Check the build backend and group definitions. |
| `cargo-workspace-or-target`, `unsupported-format` | Inspect workspace inheritance, conditional builds or the unparsed lock format. |
| `lock-name`, `lock-version`, `toolchain-format` | Review the native lock or toolchain declaration. |

Reason codes carry no source URLs, marker expressions, include targets or
raw parser diagnostics. No dependencies are installed or resolved.

## Interpreting comparisons

1. **Observation.** Only unconditional exact Python pins at the checkout root
   participate in divergence. Equivalent normalized versions are grouped.
   Pins from different dependency groups can reflect intentional choices.
2. **Lock check.** For unconditional declarations with a matching same-directory
   `uv.lock` row, `uv_versions` lists observed versions. `uv_match` reports
   `all`, `some` or `none` satisfying the declaration, including prereleases
   in the comparison. The field is absent if there is no applicable row.
   Platform, resolver markers and transitive constraints still need review.
3. **Catalog check.** Root unconditional Python rows can have `catalog_max`
   and `highest_satisfying`. Null means none of the supplied versions satisfies
   the declared specifier. A `patch_candidate` for a plain exact pin means a
   higher ordinary three-part release shares its major and minor components.
   It requires changing the pin. This annotation is independent of whether
   the project qualifies for diff generation.

Counts are per record, including duplicate declarations in different groups.
Exit 0 means the report was emitted, even if some inputs require review.
Exit 2 signals a rejected request or read failure. Inspect the status counts
and the project-specific checks before treating the inventory as evidence.


## Interpret runtime profile results

Request a [two-profile scan](advancement.md#review-declarations-for-both-python-targets)
with `--catalog`, `--baseline-python` and `--advancement-python`. The
top-level `runtime_review` records both environments and the required
consumer checks. Parsed root Python pins, ranges and unconstrained
requirements store catalog observations inside `runtime_profiles` rather
than on the row itself. The ordinary summary's `patch_candidates` count
does not count these profile-specific observations. Nested records, locks,
direct references and hashed requirements retain their ordinary evidence
without profile-specific candidates.

| Applicability | Meaning |
| --- | --- |
| `active` | Unconditional or the declaration's marker is true for the supplied Python. `not-in-catalog` indicates no release set for that package; `no-satisfying-version` means the catalog has releases but none match the unchanged constraint. |
| `excluded` | `marker-false`: the declaration does not apply for this Python target. |
| `unresolved` | `unknown-marker-input` or `unsupported-marker-comparison`: no conclusion from this marker. |

The only supplied marker values are `python_version` (major and minor) and
`python_full_version`. A marker mentioning another input stays unresolved,
even in a branch with an otherwise decisive Python comparison. The review
does not borrow platform, implementation or extra values from the host.
A comparison between two marker variables or between two literals leaves
that declaration unresolved. If evaluation rejects a comparison, for example
because it cannot interpret a version value, only that declaration's profile
result is unresolved. The other declarations remain visible.
The catalog lists versions, not release metadata; the review does not check
project or release `Requires-Python`, available artifacts, or whether the
combined declarations can resolve.

A profile's `highest_satisfying` describes the existing specifier.
A `patch_candidate` instead describes a potential pin change and sets
`resolution_required`. A candidate in one profile is not promoted to the
other or combined into a common upgrade. The consuming project must
independently resolve, install, replay numerical results and accept any
change; none of those checks is performed by this report.

## Trace a container declaration

Start with the repository commit and file SHA-256. The one-based `line`
points to the `FROM` instruction or the `image` or `build` key. Two roles
can share a Compose service. Group them by the file and its one-based
`service` ordinal in document order. Ordinals can change across commits.

| Declaration | Meaning |
| --- | --- |
| `FROM python:3.14 AS build` | `role=base`, `form=tag`. A mutable external reference. |
| `FROM build` | `form=stage` with `stage_line` pointing to the earlier alias. Count the base only once. |
| `FROM scratch` | `form=scratch` starts without an external base. |
| `image: worker` with a sibling `build: .` | One `image` record with `form=untagged` and one `build` record. The image can name the output of a local build. |
| `image: ${WORKER_IMAGE}` | `kind=dynamic`, `form=interpolated`. The value stays unresolved. |

A recognized external reference has `kind=container` and a
`reference_sha256` over the UTF-8 spelling of the parsed scalar. This
comparison key changes with the spelling. It provides no assurance about
the bytes of an image. The optional `image_sha256` copies the declared
lowercase SHA-256 in a `digest` or `tag-digest` reference. Verify an actual
build or pull separately. Image names, registry addresses, service names,
build paths, arguments and raw diagnostics stay out of the records. Hashes
can still identify known inputs. Review the repository and manifest paths
before sharing a report.

The scanner accepts `Dockerfile`, `Dockerfile.dev` and similar dot suffixes,
as well as names ending in `.Dockerfile`. It reads one-line `FROM` with
optional `--platform=...` and `AS`. An earlier stage is matched without
regard to case. Ambiguous stage declarations, continued bases, heredocs and
a backtick escape directive stop extraction with a review reason. It does
not inventory external copies, build tools or the expanded build graph.

For `compose.yml`, `docker-compose.yaml` and their `.yml` or `.yaml` variants
with optional dot suffixes before the extension, the adapter reads one
document using PyYAML's base nodes without constructing application objects.
It records service fields, including a local build with no image. A build
record identifies the declaration only. Duplicate keys, malformed mappings
and unsupported node tags invalidate the file. Aliases, merges and documents
over 20,000 parser events receive a partial result. The scanner flags
includes and extensions without following them. It performs no environment
expansion, Compose file merging, Docker execution or registry queries.

Only the documented subset is classified. Unresolved references require
review. All container records remain outside Python pin comparison, release
catalog matching and patch proposals.

## Distribution metadata

[Compare a wheel](wheel.md) to inspect the declarations an installer receives.
This separate command checks one archive against one root project. Inventory
records for locks and direct references retain their original meaning.

## Reading changes to a named dependency

A Node, Rust or Julia `declaration` record includes `name`, `scope` and
`declaration_sha256`. The digest covers the parsed value in that scope,
encoded as UTF-8 JSON with sorted object keys, literal Unicode and no
extra whitespace. Map order and punctuation outside strings do not affect
it. List order, version spelling and values inside a Cargo table do.
Julia's `deps` and `compat` are separate scopes. A version bound on the
Julia runtime can appear under `compat` without a matching `deps` entry.

Conditional Python pins, ranges and unconstrained requirements also carry
`declaration_sha256`. Their digest covers the marker's ordered tokens, not
the constraint or extras reported separately. In the compact ASCII JSON
array, quoted values are single-element arrays and other tokens are strings.
This preserves the boundary between literal text and syntax. Changing a
Python version threshold produces a removed record and an added one.
Whitespace outside marker literals and a change of quote style alone do
not affect the digest. The digest does not evaluate the condition, and the
report does not expose the marker expression. Unconditional requirements,
direct references, hashed pins and lock rows do not gain this field.

For example, changing a Cargo dependency from a version string to
`{ workspace = true }` produces a removed record and an added one even if the
package name stays the same. Inspect the workspace separately to learn
the inherited requirement. The inventory does not resolve workspaces,
interpret semver compatibility or infer which features were installed.

This field was added to version 1 reports. Recompute both editions with
the same tool revision before comparing stored reports. Raw declaration
values can contain local paths or credentials. Only their digest is
reported, and a guessed value can still be checked against that digest.
Review reports before sharing them.
