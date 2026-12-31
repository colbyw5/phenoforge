# Design

A concise account of why phenoforge is built the way it is. For narrower implementation detail,
see each module's own docstrings (also published as [API docs](https://colbyw5.github.io/phenoforge/));
for day-to-day coding conventions, see [AGENTS.md](./AGENTS.md).

## Problem

Turning a plain-English population description ("adults with type 2 diabetes and diabetic
nephropathy") into a defensible, provenance-carrying set of ICD-10-CM codes — not code *lookup*,
which existing MCP terminology servers already do, but code *set assembly*. Two gaps motivated
building this specifically: none of the existing tools cover US ICD-10-CM, and all of them proxy
NLM/WHO text search, which fails on paraphrase — a population description and a code's own
vocabulary description rarely share wording.

This is a portfolio/demonstration project, not a production system. That shapes some of the
calls below: scope stayed narrow (ICD-10-CM only, a small curated library) in favor of shipping
a complete, working pipeline end to end rather than a wider but half-finished one.

## Key decisions

**Vocabulary source: OHDSI Athena bulk download, loaded into DuckDB.** It's the only realistic
offline path to a real transitive ICD-10-CM concept hierarchy and to SNOMED↔ICD-10-CM mapping —
NLM's rate-limited APIs can't support bulk hierarchy expansion or embedding ~70k concepts.
Requires the user's own download rather than bundling it, since vocabulary content carries its
own license terms accepted at download time. `CONCEPT_ANCESTOR` (OMOP's precomputed transitive
closure) turned out to have zero ICD-10-CM rows in the real download — hierarchy expansion is
instead a guarded recursive CTE over `CONCEPT_RELATIONSHIP`'s `Is a` edges.

**Vocabulary scope: ICD-10-CM only; SNOMED loaded but never shipped.** ICD-10-CM is the currency
of US claims data and phenotype libraries, and is US government content — legally simpler than
SNOMED for a future hosted endpoint. SNOMED is loaded locally purely to resolve OHDSI Phenotype
Library concept sets back to ICD-10-CM; it's never a lookup/search target and never appears in a
released artifact. The schema reserves a `domain` field (`condition | measurement | drug |
procedure`) for RxNorm/LOINC to be added later without a rewrite — not yet implemented.

**Curated ground truth: OHDSI Phenotype Library, not VSAC.** OHDSI PL is publicly accessible,
version-controlled with a DOI per version, OMOP CDM conformant, and references OMOP concept IDs
directly — no separate mapping layer needed against an Athena-loaded vocabulary. VSAC is the
authoritative source for CMS eCQM value sets but requires a UMLS license, which can't be bundled.
Cost accepted plainly: OHDSI PL definitions are written against SNOMED, so resolving them to
ICD-10-CM keeps the Athena download on the critical path even for curated matching alone.

**Storage: embedded, no hosted database.** DuckDB for vocabulary tables, LanceDB for the
embedding index — `pip install` and go. A ~70k-concept corpus doesn't need a hosted vector
database, and reaching for one would misjudge the actual scale of the problem.

**Architecture: three layers — `engine`, `mcp`, `agent` — and the agent calls `engine` directly,
not through MCP.** `engine` (retrieval, expansion, curated matching, provenance) is the actual
contribution and imports nothing from the other two. `mcp` and `agent` are both independent,
direct consumers of `engine`. MCP exists because there's a real second consumer that isn't
"ours" — Claude Desktop, Cursor, a colleague's own agent — not for the agent to dogfood through;
if the agent were the only consumer, a direct function call would be correct and MCP would be
pure ceremony.

**Retrieval: hybrid by design — BM25, dense (BioLORD-2023), and hierarchy expansion — fused by
reciprocal rank fusion.** Each component covers a distinct real failure mode (exact strings and
rare terms; paraphrase and synonymy; structural relationships) rather than relying on one
"good enough" method. `search_concepts` fuses by default rather than exposing a separate
explicitly-hybrid tool, so a calling model can't default to the cheaper lexical-only path and
silently miss paraphrased queries.

**Tiered provenance drives the agent's control flow.** See "Provenance tiers" below — this is
the project's structural anti-hallucination commitment, and it's the actual reason the agent is
a LangGraph state machine rather than a linear chain: routing between tiers (check curated,
branch on miss, interrupt for human confirmation) is a real branching workflow.

**Curated-cohort matching works on resolved code content, not display-name text.**
`find_curated_definition` runs the same retrieval used for `generated` results against the full
vocabulary, then checks whether the best-ranked hit is a member of exactly one cohort's actual
resolved code list. A hit claimed by more than one cohort, or by none of the top-k results, is
treated as no match — never guessed, since a `curated` result claims to be safe to use as-is.
This replaced two earlier, simpler designs (plain token overlap on cohort *names*, then a
majority-token-overlap patch) that both broke on cohorts sharing incidental words in their
titles but not their actual clinical content.

**Evaluation: not recall@k.** Retrieving a near-miss under the same hierarchy parent and
retrieving a code from a totally unrelated chapter are different failures; recall@k scores both
zero. Metrics built instead: hierarchical distance-weighted scoring, set-level coverage, an
over-inclusion penalty, and decomposition accuracy scored separately from retrieval accuracy.
Ground truth comes free from the curated OHDSI PL value sets — no hand-annotation required.

## Provenance tiers, as actually implemented

- **`CURATED`** — from the bundled OHDSI Phenotype Library. Use as-is, citing the cohort. The
  only tier actually producing results today, via `find_curated_definition`.
- **`PUBLISHED`** — intended for a validated, literature-published phenotyping algorithm, cited
  by name. **Not built.** The tier exists in the schema (`ProvenanceTier.PUBLISHED`) so a future
  version can add it without a breaking model change, but nothing in this codebase produces it.
- **`GENERATED`** — from BM25/dense retrieval or hierarchy expansion. Ungrounded, and the only
  tier that requires human confirmation before use. The agent's confirmation gate has no
  confidence threshold today — every `generated` candidate requires confirmation,
  unconditionally. That's a placeholder, not a closed design decision; a threshold that lets
  high-confidence candidates skip the gate is still intended for later.

## Designed but not built

- **`CohortLogic` — temporal windows and inclusion-rule logic.** A real OHDSI cohort definition
  (Circe JSON) carries `PrimaryCriteria`/`InclusionRules`/observation-window logic alongside its
  concept sets. `engine/curated.py` deliberately extracts only the concept-set portion — a
  `ConceptSet` here is a flat list of codes with provenance, nothing more. A full cohort
  definition (index event, time windows, inclusion/exclusion rules as a composable expression)
  was scoped out from the start, not discovered to be missing later.
- **Per-concept proxy state.** Some real phenotype criteria aren't a diagnosis code at all —
  "poorly controlled diabetes" is a LOINC lab result plus a numeric threshold; "currently on
  insulin" is an RxNorm drug concept. The schema reserves space for this (the `domain` field on
  `Concept`), but no measurement-threshold or drug-exposure proxy logic exists; every concept in
  a result set today is a condition code or nothing.
