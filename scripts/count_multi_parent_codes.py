"""Report-only: how many codes have multiple direct parents, and what that costs the metric.

``eval/metrics.py``'s ``tree_distance`` walks ``ancestor_chain_ids``'s flattened,
index-ordered ancestor list and uses list index as "distance from seed." That's
only correct if every concept has exactly one path to each ancestor. The real
Athena data has concepts with more than one direct ``Is a`` parent (documented
as a known limitation in ``expansion.py``'s docstring, never quantified) —
for those, the flattened list's index position can overstate true graph
distance, because a sibling ancestor at the same real depth gets pushed to a
later index by the concept_id tiebreak.

This script quantifies that, against the real bundled 23-cohort benchmark, by
recomputing every ground-truth/predicted code pair's distance via true BFS
shortest-path over ``Is a`` edges (correctly handling multiple parents) and
comparing the resulting coverage/over-inclusion/hierarchical scores to the
production (index-based) numbers. It does not change ``eval/metrics.py`` or
``eval/harness.py`` — purely diagnostic, intended to be run once and read.
"""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import typer
from pydantic import BaseModel

from phenoforge.engine.curated import load_curated_concept_set
from phenoforge.engine.db import connect
from phenoforge.engine.dense import DenseRetriever
from phenoforge.engine.lookup import lookup_by_code
from phenoforge.engine.retrieval import BM25Retriever
from phenoforge.eval.harness import _DEFAULT_METHODS, _predict, score_cohort
from phenoforge.eval.metrics import (
    distance_weighted_score,
    hierarchical_score,
    over_inclusion_penalty,
    set_coverage,
)

app = typer.Typer(add_completion=False)

#: Matches distance_weighted_score's own default: a true distance at or
#: beyond this never contributes partial credit, so BFS need not go deeper.
_MAX_DISTANCE = 6


class MultiParentReport(BaseModel):
    """Summary of multi-direct-parent codes and their effect on the headline metric.

    :ivar n_codes_checked: Distinct ICD-10-CM codes checked (ground truth +
        predicted across all cohorts/methods, deduplicated).
    :ivar n_multi_parent: How many of those have more than one direct
        ``Is a`` parent.
    :ivar multi_parent_codes: The actual codes, for inspection.
    :ivar mean_hierarchical_score_by_method_index_based: Production numbers
        (index-position distance, i.e. today's actual metric).
    :ivar mean_hierarchical_score_by_method_bfs_based: Same cohorts/methods,
        recomputed with true BFS shortest-path distance instead.
    :ivar max_abs_per_cohort_delta: Largest single per-cohort,
        per-method absolute difference between the two, with its label.
    """

    n_codes_checked: int
    n_multi_parent: int
    multi_parent_codes: list[str]
    mean_hierarchical_score_by_method_index_based: dict[str, float]
    mean_hierarchical_score_by_method_bfs_based: dict[str, float]
    max_abs_per_cohort_delta: tuple[str, float]


def _direct_parent_counts(con: duckdb.DuckDBPyConnection, concept_ids: list[int]) -> dict[int, int]:
    """Count distinct direct ``Is a`` parents per concept id.

    :param con: Open connection to ``vocab.duckdb``.
    :param concept_ids: Concept ids to check.
    :returns: ``concept_id`` -> count of distinct direct parents (0 if none).
    :rtype: dict[int, int]
    """
    if not concept_ids:
        return {}
    rows = con.execute(
        "SELECT concept_id_1, COUNT(DISTINCT concept_id_2) "
        "FROM concept_relationship "
        "WHERE relationship_id = 'Is a' AND concept_id_1 = ANY(?) "
        "GROUP BY concept_id_1",
        [concept_ids],
    ).fetchall()
    return {int(row[0]): int(row[1]) for row in rows}


