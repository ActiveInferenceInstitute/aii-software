# Which dependencies changed since the published source?

Use `compare` on one checkout that contains both commits and the manifest
blobs needed for each. This example compares the published
[AILM v1.0.0 source](https://github.com/ActiveInferenceInstitute/active_inference_language_model/tree/e8f0a4d199906d457b115c050d48cbada453d371)
with a [later revision](https://github.com/ActiveInferenceInstitute/active_inference_language_model/tree/2c6e997f594bf12247c057ea71bc7c46620cbc18).
Run from the aii-software checkout with the project alongside it.

```sh
uv run --frozen aii-software compare ../active_inference_language_model \
  --before e8f0a4d199906d457b115c050d48cbada453d371 \
  --after 2c6e997f594bf12247c057ea71bc7c46620cbc18
```

Each side has four recognized files. With all required Git objects available,
the report has three changes.

| File | Observation |
| --- | --- |
| `formal/lean-toolchain` | Lean moves from v4.28.0 to v4.35.0. |
| `uv.lock` | Five packages change versions. They are certifi, nltk, pillow, setuptools and urllib3. |
| `pyproject.toml` | The file hash stays the same. The adjacent lock now resolves nltk 3.10.4 in place of 3.10.0. This row is marked `derived`. |

This comparison covers committed declarations and recorded resolutions.
To establish what a user installs, also inspect the [wheel](../README.md#check-the-requirements-in-a-wheel)
and qualify the selected interpreter and platform. An installation can resolve
a different set of packages. Scientific measurements and release approval
require separate evidence.

## How to read a comparison

The `aii-software/edition-comparison-v1` report contains the checkout name,
both commit IDs, coverage for each edition and changes by repository-relative
path. Omit `--after` to use HEAD. Explicit revisions must be full lowercase
commit IDs. The command reads Git objects only, ignores local edits and never
switches branches, installs packages or requests missing blobs.

- A path is `added`, `removed` or `modified` when its presence, observed bytes
  or read status changes. Moving a file yields a removal and an addition.
- `derived` means the same bytes have different interpreted records, for
  example due to the adjacent lock. A changed hash with empty record lists
  means the supported fields agree. Check the source diff for other changes.
- Record differences count repeated observations within each file. A lock
  going from two copies of one version to one copy reports one removal.
  No dependency graph or parent path is inferred from the count.
- An unreadable file cannot establish a package removal. If an existing
  side of a changed path is not fully parsed, both record lists are null.
  The two `unresolved` arrays also include unchanged files with incomplete
  coverage. A missing blob may be available in a fuller local clone.
- Exit 0 means each side has at least one recognized file and every such
  file parsed within the [declared scope](report.md). Changes can be present.
  Exit 1 retains the report with `complete: false` for incomplete coverage.
  Exit 2 indicates a failed comparison, such as a missing commit or a nested
  checkout path. An empty change list alone establishes no release property.

## A dependency changed but its name stayed the same

To see this on a historical Node project, use a CEREBRUM checkout with
both revisions available. Run from the tool checkout.

```sh
uv run --frozen aii-software compare ../CEREBRUM \
  --before e71f3927a7e426e7451000d75412f35350e99df2 \
  --after 611373773367ff926976f5443e0aa7b72dc4b88a
```

In the `package.json` change, look for `@mermaid-js/mermaid-cli` under
both `removed` and `added`. Its declaration digest changes. The
[report reference](report.md#reading-changes-to-a-named-dependency)
explains what the comparison includes. The same rule applies to Cargo
member dependencies and Julia compatibility tables.