- **RxNorm and LOINC domains.** Only ICD-10-CM conditions are implemented. Real phenotypes
  routinely need drug and lab domains (see proxy state above) — reserved in the schema, not
  built.
- **The `PUBLISHED` provenance tier**, see above.
- **A second bundled curated source** (Tuva value sets / CMS Chronic Conditions Data Warehouse)
  was considered as a complement to OHDSI PL — some of its terminology sets are public-domain,
  but its quality-measure value sets draw on AMA-licensed CPT, so redistributability needs a
  per-value-set check that was never done. Genuinely unstarted, not rejected.
- **`explain_inclusion` as a standalone MCP tool was, at one point, planned to be dropped** —
  an earlier note argued the agent's confirmation-gate UI already surfaces the same information
  (term, source, tier) at the point of decision, so a separate tool wasn't worth building. That
  reasoning didn't hold up once a second real consumer showed up: anything calling the MCP
  server directly (Claude Desktop, Cursor, a colleague's own agent) has no confirmation-gate UI
  to read provenance from. `explain_inclusion` **is built** — it's the fifth MCP tool, re-deriving
  which path(s) produced a given code (curated citation, search rank, or hierarchy distance)
  rather than reading back any stored state, since MCP tool calls are stateless.

## A caveat on the hierarchical score, carried from EVALUATION.md

Most ICD-10-CM codes have more than one direct parent in the loaded `Is a` graph (74% of codes
touched by the 23-cohort benchmark, measured directly — see `scripts/count_multi_parent_codes.py`).
The shipped `hierarchical_score` approximates tree distance using index position in a single
ancestor chain rather than a true shortest-path BFS over the full DAG. Measured effect on the
benchmark: small (the current metric is slightly pessimistic, not inflated) — see
EVALUATION.md for the numbers. Not fixed, since the measured effect didn't justify the change;
documented here so the simplification is visible rather than silently load-bearing.