def _bfs_ancestor_distances(
    con: duckdb.DuckDBPyConnection, seed_concept_id: int, max_depth: int = _MAX_DISTANCE
) -> dict[int, int]:
    """Compute the true shortest-path distance from ``seed_concept_id`` to every ancestor.

    Correctly handles multiple direct parents: a node reached by more than
    one path gets its true minimum distance, via breadth-first search
    rather than any single flattened chain.

    :param con: Open connection to ``vocab.duckdb``.
    :param seed_concept_id: Concept id to search upward from.
    :param max_depth: Stop expanding past this depth — matches
        ``distance_weighted_score``'s own cutoff, beyond which distance
        never contributes partial credit anyway.
    :returns: ``concept_id`` -> shortest distance, self-inclusive at 0.
    :rtype: dict[int, int]
    """
    distances = {seed_concept_id: 0}
    frontier = [seed_concept_id]
    depth = 0
    while frontier and depth < max_depth:
        rows = con.execute(
            "SELECT DISTINCT concept_id_1, concept_id_2 FROM concept_relationship "
            "WHERE relationship_id = 'Is a' AND concept_id_1 = ANY(?)",
            [frontier],
        ).fetchall()
        next_frontier: list[int] = []
        for _child, parent in rows:
            parent = int(parent)
            if parent not in distances:
                distances[parent] = depth + 1
                next_frontier.append(parent)
        frontier = next_frontier
        depth += 1
    return distances


def _true_distance(dist_a: dict[int, int], dist_b: dict[int, int]) -> int | None:
    """Best (lowest) combined distance to any ancestor shared by both distance maps."""
    best: int | None = None
    for node, da in dist_a.items():
        db_ = dist_b.get(node)
        if db_ is not None and (best is None or da + db_ < best):
            best = da + db_
    return best


def _bfs_match_scores(
    bfs_cache: dict[str, dict[int, int]],
    con: duckdb.DuckDBPyConnection,
    from_codes: list[str],
    to_codes: list[str],
) -> list[float]:
    """``harness.match_scores``'s counterpart using true BFS distance, not chain index."""
    if not to_codes:
        return [0.0] * len(from_codes)

    def distances_for(code: str) -> dict[int, int]:
        if code not in bfs_cache:
            concept = lookup_by_code(con, code)
            bfs_cache[code] = (
                _bfs_ancestor_distances(con, concept.concept_id) if concept is not None else {}
            )
        return bfs_cache[code]

    to_dists = [distances_for(code) for code in to_codes]
    scores = []
    for code in from_codes:
        dist_a = distances_for(code)
        best_distance: int | None = None
        for dist_b in to_dists:
            d = _true_distance(dist_a, dist_b)
            if d is not None and (best_distance is None or d < best_distance):
                best_distance = d
        scores.append(distance_weighted_score(best_distance, max_distance=_MAX_DISTANCE))
    return scores


