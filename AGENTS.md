# Working on aii-software

## Preserve review boundaries

- Share the checkout-root check across Git-backed commands. Preserve explicit fixture mode. Test nested and root manifests at the same commit, including historical wheel comparisons.
- [inventory.py](src/aii_software/inventory.py) reads committed Git objects and compares declarations with nearby locks. Keep fixture mode distinct. Scan explicit roots without importing projects, evaluating manifests or fetching releases.
- [editions.py](src/aii_software/editions.py) compares historical inventories. Exercise [two revisions](tests/test_compare.py) with repeated locked packages, derived changes, missing blobs and partial coverage. Verify the [AILM example](docs/editions.md) against the two named commits.
- [manifests.py](src/aii_software/manifests.py) owns format support. Add parser cases for an ordinary manifest, malformed data and partial coverage. Document the measured subset in the [report reference](docs/report.md).
- Compare Node, Cargo and Julia declaration digests across revisions. Exercise same-name changes, equivalent map order and withheld source values with [these checks](tests/test_declarations.py).
- For unresolved records, preserve a bounded reason code. Exercise redaction, mixed files and [hashed requirement isolation](tests/test_evidence.py). Keep artifact and manifest digests distinct.
- [containers.py](src/aii_software/containers.py) reads literal build and service declarations. Preserve line numbers and both service roles. [Test](tests/test_containers.py) redaction, ambiguous syntax, duplicate keys, reused stages and uncommitted overrides without running container tools or reading environment files.
- [source_pins.py](src/aii_software/source_pins.py) compares exact direct references. Test [different origins, duplicate rows and unsupported forms](tests/test_source_pins.py). Keep URLs, credentials and temporary comparison keys out of reports.
- [modules.py](src/aii_software/modules.py) compares selected Python files by SHA-256. Preserve the original wheel bytes, read bounded committed blobs and [test](tests/test_modules.py) conflicts with unchanged dependencies, malformed layouts and historical revisions.
- [payloads.py](src/aii_software/payloads.py) compares two local archives in memory. Preserve both raw hashes, bounded reads, member identity and the distinction between payload and archive equality. Exercise [both archive families](tests/test_payloads.py). Keep the [summary](tests/test_payload_summary.py) free of member paths and owner values. Check that changes in the gzip header, member times and tar ownership remain distinguishable.
- [wheel.py](src/aii_software/wheel.py) compares committed static requirements to the METADATA of one local wheel. Keep the base profile distinct from any extra and reject ambiguous identities. [Exercise](tests/test_wheel.py) historical commits, malformed inputs and duplicate names. Never extract or install the wheel during comparison.
- [catalog.py](src/aii_software/catalog.py) evaluates curated versions. Keep observed pin differences separate from release candidates. Preserve nested evidence and conditional requirements without suggesting edits to them.
- [propose.py](src/aii_software/propose.py) emits a diff only. Use real temporary Git repositories to check committed, staged and working bytes. Test stale digests, duplicate normalized names and competing inputs including untracked locks.

## Review the command boundary

Run the [offline scan](README.md#read-a-first-report) and the [standalone example](README.md#check-a-proposal-without-changing-a-project). Preserve stdout for JSON or a unified diff. A refusal should return status 2 without printing source contents. No generated patch may modify a checkout.

```sh
uv run --frozen pytest -q tests/test_propose.py
```

Before publishing a report, review the scope for private repository names, paths and release information. Apply the [two-environment protocol](docs/advancement.md) to dependency updates in this tool too.

## Run the full checks

Run from the checkout root with uv. Repeat with Python 3.11 and 3.15 using separate project environments. The [verification workflow](.github/workflows/verify.yml) defines the matrix.

```sh
uv lock --check
uv sync --frozen
uv run --frozen ruff check
uv run --frozen ruff format --check
uv run --frozen mypy src
uv run --frozen pytest --cov=aii_software --cov-fail-under=75 --durations=5
uv build --wheel
```

Add a regression test for each behavior change. Keep the examples runnable offline after installation. Compare a dependency update with the locked baseline on both interpreters and retain the commands, versions and observed changes.
