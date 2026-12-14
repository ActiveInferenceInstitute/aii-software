# Reading a version inventory

`aii-software scan` emits a single JSON document to standard output. Version 1
has five fields.

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer format version, currently 1 |
| `catalog_sha256` | SHA-256 of the original catalog bytes, or null |
| `repositories` | Explicit checkout names, commit IDs and manifest records |
| `observed_pin_divergence` | Package → observed version → sorted repository names for distinct root pins across at least two projects |
| `summary` | Counts by file status, ecosystem, record kind, patch candidate and comparable lock outcome |

Repository names come from directory basenames. Duplicate names fail the
request. Use locally available Git checkouts that you trust. Each checkout
is read at one commit via Git tree and blob operations. The command does not
follow tracked symlinks or traverse submodules. `--files` reads top-level
files from explicit local fixture directories without a revision claim.

## Supported inputs

| Ecosystem | Inputs and scope |
| --- | --- |
| Python | `pyproject.toml` project, optional, build and dependency groups. Requirements and constraints files ending in `.txt` or `.in`. Package names and versions from `uv.lock` and `poetry.lock`. |
| Node | `package.json` direct, development, peer and optional names. Modern `package-lock.json` package entries. Bun, pnpm and Yarn locks are identified only. |
| Lean | Lean 4 toolchain tag and Lake package revisions. |
| Julia | Direct dependency names from `Project.toml` and package versions from modern `Manifest.toml`. |
| Rust | Direct, build and development names in `Cargo.toml` and versions in `Cargo.lock`. Target and workspace sections need manual review. |

Every recognized file has a repository-relative `path`, `ecosystem`, byte
`sha256`, `status` and `records`. A file marked `parsed` was read within the
adapter's documented scope. `partial` signals unsupported entries, dynamic
metadata or references. `invalid` signals an adapter failure. `oversized` and
`nonregular` have no digest or records. The size limit is 16 MiB per file.
Other file formats are outside coverage. A repository without a recognized
manifest still appears in the inventory.

Python rows preserve a one-based line number or a group and zero-based list
index. Names are normalized. Direct URLs, include directives, hash blocks,
group inclusions and environment markers are never resolved. Project names,
paths, labels and package metadata can be private. Review them before sharing.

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
