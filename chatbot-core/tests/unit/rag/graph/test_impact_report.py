"""Unit tests for the inventory-only plugin impact report."""

import random

import pytest

from rag.graph.impact_report import (
    InventoryDependency,
    InventoryPlugin,
    build_impact_report,
)


def build_plugin(plugin_id, *required_ids):
    """
    Build an enabled inventory plugin with required dependencies.

    Args:
        plugin_id (str): Plugin ID of the inventory entry.
        *required_ids (str): Plugin IDs the entry requires.

    Returns:
        InventoryPlugin: Test inventory entry.
    """
    return InventoryPlugin(
        plugin_id=plugin_id,
        enabled=True,
        dependencies=tuple(
            InventoryDependency(plugin_id=required_id, optional=False)
            for required_id in required_ids
        ),
    )


def test_report_returns_full_path_for_each_transitive_dependent():
    """
    Verify a chain deeper than two hops is reported with complete paths.
    """
    inventory = (
        build_plugin("plugin-x", "plugin-a"),
        build_plugin("plugin-a", "plugin-b"),
        build_plugin("plugin-b", "credentials"),
        build_plugin("credentials"),
        build_plugin("unrelated"),
    )

    report = build_impact_report(inventory, "credentials")

    assert [dependent.path for dependent in report.dependents] == [
        ("plugin-a", "plugin-b", "credentials"),
        ("plugin-b", "credentials"),
        ("plugin-x", "plugin-a", "plugin-b", "credentials"),
    ]


def test_report_keeps_one_shortest_path_and_every_direct_edge():
    """
    Verify equal routes give one stable path while the edges keep all routes.
    """
    middle_ids = [f"plugin-{number:02d}" for number in range(20)]
    inventory = (
        build_plugin("plugin-x", *reversed(middle_ids)),
        *(build_plugin(middle_id, "credentials") for middle_id in reversed(middle_ids)),
        build_plugin("credentials"),
    )

    report = build_impact_report(inventory, "credentials")

    assert report.dependents[-1].path == ("plugin-x", "plugin-00", "credentials")
    assert [(edge.source_id, edge.target_id) for edge in report.edges] == [
        *((middle_id, "credentials") for middle_id in middle_ids),
        *(("plugin-x", middle_id) for middle_id in middle_ids),
    ]


def test_report_ends_on_cycle_through_selected_plugin():
    """
    Verify a cycle ends and never counts the selected plugin as a dependent.
    """
    inventory = (
        build_plugin("credentials", "plugin-a"),
        build_plugin("plugin-a", "plugin-b"),
        build_plugin("plugin-b", "credentials", "plugin-a"),
    )

    report = build_impact_report(inventory, "credentials")

    assert [dependent.path for dependent in report.dependents] == [
        ("plugin-a", "plugin-b", "credentials"),
        ("plugin-b", "credentials"),
    ]
    assert [(edge.source_id, edge.target_id) for edge in report.edges] == [
        ("plugin-a", "plugin-b"),
        ("plugin-b", "credentials"),
        ("plugin-b", "plugin-a"),
    ]


def test_report_does_not_count_self_dependency():
    """
    Verify self dependencies add no dependent and no edge.
    """
    inventory = (
        build_plugin("credentials", "credentials"),
        build_plugin("plugin-a", "plugin-a", "credentials"),
    )

    report = build_impact_report(inventory, "credentials")

    assert [dependent.plugin_id for dependent in report.dependents] == ["plugin-a"]
    assert [(edge.source_id, edge.target_id) for edge in report.edges] == [
        ("plugin-a", "credentials"),
    ]


def test_report_is_complete_and_ordered_on_dense_graph():
    """
    Verify a fully connected graph keeps an exact total in a stable order.
    """
    plugin_ids = [f"plugin-{number:02d}" for number in range(40)]
    inventory = [
        build_plugin(plugin_id, *plugin_ids[:number])
        for number, plugin_id in enumerate(plugin_ids)
    ]
    shuffled_inventory = [
        build_plugin(plugin_id, *reversed(plugin_ids[:number]))
        for number, plugin_id in enumerate(plugin_ids)
    ]
    random.Random(613).shuffle(shuffled_inventory)

    report = build_impact_report(inventory, "plugin-00")

    assert report.total_dependents == 39
    assert len(report.edges) == 780
    assert [dependent.plugin_id for dependent in report.dependents] == plugin_ids[1:]
    assert build_impact_report(shuffled_inventory, "plugin-00") == report


@pytest.mark.parametrize("plugin_id", ["", "  "])
def test_report_rejects_empty_selected_plugin(plugin_id):
    """
    Verify a report cannot be built without a selected plugin ID.
    """
    with pytest.raises(ValueError, match="plugin_id must not be empty"):
        build_impact_report((), plugin_id)
