"""Unit tests for GraphRAG retrieval and context formatting."""

import networkx as nx
import pytest

from rag.graph.graph_retriever import retrieve_graph_relations
from rag.graph.hybrid_context import (
    MAX_GRAPH_CONTEXT_RELATIONS,
    build_chunk_lookup,
    format_graph_retrieval_result,
)
from rag.graph.models import GraphRetrievalResult
from rag.graph.query_parser import (
    detect_graph_relation_types,
    normalize_graph_query,
    parse_graph_query,
    resolve_query_entities,
)
from rag.graph.schema import GraphEntityType, GraphRelationType
from rag.graph.triple_extractor import build_plugin_lookup


PLUGIN_IDS = ("blueocean", "git", "workflow", "legacy-plugin")
PLUGIN_LOOKUP = build_plugin_lookup(PLUGIN_IDS)
TEST_EDGES = (
    (
        "blueocean",
        "git",
        GraphRelationType.DEPENDS_ON.value,
        "chunk-blue-git",
        "Blue Ocean depends on Git.",
    ),
    (
        "workflow",
        "git",
        GraphRelationType.OPTIONAL_DEPENDS_ON.value,
        "chunk-workflow-git",
        "Workflow optionally depends on Git.",
    ),
    (
        "blueocean",
        "legacy-plugin",
        GraphRelationType.CONFLICTS_WITH.value,
        "chunk-blue-legacy",
        "Blue Ocean conflicts with Legacy Plugin.",
    ),
)


def build_test_graph() -> nx.MultiDiGraph:
    """Build a small plugin relation graph for retriever tests."""
    graph = nx.MultiDiGraph()
    graph.add_nodes_from(
        (
            plugin_id,
            {"name": plugin_id, "entity_type": GraphEntityType.PLUGIN.value},
        )
        for plugin_id in PLUGIN_IDS
    )

    for source, target, relation, chunk_id, evidence in TEST_EDGES:
        graph.add_edge(
            source,
            target,
            relation=relation,
            source_chunk_id=chunk_id,
            source_title=source,
            source_data_source="jenkins_plugins_documentation",
            evidence=evidence,
    )
    return graph


def test_detect_graph_relation_types_without_direction():
    """Verify relation-family detection remains independent of plan building."""
    dependency_query = "Which plugins depend on Git Plugin?"
    conflict_query = "Which plugins conflict with Legacy Plugin?"

    assert detect_graph_relation_types(dependency_query) == (
        "DEPENDS_ON",
        "OPTIONAL_DEPENDS_ON",
    )
    assert detect_graph_relation_types(conflict_query) == ("CONFLICTS_WITH",)


def test_normalize_graph_query_wording():
    """Verify graph-query formatting is normalized without changing meaning."""
    assert normalize_graph_query(
        "  Which  PLUG-INS are dependent upon Credentials?!  "
    ) == "which plugins are dependent upon credentials"
    assert normalize_graph_query(
        "What are Git\u2019s dependencies?"
    ) == "what are git's dependencies"
    assert normalize_graph_query(
        "Which plugins rely upon Credentials?"
    ) == "which plugins rely upon credentials"
    assert normalize_graph_query(
        "Does Git-Client depend upon Credentials?"
    ) == "does git-client depend upon credentials"


def test_parse_graph_query_resolves_alias_entity():
    """Verify human plugin names resolve to canonical graph node IDs."""
    plan = parse_graph_query(
        "What does Blue Ocean depend on?",
        PLUGIN_LOOKUP,
    )
    assert plan.source_entity.entity_id == "blueocean"
    assert plan.direction == "outgoing"
    assert plan.matched_rule == "dependency_by_position"


def test_parse_graph_query_keeps_multi_entity_roles_unassigned():
    """Verify pairwise entities are assigned directly by their positions."""
    plan = parse_graph_query(
        "Does Blue Ocean depend on Git?",
        PLUGIN_LOOKUP,
    )

    assert plan.direction == "pairwise"
    assert plan.source_entity.entity_id == "blueocean"
    assert plan.target_entity.entity_id == "git"


@pytest.mark.parametrize(
    "query",
    [
        "Which plugins don't depend on Git?",
        "Which plugin doesn't require Git?",
        "Which plugins don\u2019t depend on Git?",
        "Which plugins cannot depend on Git?",
    ],
)
def test_parse_graph_query_abstains_on_negated_query(query):
    """Verify contractions and "cannot" are treated as negation."""
    assert parse_graph_query(query, PLUGIN_LOOKUP) is None