@app.command()
def main(
    db: Path = typer.Option(
        Path("data/vocab.duckdb"), "--db", help="Path to a built vocab.duckdb."
    ),
    library_dir: Path = typer.Option(
        Path("data/phenotype_library"),
        "--library-dir",
        help="Path to fetched OHDSI Phenotype Library cohorts.",
    ),
    index: Path | None = typer.Option(
        None, "--index", help="Path to a built LanceDB index. Omit to skip dense/hybrid."
    ),
    k: int = typer.Option(
        25, "--k", help="Result count per method, matching run_benchmark's default."
    ),
) -> None:
    """Count multi-direct-parent codes across the 23 cohorts and estimate the metric's exposure."""
    manifest = json.loads((library_dir / "manifest.json").read_text())
    cohort_ids = list(manifest)

    con = connect(db)
    try:
        dense = DenseRetriever(con, index_path=index) if index is not None else None
        bm25 = BM25Retriever(con)

        per_cohort: list[tuple[str, str, str, list[str], list[str]]] = []
        all_codes: set[str] = set()
        for cohort_id in cohort_ids:
            cohort_name = manifest.get(cohort_id, cohort_id)
            ground_truth = load_curated_concept_set(con, cohort_id, library_dir)
            ground_truth_codes = [c.concept_code for c in ground_truth.concepts]
            all_codes.update(ground_truth_codes)
            for method in _DEFAULT_METHODS:
                predicted = _predict(con, method, cohort_name, ground_truth_codes, bm25, dense, k)
                if predicted is None:
                    continue
                all_codes.update(predicted)
                per_cohort.append((cohort_id, cohort_name, method, ground_truth_codes, predicted))

        code_to_concept_id = {
            code: c.concept_id for code in all_codes if (c := lookup_by_code(con, code)) is not None
        }
        parent_counts = _direct_parent_counts(con, list(code_to_concept_id.values()))
        multi_parent_codes = sorted(
            code for code, cid in code_to_concept_id.items() if parent_counts.get(cid, 0) > 1
        )

        bfs_cache: dict[str, dict[int, int]] = {}
        index_based_by_method: dict[str, list[float]] = {}
        bfs_based_by_method: dict[str, list[float]] = {}
        max_delta = ("", 0.0)

        for cohort_id, cohort_name, method, ground_truth_codes, predicted_codes in per_cohort:
            index_based = score_cohort(
                con, cohort_id, cohort_name, ground_truth_codes, predicted_codes, method
            )

            coverage_scores = _bfs_match_scores(bfs_cache, con, ground_truth_codes, predicted_codes)
            over_inclusion_scores = _bfs_match_scores(
                bfs_cache, con, predicted_codes, ground_truth_codes
            )
            bfs_coverage = set_coverage(coverage_scores, len(ground_truth_codes))
            bfs_penalty = over_inclusion_penalty(over_inclusion_scores, len(predicted_codes))
            bfs_hierarchical = hierarchical_score(bfs_coverage, bfs_penalty)

            index_based_by_method.setdefault(method, []).append(index_based.hierarchical_score)
            bfs_based_by_method.setdefault(method, []).append(bfs_hierarchical)

            delta = abs(index_based.hierarchical_score - bfs_hierarchical)
            if delta > max_delta[1]:
                max_delta = (f"{cohort_id} ({cohort_name}) / {method}", delta)

        report = MultiParentReport(
            n_codes_checked=len(code_to_concept_id),
            n_multi_parent=len(multi_parent_codes),
            multi_parent_codes=multi_parent_codes,
            mean_hierarchical_score_by_method_index_based={
                m: sum(v) / len(v) for m, v in index_based_by_method.items()
            },
            mean_hierarchical_score_by_method_bfs_based={
                m: sum(v) / len(v) for m, v in bfs_based_by_method.items()
            },
            max_abs_per_cohort_delta=max_delta,
        )
    finally:
        con.close()

    typer.echo(f"Codes checked (ground truth + predicted, deduplicated): {report.n_codes_checked}")
    typer.echo(f"Codes with >1 direct 'Is a' parent: {report.n_multi_parent}")
    if report.multi_parent_codes:
        typer.echo(f"  {', '.join(report.multi_parent_codes)}")
    typer.echo("")
    typer.echo(f"{'method':<20}{'index-based':>14}{'bfs-based':>14}{'delta':>10}")
    for method in sorted(report.mean_hierarchical_score_by_method_index_based):
        idx = report.mean_hierarchical_score_by_method_index_based[method]
        bfs = report.mean_hierarchical_score_by_method_bfs_based.get(method, float("nan"))
        typer.echo(f"{method:<20}{idx:>14.4f}{bfs:>14.4f}{idx - bfs:>+10.4f}")
    typer.echo("")
    typer.echo(
        f"Largest single per-cohort/method delta: {report.max_abs_per_cohort_delta[0]} "
        f"({report.max_abs_per_cohort_delta[1]:+.4f})"
    )


if __name__ == "__main__":
    app()
