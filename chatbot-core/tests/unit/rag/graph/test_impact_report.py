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


def build_entry(plugin_id, enabled, *dependencies):
    """
    Build an inventory plugin with an explicit state and dependency flags.

    Args:
        plugin_id (str): Plugin ID of the inventory entry.
        enabled (bool | None): Enabled state of the entry.
        *dependencies (tuple[str, bool | None]): Dependency ID and optional flag.

    Returns:
        InventoryPlugin: Test inventory entry.
    """
    return InventoryPlugin(
        plugin_id=plugin_id,
        enabled=enabled,
        dependencies=tuple(
            InventoryDependency(plugin_id=dependency_id, optional=optional)
            for dependency_id, optional in dependencies
        ),
    )


def summarize(report):
    """
    Reduce report dependents to the fields that describe their impact.

    Args:
        report (PluginImpactReport): Report under test.

    Returns:
        list[tuple]: Plugin ID, impact and enabled state per dependent.
    """
    return [
        (dependent.plugin_id, dependent.impact, dependent.enabled)
        for dependent in report.dependents
    ]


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


def test_report_separates_dependents_by_impact():
    """
    Verify each kind of dependent keeps its own label and enabled state.
    """
    inventory = (
        build_plugin("credentials"),
        build_plugin("needs-it", "credentials", "unrelated"),
        build_plugin("unrelated"),
        build_entry("may-use-it", True, ("credentials", True)),
        build_entry("no-flag", True, ("credentials", None)),
        build_entry("no-state", None, ("credentials", False)),
        build_entry("switched-off", False, ("credentials", False)),
    )

    report = build_impact_report(inventory, "credentials")

    assert summarize(report) == [
        ("may-use-it", "optional", True),
        ("needs-it", "required", True),
        ("no-flag", "unknown", True),
        ("no-state", "unknown", None),
        ("switched-off", "disabled", False),
    ]
    assert report.total_dependents == 5
    assert [(edge.source_id, edge.optional) for edge in report.edges] == [
        ("may-use-it", True),
        ("needs-it", False),
        ("no-flag", None),
        ("no-state", False),
        ("switched-off", False),
    ]


@pytest.mark.parametrize(
    ("enabled", "optional", "impact"),
    [
        (True, True, "optional"),
        (True, None, "unknown"),
        (None, False, "unknown"),
        (None, True, "unknown"),
        (False, False, "disabled"),
        (False, None, "disabled"),
    ],
)
def test_report_carries_weakest_link_to_transitive_dependents(enabled, optional, impact):
    """
    Verify an enabled plugin behind a weaker link gets that link's impact.
    """
    inventory = (
        build_plugin("credentials"),
        build_entry("plugin-a", enabled, ("credentials", optional)),
        build_plugin("plugin-x", "plugin-a"),
    )

    report = build_impact_report(inventory, "credentials")

    assert summarize(report) == [
        ("plugin-a", impact, enabled),
        ("plugin-x", impact, True),
    ]


@pytest.mark.parametrize(
    ("enabled", "optional"),
    [(True, True), (True, None), (None, False), (False, False)],
)
def test_report_prefers_longer_required_route(enabled, optional):
    """
    Verify a required route wins over a shorter route with a weaker link.
    """
    inventory = (
        build_plugin("credentials"),
        build_entry("shortcut", enabled, ("credentials", optional)),
        build_plugin("plugin-a", "credentials"),
        build_plugin("plugin-b", "plugin-a"),
        build_plugin("plugin-x", "shortcut", "plugin-b"),
    )

    report = build_impact_report(inventory, "credentials")

    dependent = report.dependents[2]
    assert (dependent.plugin_id, dependent.impact) == ("plugin-x", "required")
    assert dependent.path == ("plugin-x", "plugin-b", "plugin-a", "credentials")
    assert ("plugin-x", "shortcut") in [
        (edge.source_id, edge.target_id) for edge in report.edges
    ]


