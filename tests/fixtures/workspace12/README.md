# The 12-repo fixture (P4-01) and its hand-written expectation (P4-02)

`gen.py <dest>` builds twelve repositories across the four ecosystems. `expectation.json`
is written by hand from the manifests in `gen.py`, not computed: Phase 4's exit is that
the graph built by the readers equals it.

## Keys (the contract the readers implement)

An edge joins a `requires` fact of one repo to a `provides` fact of **another** repo with
the same key (spec 13.1). Joins inside one repo (a workspace package, a Gradle
`project(':x')`) are not edges between repos and are not listed.

| Ecosystem | provides | requires |
|---|---|---|
| Maven | `maven:<groupId>:<artifactId>` of the pom (groupId inherited from the parent) | each dependency and dependencyManagement entry, and the parent, as `maven:<g>:<a>` |
| Gradle | `maven:<group>:<rootProject.name>` | string notations `'g:a:v'` and version-catalog libraries, as `maven:<g>:<a>` |
| npm | `npm:<name>` | `npm:<name>` for dependencies, devDependencies, peerDependencies, optionalDependencies |
| Python | `pypi:<name>` normalised (PEP 503: lower case, runs of `-_.` become `-`) | the same, from PEP 621 / Poetry dependencies and requirements files (following `-r`) |
| OpenAPI | `openapi:<repo remote>/<path>` | an external `$ref` to a GitHub URL, normalised to `openapi:<host>/<owner>/<repo>/<path>` (the `/blob/<ref>` or `/raw/<ref>` part dropped, the fragment dropped) |
| Proto | `proto:<path below the last proto/ directory>` for each `.proto` file | each `import` that no file in the same repo provides |
| Compose | `image:<name without tag>` for a service that has `build` | `image:<name without tag>` for a service without `build` |
| Terraform | `tf:<repo remote>//<dir>` for each directory under `modules/` with `.tf` files | a module `source` of the form `git::<url>//<dir>?ref=…`, as `tf:<normalised url>//<dir>` |
| Declared keys | `key:<name>` for the declaring provider in `declared.json` | `key:<name>` in any other repo where `git grep -F` finds the name |

External packages (junit, guava, react, postgres, the aws provider) have no provider in
the workspace, so they make no edge.

Rules that go beyond the spec's table, so the readers and this oracle agree:

- **Gradle**: only the root project provides (`group` from `allprojects`/root, name from
  `rootProject.name`); subprojects provide nothing. Version-catalog libraries are
  `requires` only where a build file references them (`libs.<alias>`), not every
  catalog entry. Plan 4.9 rates Gradle coordinates low.
- **Poetry**: the `python` key is not a dependency.
- **Terraform**: the HCL reader looks only inside `module` and `terraform` blocks; other
  blocks (`variable`, `resource`, …) are skipped, not parsed, so `var.x` there is not an
  "expression" refusal. An expression, `for_each` or heredoc *inside* a `module` or
  `terraform` block is refused. `modules/<name>` provides come from which directories
  hold `.tf` files.
- **tsconfig `paths`** yield `module` facts only, never an edge.

Refusals the spec lists that the fixture does not carry (Maven profiles and BOM imports
from outside the workspace, a file `tomllib` rejects, YAML anchors, aliases, tags, flow
style and multi-document) are covered by each reader's own corpus test (P4-05..P4-10).

## Unparsed and fan-out

`reports-kts/build.gradle.kts` declares its dependencies through code (`listOf(…).forEach`)
and `infra-live/dns.tf` uses `for_each`: each gives one `unparsed` fact and no other facts
from that file (13.2).

Fan-out is the number of other repos with an edge to this one, tri-state (4.9):

- `unknown` when this repo has an unparsed manifest (what it provides may be missing);
- else `known` with the count when the count is above zero;
- else `unknown` when any repo in the workspace has an unparsed manifest (that repo might
  consume this one), and `none` (verified) only when no manifest anywhere is unparsed.

The last rule reads 13.2's "any unparsed manifest makes that repo's fan-out unknown" in
the conservative direction: "verified none" must not be claimed while some repo's
dependencies are unknown. For the same reason a `known` count is a lower bound while any
manifest is unparsed (core-lib is really consumed by reports-kts too); a known count
above zero arms compatibility checks either way (spec 14).
