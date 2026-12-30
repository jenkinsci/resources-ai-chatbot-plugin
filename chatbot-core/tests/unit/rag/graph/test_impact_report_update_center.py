"""Local Update Center comparisons must never change the installed graph."""

from copy import deepcopy
from dataclasses import replace

import pytest

from rag.graph.impact_report import (
    InventoryDependency,
    InventoryPlugin,
    InventoryUnknown,
    UnknownReason,
    build_impact_report,
)


def plugin(plugin_id, version, requires=None):
    """Create one installed plugin with at most one required dependency."""
    dependencies = ()
    if requires:
        target, minimum = requires
        dependencies = (InventoryDependency(target, optional=False, minimum_version=minimum),)
    return InventoryPlugin(plugin_id, enabled=True, dependencies=dependencies, version=version)


def test_update_center_mismatch_keeps_installed_dependencies():
    """Compare release labels even when a declared dependency minimum matches."""
    inventory = (
        plugin("credentials", "2.7"),
        plugin("git", "123.vabc", ("credentials", "2.7")),
        plugin("app", "3.0", ("git", "123.vabc")),
        plugin("unrelated", "1.0"),
    )
    snapshot = {
        "plugins": {
            "credentials": {"version": "2.7"},
            "git": {
                "version": "123.vdef",
                "dependencies": [{"name": "credentials", "version": "2.7", "optional": True}],
            },
            "app": {"version": "3.0"},
            "other": {"version": "1.0", "dependencies": [{"name": "credentials"}]},
        }
    }
    before = build_impact_report(inventory, "credentials")
    report = build_impact_report(reversed(inventory), "credentials", update_center=snapshot)

    assert replace(report, update_center_evidence=()) == before
    assert [
        (row.plugin_id, row.installed_version, row.update_center_version, row.status)
        for row in report.update_center_evidence
    ] == [
        ("app", "3.0", "3.0", "match"),
        ("credentials", "2.7", "2.7", "match"),
        ("git", "123.vabc", "123.vdef", "version_mismatch"),
    ]
    assert "Version mismatches: 1" in report.summary
    assert "git (installed '123.vabc', Update Center '123.vdef')" in report.summary
    assert "Pipelines or jobs" in report.summary


@pytest.mark.parametrize(
    "plugins",
    [{}, {"git": None}, {"git": {}}, {"git": {"version": "  "}}, {"git": {"version": 2}}],
)
def test_update_center_missing_metadata_is_explicit(plugins):
    """An empty snapshot or unusable release leaves the installed version intact."""
    inventory = (plugin("git", "1.0"),)
    assert not build_impact_report(inventory, "git").update_center_evidence
    report = build_impact_report(inventory, "git", update_center={"plugins": plugins})

    assert len(report.update_center_evidence) == 1
    evidence = report.update_center_evidence[0]
    assert evidence.status == "missing_metadata"
    assert evidence.installed_version == "1.0"
    assert evidence.update_center_version is None
    assert "Missing metadata: 1 — git." in report.summary
    assert not report.unknowns


def test_shared_snapshot_keeps_controller_paths_and_versions_separate():
    """A shared catalogue cannot supply an installed version or invent a dependent."""
    snapshot = {
        "plugins": {
            "git": {"version": "2.0", "dependencies": [{"name": "credentials"}]},
            "credentials": {"version": "1.0"},
        }
    }
    original = deepcopy(snapshot)
    first = (plugin("credentials", None), plugin("git", "2.0", ("credentials", "1.0")))
    second = (plugin("credentials", "1.0"), plugin("git", "2.0"))
    a = build_impact_report(first, "credentials", update_center=snapshot)
    b = build_impact_report(second, "credentials", update_center=snapshot)

    assert a.update_center_evidence[0].status == "unknown_installed_version"
    assert a.update_center_evidence[0].installed_version is None
    assert a.dependents[0].path == ("git", "credentials")
    assert a.unknowns == build_impact_report(first, "credentials").unknowns
    assert b.update_center_evidence[0].status == "match"
    assert "All compared versions match." in b.summary
    assert not b.dependents
    assert len(b.update_center_evidence) == 1
    assert a == build_impact_report(first, "credentials", update_center=snapshot)
    assert snapshot == original


def test_update_center_cannot_supply_an_absent_plugin():
    """A release in the catalogue is not proof of installation."""
    snapshot = {"plugins": {"git": {"version": "2.0"}}}
    report = build_impact_report((), "git", update_center=snapshot)
    assert not report.installed
    assert not report.update_center_evidence


def test_summary_prioritizes_selected_plugin_without_truncating_evidence():
    """Only the summary example is limited, even beyond the graph prompt limit."""
    inventory = [plugin("credentials", "1")]
    inventory.extend(plugin(f"app-{i}", "1", ("credentials", "1")) for i in range(15))
    snapshot = {"plugins": {item.plugin_id: {"version": "2"} for item in inventory}}
    report = build_impact_report(inventory, "credentials", update_center=snapshot)

    assert report.total_dependents == 15
    assert len(report.update_center_evidence) == 16
    assert "Version mismatches: 16" in report.summary
    assert "credentials (installed '1', Update Center '2')" in report.summary
    assert "app-" not in report.summary
    assert report == build_impact_report(reversed(inventory), "credentials", update_center=snapshot)


def test_update_center_cannot_choose_between_duplicate_entries():
    """Even a matching release cannot settle a duplicate inventory entry."""
    inventory = (plugin("git", "1"), plugin("git", "2"))
    snapshot = {"plugins": {"git": {"version": "1"}}}
    report = build_impact_report(inventory, "git", update_center=snapshot)
    assert report == build_impact_report(reversed(inventory), "git", update_center=snapshot)
    assert len(report.update_center_evidence) == 1
    evidence = report.update_center_evidence[0]
    assert evidence.installed_version is None
    assert evidence.status == "unknown_installed_version"
    assert InventoryUnknown("git", UnknownReason.DUPLICATE_ENTRY) in report.unknowns


@pytest.mark.parametrize("snapshot", [{}, {"plugins": []}, "snapshot.json"])
def test_invalid_update_center_snapshot_is_rejected(snapshot):
    """A malformed container should not look like a valid empty catalogue."""
    with pytest.raises(ValueError, match="plugins map"):
        build_impact_report((), "git", update_center=snapshot)


def test_missing_release_and_installed_version_are_both_reported():
    """A missing Update Center entry must not hide a gap in the inventory."""
    inventory = (InventoryPlugin("git", version="  "),)
    report = build_impact_report(inventory, "git", update_center={"plugins": {}})
    row = report.update_center_evidence[0]
    assert row.installed_version is None
    assert row.update_center_version is None
    assert row.status == "missing_metadata"
    assert "Missing metadata: 1" in report.summary
    assert "Unknown installed versions: 1" in report.summary