def test_report_ranks_weaker_impacts():
    """
    Verify optional wins over unknown, and unknown wins over disabled.
    """
    inventory = (
        build_plugin("credentials"),
        build_entry("off", False, ("credentials", False)),
        build_entry("no-state", None, ("credentials", False)),
        build_entry("plugin-a", True, ("off", False), ("no-state", False)),
        build_entry("plugin-b", True, ("no-state", False), ("credentials", True)),
    )

    report = build_impact_report(inventory, "credentials")

    assert summarize(report) == [
        ("no-state", "unknown", None),
        ("off", "disabled", False),
        ("plugin-a", "unknown", True),
        ("plugin-b", "optional", True),
    ]


def test_report_keeps_conflicting_declarations_of_one_dependency():
    """
    Verify a dependency declared twice counts once and keeps both flags in order.
    """
    plugin_ids = [f"plugin-{number:02d}" for number in range(20)]
    inventory = (
        build_plugin("credentials"),
        *(
            build_entry(plugin_id, True, ("credentials", True), ("credentials", False))
            for plugin_id in plugin_ids
        ),
    )

    report = build_impact_report(inventory, "credentials")

    assert summarize(report) == [
        (plugin_id, "required", True) for plugin_id in plugin_ids
    ]
    assert [(edge.source_id, edge.optional) for edge in report.edges] == [
        (plugin_id, optional)
        for plugin_id in plugin_ids
        for optional in (False, True)
    ]


def test_report_lists_absent_dependencies():
    """
    Verify declared dependencies missing from the inventory are not dropped.
    """
    inventory = (
        build_plugin("credentials"),
        build_entry("plugin-a", True, ("credentials", False), ("absent-b", True)),
        build_plugin("plugin-x", "absent-a"),
    )

    report = build_impact_report(inventory, "credentials")

    assert summarize(report) == [("plugin-a", "required", True)]
    assert [
        (edge.source_id, edge.target_id, edge.optional)
        for edge in report.absent_dependencies
    ] == [
        ("plugin-a", "absent-b", True),
        ("plugin-x", "absent-a", False),
    ]


def test_report_handles_selected_plugin_not_in_inventory():
    """
    Verify an absent selected plugin is marked and keeps its dependents.
    """
    inventory = (
        build_plugin("plugin-a", "credentials"),
        build_plugin("plugin-x", "plugin-a"),
    )

    report = build_impact_report(inventory, "credentials")

    assert report.installed is False
    assert report.enabled is None
    assert [dependent.path for dependent in report.dependents] == [
        ("plugin-a", "credentials"),
        ("plugin-x", "plugin-a", "credentials"),
    ]
    assert [(edge.source_id, edge.target_id) for edge in report.absent_dependencies] == [
        ("plugin-a", "credentials"),
    ]


@pytest.mark.parametrize("enabled", [True, False, None])
def test_report_shows_selected_plugin_state_without_changing_impact(enabled):
    """
    Verify the selected plugin's own state is shown, also inside a cycle.
    """
    inventory = (
        build_entry("credentials", enabled, ("plugin-a", False)),
        build_plugin("plugin-a", "credentials"),
    )

    report = build_impact_report(inventory, "credentials")

    assert (report.installed, report.enabled) == (True, enabled)
    assert summarize(report) == [("plugin-a", "required", True)]


def test_report_does_not_pick_between_duplicate_entries():
    """
    Verify duplicates join dependencies and never depend on inventory order.
    """
    inventory = (
        build_plugin("credentials"),
        build_entry("credentials", False),
        build_plugin("plugin-a", "credentials"),
        build_entry("plugin-a", False, ("other", False)),
        build_plugin("other"),
    )

    report = build_impact_report(inventory, "credentials")

    assert (report.installed, report.enabled) == (True, None)
    assert summarize(report) == [("plugin-a", "unknown", None)]
    assert build_impact_report(reversed(inventory), "credentials") == report
    assert summarize(build_impact_report(inventory, "other")) == [
        ("plugin-a", "unknown", None),
    ]


@pytest.mark.parametrize("plugin_id", ["", "  "])
def test_report_rejects_empty_selected_plugin(plugin_id):
    """
    Verify a report cannot be built without a selected plugin ID.
    """
    with pytest.raises(ValueError, match="plugin_id must not be empty"):
        build_impact_report((), plugin_id)
