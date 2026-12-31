# Changelog

Format loosely follows [Keep a Changelog](https://keepachangelog.com/). Dates are when a
version's tag was cut, not when individual commits landed.

## [Unreleased]

### Fixed
- **Corrected the decomposition eval's headline number.** Earlier versions of EVALUATION.md
  reported a net decomposition benefit; that gap was confounded by `find_curated_definition`'s
  curated-match shortcut firing identically for a test case's own cohort on the decomposed side
  but never on the baseline side. The corrected, curated-access-equalized comparison
  (`gap_curated_aware`) shows splitting slightly hurts on net across 23 cohorts, concentrated in
  4 cases — see EVALUATION.md's decomposition eval section.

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