@pytest.mark.parametrize(
    "query",
    [
        "I need help with the Git plugin",
        "Do I need the Git plugin to send notifications?",
        "What do you require to configure Blue Ocean?",
        "We need to update the Git plugin",
        "I really need help with the Git plugin",
        "Do I really need the Git plugin to send notifications?",
        "What do you actually require to configure Blue Ocean?",
        "I will need the Git plugin",
        "You might need the Git plugin",
        "I'll need the Git plugin",
    ],
)
def test_parse_graph_query_abstains_when_person_is_the_subject(query):
    """Verify "I need" style wording is not read as a plugin dependency."""
    assert parse_graph_query(query, PLUGIN_LOOKUP) is None


def test_parse_graph_query_finds_later_relation_after_person_subject():
    """Verify a real relation later in the query is still parsed."""
    plan = parse_graph_query(
        "I need to know if Blue Ocean depends on Git",
        PLUGIN_LOOKUP,
    )

    assert plan.direction == "pairwise"
    assert plan.source_entity.entity_id == "blueocean"
    assert plan.target_entity.entity_id == "git"


def test_parse_graph_query_keeps_need_with_plugin_subject():
    """Verify "need" still parses when a plugin is the subject."""
    plan = parse_graph_query("Does Blue Ocean need Git?", PLUGIN_LOOKUP)

    assert plan.direction == "pairwise"
    assert plan.target_entity.entity_id == "git"


def test_parse_graph_query_finds_later_relation_after_adverb_and_person():
    """Verify "I really need" does not hide a later real relation."""
    plan = parse_graph_query(
        "I really need to know if Blue Ocean depends on Git",
        PLUGIN_LOOKUP,
    )

    assert plan.direction == "pairwise"
    assert plan.source_entity.entity_id == "blueocean"
    assert plan.target_entity.entity_id == "git"


def test_parse_graph_query_keeps_need_after_adverb_with_plugin_subject():
    """Verify an adverb before "need" still parses with a plugin subject."""
    plan = parse_graph_query("Does Blue Ocean really need Git?", PLUGIN_LOOKUP)

    assert plan.direction == "pairwise"
    assert plan.source_entity.entity_id == "blueocean"
    assert plan.target_entity.entity_id == "git"


def test_parse_graph_query_keeps_positive_dependency_query():
    """Verify a non-negated incoming dependency query still parses."""
    plan = parse_graph_query("Which plugins depend on Git?", PLUGIN_LOOKUP)

    assert plan.direction == "incoming"
    assert plan.target_entity.entity_id == "git"


def test_resolve_query_entities_preserves_multiple_plugin_spans():
    """Verify all known plugins are resolved with positions in the raw query."""
    query = "Can CloverPHP be installed with Clover?"
    plugin_lookup = build_plugin_lookup(("cloverphp", "clover"))

    entities = resolve_query_entities(query, plugin_lookup)

    assert [entity.entity.entity_id for entity in entities] == [
        "cloverphp",
        "clover",
    ]
    assert [query[entity.start : entity.end] for entity in entities] == [
        "CloverPHP",
        "Clover",
    ]
    assert all(entity.start < entity.end for entity in entities)


def test_retrieve_graph_relations_handles_dependency_directions():
    """Verify outgoing and incoming dependency traversal."""
    graph = build_test_graph()
    outgoing = retrieve_graph_relations(
        "What does Blue Ocean depend on?",
        PLUGIN_LOOKUP,
        graph,
    )
    incoming = retrieve_graph_relations(
        "Which plugins depend on Git Plugin?",
        PLUGIN_LOOKUP,
        graph,
    )
    assert [relation.target.entity_id for relation in outgoing.relations] == ["git"]
    assert sorted(relation.source.entity_id for relation in incoming.relations) == [
        "blueocean",
        "workflow",
    ]


def test_retrieve_graph_relations_always_returns_list_context():
    """Return graph relations regardless of wording that implies an answer shape."""
    graph = build_test_graph()

    list_result = retrieve_graph_relations(
        "Which plugins depend on Git Plugin?",
        PLUGIN_LOOKUP,
        graph,
    )
    boolean_result = retrieve_graph_relations(
        "Does Blue Ocean depend on Git?",
        PLUGIN_LOOKUP,
        graph,
    )
    count_result = retrieve_graph_relations(
        "How many plugins depend on Git Plugin?",
        PLUGIN_LOOKUP,
        graph,
    )

    assert sorted(relation.source.entity_id for relation in list_result.relations) == [
        "blueocean",
        "workflow",
    ]
    assert [
        (relation.source.entity_id, relation.target.entity_id)
        for relation in boolean_result.relations
    ] == [("blueocean", "git")]
    assert sorted(relation.source.entity_id for relation in count_result.relations) == [
        "blueocean",
        "workflow",
    ]


