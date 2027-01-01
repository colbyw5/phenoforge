# Changelog

Format loosely follows [Keep a Changelog](https://keepachangelog.com/). Dates are when a
version's tag was cut, not when individual commits landed.

## [0.2.2] - 2027-01-01

A second independent review (this time cross-checking against a sibling project) found a real
ground-truth leak in the retrieval benchmark and a search-depth mismatch between the benchmark
and the product, on top of a confirm-node input-validation gap. All three fixed; one retrieval
benchmark number changes as a result.

### Fixed
- **`expand_descendants` was seeded from the cohort's own ground-truth code.** `run_benchmark`
  picked the shortest code in each cohort's curated answer set and expanded its hierarchy from
  there — unlike `bm25`/`dense`/`hybrid`, which only ever see the cohort's free-text display
  name, it was handed one of the answers directly. The published benchmark table showed it
  beating `hybrid` (0.670 vs 0.647) with no indication of this, which a reader could reasonably
  read as "a simple baseline beats hybrid search." Pulled out of the headline comparison table
  entirely and reported separately as what it actually is: an oracle measurement of how much of
  a cohort pure hierarchy expansion recovers given one already-correct code (relevant to the
  `expand_hierarchy` MCP tool's real usage), not a competing retrieval method.
- **The retrieval benchmark searched deeper than the product does.** `run_benchmark` defaulted
  to `k=25`; the agent's `generate` node and the MCP server's `search_concepts` both default to
  `k=10` — the same mismatch class already found and fixed once in the decomposition eval, never
  checked here. Not cosmetic: at the corrected `k=10` depth, `dense` alone (0.702 hierarchical)
  beats `hybrid` (0.668), reversing which real method the benchmark says is best. See
  EVALUATION.md for the full before/after table.
- **`confirm()`'s resume value was type-hinted but never validated.** `langgraph.types.interrupt()`
  hands back whatever `Command(resume=...)` passed with no runtime check; a caller passing a bare
  string instead of a list (`Command(resume="E11.21")` instead of `Command(resume=["E11.21"])`)
  would have silently iterated into one-character "codes" matching no real candidate, rejecting
  every pending candidate with no error explaining why. Now raises `TypeError` with a clear
  message.
- README's decomposition-eval summary bullet still read "decomposition helps on average (mean
  gap -0.125 to -0.165)" — the confounded, pre-correction number from `0.2.1`'s own review pass,
  never updated when `EVALUATION.md`'s decomposition section was corrected in that same release.

### Added
- Disclosed that the fusion weight, candidate-pool multiplier, and embedding model were all
  tuned by measuring against the same 23 cohorts every benchmark number in this project reports
  results on, with no held-out split — every number should be read as "best observed on this
  benchmark," not a generalization estimate.
- A test covering `confirm()`'s new resume-value validation (a bare-string resume raises).

## [0.2.1] - 2026-12-31

A docs-accuracy and hardening pass from a code review done ahead of linking this project
publicly, plus one real eval-methodology correction. No retrieval behavior changed; numbers in
README/EVALUATION.md are unchanged except where noted below.

### Added
- `DESIGN.md`: a concise public design doc covering the problem, key decisions with their
  rationale, provenance tiers as actually implemented, and what was designed but never built
  (`CohortLogic`/temporal-rule logic, per-concept proxy state, RxNorm/LOINC domains, the
  `PUBLISHED` tier). Linked from README.
- `scripts/count_multi_parent_codes.py` (report-only): quantifies how much of the
  `hierarchical_score` metric's index-position tree-distance approximation differs from a true
  BFS shortest path, given that 74% of codes touched by the 23-cohort benchmark have more than
  one direct parent. Effect is small (-0.009 to -0.019 mean) and the current metric is slightly
  pessimistic, not inflated — not changed.
- A `decomposed_generated_only` and a `baseline_curated_aware` arm in the decomposition eval
  (see "Fixed" below), each with their own gap metric, both surfaced in
  `scripts/eval_decomposition.py`'s output and `EVALUATION.md`.
- A graph-level reject-all test (`Command(resume=[])`) confirming only `curated` concepts
  survive when every `generated` candidate is rejected at the confirmation gate.

### Fixed
- **Corrected the decomposition eval's headline number.** Earlier versions of EVALUATION.md
  reported a net decomposition benefit; that gap was confounded by `find_curated_definition`'s
  curated-match shortcut firing identically for a test case's own cohort on the decomposed side
  but never on the baseline side. The corrected, curated-access-equalized comparison
  (`gap_curated_aware`) shows no clean decomposition win on this sample: the one cohort that
  scored better did so via a cross-cohort curated-match coincidence, not real splitting benefit,
  and three single-condition cohorts scored worse. See EVALUATION.md's decomposition eval
  section for the full per-cohort investigation and two documented benchmark limitations found
  along the way (a narrow reference cohort inflating measured over-inclusion; umbrella clinical
  terms with no ICD-10-CM code of their own ranking poorly).
- Stale docs: README said `v0.1.0`/"one PyPI release" and "four tools" after `0.2.0` shipped a
  second release and a fifth tool; `ProvenanceTier.CURATED`'s docstring claimed it was "not yet
  produced by anything in this codebase," which stopped being true as of `engine/curated.py`.
- `DECISIONS.md` (local-only) said `explain_inclusion` was dropped in favor of the agent's
  confirmation-gate UI; it was actually built and shipped as the fifth MCP tool. Corrected, and
  carried forward accurately into the new public `DESIGN.md`.

### Changed
- **Hardened the MCP boundary.** `expand_hierarchy` had no result cap — added `limit: int = 100`
  mirroring `search_concepts`'s `k`. Both `limit` and `k` now raise `ValueError` if given a value
  less than 1, instead of silently returning something unintended.

## [0.2.0] - 2026-12-29

**The headline numbers in README/EVALUATION.md as of this release are measured on this
version (`v0.2.0+`) — not on `v0.1.0`, which was measured against a narrower 8-cohort set.
See "Changed" below for why the numbers moved and by how much.**

### Added
- `explain_inclusion`, a fifth MCP tool: explains why a specific code would be included, via
  which retrieval path, with what evidence.
- Decomposition-accuracy evaluation (`scripts/eval_decomposition.py`), isolated from retrieval
  quality, covering all 23 bundled cohorts.
- Encoder benchmark (`scripts/compare_encoders.py`): measured BioLORD-2023 against SapBERT and
  MedCPT on the same benchmark. BioLORD stays the default. (Predates the determinism fix below —
  see EVALUATION.md's note on re-running it.)
- Hosted API docs via Sphinx + GitHub Pages.
- `EVALUATION.md`, splitting all eval methodology and numbers out of `README.md`.
- `CHANGELOG.md` (this file).

### Changed
- **Broadened the curated phenotype library from 8 to 23 cohorts**, spanning diabetes/kidney,
  cardiovascular, respiratory, mental health, and more — not just diabetes/kidney. Every
  method's score moved when the set broadened; see EVALUATION.md for the comparison.
- **Fixed `hybrid_search`'s candidate-pool/output-size coupling.** `candidate_k` (how many
  results each of BM25/dense considers *before* RRF fusion) used to default to `k` itself, so a
  concept ranked just outside `k` in one sub-retriever was invisible to fusion even when
  pooling would have surfaced it. Now defaults to `5 * k`. Measured effect on the (then
  8-cohort) benchmark: over-inclusion down, hierarchical score up, coverage unchanged.
- **Upgraded `anthropic`, `mcp`, `langgraph`, `duckdb`, `sentence-transformers`.** `mcp` 1.x->2.x
  renamed `FastMCP` to `MCPServer` (`mcp.server.fastmcp` -> `mcp.server.mcpserver`); otherwise a
  drop-in API match. No other code changes needed for the other four.
- **Fixed a latent run-to-run nondeterminism bug**, found while isolating an eval-score shift
  across the `duckdb` upgrade above. Several SQL queries (`engine/curated.py`,
  `engine/retrieval.py`, `engine/dense.py`) had no `ORDER BY`, and downstream code relied
  positionally on that unordered result — `eval/harness.py`'s `expand_descendants` seed pick,
  and `BM25Retriever`'s top-k tie-break. Confirmed directly: running unpatched code twice,
  identical inputs and dependencies, produced two different `expand_descendants` eval scores
  (0.617 vs. 0.651) — not a dependency-version artifact, a pre-existing bug the upgrade
  happened to surface. Fixed with explicit `ORDER BY` plus a deterministic secondary sort key
  at each call site; confirmed bit-identical across repeated reruns post-fix.
  **This fix changed the headline retrieval numbers** (e.g. `bm25` hierarchical 0.582 -> 0.579,
  `expand_descendants` hierarchical ~0.617-0.684 across unpatched reruns -> a stable 0.670,
  `hybrid` hierarchical 0.649 -> 0.647) — small shifts from which tied result now
  deterministically wins, not a regression.
- Collapsed reference-heavy README sections for newcomers; clarified `explain_inclusion`'s `k`
  parameter and evidence wording.
- Renamed the Roadmap's development-phase labels from `v0.1`-`v1.0` to `M1`-`M8`, since they
  visually collided with the package's actual semver version despite meaning something
  unrelated (8 build phases, all shipped under this one package version lineage). Fixed
  `README.md`'s "See Roadmap." from plain text into a real link.

### Fixed
- Two internal audit findings: the decomposition eval was silently running at a wider search
  depth (`k=25`) than the real pipeline ever uses (`k=10`), inflating how good decomposition
  looked; and `unresolvable_ground_truth` existed but had never actually been populated.

## [0.1.0] - 2026-10-06

Initial release. Vocabulary loader, hierarchy expansion, hybrid (BM25 + dense) search, curated
OHDSI Phenotype Library matching (8 hand-picked demo cohorts), an eval harness, a thin MCP
server (4 tools), and a LangGraph agent with a human-confirmation gate before including any
generated candidate. See the [v0.1.0 release notes](https://github.com/colbyw5/phenoforge/releases/tag/v0.1.0)
for that version's own measured numbers.
