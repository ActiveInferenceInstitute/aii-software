# Reviewing a candidate alongside the baseline

A scientific default can depend on solver details, random number streams,
floating-point precision and backend behavior. Preserve the original evidence
and record any intentional differences in a separate review.

## Choose a release set

Start with the [synthetic catalog](../examples/catalog.json) to learn the
format. For a live review, curate an explicit set of stable release versions
from approved sources. Record the source, retrieval date, file hashes, target
interpreters and platform support alongside the catalog. Screen out withdrawn
versions and verify artifact availability for each target. The offline tool
only validates catalog structure and version syntax.

The catalog has exactly `schema_version` (integer 1) and `python` (a map from
package names to nonempty lists of canonical version strings). Duplicate keys,
equivalent package names, equivalent versions, local, development and
prerelease versions are rejected. The largest version means the largest
**in that input**.

## Review declarations for both Python targets

Pass the full versions you intend to use, including the patch components.
For example, this reviews the same offline fixture and catalog under the
baseline and advancement Python lines:

```sh
uv run --frozen aii-software scan --files --catalog examples/catalog.json \
  --baseline-python 3.11.0 --advancement-python 3.15.0 examples/toy
```

Omit `--files` and pass trusted consumer checkout roots to review their
committed inputs. Both profiles use the same commit and manifest digests
for each checkout and the same catalog digest. Read `runtime_profiles` on
each root Python requirement, separately for `baseline` and `advancement`.
An excluded or unresolved declaration supplies no candidate for that profile.
If either profile has a `patch_candidate`, resolve that proposed change
separately in the consuming project. Even identical observations in the two
columns are not a common upgrade recommendation.

The [report reference](report.md#interpret-runtime-profile-results) describes
the exclusion reasons and the marker inputs supported by this review.
The review neither changes the original checkout nor resolves or installs
anything. The consuming project owns installation, numerical replay and
acceptance on each target.

## Compare two environments

| Evidence | Locked baseline | Candidate |
| --- | --- | --- |
| Inputs | Exact source commit, interpreter, platform, lock and artifact digests | Same inputs except the reviewed change and new resolution |
| Software | Clean install, package import, installed command, tests, build | Repeat all checks and review transitive changes |
| Scientific | Fixed model, seed, units, reference outputs, error tolerances | Compare the same observables and explain differences |
| Publication | Equation references, generated tables, figure data and source links | Rebuild and compare numbers, labels and provenance |

Keep baseline and candidate environments isolated. Use the owning repository's
commands, agreed tolerances and review requirements. If either side cannot be
reproduced, retain the baseline and document the gap. A successful smoke test
alone cannot certify model equivalence.

## Diff safeguards

`propose` accepts only the checkout root's tracked, ordinary,
non-executable `requirements.txt`. Its current bytes, index bytes, committed
bytes and supplied SHA-256 must agree. Recognized competing Python inputs at
the root block the operation. Files must contain only blank lines or unique
`name==X.Y.Z` lines in ASCII with LF endings and a final newline.

The candidate must increase the patch number for the specified package.
Comments, includes, extras, constraints, ranges, environment markers and
native locks require a project-specific review. Nested inputs, archived
evidence and generated locks are outside the diff command. A proposal never
installs, writes, commits, pushes or merges a change. Inspect the entire diff
and verify the source commit again before applying it in a review checkout.
