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
