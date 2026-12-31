"""Pure result types for the eval harness. No DB dependency.

Gives ``metrics.py`` and ``harness.py`` a shared vocabulary of typed results
without either depending on the other's I/O — ``metrics.py`` stays a pure,
DB-free module that property-based tests can target cheaply.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class CohortEvalResult(BaseModel):
    """Per-cohort scoring result for one retrieval method against curated ground truth.

    :ivar cohort_id: OHDSI Phenotype Library cohort id.
    :ivar cohort_name: Cohort display name — also the query fed to
        retrieval methods that generated ``predicted_codes``.
    :ivar method: Label for the method under test, e.g. ``"bm25"``,
        ``"dense"``, ``"hybrid"``, ``"expand_descendants"``.
    :ivar predicted_codes: ICD-10-CM codes the method produced.
    :ivar ground_truth_codes: ICD-10-CM codes from the curated cohort.
    :ivar coverage: Ground-truth -> predicted direction score, ``[0, 1]`` —
        did the whole curated set get assembled.
    :ivar over_inclusion_penalty: Predicted -> ground-truth direction
        score, ``[0, 1]`` — how much of what was predicted has no good
        match anywhere in the curated set.
    :ivar hierarchical_score: Harmonic mean of ``coverage`` and
        ``1 - over_inclusion_penalty``; a single combined quality number.
    :ivar unresolvable_ground_truth: Curated codes not found in the loaded
        vocabulary (a data-quality escape hatch, not expected to be
        nonempty in normal operation).
    """

    cohort_id: str
    cohort_name: str
    method: str
    predicted_codes: list[str] = Field(default_factory=list)
    ground_truth_codes: list[str] = Field(default_factory=list)
    coverage: float
    over_inclusion_penalty: float
    hierarchical_score: float
    unresolvable_ground_truth: list[str] = Field(default_factory=list)


class DecompositionCaseResult(BaseModel):
    """One test case's scores: retrieval alone vs. decomposition + retrieval.

    Both scores are measured against the same ``cohort_id``'s curated
    ground truth, isolating what the ``decompose`` step costs (or doesn't)
    on top of retrieval quality that's already measured separately by
    :class:`~phenoforge.eval.harness.run_benchmark`.

    :ivar cohort_id: Bundled OHDSI Phenotype Library cohort id used as
        ground truth.
    :ivar cohort_name: Cohort display name.
    :ivar population_description: The free-text input fed to ``decompose``.
    :ivar seed_terms: What ``decompose`` actually extracted.
    :ivar baseline_hierarchical_score: Hybrid search's score using the
        cohort's own display name as the query directly, no curated lookup
        at all — "if decomposition were skipped and curated matching
        didn't exist."
    :ivar baseline_curated_aware_hierarchical_score: Curated-first,
        generated-fallback resolution (the same production path
        ``decomposed_hierarchical_score`` uses) on the *undecomposed*
        cohort name as a single term — "if decomposition specifically were
        skipped, but curated matching still ran." Directly comparable to
        ``decomposed_hierarchical_score`` since both get curated access;
        see ``gap_curated_aware``.
    :ivar decomposed_hierarchical_score: Score from running the real
        ``decompose`` → per-term curated/generated resolution → assemble
        pipeline, starting from ``population_description``. Production-
        faithful — mirrors ``agent/nodes.py``'s real
        ``check_curated``/``generate`` behavior exactly, so its *absolute*
        value answers "what does a real user actually get back." **Not
        apples-to-apples as a gap against ``baseline_hierarchical_score``**:
        a term that curated-matches its own test case's cohort returns that
        cohort's ground-truth codes verbatim, scoring a tautological 1.0
        that measures "did curated string-matching fire," not whether
        splitting the query helped. Use ``gap_curated_aware`` (curated
        access on both sides) to isolate decomposition's effect, or
        ``gap_generated_only`` (curated access on neither side) to isolate
        it the other way.
    :ivar decomposed_generated_only_hierarchical_score: Same decomposition
        pipeline, but every term is resolved via ``hybrid_search`` only —
        the curated-lookup shortcut above is skipped entirely, so this is
        directly comparable to ``baseline_hierarchical_score``. Removes
        curated access from decomposition entirely — doesn't reflect what
        a real curated-aware user experiences, but isolates decomposition
        from curated matching from the other direction than
        ``gap_curated_aware``.
    :ivar gap: ``baseline_hierarchical_score - decomposed_hierarchical_score``.
        Confounded by the curated shortcut — see
        ``decomposed_hierarchical_score``. Kept for continuity with earlier
        reports; prefer ``gap_curated_aware``.
    :ivar gap_curated_aware: ``baseline_curated_aware_hierarchical_score -
        decomposed_hierarchical_score``. Both arms get curated access
        equally; the only difference is whether the query was split into
        multiple terms. This is the cleanest answer to "does splitting the
        query help a real, curated-aware user."
    :ivar gap_generated_only: ``baseline_hierarchical_score -
        decomposed_generated_only_hierarchical_score``, the same comparison
        with curated access removed from both arms instead of equalized.
    """

    cohort_id: str
    cohort_name: str
    population_description: str
    seed_terms: list[str] = Field(default_factory=list)
    baseline_hierarchical_score: float
    baseline_curated_aware_hierarchical_score: float
    decomposed_hierarchical_score: float
    decomposed_generated_only_hierarchical_score: float
    gap: float
    gap_curated_aware: float
    gap_generated_only: float


class DecompositionReport(BaseModel):
    """Aggregate report across every decomposition test case.

    :ivar results: One result per test case.
    :ivar mean_gap: Mean :attr:`DecompositionCaseResult.gap` across cases.
        Confounded by the curated-lookup shortcut — see
        :attr:`DecompositionCaseResult.decomposed_hierarchical_score`.
        Prefer :attr:`mean_gap_curated_aware`.
    :ivar mean_gap_curated_aware: Mean
        :attr:`DecompositionCaseResult.gap_curated_aware` across cases —
        decomposition's effect with curated access equalized on both
        sides. The cleanest "does splitting the query help" number.
    :ivar mean_gap_generated_only: Mean
        :attr:`DecompositionCaseResult.gap_generated_only` across cases —
        the same question with curated access removed from both sides
        instead of equalized.
    """

    results: list[DecompositionCaseResult] = Field(default_factory=list)
    mean_gap: float = 0.0
    mean_gap_curated_aware: float = 0.0
    mean_gap_generated_only: float = 0.0


class BenchmarkReport(BaseModel):
    """Aggregate report across all cohorts and methods.

    :ivar results: Every per-cohort, per-method result.
    :ivar mean_coverage_by_method: Mean :attr:`CohortEvalResult.coverage`,
        grouped by method.
    :ivar mean_over_inclusion_by_method: Mean
        :attr:`CohortEvalResult.over_inclusion_penalty`, grouped by method.
    :ivar mean_hierarchical_score_by_method: Mean
        :attr:`CohortEvalResult.hierarchical_score`, grouped by method.
    """

    results: list[CohortEvalResult] = Field(default_factory=list)
    mean_coverage_by_method: dict[str, float] = Field(default_factory=dict)
    mean_over_inclusion_by_method: dict[str, float] = Field(default_factory=dict)
    mean_hierarchical_score_by_method: dict[str, float] = Field(default_factory=dict)