def test_retrieve_graph_relations_handles_conflicts_and_fallback():
    """Verify conflict traversal works and normal how-to queries do not activate."""
    graph = build_test_graph()
    conflict = retrieve_graph_relations(
        "Does Blue Ocean conflict with Legacy Plugin?",
        PLUGIN_LOOKUP,
        graph,
    )
    assert conflict.relations[0].source.entity_id == "blueocean"
    assert conflict.relations[0].target.entity_id == "legacy-plugin"
    assert retrieve_graph_relations(
        "How do I configure Blue Ocean?",
        PLUGIN_LOOKUP,
        graph,
    ) is None


def test_retrieve_graph_relations_honors_pairwise_order():
    """Return only the ordered dependency edge requested by a pairwise plan."""
    graph = build_test_graph()
    graph.add_edge(
        "git",
        "blueocean",
        relation=GraphRelationType.DEPENDS_ON.value,
        source_chunk_id="chunk-git-blue",
        source_title="Git",
        source_data_source="jenkins_plugins_documentation",
        evidence="Git depends on Blue Ocean.",
    )

    result = retrieve_graph_relations(
        "Does Blue Ocean depend on Git?",
        PLUGIN_LOOKUP,
        graph,
    )

    assert [(item.source.entity_id, item.target.entity_id) for item in result.relations] == [
        ("blueocean", "git")
    ]


def add_test_dependency(graph, source, target, *, optional=False):
    """Add one directed edge with a distinct evidence ID."""
    relation = GraphRelationType.OPTIONAL_DEPENDS_ON if optional else GraphRelationType.DEPENDS_ON
    graph.add_edge(
        source,
        target,
        relation=relation.value,
        source_chunk_id=f"{source}-{target}",
        source_title=source,
        source_data_source="jenkins_plugins_documentation",
        evidence=f"{source} depends on {target}.",
    )


@pytest.mark.parametrize("modifier", ["indirectly", "transitively"])
def test_pairwise_query_includes_only_paths_to_the_requested_plugin(modifier):
    """Ignore dead ends, unrelated edges and paths through conflicts."""
    graph = build_test_graph()
    add_test_dependency(graph, "git", "workflow")
    add_test_dependency(graph, "git", "unrelated")
    add_test_dependency(graph, "blueocean", "dead-end")
    add_test_dependency(graph, "legacy-plugin", "workflow")

    result = retrieve_graph_relations(
        f"Does Blue Ocean {modifier} depend on Workflow?", PLUGIN_LOOKUP, graph
    )

    assert result.traversal_depth == 2
    assert [item.evidence.source_chunk_id for item in result.relations] == [
        "chunk-blue-git", "git-workflow",
    ]
    context = format_graph_retrieval_result(result)
    assert "blueocean DEPENDS_ON git." in context
    assert "git DEPENDS_ON workflow." in context


def test_pairwise_paths_precede_duplicate_evidence_in_limited_context():
    """Fit both complete paths before additional sources for the first edge."""
    graph = build_test_graph()
    first = graph["blueocean"]["git"][0]
    graph.add_edge("blueocean", "git", **first)
    for index in range(MAX_GRAPH_CONTEXT_RELATIONS):
        graph.add_edge("blueocean", "git", **{**first, "source_chunk_id": f"extra-{index}"})
    add_test_dependency(graph, "git", "workflow")
    add_test_dependency(graph, "blueocean", "other")
    add_test_dependency(graph, "other", "workflow")
    add_test_dependency(graph, "blueocean", "workflow")

    result = retrieve_graph_relations(
        "Does Blue Ocean indirectly depend on Workflow?", PLUGIN_LOOKUP, graph
    )

    assert len(result.relations) == 5 + MAX_GRAPH_CONTEXT_RELATIONS
    assert [item.evidence.source_chunk_id for item in result.relations[:5]] == [
        "chunk-blue-git", "git-workflow", "blueocean-other", "other-workflow", "blueocean-workflow",
    ]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Does Blue Ocean indirectly depend on Workflow?", ["chunk-blue-git", "git-workflow"]),
        ("Does Blue Ocean indirectly require Workflow?", []),
        ("Does Blue Ocean optionally depend on Workflow indirectly?", []),
        ("Does Blue Ocean depend on Workflow?", []),
        ("Does Workflow indirectly depend on Blue Ocean?", []),
        ("Does Blue Ocean indirectly conflict with Workflow?", []),
        ("Does Git indirectly depend on Git?", []),
    ],
)
def test_pairwise_dependency_filters_apply_to_both_hops(query, expected):
    """A required edge followed by an optional edge only matches a general query."""
    graph = build_test_graph()
    add_test_dependency(graph, "git", "workflow", optional=True)

    result = retrieve_graph_relations(query, PLUGIN_LOOKUP, graph)

    assert [item.evidence.source_chunk_id for item in result.relations] == expected


