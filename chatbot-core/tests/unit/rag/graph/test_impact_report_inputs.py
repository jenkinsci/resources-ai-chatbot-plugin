"""Unit tests for input validation of the plugin impact report."""

import pytest

from rag.graph.impact_report import (
    InventoryDependency,
    InventoryPlugin,
    build_impact_report,
)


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
        build_impact_report((InventoryPlugin(plugin_id="credentials"),), plugin_id)
