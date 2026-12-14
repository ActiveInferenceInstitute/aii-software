# aii-software

Review software versions across scientific projects without executing their code.
A checkout can hold an active environment, examples, and a paper's original
reproduction inputs. This tool records each one at its own path and compares
only root declarations with an explicit release catalog.

## Try an offline review

Use Python 3.11 or newer, Git, and uv. Install once from this checkout.

```sh
uv sync --frozen
uv run --frozen aii-software scan --files --catalog examples/catalog.json examples/toy
```

The toy example pins NumPy at `2.0.0`. Its range permits `2.0.1` and excludes
`2.1.0`. The simulated catalog demonstrates why a project's newest allowed
release can differ from the largest version available. The conditional
dependency gets no candidate until a reviewer checks the target runtime.
`--files` reads a directory's top level only and records a null commit.

## Review several projects

Pass explicit checkout roots. Keep the report local until the audience,
repository list and source paths have been reviewed.

```sh
uv run --frozen aii-software scan ../fep_formal ../Generalized_Notation_Notation > /tmp/review.json
```

- Each root contributes its committed `HEAD`, path, file SHA-256 and observations.
  Untracked files and working edits are excluded. A locked version is compared
  with declarations beside that lock, never with a historical copy elsewhere.
- `observed_pin_divergence` groups differing unconditional Python pins across
  repository roots. Different runtimes may legitimately require different pins.
- `--catalog PATH` adds a separate comparison with curated stable Python
  releases. `catalog_sha256` identifies the input. No project or network code
  runs to discover candidates.
- The [report reference](docs/report.md) covers manifest support, counts,
  omissions, statuses and review boundaries.

## Propose one change

For a standalone root `requirements.txt` of simple pins, pass the exact SHA-256
from a new scan. Substitute the checkout, catalog, package and digest from
that review. Output is a unified diff. The command makes no edits.

```sh
uv run --frozen aii-software propose "$checkout" --catalog "$catalog" \
  --path requirements.txt --package "$package" --sha256 "$digest" > "$patch"
git -C "$checkout" apply --check "$patch"
```

For projects with native locks, use the project’s resolver and its own tests.
Follow the [two-environment review](docs/advancement.md) before promoting any
candidate. A matching range alone does not certify scientific reproducibility.

## Development

[AGENTS.md](AGENTS.md) lists the locked checks and wheel build. The tests
exercise local Git histories, malformed manifests, stale digests, ambiguous
pins, conditional declarations and diff applicability. The CLI and test
fixtures need no live package index after installation.
