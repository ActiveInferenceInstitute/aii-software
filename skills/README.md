# Active Inference Skills for aii-software

Use this portable bundle to choose a procedure and record what its result supports.

| Skill | Observable output | Role |
| --- | --- | --- |
| [Check release and consumer compatibility](aii-check-release-compatibility/SKILL.md) | Compatibility matrix with observed scope | Task skill |
| [Validate a GNN model](aii-validate-gnn/SKILL.md) | Strict parser and type-check diagnostics | Prerequisite |

## Choose a workflow

- [aii-software-offline-inventory](https://github.com/ActiveInferenceInstitute/aii-software/blob/94d3c33cd2119229b9a470f83c881aded157ff5c/README.md) uses `local`. Catalogue status `reference`. Documentary route.
- [repo-1495645159](https://github.com/ActiveInferenceInstitute/aii-software/blob/94d3c33cd2119229b9a470f83c881aded157ff5c/README.md) uses `unspecified runtime`. Catalogue status `reference`. Documentary route.

The source links identify reviewed procedures. Check the runtime, input and revision listed by the route before using a retained check as evidence. Record a new observation separately.

## Install or refresh

Use the [pinned Active Inference Skills source](https://github.com/ActiveInferenceInstitute/aii-active-inference-skills/tree/7fc3aef6614904ac8ed0aef909f3a2ab681b8e5e) with Python 3.14 or 3.15. Set the source and destination to your checkouts. Review the dry run before installing in a project.

```sh
skills_source=/path/to/aii-active-inference-skills
project=/path/to/agent-project
test "$(git -C "$skills_source" rev-parse HEAD)" = "7fc3aef6614904ac8ed0aef909f3a2ab681b8e5e" && \
PYTHONPATH="$skills_source/src" python3.14 -m aii_skills export \
  --target codex --out "$project" --repository ActiveInferenceInstitute/aii-software --dry-run
```

For Claude Code use `--target claude`. For Markdown that can be read without agent discovery use `--target portable`. An existing managed installation can be upgraded after inspecting conflicts. A fresh export to an empty staging directory gives an independent copy for comparison.

The [selection receipt](repository-selection.json) records the host baseline, source revision, closure and route evidence. The [install manifest](.aii-skills-install.json) maps files to SHA-256 hashes. Each skill directory carries its own license and notices.
