# phenoforge

[![CI](https://github.com/colbyw5/phenoforge/actions/workflows/ci.yml/badge.svg)](https://github.com/colbyw5/phenoforge/actions/workflows/ci.yml)
[![Docs](https://github.com/colbyw5/phenoforge/actions/workflows/docs.yml/badge.svg)](https://colbyw5.github.io/phenoforge/)

> Semantic value set assembly for clinical cohort definitions, over MCP.

**Status: early prototype.** The vocabulary loader, hierarchy expansion, hybrid (BM25 + dense)
search, curated OHDSI Phenotype Library matching, an eval harness scoring all of it against
curated ground truth, a thin MCP server exposing them all, and a LangGraph agent that decomposes
a population description, checks curated first, and pauses for human confirmation before
including anything generated — all work end-to-end against a real Athena download. See
[Roadmap](#roadmap) and [DESIGN.md](./DESIGN.md) for the reasoning behind these choices.

## Try it now, no setup

```bash
git clone https://github.com/colbyw5/phenoforge && cd phenoforge
uv run python scripts/run_demo.py "diabetic nephropathy"   # or: make demo
```

Runs real hybrid search and hierarchy expansion against a small, bundled, redistributable
ICD-10-CM-only demo vocabulary (see `demo/README.md`) — no Athena account, no API key, no model
download. It only exercises the `generated` tier (BM25 + hierarchy expansion); the `curated`
tier, dense retrieval, and the full agent need the real Setup below.

## Setup

Published to PyPI as `py-phenoforge` (the bare `phenoforge` name is taken by an unrelated
package) — `pip install py-phenoforge` or `uv add py-phenoforge` gets you the library and the
`phenoforge-mcp` CLI, importable as `phenoforge`. That alone isn't runnable yet, though: every
tool needs the vocabulary database built below from your own Athena download, which can't be
redistributed on PyPI.

Requires your own [OHDSI Athena](https://athena.ohdsi.org/) bulk download — vocabulary content
carries its own license terms, so it can't be bundled with this repo.

1. Create a free account at [athena.ohdsi.org](https://athena.ohdsi.org/).
2. Under Search, select at least **ICD10CM** and **SNOMED** as vocabularies, then click
   Download. SNOMED is used locally only — to resolve curated-set matching (`find_curated_definition`)
   — and is never shipped or exposed through any tool surface.
3. Unzip the download into `data/athena/` (this directory is gitignored — nothing under `data/`
   is ever committed or shipped). It contains OMOP CDM vocabulary tables (`CONCEPT.csv`,
   `CONCEPT_RELATIONSHIP.csv`, etc.) — Athena ships vocabulary content pre-shaped as OMOP, so no
   separate mapping step is needed.

```bash
uv sync
python scripts/load_vocab.py data/athena --output data/vocab.duckdb
phenoforge-mcp  # stdio MCP server; add to Claude Desktop's mcpServers config to try it
```

Or, once the Athena download is in place, `make setup` chains install + every optional data-build
step below (vocab, phenotype library, dense index) in one call. `make check` runs lint, type
checks, and the full test suite — the same checks CI runs on every push. See the `Makefile` for
the full target list.

<details>
<summary><strong>Optional: curated phenotype library</strong></summary>

`find_curated_definition` needs a small local cache of OHDSI Phenotype Library cohort
definitions. Like the Athena download, this content carries its own terms — the OHDSI
PhenotypeLibrary GitHub repo has no confirmed LICENSE file (its R package `DESCRIPTION` claims
Apache, but that's a manifest claim, not a verified grant for the cohort content itself) — so
it's fetched into a gitignored local directory, never committed to this repo. Without this step,
`find_curated_definition` still runs and reports why nothing matched.

```bash
python scripts/fetch_phenotype_library.py  # writes data/phenotype_library/
```

Bundles 23 hand-picked cohorts (not the full ~1,100-cohort library), spanning: diabetes (type
2/type 1/gestational, ketoacidosis, retinopathy), chronic kidney disease, cardiovascular (MI,
atrial fibrillation, heart failure), respiratory (pneumonia, asthma), mental health (depression,
anxiety), rheumatoid arthritis, neurological (epilepsy, migraine), sepsis, inflammatory bowel
disease, cirrhosis, hyperlipidemia, and obesity. See `scripts/fetch_phenotype_library.py` for
exact cohort ids and selection rationale.

</details>

<details>
<summary><strong>Optional: dense (semantic) search</strong></summary>

`search_concepts` fuses lexical and semantic matching when a dense index has been built;
without one, it falls back to lexical-only search automatically.

```bash
python scripts/build_index.py  # writes data/concept_index.lance; downloads BioLORD-2023 on first run
```

</details>

<details>
<summary><strong>Optional: eval harness</strong></summary>

Scores each retrieval method (BM25, dense, hybrid, hierarchy expansion) against the curated
demo cohorts as ground truth — hierarchical distance-weighted scoring, set-level coverage, and
an over-inclusion penalty (partial credit for near-misses under the same hierarchy parent, not
exact-match recall). Requires the phenotype library fetch step above; dense/hybrid scoring also
needs the built index.

```bash
python scripts/run_eval.py                                 # bm25 + expand_descendants
python scripts/run_eval.py --index data/concept_index.lance # + dense + hybrid
```

Separately, `scripts/eval_decomposition.py` scores the agent's `decompose` step itself (needs
`ANTHROPIC_API_KEY` and the `agent` extra — see Validation and limitations below):

```bash
python scripts/eval_decomposition.py --index data/concept_index.lance
```

</details>

<details>
<summary><strong>Optional: the agent</strong></summary>

The LangGraph agent decomposes a plain-English population description into seed terms, checks
each against the curated phenotype library first, and pauses on the command line for you to
accept or reject any generated (unverified) candidates before they're included. Requires an
Anthropic API key (decomposition is a real Claude call) and the `agent` extra.
`scripts/run_agent.py` loads a local `.env` automatically (gitignored — never commit real keys),
or export the variable directly.

```bash
uv sync --extra agent
echo 'ANTHROPIC_API_KEY=...' > .env   # or: export ANTHROPIC_API_KEY=...
python scripts/run_agent.py "adults with type 2 diabetes and diabetic nephropathy"
python scripts/run_agent.py "..." --index data/concept_index.lance  # + dense retrieval for generated candidates
```

</details>

<details>
<summary><strong>Optional: API docs</strong></summary>

Hosted at [colbyw5.github.io/phenoforge](https://colbyw5.github.io/phenoforge/), rebuilt on
every push to `main`. To build locally instead:

```bash
make docs  # writes docs/_build/index.html
```

</details>

<details>
<summary><strong>Optional: interactive exploration (notebooks)</strong></summary>

Both notebooks are exploration only, never pushed to production — reusable logic stays in
`src/phenoforge/`.

- `notebooks/explore.ipynb` calls the engine directly (no MCP transport) against your real
  built `data/vocab.duckdb`.
- `notebooks/evaluate.ipynb` runs the eval harness and walks through the metrics with
  explanatory text, a method-comparison chart, and a sortable per-cohort results table.

```bash
uv sync --extra dev
jupyter lab notebooks/explore.ipynb
```

</details>

## What it does

Turns a plain-English patient population description into a defensible set of ICD-10-CM codes,
where every code carries provenance — whether it came from a peer-reviewed phenotype
definition, from hierarchy expansion, or from semantic retrieval that a human should check.

```
"adults with type 2 diabetes and diabetic nephropathy"
  → decomposes into seed clinical terms
  → checks OHDSI Phenotype Library for a validated definition for each
  → falls back to hybrid retrieval for terms with no curated match,
    pausing for human confirmation before including anything generated
  → returns a ConceptSet with per-code provenance and citations
```

Run it for real: `python scripts/run_agent.py "adults with type 2 diabetes and diabetic
nephropathy"` (see Setup).

## Why not an existing terminology server

Several good MCP terminology servers exist. They solve *lookup* — "what is code X", "map X to
Y". This solves *set assembly*, which is the actual task in cohort definition. It also covers
US ICD-10-CM, which the existing servers do not, and uses semantic retrieval rather than
proxied keyword search, which fails when a population description and a code description share
no vocabulary.

## Architecture

Three layers — a retrieval engine, a thin MCP server, and a LangGraph agent. The MCP server
and the agent are independent consumers of the same engine. See [DESIGN.md](./DESIGN.md) for
why it's laid out this way, what each provenance tier actually does today, and what was
designed but never built.

<a id="roadmap"></a>
<details>
<summary><strong>Roadmap</strong></summary>

Milestones below (`M1`-`M8`) are development phases, tracked separately from the package's own
release version (`pyproject.toml`, currently `0.2.1` — three PyPI releases so far cover all of
them).

- [x] **M1 — vocabulary layer.** Athena loader, DuckDB schema, hierarchy queries
- [x] **M2 — retrieval.** BM25, BioLORD-2023 embeddings, LanceDB index, RRF hybrid scoring
- [x] **M3 — expansion + provenance.** `ConceptSet` model, descendant expansion, and OHDSI PL
      curated matching (small hand-picked demo set — see Setup)
- [x] **M4 — MCP server.** stdio transport, five tools (see below), Claude Desktop config
- [x] **M5 — eval harness.** Distance-weighted scoring, coverage, over-inclusion penalty;
      curated demo cohorts as ground truth. Decomposition accuracy deferred to `M6` (see
      `phenoforge.eval`) — nothing decomposes a population description yet
- [x] **M6 — LangGraph agent.** Decompose → check curated first → generate only for
      unresolved terms → human confirmation gate on anything generated → assemble. Real
      interactive CLI (`scripts/run_agent.py`)
- [x] **M7 — encoder benchmark.** `scripts/compare_encoders.py` measured BioLORD-2023 against
      SapBERT and MedCPT on the same benchmark; BioLORD stays the default (see EVALUATION.md)
- [x] **M8 — packaging.** One-command setup (`make setup`), CI (lint/typecheck/test on every
      push), a PyPI release pipeline (tag-triggered, trusted publishing) as `py-phenoforge`, a
      zero-setup demo (`make demo`, no account/key/download needed), hosted API docs
      ([colbyw5.github.io/phenoforge](https://colbyw5.github.io/phenoforge/), built from the
      same docstrings every function already carries), and a validation and limitations
      section (see below)

Next (no dates — priority, not a schedule):

1. **Reduce over-inclusion.** The dominant error mode across every retrieval method (0.321 for
   `hybrid` at the product's real search depth — see Validation and limitations below); likely
   the highest-value next retrieval change.
2. **Expand the benchmark past 23 cohorts**, toward the OHDSI Phenotype Library's full ~1,100,
   to test whether current numbers hold up outside diabetes/kidney/cardio/respiratory/mental
   health.
3. **Literature-derived phenotype algorithms** (`published` provenance tier) — codified
   algorithms from the literature, not just the OHDSI PL.
4. **RxNorm and LOINC domains**, alongside the current ICD-10-CM-only scope.
5. **An audit trail for the human-confirmation gate** — `confirm` pauses for review today, but
   nothing records who approved what or persists decisions across runs.
6. **Conditional decomposition** — a hypothesis, not yet tested: only decompose a population
   description when it names more than one distinct condition, and pass single-condition
   descriptions straight to curated-first resolution unsplit. See EVALUATION.md's decomposition
   eval — on the sample tested, splitting produced no clean win, hurt on three single-condition
   cases, and was neutral on the rest.
7. **Map umbrella clinical terms through SNOMED hierarchy, then expand to descendant
   ICD-10-CM codes.** Terms like "inflammatory bowel disease" have no ICD-10-CM code of their
   own (only disease-specific children like Crohn's/ulcerative colitis do) and currently rank
   poorly in `hybrid_search`, which only matches on concept names. See EVALUATION.md's
   decomposition eval.
8. **Re-evaluate `dense` vs. `hybrid` as the default on a held-out split.** At the product's
   real search depth, `dense` alone currently scores best on the 23-cohort benchmark (see
   Validation and limitations below) — but every setting going into that number, including
   `hybrid`'s own fusion weight, was tuned on that same benchmark with no held-out split. Not
   acted on yet: switching the default based on a number that settings were tuned against would
   repeat the same methodology gap it would be trying to fix.

Watching: [TypeSafe AI's Jev](https://typesafe.ai/blog/introducing-system-one-models-and-jev), a
schema-constrained "System One Model" that could fit the `decompose` node's structured-output
call. Early access/waitlist, proprietary, no independent benchmarks yet as of 2026-10 — not
adopted; revisit if it leaves early access and the latency/cost tradeoff is verified
independently.

</details>

<details>
<summary><strong>Tools</strong></summary>

| Tool | Status | Purpose |
|------|--------|---------|
| `lookup_concept` | done | Exact ICD-10-CM code → name and metadata |
| `expand_hierarchy` | done | Seed code → full descendant expansion (`generated` provenance) |
| `search_concepts` | done | Hybrid BM25 + dense search over ICD-10-CM names, RRF-fused (`generated` provenance); falls back to BM25-only if no dense index is built |
| `find_curated_definition` | done | Search the bundled OHDSI Phenotype Library demo set before generating anything (`curated` provenance) |
| `explain_inclusion` | done | Why a code would be included, via which path(s), with what evidence — re-derives rather than reading back state, since nothing persists server-side |

`find_curated_definition` is the only source of `curated` provenance today, and only for the 23
bundled demo cohorts. Everything from `expand_hierarchy` and `search_concepts` is `generated`
provenance — ungrounded, structural or lexical/semantic only, and meant to be confirmed by a
human before use in a cohort definition.

</details>

<details>
<summary><strong>Validation and limitations</strong></summary>

Full methodology, numbers, and investigation notes live in [EVALUATION.md](./EVALUATION.md) —
this is a short summary, not the analysis itself.

The only quantitative evaluation that exists is `scripts/run_eval.py` scoring each retrieval
method against the 23 bundled OHDSI Phenotype Library demo cohorts (spanning diabetes/kidney,
cardiovascular, respiratory, mental health, and more — see Setup) as ground truth, each method
given only the cohort's own free-text display name as input — the same as a real caller would
give `search_concepts`. Numbers below apply to `v0.2.2+` and search at `k=10`, the real product
depth (see CHANGELOG.md — an earlier version of this table measured at `k=25`, which it turns out
matters: `dense` alone currently scores best, not `hybrid`. `v0.1.0`'s own numbers, from a
narrower 8-cohort set, are in its release notes):

| method | coverage | over-inclusion | hierarchical |
|---|---|---|---|
| `bm25` | 0.664 | 0.424 | 0.563 |
| `dense` | 0.808 | 0.357 | **0.702** |
| `hybrid` (0.5/0.5) | 0.734 | 0.321 | 0.668 |

The headline caveats (see EVALUATION.md for the full writeup of each):

- **23 cohorts across several disease areas — still not a general benchmark.** It says nothing
  about conditions outside the set, rare diseases, or codes with sparse/ambiguous
  natural-language descriptions.
- **Over-inclusion is the dominant error mode, not coverage.** Every method pulls in more codes
  than curated ground truth; the `generated` tier should be expected to need rejection of a
  meaningful fraction of what it returns, not a rubber stamp.
- **A fourth method, `expand_descendants`, is deliberately left out of the table above — it's
  seeded from the cohort's own ground-truth code, not a fair comparison against the three
  query-based methods.** Scored in isolation as an oracle measurement: 0.670 hierarchical. See
  EVALUATION.md.
- **Decomposition showed no clean win on the sample tested** — the one cohort that scored better
  did so via a cross-cohort curated-match coincidence, not real splitting benefit; it hurt on
  three single-condition cohorts and was neutral on the other 19. See EVALUATION.md.
- **Settings (fusion weight, candidate-pool size, embedding model) were all tuned on these same
  23 cohorts, with no held-out split** — every number here is "best observed on this benchmark,"
  not a generalization estimate. Disclosed, not yet fixed. See EVALUATION.md.
- **The encoder benchmark (`M7`) confirmed BioLORD-2023 as the right default** over SapBERT
  and MedCPT on `hybrid` (0.654 vs. 0.599/0.617) — though MedCPT is actually the stronger
  dense-only retriever standalone. Predates both the determinism fix and the `k=25`→`k=10` fix
  above and hasn't been rerun against either. See EVALUATION.md.
- **Curated-tier coverage is still narrow by construction.** 23 cohorts out of the library's
  ~1,100 are bundled; any population description outside them falls through entirely to the
  unverified `generated` tier.
- **No scale or concurrency testing, English/ICD-10-CM only, no audit trail on the
  human-confirmation gate.** See EVALUATION.md.

</details>

<details>
<summary><strong>Releasing</strong></summary>

`.github/workflows/publish.yml` builds and publishes to PyPI on any `v*.*.*` tag push, via
[PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/) (OIDC — no stored API
token). One-time setup, done outside this repo:

1. On PyPI: Account settings → Publishing → add a pending publisher for `py-phenoforge`,
   repository `colbyw5/phenoforge`, workflow `publish.yml`, environment `pypi`.
2. On GitHub: Settings → Environments → create an environment named `pypi` (optionally with
   required reviewers, for a manual approval gate before each publish).

To cut a release: bump `version` in `pyproject.toml`, commit, then `git tag v0.1.0 && git push
origin v0.1.0`.

`.github/workflows/docs.yml` builds and deploys the API docs to GitHub Pages on every push to
`main`. One-time setup: on GitHub, Settings → Pages → set "Source" to "GitHub Actions" (no
separate environment to create — `deploy-pages` manages the `github-pages` environment itself).

</details>

## License

Apache 2.0. Vocabulary content (ICD-10-CM, SNOMED) carries its own license terms from OHDSI/
Athena, separate from this repo's license — nothing from `data/` is redistributed.

## Not a clinical decision tool

This produces code sets for research and analytics. It does not make clinical determinations
and has not been validated for patient care.
