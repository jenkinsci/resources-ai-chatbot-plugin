"""Read-only impact report for disabling a plugin, built from one inventory."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import Enum


class ImpactType(str, Enum):
    """
    Weakest link on the strongest route from a dependent to the selected plugin.

    Members are ordered from the strongest impact to the weakest.
    """

    REQUIRED = "required"
    OPTIONAL = "optional"
    UNKNOWN = "unknown"
    DISABLED = "disabled"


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
        impact (ImpactType): Impact of the strongest route to the selected
            plugin. DISABLED means that every route needs a disabled plugin,
            which can be the dependent or another plugin on the route.
        enabled (bool | None): The dependent's own enabled state, or None when
            the inventory does not settle it.
        path (tuple[str, ...]): Shortest path of that impact, from the dependent
            to the selected plugin.
    """

    plugin_id: str
    impact: ImpactType
    enabled: bool | None
    path: tuple[str, ...]


@dataclass(frozen=True)
class DependencyEdge:
    """
    Direct dependency declared by one inventory plugin.

    Args:
        source_id (str): Plugin ID that declares the dependency.
        target_id (str): Plugin ID of the dependency.
        optional (bool | None): Whether the dependency is optional, or None when
            the inventory does not supply it.
    """

    source_id: str
    target_id: str
    optional: bool | None


@dataclass(frozen=True)
class PluginImpactReport:
    """
    Dependents of a selected plugin found in one inventory.

    Args:
        plugin_id (str): Plugin ID of the selected plugin.
        installed (bool): Whether the inventory contains the selected plugin.
        enabled (bool | None): Enabled state of the selected plugin, or None when
            the inventory does not settle it.
        dependents (tuple[PluginDependent, ...]): Every affected plugin, sorted
            by plugin ID.
        edges (tuple[DependencyEdge, ...]): Every direct dependency from an
            affected plugin to another one or to the selected plugin, sorted by
            source and target. Together they hold every dependency path.
        absent_dependencies (tuple[DependencyEdge, ...]): Every dependency in the
            inventory whose target is not in it, sorted the same way. Routes
            through an absent plugin cannot be followed.
    """

    plugin_id: str
    installed: bool
    enabled: bool | None
    dependents: tuple[PluginDependent, ...]
    edges: tuple[DependencyEdge, ...]
    absent_dependencies: tuple[DependencyEdge, ...]

    @property
    def total_dependents(self) -> int:
        """
        Count every affected plugin.

        Returns:
            int: Number of direct and transitive dependents.
        """
        return len(self.dependents)


def _index_enabled_states(
    inventory: Iterable[InventoryPlugin],
) -> dict[str, bool | None]:
    """
    Map each inventory plugin to its enabled state.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.

    Returns:
        dict[str, bool | None]: Enabled state keyed by plugin ID. A plugin with
            more than one entry maps to None, because no entry is preferred.
    """
    enabled_by_id = {}
    for plugin in inventory:
        is_duplicate = plugin.plugin_id in enabled_by_id
        enabled_by_id[plugin.plugin_id] = None if is_duplicate else plugin.enabled
    return enabled_by_id


def _collect_edges(inventory: Iterable[InventoryPlugin]) -> list[DependencyEdge]:
    """
    Collect every distinct dependency declared in the inventory.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.

    Returns:
        list[DependencyEdge]: Dependencies sorted by source and target, without
            self dependencies.
    """
    edges = {
        DependencyEdge(plugin.plugin_id, dependency.plugin_id, dependency.optional)
        for plugin in inventory
        for dependency in plugin.dependencies or ()
        if dependency.plugin_id != plugin.plugin_id
    }
    return sorted(
        edges,
        key=lambda edge: (edge.source_id, edge.target_id, str(edge.optional)),
    )


def _classify_edge(edge: DependencyEdge, source_enabled: bool | None) -> ImpactType:
    """
    Classify how one dependency passes an impact on to its source plugin.

    Args:
        edge (DependencyEdge): Declared dependency.
        source_enabled (bool | None): Enabled state of the source plugin.

    Returns:
        ImpactType: Impact of this single dependency.
    """
    if source_enabled is False:
        return ImpactType.DISABLED
    if source_enabled is None or edge.optional is None:
        return ImpactType.UNKNOWN
    if edge.optional:
        return ImpactType.OPTIONAL
    return ImpactType.REQUIRED


def _find_shortest_paths(
    edges: Iterable[DependencyEdge],
    plugin_id: str,
) -> dict[str, tuple[str, ...]]:
    """
    Walk reverse dependencies breadth-first from the selected plugin.

    Args:
        edges (Iterable[DependencyEdge]): Dependencies the walk can use.
        plugin_id (str): Plugin ID of the selected plugin.

    Returns:
        dict[str, tuple[str, ...]]: Shortest path to the selected plugin, keyed
            by plugin ID. The selected plugin maps to itself. Between equally
            short paths, the lowest next plugin ID wins.
    """
    sources_by_target = {}
    for edge in edges:
        sources_by_target.setdefault(edge.target_id, []).append(edge.source_id)

    paths = {plugin_id: (plugin_id,)}
    frontier = [plugin_id]
    while frontier:
        next_frontier = []
        for target_id in frontier:
            for source_id in sources_by_target.get(target_id, ()):
                if source_id in paths:
                    continue
                paths[source_id] = (source_id, *paths[target_id])
                next_frontier.append(source_id)
        frontier = sorted(next_frontier)
    return paths


def _find_dependents(
    edges: Iterable[DependencyEdge],
    enabled_by_id: dict[str, bool | None],
    plugin_id: str,
) -> dict[str, PluginDependent]:
    """
    Find every dependent together with its strongest impact.

    One walk runs per impact type, from the strongest to the weakest, and each
    walk can also use the dependencies of the walks before it. The first walk
    that reaches a plugin sets its impact and path.

    Args:
        edges (Iterable[DependencyEdge]): Dependencies declared in the inventory.
        enabled_by_id (dict[str, bool | None]): Enabled state keyed by plugin ID.
        plugin_id (str): Plugin ID of the selected plugin.

    Returns:
        dict[str, PluginDependent]: Affected plugins keyed by plugin ID.
    """
    edges_by_impact = {impact: [] for impact in ImpactType}
    for edge in edges:
        impact = _classify_edge(edge, enabled_by_id[edge.source_id])
        edges_by_impact[impact].append(edge)

    dependents = {}
    usable_edges = []
    for impact in ImpactType:
        usable_edges.extend(edges_by_impact[impact])
        for dependent_id, path in _find_shortest_paths(usable_edges, plugin_id).items():
            if dependent_id == plugin_id or dependent_id in dependents:
                continue
            dependents[dependent_id] = PluginDependent(
                plugin_id=dependent_id,
                impact=impact,
                enabled=enabled_by_id[dependent_id],
                path=path,
            )
    return dependents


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
    inventory = tuple(inventory)
    enabled_by_id = _index_enabled_states(inventory)
    edges = _collect_edges(inventory)
    dependents = _find_dependents(edges, enabled_by_id, plugin_id)

    return PluginImpactReport(
        plugin_id=plugin_id,
        installed=plugin_id in enabled_by_id,
        enabled=enabled_by_id.get(plugin_id),
        dependents=tuple(dependents[key] for key in sorted(dependents)),
        edges=tuple(
            edge
            for edge in edges
            if edge.source_id in dependents
            and (edge.target_id in dependents or edge.target_id == plugin_id)
        ),
        absent_dependencies=tuple(
            edge for edge in edges if edge.target_id not in enabled_by_id
        ),
    )
