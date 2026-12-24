"""Unit tests for the inventory-only plugin impact report."""

import random
from copy import deepcopy
from dataclasses import asdict

import pytest

from rag.graph.impact_report import (
    InventoryDependency,
    InventoryPlugin,
    InventoryUnknown,
    UnknownReason,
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


def build_versioned(plugin_id, version, *dependencies):
    """
    Build an enabled inventory plugin with every field supplied.

    Args:
        plugin_id (str): Plugin ID of the inventory entry.
        version (str): Installed version of the entry.
        *dependencies (tuple[str, str]): Required dependency ID and minimum version.

    Returns:
        InventoryPlugin: Test inventory entry.
    """
    return InventoryPlugin(
        plugin_id=plugin_id,
        version=version,
        enabled=True,
        dependencies=tuple(
            InventoryDependency(
                plugin_id=dependency_id,
                minimum_version=minimum_version,
                optional=False,
            )
            for dependency_id, minimum_version in dependencies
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


def test_report_path_takes_lowest_next_plugin_id():
    """
    Verify the next plugin ID decides between equal routes, not a later one.
    """
    inventory = (
        build_plugin("plugin-x", "plugin-a", "plugin-b"),
        build_plugin("plugin-a", "plugin-d"),
        build_plugin("plugin-b", "plugin-c"),
        build_plugin("plugin-c", "credentials"),
        build_plugin("plugin-d", "credentials"),
        build_plugin("credentials"),
    )

    report = build_impact_report(inventory, "credentials")

    assert report.dependents[-1].path == (
        "plugin-x",
        "plugin-a",
        "plugin-d",
        "credentials",
    )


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


def test_report_has_no_unknowns_for_complete_inventory():
    """
    Verify a complete and consistent inventory adds no unknown.
    """
    inventory = (
        build_versioned("credentials", "2.6.1"),
        build_versioned("plugin-a", "1.0", ("credentials", "2.6")),
    )

    report = build_impact_report(inventory, "credentials")

    assert not report.unknowns
    assert report.may_miss_dependents is False


@pytest.mark.parametrize(
    ("installed", "minimum", "reason"),
    [
        ("2.6", "2.6", None),
        ("2.6.0", "2.6", None),
        ("2.6", "2.6.0", None),
        ("2.6.1", "2.6", None),
        ("2.10", "2.9", None),
        ("2.6.1-rc", "2.6.1-rc", None),
        ("2.7-rc", "2.6.1", None),
        ("4740.v75a_90f6fefb_7", "4739.vfe925b_6b_e7f3", None),
        ("4.5.14-269.vfa_2321039a_83", "4.5.14-208.v438351942757", None),
        ("2.6-5", "2.6", None),
        ("2.06", "2.6", None),
        ("2.6", "2.6.00", None),
        pytest.param("9" * 5000, "1", None, id="long-installed"),
        pytest.param("1", "9" * 5000, "version_below_minimum", id="long-minimum"),
        pytest.param(
            "9" * 4999 + "8", "9" * 5000, "version_below_minimum", id="long-last-digit"
        ),
        ("2.09", "2.10", "version_below_minimum"),
        ("2.6", "2.6.1", "version_below_minimum"),
        ("2.9", "2.10", "version_below_minimum"),
        ("2.6-5", "2.6.1", "version_below_minimum"),
        ("2.6", "2.6-5", "version_below_minimum"),
        ("4.5.14-208.v438351942757", "4.5.14-269.vfa_2321039a_83", "version_below_minimum"),
        ("4739.vfe925b_6b_e7f3", "4740.v75a_90f6fefb_7", "version_below_minimum"),
        ("2.6.1-rc", "2.6.1", "version_not_comparable"),
        ("2.6.1", "2.6.1-rc", "version_not_comparable"),
        ("4740.v75a_90f6fefb_7", "4740.vfe925b_6b_e7f3", "version_not_comparable"),
        ("1.0-5.v7a", "1.0-5.v7b", "version_not_comparable"),
        ("1.0rc1", "1-1", "version_not_comparable"),
        ("2.*", "2.5", "version_not_comparable"),
        ("2..5", "2.0.3", "version_not_comparable"),
        ("unspecified", "2.6", "version_not_comparable"),
    ],
)
def test_report_checks_installed_version_against_minimum(installed, minimum, reason):
    """
    Verify only numbers decide the order, and the dependent always counts.
    """
    inventory = (
        build_versioned("credentials", installed),
        build_versioned("plugin-a", "1.0", ("credentials", minimum)),
    )

    report = build_impact_report(inventory, "credentials")

    assert summarize(report) == [("plugin-a", "required", True)]
    assert report.unknowns == (
        ()
        if reason is None
        else (
            InventoryUnknown(
                plugin_id="plugin-a",
                reason=UnknownReason(reason),
                dependency_id="credentials",
                installed_version=installed,
                minimum_version=minimum,
            ),
        )
    )


@pytest.mark.parametrize("blank", [None, "", "  "])
def test_report_lists_each_missing_field(blank):
    """
    Verify every field that is not supplied becomes its own unknown.
    """
    inventory = (
        build_versioned("credentials", "2.6"),
        InventoryPlugin(plugin_id="no-fields", version=blank),
        InventoryPlugin(
            plugin_id="plugin-a",
            version="1.0",
            enabled=True,
            dependencies=(
                InventoryDependency(plugin_id="credentials", minimum_version=blank),
            ),
        ),
    )

    report = build_impact_report(inventory, "credentials")

    assert [
        (unknown.plugin_id, unknown.dependency_id, unknown.reason)
        for unknown in report.unknowns
    ] == [
        ("no-fields", None, "missing_dependencies"),
        ("no-fields", None, "missing_enabled"),
        ("no-fields", None, "missing_version"),
        ("plugin-a", "credentials", "missing_minimum_version"),
        ("plugin-a", "credentials", "missing_optional"),
    ]


@pytest.mark.parametrize(
    ("entries", "conflicts"),
    [
        ([[("credentials", True), ("credentials", False)]], ["credentials"]),
        ([[("credentials", False), ("credentials", True)]], ["credentials"]),
        ([[("absent", True), ("absent", False), ("absent", True)]], ["absent"]),
        ([[("credentials", True), ("credentials", True)]], []),
        ([[("credentials", False), ("credentials", False)]], []),
        ([[("credentials", True), ("credentials", None)]], []),
        ([[("credentials", False), ("credentials", None)]], []),
        ([[("credentials", True), ("absent", False)]], []),
        ([[("credentials", True)], [("credentials", False)]], []),
    ],
)
def test_report_lists_conflicting_optional_flags_of_one_entry(entries, conflicts):
    """
    Verify only an optional and a required declaration in one entry conflict.
    """
    inventory = (
        build_plugin("credentials"),
        *(build_entry("plugin-a", True, *dependencies) for dependencies in entries),
    )

    report = build_impact_report(inventory, "credentials")

    assert [
        unknown
        for unknown in report.unknowns
        if unknown.reason.value == "conflicting_optional"
    ] == [
        InventoryUnknown("plugin-a", UnknownReason.CONFLICTING_OPTIONAL, dependency_id)
        for dependency_id in conflicts
    ]


def test_report_does_not_compare_versions_of_duplicate_entries():
    """
    Verify duplicates give one unknown and no version is picked from them.
    """
    inventory = (
        build_versioned("credentials", "2.5"),
        build_versioned("credentials", "2.7"),
        build_versioned("credentials", "2.8"),
        build_versioned("plugin-a", "1.0", ("credentials", "2.6")),
    )

    report = build_impact_report(inventory, "credentials")

    assert report.unknowns == (
        InventoryUnknown("credentials", UnknownReason.DUPLICATE_ENTRY),
    )
    assert build_impact_report(reversed(inventory), "credentials") == report


def test_report_lists_self_dependency_as_unknown():
    """
    Verify a self dependency is reported once and its version is not checked.
    """
    inventory = (
        build_versioned("credentials", "2.6"),
        build_versioned("plugin-a", "1.0", ("plugin-a", "2.0"), ("credentials", "2.6")),
    )

    report = build_impact_report(inventory, "credentials")

    assert report.unknowns == (
        InventoryUnknown("plugin-a", UnknownReason.SELF_DEPENDENCY, "plugin-a"),
    )


def test_report_lists_selected_plugin_not_in_inventory_as_unknown():
    """
    Verify an absent selected plugin is an unknown, not a mismatch.
    """
    inventory = (build_versioned("plugin-a", "1.0", ("credentials", "2.6")),)

    report = build_impact_report(inventory, "credentials")

    assert report.unknowns == (
        InventoryUnknown("credentials", UnknownReason.NOT_IN_INVENTORY),
    )
    assert report.may_miss_dependents is False


def test_report_orders_unknowns_independently_of_inventory_order():
    """
    Verify unknowns are complete for the whole inventory and sorted.
    """
    plugin_ids = [f"plugin-{number:02d}" for number in range(20)]
    inventory = [
        build_versioned("credentials", "2.6"),
        *(
            build_versioned(
                plugin_id, "1.0", ("credentials", "2.8"), ("credentials", "2.7")
            )
            for plugin_id in plugin_ids
        ),
    ]

    report = build_impact_report(inventory, "unrelated")

    assert report.unknowns[-1] == InventoryUnknown(
        "unrelated", UnknownReason.NOT_IN_INVENTORY
    )
    assert [
        (unknown.plugin_id, unknown.minimum_version)
        for unknown in report.unknowns[:-1]
    ] == [
        (plugin_id, minimum)
        for plugin_id in plugin_ids
        for minimum in ("2.7", "2.8")
    ]


@pytest.mark.parametrize(
    ("entry", "may_miss"),
    [
        (InventoryPlugin(plugin_id="plugin-a", enabled=True), True),
        (build_entry("plugin-a", True, ("absent", False)), True),
        (build_entry("plugin-a", True, ("absent", None)), True),
        (build_entry("plugin-a", True, ("absent", True)), False),
        (build_entry("plugin-a", True, ("credentials", True), ("absent", False)), False),
        (build_entry("plugin-a", True), False),
        (InventoryPlugin(plugin_id="credentials"), False),
    ],
)
def test_report_shows_when_total_can_be_too_low(entry, may_miss):
    """
    Verify gaps that can hide a dependent are flagged, and other gaps are not.
    """
    report = build_impact_report((build_plugin("credentials"), entry), "credentials")

    assert report.may_miss_dependents is may_miss


def test_report_flags_impact_that_absent_dependency_can_strengthen():
    """
    Verify an optional impact is not certain when a required dependency is absent.
    """
    inventory = (
        build_plugin("credentials"),
        build_entry("plugin-a", True, ("credentials", True), ("absent", False)),
        build_plugin("plugin-y", "plugin-a"),
    )

    report = build_impact_report(inventory, "credentials")

    assert [
        (dependent.plugin_id, dependent.impact, dependent.may_be_stronger)
        for dependent in report.dependents
    ] == [("plugin-a", "optional", True), ("plugin-y", "optional", True)]
    assert "Impacts that can be stronger than shown: 2." in report.summary


@pytest.mark.parametrize(
    ("entries", "impact", "may_be_stronger"),
    [
        ((build_entry("plugin-a", True, ("credentials", True)),), "optional", False),
        (
            (build_entry("plugin-a", True, ("credentials", True), ("absent", None)),),
            "optional",
            True,
        ),
        (
            (build_entry("plugin-a", True, ("credentials", True), ("absent", True)),),
            "optional",
            False,
        ),
        (
            (build_entry("plugin-a", True, ("credentials", False), ("absent", False)),),
            "required",
            False,
        ),
        (
            (build_entry("plugin-a", None, ("credentials", True), ("absent", False)),),
            "unknown",
            False,
        ),
        (
            (build_entry("plugin-a", False, ("credentials", True), ("absent", False)),),
            "disabled",
            False,
        ),
        (
            (
                build_entry("plugin-a", True, ("plugin-b", False), ("absent", False)),
                build_entry("plugin-b", False, ("credentials", False)),
            ),
            "disabled",
            True,
        ),
        (
            (
                build_entry("plugin-a", True, ("credentials", True), ("plugin-b", False)),
                InventoryPlugin(plugin_id="plugin-b", enabled=True),
            ),
            "optional",
            True,
        ),
        (
            (
                build_entry("plugin-a", True, ("credentials", True), ("plugin-b", False)),
                build_entry("plugin-b", None, ("credentials", False)),
            ),
            "optional",
            True,
        ),
        (
            (
                build_entry("plugin-a", True, ("plugin-b", False), ("absent", True)),
                build_entry("plugin-b", False, ("credentials", False)),
                build_plugin("plugin-c", "absent"),
            ),
            "disabled",
            False,
        ),
    ],
)
def test_report_flags_only_impacts_that_a_gap_can_strengthen(
    entries, impact, may_be_stronger
):
    """
    Verify the flag follows open routes, and skips impacts a gap cannot change.
    """
    report = build_impact_report((build_plugin("credentials"), *entries), "credentials")
    dependent = report.dependents[0]

    assert dependent.plugin_id == "plugin-a"
    assert dependent.impact == impact
    assert dependent.may_be_stronger is may_be_stronger


def test_report_does_not_treat_absent_selected_plugin_as_open_route():
    """
    Verify the selected plugin is a known target, also when it is not installed.
    """
    inventory = (build_entry("plugin-a", True, ("credentials", True)),)

    report = build_impact_report(inventory, "credentials")

    assert report.dependents[0].impact == "optional"
    assert not report.dependents[0].may_be_stronger


@pytest.mark.parametrize(
    ("inventory", "findings"),
    [
        ((build_versioned("credentials", "2.6"),), "Dependents found: 0."),
        (
            (
                build_versioned("credentials", "2.6"),
                build_versioned("plugin-a", "1.0", ("credentials", "2.7")),
            ),
            "Dependents found: 1 (1 required). "
            "Unknowns in the inventory: 1.",
        ),
        (
            (
                build_plugin("credentials"),
                build_entry("plugin-a", False, ("credentials", False)),
                build_entry("plugin-b", True, ("credentials", True)),
                build_entry("plugin-c", True, ("credentials", True)),
            ),
            "Dependents found: 3 (2 optional, 1 disabled). "
            "Unknowns in the inventory: 7.",
        ),
        (
            (build_plugin("credentials"), InventoryPlugin(plugin_id="plugin-a")),
            "Dependents found: 0. "
            "The inventory has gaps, so this number can be too low. "
            "Unknowns in the inventory: 4.",
        ),
        (
            (),
            "Dependents found: 0. "
            "The selected plugin is not in the inventory. "
            "Unknowns in the inventory: 1.",
        ),
    ],
)
def test_report_summary_always_states_scope(inventory, findings):
    """
    Verify no result, also an empty one, reads as a promise that disabling is safe.
    """
    report = build_impact_report(inventory, "credentials")

    assert report.summary == (
        f"{findings} "
        "This report uses only the supplied inventory and its declared dependencies. "
        "It does not check whether Pipelines or jobs use the plugin."
    )
    assert asdict(report)["summary"] == report.summary


def test_report_keeps_inventories_with_shared_entries_apart():
    """
    Verify two inventories that reuse the same entries do not affect each other.
    """
    shared = (
        build_versioned("credentials", "2.6"),
        build_versioned("plugin-a", "1.0", ("plugin-b", "1.0")),
    )
    first = (*shared, build_versioned("plugin-b", "1.0", ("credentials", "2.6")))
    second = (*shared, build_versioned("plugin-b", "0.9"))

    first_report = build_impact_report(first, "credentials")
    second_report = build_impact_report(second, "credentials")

    assert [dependent.path for dependent in first_report.dependents] == [
        ("plugin-a", "plugin-b", "credentials"),
        ("plugin-b", "credentials"),
    ]
    assert not first_report.unknowns
    assert not second_report.dependents
    assert [
        (unknown.plugin_id, unknown.reason) for unknown in second_report.unknowns
    ] == [("plugin-a", "version_below_minimum")]
    assert build_impact_report(first, "credentials") == first_report


def test_report_does_not_mutate_inventory():
    """
    Verify the inventory keeps its entries, their order and their values.
    """
    inventory = [
        build_plugin("plugin-x", "plugin-a", "absent"),
        build_entry("plugin-a", None, ("plugin-a", False), ("credentials", None)),
        build_entry("plugin-a", False, ("credentials", True)),
        build_plugin("credentials"),
    ]
    original = deepcopy(inventory)

    build_impact_report(inventory, "credentials")

    assert inventory == original


def test_inventory_entry_does_not_follow_changes_to_caller_list():
    """
    Verify an entry built from a list keeps the dependencies it was given.
    """
    dependencies = [InventoryDependency(plugin_id="credentials", optional=False)]
    entry = InventoryPlugin(plugin_id="plugin-a", dependencies=dependencies)

    dependencies.clear()

    assert entry.dependencies == (
        InventoryDependency(plugin_id="credentials", optional=False),
    )


@pytest.mark.parametrize("plugin_id", ["", "  "])
def test_inventory_rejects_entries_without_plugin_id(plugin_id):
    """
    Verify an entry that cannot be identified fails instead of being dropped.
    """
    with pytest.raises(ValueError, match="plugin_id must not be empty"):
        InventoryPlugin(plugin_id=plugin_id)
    with pytest.raises(ValueError, match="plugin_id must not be empty"):
        InventoryDependency(plugin_id=plugin_id)


@pytest.mark.parametrize("plugin_id", ["", "  "])
def test_report_rejects_empty_selected_plugin(plugin_id):
    """
    Verify a report cannot be built without a selected plugin ID.
    """
    with pytest.raises(ValueError, match="plugin_id must not be empty"):
        build_impact_report((), plugin_id)


@pytest.mark.parametrize("plugin_id", [None, 5, True, ["credentials"]])
def test_plugin_ids_must_be_strings(plugin_id):
    """
    Verify an ID of another type fails the same way in every position.
    """
    with pytest.raises(ValueError, match="plugin_id must be a string"):
        InventoryPlugin(plugin_id=plugin_id)
    with pytest.raises(ValueError, match="plugin_id must be a string"):
        InventoryDependency(plugin_id=plugin_id)
    with pytest.raises(ValueError, match="plugin_id must be a string"):
        build_impact_report((), plugin_id)


@pytest.mark.parametrize(
    ("entry_type", "field_name", "value"),
    [
        (InventoryPlugin, "enabled", 0),
        (InventoryPlugin, "enabled", 1),
        (InventoryPlugin, "enabled", "false"),
        (InventoryPlugin, "version", 2.6),
        (InventoryDependency, "optional", 0),
        (InventoryDependency, "optional", "false"),
        (InventoryDependency, "minimum_version", 2.6),
    ],
)
def test_inventory_rejects_wrong_typed_fields(entry_type, field_name, value):
    """
    Verify a value of the wrong type fails instead of being guessed.
    """
    with pytest.raises(ValueError, match=f"{field_name} must be a .* or None"):
        entry_type(**{"plugin_id": "plugin-a", field_name: value})


@pytest.mark.parametrize(
    "dependencies",
    ["credentials", "", b"", 5, ["credentials"], [None], {"credentials": False}],
)
def test_inventory_rejects_invalid_dependencies(dependencies):
    """
    Verify dependencies that are not InventoryDependency entries fail.
    """
    with pytest.raises(ValueError, match="dependencies must"):
        InventoryPlugin(plugin_id="plugin-a", dependencies=dependencies)


@pytest.mark.parametrize("inventory", [None, "", "credentials", [{"plugin_id": "a"}]])
def test_report_rejects_invalid_inventory(inventory):
    """
    Verify an inventory that does not hold InventoryPlugin entries fails.
    """
    with pytest.raises(ValueError, match="inventory must"):
        build_impact_report(inventory, "credentials")


def test_inventory_accepts_any_iterable_of_entries():
    """
    Verify generators work for the inventory and for its dependencies.
    """
    entry = InventoryPlugin(
        plugin_id="plugin-a",
        enabled=True,
        dependencies=(
            InventoryDependency(plugin_id=dependency_id, optional=False)
            for dependency_id in ("credentials",)
        ),
    )

    report = build_impact_report((plugin for plugin in (entry,)), "credentials")

    assert [dependent.plugin_id for dependent in report.dependents] == ["plugin-a"]


@pytest.mark.parametrize(
    "plugin_id",
    [" credentials", "credentials ", "credentials\n", "cred entials", "credentials\u00a0"],
)
def test_plugin_ids_must_not_contain_whitespace(plugin_id):
    """
    Verify a padded ID fails in every position instead of naming another plugin.
    """
    with pytest.raises(ValueError, match="plugin_id must not contain whitespace"):
        InventoryPlugin(plugin_id=plugin_id)
    with pytest.raises(ValueError, match="plugin_id must not contain whitespace"):
        InventoryDependency(plugin_id=plugin_id)
    with pytest.raises(ValueError, match="plugin_id must not contain whitespace"):
        build_impact_report((build_plugin("credentials"),), plugin_id)
