"""Read-only impact report for disabling a plugin, built from one inventory."""

from collections.abc import Iterable
from dataclasses import dataclass


def _require_plugin_id(plugin_id: str) -> None:
    """
    Require a plugin ID to contain a non-whitespace value.

    Args:
        plugin_id (str): Plugin ID to validate.

    Raises:
        ValueError: If the plugin ID is empty or only whitespace.
    """
    if not plugin_id or not plugin_id.strip():
        raise ValueError("plugin_id must not be empty")


@dataclass(frozen=True)
class InventoryDependency:
    """
    Dependency declared by an inventory plugin.

    Args:
        plugin_id (str): Plugin ID of the dependency.
        optional (bool | None): Whether the dependency is optional, or None when
            the inventory does not supply it.
    """

    plugin_id: str
    optional: bool | None = None

    def __post_init__(self) -> None:
        """
        Validate dependency fields after dataclass construction.

        Raises:
            ValueError: If the plugin ID is empty.
        """
        _require_plugin_id(self.plugin_id)


@dataclass(frozen=True)
class InventoryPlugin:
    """
    Plugin entry supplied by one controller inventory.

    Args:
        plugin_id (str): Plugin ID of the entry.
        enabled (bool | None): Whether the plugin is enabled, or None when the
            inventory does not supply it.
        dependencies (tuple[InventoryDependency, ...] | None): Declared
            dependencies. An empty tuple means the plugin declares none, and
            None means the inventory does not supply them.
    """

    plugin_id: str
    enabled: bool | None = None
    dependencies: tuple[InventoryDependency, ...] | None = None

    def __post_init__(self) -> None:
        """
        Validate plugin fields after dataclass construction.

        Raises:
            ValueError: If the plugin ID is empty.
        """
        _require_plugin_id(self.plugin_id)
        if self.dependencies is not None and not isinstance(self.dependencies, tuple):
            object.__setattr__(self, "dependencies", tuple(self.dependencies))


@dataclass(frozen=True)
class PluginDependent:
    """
    Plugin that directly or transitively depends on the selected plugin.

    Args:
        plugin_id (str): Plugin ID of the dependent.
        path (tuple[str, ...]): Shortest dependency path, from the dependent to
            the selected plugin.
    """

    plugin_id: str
    path: tuple[str, ...]


@dataclass(frozen=True)
class DependencyEdge:
    """
    Direct dependency declared by one affected plugin.

    Args:
        source_id (str): Plugin ID that declares the dependency.
        target_id (str): Plugin ID of the dependency.
    """

    source_id: str
    target_id: str


@dataclass(frozen=True)
class PluginImpactReport:
    """
    Dependents of a selected plugin found in one inventory.

    Args:
        plugin_id (str): Plugin ID of the selected plugin.
        dependents (tuple[PluginDependent, ...]): Every affected plugin, sorted
            by plugin ID.
        edges (tuple[DependencyEdge, ...]): Every direct dependency from an
            affected plugin to another one or to the selected plugin, sorted by
            source and target. Together they hold every dependency path.
    """

    plugin_id: str
    dependents: tuple[PluginDependent, ...]
    edges: tuple[DependencyEdge, ...]

    @property
    def total_dependents(self) -> int:
        """
        Count every affected plugin.

        Returns:
            int: Number of direct and transitive dependents.
        """
        return len(self.dependents)


def _index_dependents(inventory: Iterable[InventoryPlugin]) -> dict[str, set[str]]:
    """
    Map each dependency to the enabled plugins that require it.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.

    Returns:
        dict[str, set[str]]: Direct dependents keyed by dependency plugin ID.
    """
    dependents_by_id = {}
    for plugin in inventory:
        if plugin.enabled is not True:
            continue
        for dependency in plugin.dependencies or ():
            if dependency.optional is not False:
                continue
            if dependency.plugin_id == plugin.plugin_id:
                continue
            dependents_by_id.setdefault(dependency.plugin_id, set()).add(plugin.plugin_id)
    return dependents_by_id


def _find_shortest_paths(
    dependents_by_id: dict[str, set[str]],
    plugin_id: str,
) -> dict[str, tuple[str, ...]]:
    """
    Walk reverse dependencies breadth-first from the selected plugin.

    Args:
        dependents_by_id (dict[str, set[str]]): Direct dependents keyed by
            dependency plugin ID.
        plugin_id (str): Plugin ID of the selected plugin.

    Returns:
        dict[str, tuple[str, ...]]: Shortest path to the selected plugin, keyed
            by plugin ID. The selected plugin maps to itself. Between equally
            short paths, the lowest next plugin ID wins.
    """
    paths = {plugin_id: (plugin_id,)}
    frontier = [plugin_id]
    while frontier:
        next_frontier = []
        for target_id in frontier:
            for source_id in dependents_by_id.get(target_id, ()):
                if source_id in paths:
                    continue
                paths[source_id] = (source_id, *paths[target_id])
                next_frontier.append(source_id)
        frontier = sorted(next_frontier)
    return paths


def build_impact_report(
    inventory: Iterable[InventoryPlugin],
    plugin_id: str,
) -> PluginImpactReport:
    """
    Report which plugins are affected when the selected plugin is disabled.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.
        plugin_id (str): Plugin ID of the selected plugin.

    Returns:
        PluginImpactReport: Affected plugins and the dependencies between them.

    Raises:
        ValueError: If the selected plugin ID is empty.
    """
    _require_plugin_id(plugin_id)
    dependents_by_id = _index_dependents(inventory)
    paths = _find_shortest_paths(dependents_by_id, plugin_id)

    dependents = tuple(
        PluginDependent(plugin_id=dependent_id, path=paths[dependent_id])
        for dependent_id in sorted(paths)
        if dependent_id != plugin_id
    )
    edges = tuple(
        DependencyEdge(source_id=source_id, target_id=target_id)
        for source_id, target_id in sorted(
            (source_id, target_id)
            for target_id in paths
            for source_id in dependents_by_id.get(target_id, ())
            if source_id != plugin_id
        )
    )
    return PluginImpactReport(plugin_id=plugin_id, dependents=dependents, edges=edges)
