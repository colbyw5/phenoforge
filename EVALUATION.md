# Evaluation

Full methodology, numbers, and investigation notes for every quantitative claim about
phenoforge. The README's own "Validation and limitations" section is a short summary of this
file — read here for the real analysis, caveats, and dead ends.

Everything below is measured against the 23 bundled OHDSI Phenotype Library demo cohorts (see
the main README's Setup section) as ground truth, via `scripts/run_eval.py` /
`scripts/eval_decomposition.py` / `scripts/compare_encoders.py` and the shared harness in
`phenoforge.eval`.

**The retrieval-method numbers below apply to `v0.2.0` and later.** `v0.1.0` was measured
against a narrower 8-cohort set and predates the determinism fix described below — its own
numbers are in its [release notes](https://github.com/colbyw5/phenoforge/releases/tag/v0.1.0),
not here. See `CHANGELOG.md` for the full `v0.1.0` -> `v0.2.0` diff.

## Retrieval method benchmark

| method | coverage | over-inclusion | hierarchical |
|---|---|---|---|
| `bm25` | 0.664 | 0.424 | 0.563 |
| `dense` | 0.808 | 0.357 | **0.702** |
| `hybrid` (0.5/0.5) | 0.734 | 0.321 | 0.668 |

These are the three real, query-based methods — each takes only the cohort's own display name
as input, the same as a real caller would give `search_concepts`. **`dense` alone currently
scores best**, not `hybrid`; see "Known benchmark limitation" below before reading too much into
that ordering.

**Corrected from an earlier `k=25` to `k=10` (this table, 2027-01-01) — `run_benchmark` was
searching deeper than the product ever does.** The agent's `generate` node and the MCP server's
`search_concepts` both default to `k=10`; `run_benchmark` defaulted to `k=25`, silently measuring
a wider search — the same mismatch class already found and fixed once in the decomposition eval,
never checked here until a code review caught it. The effect wasn't cosmetic. At `k=25`:

| method | coverage | over-inclusion | hierarchical |
|---|---|---|---|
| `bm25` | 0.754 | 0.444 | 0.579 |
| `dense` | 0.834 | 0.541 | 0.579 |
| `hybrid` (0.5/0.5) | 0.872 | 0.441 | 0.647 |

At the wider, product-inaccurate depth, `hybrid` looked best; at the depth the product actually
uses, `dense` does, and by a clear margin (0.702 vs 0.668) — over-inclusion drops faster than
coverage does for both `dense` and `hybrid` as the candidate pool narrows to 10, but it drops
*more* for `dense`. `bm25` gets worse across the board at the corrected depth (0.579 → 0.563).
This doesn't mean `hybrid` is a bad default — dense-only loses the exact-string/rare-term/code-
fragment matches BM25 exists for, which this 23-cohort benchmark's free-text cohort-name queries
don't happen to exercise much — but the benchmark's own headline number no longer supports
`hybrid` as the best *measured* method, and this document shouldn't imply otherwise.

`expand_descendants` is a ground-truth-seeded oracle measurement, not a fourth peer method —
see "Known benchmark limitation" immediately below for why it isn't in the table above at all.

### Known benchmark limitation: `expand_descendants` is given the answer

An earlier version of this table included a fourth row, `expand_descendants`, scoring `0.670`
hierarchical — higher than every real method above at either depth. **That score doesn't mean
hierarchy expansion beats dense or hybrid search.** `run_benchmark` seeds `expand_descendants`
from the shortest code in the cohort's own ground truth (`eval/harness.py`'s `_predict`), then
expands that code's hierarchy — unlike `bm25`/`dense`/`hybrid`, which only ever see the cohort's
free-text display name, `expand_descendants` is handed one of the answers directly. It measures
a real but different question: given one already-correct code (as a caller of the
`expand_hierarchy` MCP tool would already have, from a prior curated or generated hit), how much
of the rest of the cohort does pure hierarchy expansion recover? That's useful to know, but it
isn't a text-query retrieval method and was never a fair comparison against the three that are.
Measured, unaffected by the `k` fix above (it doesn't take a `k` parameter): coverage `0.638`,
over-inclusion `0.124`, hierarchical `0.670`.

`dense`/`hybrid`'s numbers above also reflect two earlier fixes, both still in effect: a
determinism fix (explicit tiebreaks added to previously-unordered SQL, so results no longer
silently depended on DB engine row order) and a candidate-pool fix (`hybrid_search`'s
pre-fusion candidate pool used to default to `k` itself rather than `5 * k`, so a concept ranked
just outside `k` in one sub-retriever was invisible to fusion even when pooling would have
surfaced it — found via cohort `775`, fixed by decoupling the default). Both predate, and are
independent of, the `k=25` → `k=10` fix above.

(Earlier, measured against only the original 8 diabetes/kidney cohorts, before the library
broadened to 23: `bm25` 0.535, `dense` 0.586, `hybrid` 0.692, `expand_descendants` 0.697
hierarchical, all at the since-corrected `k=25` depth — kept here only as a historical data
point, not comparable to any number above.)

### Known benchmark limitation: settings were tuned on the same cohorts being reported on

The fusion weight (`dense_weight`, swept in `scripts/sweep_hybrid_weights.py`), the
`hybrid_search` candidate-pool multiplier, and the embedding model (`scripts/compare_encoders.py`,
see `M7` below) were all chosen by measuring against these same 23 cohorts — the identical set
every number in this document reports results on. There is no held-out split. This means every
number above should be read as "best observed on this specific benchmark," not as an estimate of
performance on unseen population descriptions; a setting genuinely overfit to these 23 cohorts'
particular phrasing would look exactly as good here as a setting that generalizes. Disclosed
rather than fixed for this release — holding out a defensible split from 23 cohorts (already a
small benchmark, see below) trades measurement precision for generalization evidence, and that
tradeoff hasn't been made yet.

## What this does and doesn't establish

- **23 cohorts across several disease areas — still not a general benchmark.** Broadening past
  diabetes/kidney measurably moved every method's score (above), which is itself the point: a
  benchmark this size is sensitive to exactly which conditions are in it. It says nothing about
  performance on conditions still absent from the set, rare diseases, or codes with sparse/
  ambiguous natural-language descriptions.
- **Over-inclusion is the dominant error mode, not coverage.** Every method pulls in more codes
  than the curated ground truth (`bm25` worst at the product-matching `k=10` depth: 0.424
  over-inclusion against 0.664 coverage; `dense`/`hybrid` similar, ~0.32-0.36 over-inclusion
  against ~0.73-0.81 coverage) — the system errs toward casting a wide net and relying on human
  review to reject false positives, not toward silently missing codes. Anyone using the
  `generated` tier should expect to reject a meaningful fraction of what it returns, not
  rubber-stamp it.
- **Curated-tier coverage is still narrow by construction.** 23 cohorts out of the library's
  ~1,100 are bundled; any population description outside them falls through entirely to the
  unverified `generated` tier. Separately, SNOMED-to-ICD-10-CM resolution deliberately drops
  concepts whose fan-out exceeds a configurable threshold (`find_high_fanout_snomed_concepts`)
  rather than including everything — a real cohort definition can lose codes this way.
- **No scale or concurrency testing.** Built and measured against one developer's own Athena
  download on one machine. No data on index build time, query latency, or memory at a larger
  vocabulary, or under concurrent MCP clients.
- **English, US ICD-10-CM only.** No other language, no RxNorm/LOINC/other domains.
- **The human-confirmation gate has no audit trail.** `confirm` pauses for review, but nothing
  records who approved what or persists decisions across runs — each CLI invocation starts a
  fresh thread with no memory of past confirmations.
- **Rejections are logged by term, not by code.** `assemble` records a rejected `generated`
  candidate as `UnmappableTerm(term=candidate.term, ...)` — if two candidates for the same term
  get rejected, both log entries are indistinguishable, and nothing in the output says which
  specific `concept_code` was rejected.
- **A code that's both curated-included and separately generated-and-rejected shows up in both
  places at once.** `assemble`'s rejection branch doesn't check whether the same `concept_id`
  already made it into `concepts` via a different (curated) term before logging the rejection —
  so the final `ConceptSet` can include a code and simultaneously list it as rejected, with
  nothing reconciling the two.
- **A cohort with zero resolved ground-truth codes would score a vacuous perfect `1.0` coverage**
  (`set_coverage`'s documented behavior for `n_ground_truth == 0`) — checked directly: none of
  the 23 bundled cohorts are currently affected, but nothing would catch it if a future cohort
  (e.g. one entirely dropped by the fan-out guard) hit this case.

## Decomposition eval

Decomposition has a test case for every bundled cohort (23/23). `scripts/eval_decomposition.py`
(`phenoforge.eval.decomposition`) compares several arms against the same ground truth; which one
answers "does splitting a description into multiple terms actually help" depends on what else
each arm is allowed to do, so this section leads with the one that isolates that question
cleanly rather than an unqualified single number.

**An earlier version of this section reported a net decomposition benefit. That number was
confounded** by `find_curated_definition`'s curated-match shortcut: when a decomposed term
happens to curated-match *that same test case's own cohort*, the decomposed arm gets back that
cohort's ground-truth codes verbatim — a tautological win that measures "did curated
string-matching fire," not whether splitting the query helped. The baseline in that comparison
never got the same shortcut. See CHANGELOG.md.

**Headline — does splitting help, curated access equal on both sides?** `gap_curated_aware =
baseline_curated_aware_hierarchical_score - decomposed_hierarchical_score`, where the baseline
arm also runs the full curated-first/generated-fallback resolution (just on the undecomposed
cohort name, as a single term) instead of a bare `hybrid_search`. This is the fair comparison:
both arms can hit the curated shortcut; the only variable left is whether the query was split.

Mean `gap_curated_aware` across all 23 cohorts: **+0.064** — splitting slightly *hurts* on net.
But the mean is misleading on its own: **19 of 23 cohorts score exactly `0.000`** (`decompose`
extracts the same single term the baseline already had, so both arms do identical work). Only 4
cohorts actually differ:

| cohort | description | `gap_curated_aware` | direction |
|---|---|---|---|
| `40` — Diabetes Mellitus Type 2 or history of diabetes | "patients with type 2 diabetes or a documented history of diabetes" | `-0.687` | splitting scored better, but not a clean win — see below |
| `775` — First Inflammatory Bowel Disease | "adults with a new diagnosis of inflammatory bowel disease" | `+1.000` | splitting **lost** |
| `594` — Depressive disorder | "adult patients with major depressive disorder" | `+0.678` | splitting **lost** |
| `647` — Retinopathy due to diabetes mellitus | "adults with diabetic retinopathy" | `+0.486` | splitting **lost** |

Investigated directly (real decompose calls, real retrieval, not simulated) — none of the three
losses are a bug (empty results, a dropped qualifier, or a malformed term); each is real,
reproducible behavior:

- **`775`**: the decomposed term `"inflammatory bowel disease"` retrieves *zero* Crohn's/UC
  codes in `hybrid_search`'s top 10 — both BM25 and dense rank "Irritable Bowel Syndrome" and
  unrelated inflammatory conditions above the correct codes for this exact phrasing. The fuller
  cohort display name's extra context happens to surface Crohn's disease at rank 7. A genuine
  BM25/dense ranking gap for this term, not something decomposition broke.
- **`594`**: the decomposed term `"major depressive disorder"` — clinically the more precise
  name — top-retrieves `F33.x` codes that aren't actually in cohort `594`'s own curated code list
  (which resolves, via its real SNOMED-to-ICD-10-CM mapping, only to `F32.A`/`F32.8`/`F32.89`/
  `F02.83`), so no curated hit registers and it falls back to a worse `generated`-only score. The
  fuller display name's retrieval ranking happens to surface a cohort-member code instead.
- **`647`**: the decomposed term `"diabetic retinopathy"` is genuinely ambiguous — its best hit
  belongs to two *other* diabetes-type-specific cohorts (`288`, `499`) — so
  `find_curated_definition`'s documented "don't guess between cohorts" rule correctly declines to
  resolve it and falls back to `generated`-only. The fuller cohort name isn't ambiguous. Splitting
  loses the disambiguating specificity the fuller description carried.

The apparent win (`40`) is not actually a decomposition win. The two seed terms are `["type 2
diabetes", "diabetes"]`; `"type 2 diabetes"` curated-matches **cohort `503`** ("Type 2 diabetes
mellitus") — a different, narrower cohort that happens to own that exact code set — not cohort
`40`'s own ground truth. The score only looks good because cohort `503`'s codes happen to
overlap heavily with cohort `40`'s. **Plainly: this benchmark shows no clean decomposition win**
— the one case that moved in decomposition's favor did so via a cross-cohort curated-match
coincidence, not because splitting the query itself produced a better search.

**Secondary — ablation with curated access removed from both sides.** `gap_generated_only =
baseline_hierarchical_score - decomposed_generated_only_hierarchical_score`, where neither arm
ever calls `find_curated_definition`. Mean: **-0.017**. This isolates decomposition from curated
matching entirely, but doesn't reflect what a real curated-aware user experiences — real users do
benefit from curated hits either way, which is exactly what `gap_curated_aware` above accounts
for and this ablation deliberately removes. Reported for completeness, not as the headline.

**Hedged takeaway:** on this 23-cohort sample, decomposition did not produce a clean win anywhere
— its one apparent win was a cross-cohort curated-match coincidence, not evidence that splitting
the query helped — while it hurt on three single-condition cases and was neutral on the other 19.
This is not evidence that splitting helps; if anything it's a reason to be skeptical of
decomposition's net value on single-condition descriptions, and inconclusive on genuinely
multi-condition ones (the only candidate example here doesn't isolate cleanly from the cross-
cohort coincidence above). See the roadmap's "conditional decomposition" item — still worth
testing on better examples, just not demonstrated here.

**Known benchmark limitation — some reference cohorts are narrower than their clinical name
suggests.** Cohort `594` ("Depressive disorder")'s real SNOMED-to-ICD-10-CM mapping excludes
`F33.x` (recurrent major depressive disorder) entirely, resolving only to `F32.A`/`F32.8`/
`F32.89`/`F02.83`. A search that correctly retrieves `F33.x` for a depression query scores as
over-inclusion against this ground truth, when it's arguably still clinically correct. Part of
every method's measured over-inclusion in this document reflects narrow or idiosyncratic
curated ground truth, not necessarily retrieval error — this wasn't separated out, so headline
over-inclusion numbers should be read as "doesn't match this specific curated set," not "is
clinically wrong."

**Retrieval gap — umbrella clinical terms without their own ICD-10-CM code rank poorly.**
"Inflammatory bowel disease" is a real umbrella term that OHDSI's own vocabulary resolves to
disease-specific child codes (`K50.x` Crohn's disease, `K51.x` ulcerative colitis) — it has no
code of its own. `hybrid_search` has no notion of this umbrella/descendant relationship; it can
only rank concept *names*, and "inflammatory bowel disease" the term doesn't lexically or
semantically resolve well to "Crohn's disease" or "ulcerative colitis" by name alone (see
cohort `775` above). See the roadmap item below.

(Checked separately: none of the 23 bundled cohorts currently have a ground-truth code missing
from the loaded vocabulary — `unresolvable_ground_truth` exists for exactly this case but had
never actually been populated until now; see `eval/harness.py`.)

## Encoder benchmark (`M7`)

`scripts/compare_encoders.py` builds a fresh LanceDB index per candidate embedding model
(re-embedding every ICD-10-CM concept name for real — no caching across embedders, since
different models produce different-dimension, incomparable vectors) and scores `dense`/`hybrid`
against the same 23 bundled cohorts, to check whether BioLORD-2023 (the shipped default) is
actually the best choice rather than just the first one tried.

Three candidates: **BioLORD-2023** (current default, symmetric), **SapBERT**
(`cambridgeltl/SapBERT-from-PubMedBERT-fulltext`, symmetric), and **MedCPT**
(`ncbi/MedCPT-Query-Encoder` + `ncbi/MedCPT-Article-Encoder`, asymmetric — a separate query
encoder and article encoder trained specifically for query-to-article retrieval, wired through
`DenseRetriever`'s `query_embed_fn` so the comparison doesn't misrepresent how MedCPT is meant to
be used). SapBERT and MedCPT both require explicit `[CLS]`-token pooling via raw `transformers`
(per their model cards' own reference code) rather than `sentence-transformers`'s default mean
pooling, which would silently not match either model's documented usage.

| embedder | dense coverage | dense over-inclusion | dense hierarchical | hybrid coverage | hybrid over-inclusion | hybrid hierarchical |
|---|---|---|---|---|---|---|
| **biolord** (current default) | 0.828 | 0.541 | 0.577 | 0.873 | 0.436 | **0.654** |
| sapbert | 0.847 | 0.589 | 0.538 | 0.854 | 0.486 | 0.599 |
| medcpt | 0.809 | 0.399 | 0.634 | 0.803 | 0.423 | 0.617 |

**Result: BioLORD stays the default.** Not a close call on the metric that actually matters —
`hybrid` is what every tool surface uses, and BioLORD wins there (0.654 vs. MedCPT's 0.617 and
SapBERT's 0.599).

**This table predates both the `k=25` → `k=10` fix and the determinism fix above** — it hasn't
been rerun since either landed and its numbers shouldn't be compared directly to the retrieval
benchmark table's current numbers (different depth, measured before deterministic tiebreaks
existed). A rerun (~50 min, no API cost) would be needed to bring it current; not done here,
same as when the determinism fix first left this table stale — out of scope for this pass.
Whether BioLORD still wins at `k=10` specifically is untested.

The more interesting finding is the split between dense-only and hybrid: MedCPT is actually the
*best dense-only* retriever of the three by a clear margin (0.634 vs. BioLORD's 0.577), and
meaningfully less over-inclusive standalone (0.399 vs. 0.541) — its purpose-built query/article
asymmetry pays off in isolation. But once fused with BM25 into `hybrid`, BioLORD comes out ahead
again — its errors apparently complement BM25's gaps better than MedCPT's already-tighter
results do, so the fusion has less room to add value for MedCPT. SapBERT is the weakest of the
three on both dense and hybrid here. Worth revisiting if `hybrid`'s fusion weights or RRF
parameters change, since that's the exact mechanism behind the dense-vs-hybrid flip.
