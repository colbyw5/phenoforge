"""Evaluate the agent's ``decompose`` step, isolated from retrieval quality.

``run_benchmark`` (``harness.py``) measures retrieval given an already-correct
search term. Nothing measures the step before that: given a free-text
population description, does ``decompose`` (a real Claude call) extract the
right seed terms? Before this module, that had been exercised exactly once,
by hand, in ``notebooks/agent_walkthrough.ipynb``.

Scoring term strings directly would need a new, somewhat arbitrary
similarity metric and a hand-labeled "correct terms" dataset — and would
measure something beside the point, since nobody cares about the terms
themselves, only the codes that come out the other end. Instead, this
reuses the bundled cohorts' existing ground truth and ``score_cohort``
unchanged: for each test case, compare "hybrid search using the cohort's
own name directly" (decomposition skipped entirely) against "the real
decompose step, then per-term curated/generated resolution" (mirroring
``agent/nodes.py``'s ``check_curated``/``generate``, minus the human
confirmation gate — this measures decomposition and retrieval together,
not human review). The gap between those two scores, against the *same*
ground truth, is what decomposition costs — or saves, if splitting a
description into multiple terms does better than one query.

**The curated-lookup comparison above is not apples-to-apples for isolating
decomposition, and this module reports two more alongside it, each
answering a different question:**

- ``decomposed_hierarchical_score`` (curated-first, generated-fallback per
  decomposed term) is the production-faithful number — it mirrors
  ``agent/nodes.py``'s real ``check_curated``/``generate`` behavior exactly,
  so its *absolute* value answers "what does a real user typing this
  description actually get back." A curated hit here is the system working
  as designed, not a measurement artifact.
- It is, however, a bad ingredient for a *gap* against
  ``baseline_hierarchical_score`` (plain ``hybrid_search`` on the raw
  cohort name, no curated lookup at all): when a decomposed term
  curated-matches its own cohort, the "decomposed" codes become that
  cohort's own ground-truth codes verbatim, scoring a tautological 1.0 —
  that gap mixes "decomposition helped" with "curated matching exists",
  and the baseline never gets a chance at the latter.
- :func:`_resolve_terms_generated_only` (``hybrid_search`` only, no
  curated lookup, for both the decomposed terms and — via
  ``baseline_hierarchical_score`` itself — the undecomposed query) removes
  curated access from *both* sides, giving a gap that isolates
  decomposition from curated matching entirely — but at the cost of no
  longer reflecting what a real curated-aware user actually experiences.
- ``baseline_curated_aware_hierarchical_score`` (curated-first,
  generated-fallback on the *undecomposed* cohort name as a single term —
  i.e. the same production path as the decomposed arm, just skipping
  ``decompose``) gives both arms curated access equally. ``gap_curated_aware
  = baseline_curated_aware_hierarchical_score -
  decomposed_hierarchical_score`` is the cleanest answer to "does
  splitting the query into multiple terms help, given a real user who
  benefits from curated matching either way" — the comparison this module
  exists to make.
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
from pydantic import BaseModel

from phenoforge.agent.nodes import DecomposeFn
from phenoforge.engine.curated import find_curated_definition, load_curated_concept_set
from phenoforge.engine.dense import DenseRetriever
from phenoforge.engine.hybrid import hybrid_search
from phenoforge.engine.models import ConceptWithProvenance
from phenoforge.engine.retrieval import BM25Retriever
from phenoforge.eval.harness import score_cohort
from phenoforge.eval.models import DecompositionCaseResult, DecompositionReport


class DecompositionTestCase(BaseModel):
    """A free-text population description mapped to the cohort it should resolve to.

    :ivar population_description: Phrased like a real study population
        description, not copied from the cohort's own bundled display
        name — otherwise decomposition would be trivially unnecessary to
        get right.
    :ivar cohort_id: Bundled OHDSI Phenotype Library cohort id this
        description should resolve to; its curated concept set is ground
        truth.
    :ivar source: Where the phrasing pattern came from, for traceability —
        not used by scoring, just documentation.
    """

    population_description: str
    cohort_id: str
    source: str


#: Phrasing patterns drawn from real ClinicalTrials.gov study titles and
#: inclusion-criteria language for each bundled cohort's condition — not the
#: cohort's own bundled display name, and not invented from scratch, so
#: these test decomposition against how population descriptions are
#: actually phrased in practice, not against this project's own wording
#: conventions.
DEFAULT_TEST_CASES: list[DecompositionTestCase] = [
    DecompositionTestCase(
        population_description="adults with type 2 diabetes mellitus",
        cohort_id="503",
        source='ClinicalTrials.gov NCT03985293, "...in Adults With Type 2 Diabetes Mellitus"',
    ),
    DecompositionTestCase(
        population_description=(
            "patients with type 2 diabetes or a documented history of diabetes"
        ),
        cohort_id="40",
        source=(
            "common trial inclusion phrasing combining current diagnosis with history of diabetes"
        ),
    ),
    DecompositionTestCase(
        population_description=(
            "type 2 diabetes mellitus confirmed by diagnosis, treatment, or laboratory testing"
        ),
        cohort_id="288",
        source=(
            "phrasing pattern from diagnosis/treatment/lab-indexed diabetes ascertainment "
            "algorithms"
        ),
    ),
    DecompositionTestCase(
        population_description="adult patients with type 1 diabetes mellitus",
        cohort_id="499",
        source='ClinicalTrials.gov NCT01421147, "A Study in Adults With Type 1 Diabetes"',
    ),
    DecompositionTestCase(
        population_description=(
            "patients presenting to the emergency department with diabetic ketoacidosis"
        ),
        cohort_id="611",
        source="common DKA trial inclusion phrasing (ED presentation with primary DKA diagnosis)",
    ),
    DecompositionTestCase(
        population_description="pregnant women diagnosed with gestational diabetes mellitus",
        cohort_id="619",
        source="common GDM trial inclusion phrasing, e.g. ClinicalTrials.gov NCT02244814",
    ),
    DecompositionTestCase(
        population_description="adults with diabetic retinopathy",
        cohort_id="647",
        source="common diabetic-retinopathy trial inclusion phrasing",
    ),
    DecompositionTestCase(
        population_description="patients with chronic kidney disease",
        cohort_id="687",
        source="common CKD trial inclusion phrasing framed around a CKD diagnosis",
    ),
    DecompositionTestCase(
        population_description="adult patients hospitalized with acute myocardial infarction",
        cohort_id="510",
        source=(
            "common AMI trial phrasing (diagnosis of acute MI, hospitalized within 48h of onset)"
        ),
    ),
    DecompositionTestCase(
        population_description="adults diagnosed with atrial fibrillation",
        cohort_id="513",
        source="common AF trial inclusion phrasing, e.g. ClinicalTrials.gov NCT04357288",
    ),
    DecompositionTestCase(
        population_description="adult patients with a diagnosis of heart failure",
        cohort_id="519",
        source="common heart failure trial inclusion phrasing",
    ),
    DecompositionTestCase(
        population_description="adults hospitalized with community-acquired pneumonia",
        cohort_id="507",
        source="common CAP trial inclusion phrasing (radiographic infiltrate plus symptoms)",
    ),
    DecompositionTestCase(
        population_description="adults with a physician's diagnosis of asthma",
        cohort_id="521",
        source="common asthma trial inclusion phrasing",
    ),
    DecompositionTestCase(
        population_description="adult patients with major depressive disorder",
        cohort_id="594",
        source=(
            'ClinicalTrials.gov NCT00795821, "A Study in Adult Patients With Major '
            'Depressive Disorder"'
        ),
    ),
    DecompositionTestCase(
        population_description="adults with generalized anxiety disorder",
        cohort_id="602",
        source="common GAD trial inclusion phrasing, e.g. ClinicalTrials.gov NCT03829241",
    ),
    DecompositionTestCase(
        population_description="adult patients with a diagnosis of rheumatoid arthritis",
        cohort_id="457",
        source="common RA trial inclusion phrasing (ACR/EULAR 2010 classification criteria)",
    ),
    DecompositionTestCase(
        population_description="adults with a diagnosis of epilepsy",
        cohort_id="549",
        source="common epilepsy trial inclusion phrasing",
    ),
    DecompositionTestCase(
        population_description="adults with a history of migraine",
        cohort_id="524",
        source="common migraine trial inclusion phrasing (ICHD-3 diagnostic criteria)",
    ),
    DecompositionTestCase(
        population_description=(
            "adult patients presenting to the emergency department with suspected sepsis"
        ),
        cohort_id="463",
        source="common sepsis trial inclusion phrasing (ED presentation, suspected infection)",
    ),
    DecompositionTestCase(
        population_description="adults with a new diagnosis of inflammatory bowel disease",
        cohort_id="775",
        source="common IBD trial inclusion phrasing (Crohn's disease or ulcerative colitis)",
    ),
    DecompositionTestCase(
        population_description="adult patients with a diagnosis of liver cirrhosis",
        cohort_id="626",
        source="common cirrhosis trial inclusion phrasing",
    ),
    DecompositionTestCase(
        population_description="adults with a diagnosis of hyperlipidemia",
        cohort_id="558",
        source="common hyperlipidemia/dyslipidemia trial inclusion phrasing",
    ),
    DecompositionTestCase(
        population_description="adults with obesity",
        cohort_id="563",
        source="common obesity trial inclusion phrasing (BMI-based eligibility)",
    ),
]


def _resolve_terms(
    con: duckdb.DuckDBPyConnection,
    terms: list[str],
    library_dir: Path,
    bm25: BM25Retriever,
    dense: DenseRetriever | None,
    fanout_threshold: int,
    k: int,
) -> list[str]:
    """Resolve each seed term via curated-first, generated-fallback — no confirmation gate.

    Mirrors ``agent/nodes.py``'s ``check_curated``/``generate`` logic
    without the ``confirm`` interrupt: this evaluates decomposition and
    retrieval together, auto-including every generated candidate, since
    there is no human in an eval loop.

    Not apples-to-apples with a baseline that never calls
    :func:`~phenoforge.engine.curated.find_curated_definition` — a term
    that curated-matches *this test case's own cohort* returns that
    cohort's ground-truth codes verbatim, scoring 1.0 regardless of
    decomposition quality. See :func:`_resolve_terms_generated_only` for
    the clean comparison.

    :returns: Deduplicated ICD-10-CM codes across every term, in
        first-seen order.
    :rtype: list[str]
    """
    codes: list[str] = []
    seen_ids: set[int] = set()

    def _extend(concepts: list[ConceptWithProvenance]) -> None:
        for concept in concepts:
            if concept.concept_id not in seen_ids:
                codes.append(concept.concept_code)
                seen_ids.add(concept.concept_id)

    for term in terms:
        curated = find_curated_definition(
            con, term, library_dir, bm25, dense, fanout_threshold=fanout_threshold, k=k
        )
        if curated.concepts:
            _extend(curated.concepts)
            continue
        generated, _ = hybrid_search(bm25, dense, term, k=k)
        _extend(generated)

    return codes


def _resolve_terms_generated_only(
    con: duckdb.DuckDBPyConnection,
    terms: list[str],
    bm25: BM25Retriever,
    dense: DenseRetriever | None,
    k: int,
) -> list[str]:
    """Resolve each seed term via ``hybrid_search`` only — no curated lookup at all.

    Unlike :func:`_resolve_terms`, this never calls
    :func:`~phenoforge.engine.curated.find_curated_definition`, so it has
    no access to this test case's own cohort ground truth and is directly
    comparable to the baseline (also plain ``hybrid_search``). Isolates
    what decomposition itself is worth, independent of the curated-match
    shortcut — see :mod:`phenoforge.eval.decomposition`'s module docstring.

    :returns: Deduplicated ICD-10-CM codes across every term, in
        first-seen order.
    :rtype: list[str]
    """
    codes: list[str] = []
    seen_ids: set[int] = set()
    for term in terms:
        generated, _ = hybrid_search(bm25, dense, term, k=k)
        for concept in generated:
            if concept.concept_id not in seen_ids:
                codes.append(concept.concept_code)
                seen_ids.add(concept.concept_id)
    return codes


def score_decomposition(
    con: duckdb.DuckDBPyConnection,
    library_dir: Path,
    decompose_fn: DecomposeFn,
    dense: DenseRetriever | None = None,
    k: int = 10,
    fanout_threshold: int = 100,
    test_cases: list[DecompositionTestCase] | None = None,
) -> DecompositionReport:
    """Score ``decompose_fn`` against each test case's bundled cohort ground truth.

    :param con: Open connection to ``vocab.duckdb``.
    :param library_dir: Directory of fetched OHDSI Phenotype Library cohorts.
    :param decompose_fn: Decomposition function under test — pass
        :func:`~phenoforge.agent.nodes.default_decomposer`'s result for a
        real Claude call, or a fake for testing.
    :param dense: Pre-built dense retriever, or ``None`` to degrade to
        BM25-only, matching ``search_concepts``'s existing fallback.
    :param k: Result count passed to each retrieval call. Defaults to ``10``
        to match ``agent/nodes.py``'s ``check_curated``/``generate`` and
        ``engine/hybrid.hybrid_search``'s own defaults — this function's
        whole premise is comparing against what the real pipeline does, so
        its depth has to match that pipeline's, not an arbitrary wider
        value (a mismatch here previously existed: this defaulted to 25
        while production defaults to 10, silently measuring a more
        generous search than what actually ships).
    :param fanout_threshold: Passed through to curated ground-truth loading
        and curated resolution.
    :param test_cases: Cases to run; defaults to :data:`DEFAULT_TEST_CASES`.
    :returns: Per-case scores and the mean gap.
    :rtype: DecompositionReport
    """
    cases = test_cases if test_cases is not None else DEFAULT_TEST_CASES
    manifest = json.loads((library_dir / "manifest.json").read_text())
    bm25 = BM25Retriever(con)

    results: list[DecompositionCaseResult] = []
    for case in cases:
        cohort_name = manifest.get(case.cohort_id, case.cohort_id)
        ground_truth = load_curated_concept_set(
            con, case.cohort_id, library_dir, fanout_threshold=fanout_threshold
        )
        ground_truth_codes = [c.concept_code for c in ground_truth.concepts]

        baseline_results, _ = hybrid_search(bm25, dense, cohort_name, k=k)
        baseline_codes = [c.concept_code for c in baseline_results]
        baseline_score = score_cohort(
            con, case.cohort_id, cohort_name, ground_truth_codes, baseline_codes, "baseline"
        ).hierarchical_score

        baseline_curated_aware_codes = _resolve_terms(
            con, [cohort_name], library_dir, bm25, dense, fanout_threshold, k
        )
        baseline_curated_aware_score = score_cohort(
            con,
            case.cohort_id,
            cohort_name,
            ground_truth_codes,
            baseline_curated_aware_codes,
            "baseline_curated_aware",
        ).hierarchical_score

        seed_terms = decompose_fn(case.population_description)
        decomposed_codes = _resolve_terms(
            con, seed_terms, library_dir, bm25, dense, fanout_threshold, k
        )
        decomposed_score = score_cohort(
            con, case.cohort_id, cohort_name, ground_truth_codes, decomposed_codes, "decomposed"
        ).hierarchical_score

        generated_only_codes = _resolve_terms_generated_only(con, seed_terms, bm25, dense, k)
        generated_only_score = score_cohort(
            con,
            case.cohort_id,
            cohort_name,
            ground_truth_codes,
            generated_only_codes,
            "decomposed_generated_only",
        ).hierarchical_score

        results.append(
            DecompositionCaseResult(
                cohort_id=case.cohort_id,
                cohort_name=cohort_name,
                population_description=case.population_description,
                seed_terms=seed_terms,
                baseline_hierarchical_score=baseline_score,
                baseline_curated_aware_hierarchical_score=baseline_curated_aware_score,
                decomposed_hierarchical_score=decomposed_score,
                decomposed_generated_only_hierarchical_score=generated_only_score,
                gap=baseline_score - decomposed_score,
                gap_curated_aware=baseline_curated_aware_score - decomposed_score,
                gap_generated_only=baseline_score - generated_only_score,
            )
        )

    mean_gap = sum(r.gap for r in results) / len(results) if results else 0.0
    mean_gap_curated_aware = (
        sum(r.gap_curated_aware for r in results) / len(results) if results else 0.0
    )
    mean_gap_generated_only = (
        sum(r.gap_generated_only for r in results) / len(results) if results else 0.0
    )
    return DecompositionReport(
        results=results,
        mean_gap=mean_gap,
        mean_gap_curated_aware=mean_gap_curated_aware,
        mean_gap_generated_only=mean_gap_generated_only,
    )
