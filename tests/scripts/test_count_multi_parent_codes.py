"""Tests for scripts/count_multi_parent_codes.py's distance/parent-count primitives.

The script itself is report-only tooling run once against the real
vocabulary (see its module docstring) — these tests target its two core
functions directly, confirming they're correct on both a single-parent
chain (the bundled mini vocab) and a genuine multi-parent DAG (built
in-process here, since the mini vocab fixture only has a linear chain).
"""

from __future__ import annotations

import duckdb

from scripts.count_multi_parent_codes import _bfs_ancestor_distances, _direct_parent_counts
from tests.scripts.conftest import MiniVocab


def test_direct_parent_counts_on_linear_chain(mini_vocab: MiniVocab) -> None:
    con = duckdb.connect(str(mini_vocab.db_path), read_only=True)
    try:
        counts = _direct_parent_counts(
            con, [mini_vocab.e11_id, mini_vocab.e11_2_id, mini_vocab.e11_21_id]
        )
    finally:
        con.close()

    # E11 is the root (no "Is a" edge out of it); E11.2 and E11.21 each have
    # exactly one direct parent in this linear chain.
    assert counts.get(mini_vocab.e11_id, 0) == 0
    assert counts[mini_vocab.e11_2_id] == 1
    assert counts[mini_vocab.e11_21_id] == 1


def test_bfs_ancestor_distances_on_linear_chain(mini_vocab: MiniVocab) -> None:
    con = duckdb.connect(str(mini_vocab.db_path), read_only=True)
    try:
        distances = _bfs_ancestor_distances(con, mini_vocab.e11_21_id)
    finally:
        con.close()

    assert distances == {
        mini_vocab.e11_21_id: 0,
        mini_vocab.e11_2_id: 1,
        mini_vocab.e11_id: 2,
    }


def test_bfs_ancestor_distances_takes_shortest_path_with_multiple_parents() -> None:
    """A concept with two direct parents at different distances from a common
    grandparent must report the *shorter* path, not whichever parent a
    flattened, order-dependent traversal happened to visit first — this is
    exactly the index-position bug ``ancestor_chain_ids``/``tree_distance``
    are exposed to (see count_multi_parent_codes.py's module docstring)."""
    con = duckdb.connect(":memory:")
    try:
        con.execute(
            "CREATE TABLE concept_relationship "
            "(concept_id_1 BIGINT, concept_id_2 BIGINT, relationship_id VARCHAR)"
        )
        # child(1) -> near_parent(2) -> root(4)   [length 2]
        # child(1) -> far_parent(3) -> mid(5) -> root(4)   [length 3, a longer alternate path]
        con.executemany(
            "INSERT INTO concept_relationship VALUES (?, ?, 'Is a')",
            [
                (1, 2),
                (2, 4),
                (1, 3),
                (3, 5),
                (5, 4),
            ],
        )
        distances = _bfs_ancestor_distances(con, 1)
        parent_counts = _direct_parent_counts(con, [1])
    finally:
        con.close()

    # BFS must find root via the length-2 path (through node 2), not the
    # length-3 one (through 3 -> 5) — the whole point of true shortest-path
    # search over a DAG with multiple parents.
    assert distances[4] == 2
    assert distances == {1: 0, 2: 1, 3: 1, 4: 2, 5: 2}
    assert parent_counts[1] == 2  # concept 1 has two distinct direct parents: 2 and 3