def test_retrieve_graph_relations_honors_depth_and_relation_filter():
    """Apply multi-hop depth and required-versus-optional edge filters."""
    indirect_graph = build_test_graph()
    indirect_graph.add_edge(
        "git",
        "workflow",
        relation=GraphRelationType.DEPENDS_ON.value,
        source_chunk_id="chunk-git-workflow",
        source_title="Git",
        source_data_source="jenkins_plugins_documentation",
        evidence="Git depends on Workflow.",
    )
    required_graph = build_test_graph()
    required_graph.add_edge(
        "blueocean",
        "workflow",
        relation=GraphRelationType.OPTIONAL_DEPENDS_ON.value,
        source_chunk_id="chunk-blue-workflow",
        source_title="Blue Ocean",
        source_data_source="jenkins_plugins_documentation",
        evidence="Blue Ocean optionally depends on Workflow.",
    )

    indirect = retrieve_graph_relations(
        "What does Blue Ocean indirectly depend on?",
        PLUGIN_LOOKUP,
        indirect_graph,
    )
    required = retrieve_graph_relations(
        "What does Blue Ocean require?",
        PLUGIN_LOOKUP,
        required_graph,
    )

    assert indirect.traversal_depth == 2
    assert [
        (item.source.entity_id, item.target.entity_id)
        for item in indirect.relations
    ] == [("blueocean", "git"), ("git", "workflow")]
    assert [item.relation for item in required.relations] == [
        GraphRelationType.DEPENDS_ON.value
    ]


def test_retrieve_graph_relations_treats_conflicts_as_symmetric():
    """Match a conflict when the stored edge is reversed from the query."""
    graph = build_test_graph()
    graph.remove_edge("blueocean", "legacy-plugin", key=0)
    graph.add_edge(
        "legacy-plugin",
        "blueocean",
        relation=GraphRelationType.CONFLICTS_WITH.value,
        source_chunk_id="chunk-legacy-blue",
        source_title="Legacy Plugin",
        source_data_source="jenkins_plugins_documentation",
        evidence="Legacy Plugin conflicts with Blue Ocean.",
    )

    result = retrieve_graph_relations(
        "Does Blue Ocean conflict with Legacy Plugin?",
        PLUGIN_LOOKUP,
        graph,
    )

    assert len(result.relations) == 1
    assert {
        result.relations[0].source.entity_id,
        result.relations[0].target.entity_id,
    } == {"blueocean", "legacy-plugin"}


def test_format_graph_retrieval_result_includes_source_chunk_context():
    """Verify graph context includes relation evidence and source chunk text."""
    result = retrieve_graph_relations(
        "What does Blue Ocean depend on?",
        PLUGIN_LOOKUP,
        build_test_graph(),
    )
    chunk_lookup = build_chunk_lookup(
        [
            {
                "id": "chunk-blue-git",
                "chunk_text": "Blue Ocean depends on Git. Extra setup detail.",
            }
        ]
    )
    context = format_graph_retrieval_result(result, chunk_lookup=chunk_lookup)

    assert "blueocean DEPENDS_ON git." in context
    assert "Evidence: Blue Ocean depends on Git." in context
    assert "Context:\nBlue Ocean depends on Git. Extra setup detail." in context
    assert "Source Chunk ID: chunk-blue-git" in context


def test_format_graph_retrieval_result_limits_prompt_relations():
    """Limit prompt context while retaining the complete retrieval result."""
    relation = retrieve_graph_relations(
        "What does Blue Ocean depend on?",
        PLUGIN_LOOKUP,
        build_test_graph(),
    ).relations[0]
    result = GraphRetrievalResult(
        query_entity="blueocean",
        matched_entity_id="blueocean",
        relations=(relation,) * (MAX_GRAPH_CONTEXT_RELATIONS + 1),
    )

    context = format_graph_retrieval_result(result)

    assert (
        f"Graph results are limited to the first {MAX_GRAPH_CONTEXT_RELATIONS} "
        f"of {MAX_GRAPH_CONTEXT_RELATIONS + 1} relations."
    ) in context
    assert context.count("[Source: plugin_relation_graph]") == MAX_GRAPH_CONTEXT_RELATIONS
