"""Unit tests for GraphRAG query parsing."""

import pytest

from rag.graph.query_parser import parse_graph_query
from rag.graph.triple_extractor import build_plugin_lookup


@pytest.mark.parametrize(
    ("query", "direction"),
    [
        ("Which plugins depend on git?", "incoming"),
        ("If I remove git, which plugins depend on it?", "incoming"),
        ("Before I upgrade git, which plugins require it?", "incoming"),
        ("If I remove the git plugin, what else relies on it?", "incoming"),
        ("I have git. What does it depend on?", "outgoing"),
        ("I have git. What does it need. It keeps failing.", "outgoing"),
        ("Does git depend on it?", "outgoing"),
        ("Does the git plugin really need it?", "outgoing"),
    ],
)
def test_direction_when_it_refers_to_a_plugin(query, direction):
    """Verify "it" as the relation's object makes the earlier plugin the target."""
    plan = parse_graph_query(query, build_plugin_lookup(["git"]))

    assert plan is not None
    assert plan.direction == direction
    known, unknown = plan.source_entity, plan.target_entity
    if direction == "incoming":
        known, unknown = unknown, known
    assert known is not None
    assert known.entity_id == "git"
    assert unknown is None
