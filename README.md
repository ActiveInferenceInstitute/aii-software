# aii-software

Review dependency versions across scientific projects without running the
projects. Inventory committed manifests, compare root Python declarations
against a release catalog and produce a reviewable patch for a standalone pin.
A paper's historical environment stays visible at its own path.

## Read a first report

Use Python 3.11 or newer, Git and [uv](https://docs.astral.sh/uv/). Run
from this checkout. The supplied release catalog is a simulated example.

```sh
uv sync --frozen
uv run --frozen aii-software scan --files --catalog examples/catalog.json examples/toy
```

The [toy directory](examples/toy) contains **two files, three records and
one patch candidate**. Here is how to interpret its JSON.

| Record | Observation | Review decision |
| --- | --- | --- |
| NumPy range in `pyproject.toml` | `highest_satisfying` is 2.0.1 | 2.1.0 lies outside the declared range |
| Exact NumPy pin in `requirements.txt` | 2.0.0 satisfies the pin, 2.0.1 is a `patch_candidate` | Changing the requirement needs a separate review |
| Conditional packaging dependency | The Python version marker matters | Check the target runtime before selecting a version |

`--files` examines the top level of fixture directories and records a null
commit. The toy directory has two Python inputs, so it is intentionally
ineligible for a standalone patch.

## Compare real checkouts

Pass distinct, trusted Git roots. Here the two repositories are sibling
clones. Store the report in a new directory and review names and source
paths before sharing it.

```sh
out=$(mktemp -d)
uv run --frozen aii-software scan ../fep_formal ../Generalized_Notation_Notation \
  > "$out/review.json"
```

1. Inspect `summary.file_status` and `repositories_without_manifests`.
   Check [`summary.review_reasons`](docs/report.md#follow-partial-records)
   for unresolved records. A successful scan can contain partial or invalid inputs.
2. Follow a record back to its committed HEAD, file path and SHA-256.
   Untracked files and working edits are excluded. The lock comparison
   uses declarations beside the lock. For direct Git and wheel references,
   [check the source comparison](docs/report.md#check-a-direct-source)
   separately from the version comparison.
3. Inspect `observed_pin_divergence` for differing unconditional Python
   pins across projects. Distinct runtimes may legitimately need them.
4. Supply `--catalog PATH` for candidate comparisons against curated stable
   releases. Retain `catalog_sha256` with the report. No live index is queried.

The [report reference](docs/report.md) describes Python, Node, Julia,
Lean, Rust and [container declarations](docs/report.md#trace-a-container-declaration).
Use the container rows to distinguish external bases from reused build
stages and to identify services that declare both an image and a build.
Check deployed image digests separately. [Hashed requirements](docs/report.md#read-a-hashed-requirement)
preserve a declared artifact digest for review. Patch generation is limited to
standalone Python pins without such a digest.

## Compare a release with a new revision

[Compare two committed editions](docs/editions.md) in one local checkout.
The AILM example shows why a change in a lockfile can affect a requirement
whose declaration stayed the same. Incomplete coverage remains visible
even when the change list is empty.

## Check the requirements in a wheel

A source checkout and a published wheel can report the same version and
admit different dependencies. Compare one local wheel against the root
Python project at HEAD. For a historical build, give the full commit ID.

```sh
uv build --wheel
uv run --frozen aii-software wheel . dist/aii_software-2026.12.16-py3-none-any.whl
```

The first command builds this project. The second reads the wheel without
installing it. Exit 0 means the supported declarations match. Exit 1 prints
a report with differences. Exit 2 means the comparison could not be
established. The [wheel comparison guide](docs/wheel.md) explains profile
names, restrictions and how to compare two editions.

Add `--package aii_software` to the wheel command to compare the
[Python implementation](docs/wheel.md#did-the-implementation-change-while-the-dependencies-stayed-the-same)
with the same commit. Two wheels can have identical requirements and
contain different code.

## Compare two package builds

Use [the archive comparison](docs/payloads.md) to distinguish changed code,
permission differences and timestamp drift in wheels and source tarballs.
A raw digest difference returns a nonzero exit even if all selected member
properties match. For a review that omits member paths and owner names,
use `aii-software payloads --summary first/model.tar.gz second/model.tar.gz`.
The summary still includes both artifact digests.

## Check a proposal without changing a project

This example copies **only** the pin into a temporary Git repository. It
reads the digest from the new scan and checks whether the diff applies.
Use a shell with Git and uv available.

```sh
out=$(mktemp -d)
checkout="$out/project"
git init -q "$checkout"
cp examples/toy/requirements.txt "$checkout/"
git -C "$checkout" add requirements.txt
git -C "$checkout" -c user.name=Example -c user.email=example@example.org \
  -c commit.gpgSign=false commit -qm "Record the example pin"
uv run --frozen aii-software scan --catalog examples/catalog.json "$checkout" > "$out/scan.json"
digest=$(uv run --frozen python -c 'import json, sys
print(json.load(sys.stdin)["repositories"][0]["files"][0]["sha256"])' < "$out/scan.json")
uv run --frozen aii-software propose "$checkout" --catalog examples/catalog.json \
  --path requirements.txt --package numpy --sha256 "$digest" > "$out/update.patch" &&
  git -C "$checkout" apply --check "$out/update.patch" &&
  cat "$out/update.patch"
```

The diff proposes `numpy==2.0.1`. The checkout remains at `2.0.0`.
A stale digest, an uncommitted change to the file or another Python input
can cause refusal. Use the native resolver for projects with locks. Never
remove a lock or competing input to force eligibility.

## Qualify a version change

Follow the [two-environment review](docs/advancement.md) to compare the
candidate with the locked baseline. For a publication, keep the
[aii-config](https://github.com/ActiveInferenceInstitute/aii-config)
profile and figure inputs fixed while testing the effect on outputs.
The [contributor guide](AGENTS.md) covers parser tests, refusal cases and
wheel builds. See the [license](LICENSE) for redistribution terms.

## Distribution versions

The package uses the UTC release date. Git tags use `vYYYY.MM.DD` and Python metadata omits leading zeros. Further releases on the same day append `.1`, `.2` and so on. For example, the tag `v2027.01.04.1` corresponds to Python version `2027.1.4.1`. Earlier tags and published artifacts retain their original identities.

This version names the auditor. Distribution metadata and lock entries reported for the package under review remain observations of that separate project.

## Active Inference Skills

See the [repository skill bundle](skills/README.md) for portable procedures, pinned sources, and installation instructions.
