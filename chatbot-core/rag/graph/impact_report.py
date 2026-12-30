"""Read-only impact report for disabling a plugin, built from one inventory."""

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum
from itertools import zip_longest

# Release numbers, build numbers and suffix, such as "4.5.14", "-269" and ".vfa_2321039a_83".
_VERSION_PATTERN = re.compile(
    r"([0-9]+(?:\.[0-9]+)*)(?:-([0-9]+(?:\.[0-9]+)*))?([.-]?[A-Za-z].*)?"
)

_USAGE_LIMIT = "It does not check whether Pipelines or jobs use the plugin."
_SCOPE_STATEMENT = (
    "This report uses only the supplied inventory and its declared dependencies. "
    f"{_USAGE_LIMIT}"
)


class ImpactType(str, Enum):
    """
    Weakest link on the strongest route from a dependent to the selected plugin.

    Members are ordered from the strongest impact to the weakest.
    """

    REQUIRED = "required"
    OPTIONAL = "optional"
    UNKNOWN = "unknown"
    DISABLED = "disabled"


class UnknownReason(str, Enum):
    """
    Why the inventory does not settle a fact.
    """

    NOT_IN_INVENTORY = "not_in_inventory"
    DUPLICATE_ENTRY = "duplicate_entry"
    SELF_DEPENDENCY = "self_dependency"
    MISSING_VERSION = "missing_version"
    MISSING_ENABLED = "missing_enabled"
    MISSING_DEPENDENCIES = "missing_dependencies"
    MISSING_MINIMUM_VERSION = "missing_minimum_version"
    MISSING_OPTIONAL = "missing_optional"
    CONFLICTING_OPTIONAL = "conflicting_optional"
    VERSION_BELOW_MINIMUM = "version_below_minimum"
    VERSION_NOT_COMPARABLE = "version_not_comparable"


def _require_plugin_id(plugin_id: str) -> None:
    """
    Require a plugin ID to be a non-empty string without whitespace.

    Args:
        plugin_id (str): Plugin ID to validate.

    Raises:
        ValueError: If the plugin ID is not a string, is empty or contains
            whitespace.
    """
    if not isinstance(plugin_id, str):
        raise ValueError("plugin_id must be a string")
    if not plugin_id.strip():
        raise ValueError("plugin_id must not be empty")
    if any(character.isspace() for character in plugin_id):
        raise ValueError("plugin_id must not contain whitespace")


def _require_type_or_none(value: object, expected_type: type, field_name: str) -> None:
    """
    Require a field that can be missing to have the expected type.

    Args:
        value (object): Field value to validate.
        expected_type (type): Type of a supplied value.
        field_name (str): Field name used in the error message.

    Raises:
        ValueError: If the value is neither None nor of the expected type.
    """
    if value is not None and not isinstance(value, expected_type):
        raise ValueError(f"{field_name} must be a {expected_type.__name__} or None")


def _to_entry_tuple(entries: Iterable, entry_type: type, field_name: str) -> tuple:
    """
    Copy entries to a tuple and require each one to have the expected type.

    Args:
        entries (Iterable): Entries to copy.
        entry_type (type): Type of every entry.
        field_name (str): Field name used in the error message.

    Returns:
        tuple: The entries in the same order.

    Raises:
        ValueError: If the value is text or not iterable, or if an entry has
            another type.
    """
    if isinstance(entries, (str, bytes)) or not isinstance(entries, Iterable):
        raise ValueError(
            f"{field_name} must be an iterable of {entry_type.__name__}"
        )
    entries = tuple(entries)
    if not all(isinstance(entry, entry_type) for entry in entries):
        raise ValueError(f"{field_name} must contain only {entry_type.__name__}")
    return entries


@dataclass(frozen=True)
class InventoryDependency:
    """
    Dependency declared by an inventory plugin.

    Args:
        plugin_id (str): Plugin ID of the dependency.
        optional (bool | None): Whether the dependency is optional, or None when
            the inventory does not supply it.
        minimum_version (str | None): Lowest version the plugin accepts. None or
            a blank value means the inventory does not supply it.
    """

    plugin_id: str
    optional: bool | None = None
    minimum_version: str | None = None

    def __post_init__(self) -> None:
        """
        Validate dependency fields after dataclass construction.

        Raises:
            ValueError: If the plugin ID is invalid or a field has a wrong type.
        """
        _require_plugin_id(self.plugin_id)
        _require_type_or_none(self.optional, bool, "optional")
        _require_type_or_none(self.minimum_version, str, "minimum_version")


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
        version (str | None): Installed version. None or a blank value means the
            inventory does not supply it.
    """

    plugin_id: str
    enabled: bool | None = None
    dependencies: tuple[InventoryDependency, ...] | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        """
        Validate plugin fields after dataclass construction.

        Raises:
            ValueError: If the plugin ID is invalid or a field has a wrong type.
        """
        _require_plugin_id(self.plugin_id)
        _require_type_or_none(self.enabled, bool, "enabled")
        _require_type_or_none(self.version, str, "version")
        if self.dependencies is not None:
            dependencies = _to_entry_tuple(
                self.dependencies, InventoryDependency, "dependencies"
            )
            object.__setattr__(self, "dependencies", dependencies)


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
        may_be_stronger (bool): Whether a gap in the inventory can hide a route
            with a stronger impact. Never set for an UNKNOWN impact, which
            already says that the inventory does not settle it. An absent
            optional dependency is normal in Jenkins, so it is not a gap.
    """

    plugin_id: str
    impact: ImpactType
    enabled: bool | None
    path: tuple[str, ...]
    may_be_stronger: bool = False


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
class InventoryUnknown:
    """
    Fact the inventory leaves open, reported instead of guessed.

    Args:
        plugin_id (str): Plugin ID the unknown is about.
        reason (UnknownReason): Why the fact is not settled.
        dependency_id (str | None): Plugin ID of the declared dependency, when
            the unknown is about one.
        installed_version (str | None): Installed version of the dependency, set
            only for version checks.
        minimum_version (str | None): Declared minimum version, set only for
            version checks.
    """

    plugin_id: str
    reason: UnknownReason
    dependency_id: str | None = None
    installed_version: str | None = None
    minimum_version: str | None = None


class VersionStatus(str, Enum):
    """How the Update Center release relates to the installed plugin."""

    MATCH = "match"
    VERSION_MISMATCH = "version_mismatch"
    MISSING_METADATA = "missing_metadata"
    UNKNOWN_INSTALLED_VERSION = "unknown_installed_version"


@dataclass(frozen=True)
class UpdateCenterEvidence:
    """Release labels for one installed plugin. No compatibility is inferred."""

    plugin_id: str
    installed_version: str | None
    update_center_version: str | None
    status: VersionStatus = field(init=False)

    def __post_init__(self) -> None:
        """Compare exact release labels, including Jenkins build suffixes."""
        if self.update_center_version is None:
            status = VersionStatus.MISSING_METADATA
        elif self.installed_version is None:
            status = VersionStatus.UNKNOWN_INSTALLED_VERSION
        elif self.installed_version == self.update_center_version:
            status = VersionStatus.MATCH
        else:
            status = VersionStatus.VERSION_MISMATCH
        object.__setattr__(self, "status", status)


def _evidence_summary(selected_id: str, evidence: tuple[UpdateCenterEvidence, ...]) -> str:
    """Show at most one example per finding, preferring the selected plugin."""
    sentences = [
        "Impact uses only the supplied inventory and its declared dependencies.",
        _USAGE_LIMIT,
        "Update Center versions are for reference only.",
    ]
    # Both versions can be missing for the same plugin. Count each gap independently.
    findings = (
        ("Version mismatches", [r for r in evidence if r.status == VersionStatus.VERSION_MISMATCH]),
        ("Missing metadata", [r for r in evidence if r.update_center_version is None]),
        ("Unknown installed versions", [r for r in evidence if r.installed_version is None]),
    )
    for label, rows in findings:
        if not rows:
            continue
        row = next((r for r in rows if r.plugin_id == selected_id), rows[0])
        example = row.plugin_id
        if row.status == VersionStatus.VERSION_MISMATCH:
            example += (
                f" (installed {row.installed_version!r}, "
                f"Update Center {row.update_center_version!r})"
            )
        sentences.append(f"{label}: {len(rows)} — {example}.")
    if all(not rows for _, rows in findings):
        sentences.append("All compared versions match.")
    return " ".join(sentences)


@dataclass(frozen=True)
class PluginImpactReport:  # pylint: disable=too-many-instance-attributes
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
        unknowns (tuple[InventoryUnknown, ...]): Every fact the whole inventory
            leaves open, sorted by plugin ID, dependency ID and reason.
        update_center_evidence: Optional version comparisons for the selected
            plugin and its installed dependents, sorted by plugin ID.
        summary (str): Number of dependents per impact, what can make them wrong,
            number of unknowns, and what the report does not cover. Always set
            from the other fields.
    """

    plugin_id: str
    installed: bool
    enabled: bool | None
    dependents: tuple[PluginDependent, ...]
    edges: tuple[DependencyEdge, ...]
    absent_dependencies: tuple[DependencyEdge, ...]
    unknowns: tuple[InventoryUnknown, ...]
    update_center_evidence: tuple[UpdateCenterEvidence, ...] = ()
    summary: str = field(init=False)

    def __post_init__(self) -> None:
        """
        Set the summary, so that no report exists without its scope.
        """
        counts = Counter(dependent.impact for dependent in self.dependents)
        by_impact = ", ".join(
            f"{counts[impact]} {impact.value}" for impact in ImpactType if counts[impact]
        )
        total = f"{self.total_dependents} ({by_impact})" if by_impact else "0"
        sentences = [f"Dependents found: {total}."]
        if not self.installed:
            sentences.append("The selected plugin is not in the inventory.")
        if self.may_miss_dependents:
            sentences.append("The inventory has gaps, so this number can be too low.")
        uncertain = sum(dependent.may_be_stronger for dependent in self.dependents)
        if uncertain:
            sentences.append(f"Impacts that can be stronger than shown: {uncertain}.")
        if self.unknowns:
            sentences.append(f"Unknowns in the inventory: {len(self.unknowns)}.")
        if self.update_center_evidence:
            sentences.append(_evidence_summary(self.plugin_id, self.update_center_evidence))
        else:
            sentences.append(_SCOPE_STATEMENT)
        object.__setattr__(self, "summary", " ".join(sentences))

    @property
    def total_dependents(self) -> int:
        """
        Count every affected plugin.

        Returns:
            int: Number of direct and transitive dependents.
        """
        return len(self.dependents)

    @property
    def may_miss_dependents(self) -> bool:
        """
        Tell whether a gap in the inventory can hide a dependent.

        A plugin that is not a known dependent can still be one when its
        dependencies are not supplied, or when it declares an absent dependency.
        An absent optional dependency is normal, so it does not count.

        Returns:
            bool: True when the total can be too low.
        """
        known_ids = {self.plugin_id, *(plugin.plugin_id for plugin in self.dependents)}
        open_ids = {
            unknown.plugin_id
            for unknown in self.unknowns
            if unknown.reason is UnknownReason.MISSING_DEPENDENCIES
        }
        open_ids.update(
            edge.source_id
            for edge in self.absent_dependencies
            if edge.optional is not True
        )
        return not open_ids <= known_ids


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


def _find_understated_ids(
    inventory: Iterable[InventoryPlugin],
    edges: Iterable[DependencyEdge],
    dependents: dict[str, PluginDependent],
    plugin_id: str,
) -> set[str]:
    """
    Find dependents whose impact can be stronger than the inventory shows.

    Every gap is filled with the value that gives the strongest impact: a missing
    state is enabled, a missing optional flag is required, and a plugin that is
    absent or has no supplied dependencies requires the selected plugin. A
    dependent with a stronger impact after that is understated. An absent
    optional dependency is normal, so it does not count as a gap.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.
        edges (Iterable[DependencyEdge]): Dependencies declared in the inventory.
        dependents (dict[str, PluginDependent]): Known dependents keyed by
            plugin ID.
        plugin_id (str): Plugin ID of the selected plugin.

    Returns:
        set[str]: Plugin IDs of the understated dependents.
    """
    enabled_by_id = {
        entry_id: enabled is not False
        for entry_id, enabled in _index_enabled_states(inventory).items()
    }
    open_ids = {plugin.plugin_id for plugin in inventory if plugin.dependencies is None}
    filled_edges = []
    for edge in edges:
        is_optional = edge.optional is True
        if edge.target_id != plugin_id and edge.target_id not in enabled_by_id:
            if is_optional:
                continue
            open_ids.add(edge.target_id)
        filled_edges.append(replace(edge, optional=is_optional))
    filled_edges.extend(
        DependencyEdge(open_id, plugin_id, False) for open_id in sorted(open_ids)
    )
    enabled_by_id = dict.fromkeys(open_ids, True) | enabled_by_id

    strongest = _find_dependents(filled_edges, enabled_by_id, plugin_id)
    strength_order = list(ImpactType)
    return {
        dependent_id
        for dependent_id, dependent in dependents.items()
        if dependent.impact is not ImpactType.UNKNOWN
        and strength_order.index(strongest[dependent_id].impact)
        < strength_order.index(dependent.impact)
    }


def _is_blank(value: str | None) -> bool:
    """
    Check whether a text field is not supplied.

    Args:
        value (str | None): Field value.

    Returns:
        bool: True for None, an empty string or only whitespace.
    """
    return not value or not value.strip()


def _is_older(installed: str, minimum: str) -> bool | None:
    """
    Compare two plugin versions by their release numbers, then build numbers.

    Jenkins orders versions with hudson.util.VersionNumber. This check covers only
    the part that numbers decide, and leaves suffixes such as "-rc" undecided.

    Args:
        installed (str): Installed version.
        minimum (str): Declared minimum version.

    Returns:
        bool | None: Whether the installed version is older, or None when the
            numbers do not decide the order.
    """
    if installed == minimum:
        return False
    matches = [_VERSION_PATTERN.fullmatch(version) for version in (installed, minimum)]
    if None in matches:
        return None
    for group in (1, 2):
        if any(match[3] and not match[group] for match in matches):
            return None
        # Compare digits as text, because int() refuses very long numbers.
        # Without leading zeros, the number with more digits is larger.
        numbers = [
            [part.lstrip("0") for part in (match[group] or "").split(".")]
            for match in matches
        ]
        for installed_part, minimum_part in zip_longest(*numbers, fillvalue=""):
            if installed_part != minimum_part:
                return (len(installed_part), installed_part) < (
                    len(minimum_part),
                    minimum_part,
                )
    has_suffix = any(match[3] for match in matches)
    return None if has_suffix else False


def _find_entry_unknowns(plugin: InventoryPlugin) -> Iterator[InventoryUnknown]:
    """
    Find missing fields, self dependencies and conflicting flags in one entry.

    An entry can declare one dependency as optional and as required. Both
    declarations stay in the report, and the required one sets the impact.

    Args:
        plugin (InventoryPlugin): Inventory entry to check.

    Yields:
        InventoryUnknown: One unknown per missing field, self dependency or
            dependency with conflicting flags.
    """
    if _is_blank(plugin.version):
        yield InventoryUnknown(plugin.plugin_id, UnknownReason.MISSING_VERSION)
    if plugin.enabled is None:
        yield InventoryUnknown(plugin.plugin_id, UnknownReason.MISSING_ENABLED)
    if plugin.dependencies is None:
        yield InventoryUnknown(plugin.plugin_id, UnknownReason.MISSING_DEPENDENCIES)
    for dependency in plugin.dependencies or ():
        reasons = []
        if dependency.plugin_id == plugin.plugin_id:
            reasons.append(UnknownReason.SELF_DEPENDENCY)
        if _is_blank(dependency.minimum_version):
            reasons.append(UnknownReason.MISSING_MINIMUM_VERSION)
        if dependency.optional is None:
            reasons.append(UnknownReason.MISSING_OPTIONAL)
        for reason in reasons:
            yield InventoryUnknown(plugin.plugin_id, reason, dependency.plugin_id)
    flags = {(entry.plugin_id, entry.optional) for entry in plugin.dependencies or ()}
    for dependency_id, optional in flags:
        if optional and (dependency_id, False) in flags:
            yield InventoryUnknown(
                plugin.plugin_id, UnknownReason.CONFLICTING_OPTIONAL, dependency_id
            )


def _find_version_unknowns(
    plugin: InventoryPlugin,
    version_by_id: dict[str, str | None],
) -> Iterator[InventoryUnknown]:
    """
    Find dependencies whose minimum version is not clearly met.

    A pair with a version that is not supplied is skipped, because the missing
    version is already an unknown.

    Args:
        plugin (InventoryPlugin): Inventory entry that declares the dependencies.
        version_by_id (dict[str, str | None]): Installed version keyed by plugin
            ID, without plugins that have more than one entry.

    Yields:
        InventoryUnknown: One unknown per mismatch or undecided comparison.
    """
    for dependency in plugin.dependencies or ():
        installed = version_by_id.get(dependency.plugin_id)
        minimum = dependency.minimum_version
        if dependency.plugin_id == plugin.plugin_id:
            continue
        if _is_blank(installed) or _is_blank(minimum):
            continue
        is_older = _is_older(installed, minimum)
        if is_older is False:
            continue
        yield InventoryUnknown(
            plugin_id=plugin.plugin_id,
            reason=(
                UnknownReason.VERSION_BELOW_MINIMUM
                if is_older
                else UnknownReason.VERSION_NOT_COMPARABLE
            ),
            dependency_id=dependency.plugin_id,
            installed_version=installed,
            minimum_version=minimum,
        )


def _collect_unknowns(
    inventory: Iterable[InventoryPlugin],
    plugin_id: str,
    entry_counts: Counter[str],
    version_by_id: dict[str, str | None],
) -> list[InventoryUnknown]:
    """
    Collect every distinct unknown in the inventory.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.
        plugin_id (str): Plugin ID of the selected plugin.
        entry_counts: Number of inventory entries per plugin.
        version_by_id: Installed versions for plugins with a unique entry.

    Returns:
        list[InventoryUnknown]: Unknowns sorted by plugin ID, dependency ID,
            reason and minimum version.
    """
    unknowns = {
        InventoryUnknown(duplicate_id, UnknownReason.DUPLICATE_ENTRY)
        for duplicate_id, count in entry_counts.items()
        if count > 1
    }
    if plugin_id not in entry_counts:
        unknowns.add(InventoryUnknown(plugin_id, UnknownReason.NOT_IN_INVENTORY))
    for plugin in inventory:
        unknowns.update(_find_entry_unknowns(plugin))
        unknowns.update(_find_version_unknowns(plugin, version_by_id))
    return sorted(
        unknowns,
        key=lambda unknown: (
            unknown.plugin_id,
            unknown.dependency_id or "",
            unknown.reason.value,
            unknown.minimum_version or "",
        ),
    )


def _version_label(value: object) -> str | None:
    """Ignore empty or non-string release labels."""
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _update_center_evidence(
    snapshot: Mapping[str, object] | None,
    plugin_ids: set[str],
    version_by_id: dict[str, str | None],
) -> tuple[UpdateCenterEvidence, ...]:
    """Read only the source release label, never a dependency's minimum version."""
    if snapshot is None:
        return ()
    plugins = snapshot.get("plugins") if isinstance(snapshot, Mapping) else None
    if not isinstance(plugins, Mapping):
        raise ValueError("Update Center snapshot must contain a plugins map")

    rows = []
    for plugin_id in sorted(plugin_ids):
        entry = plugins.get(plugin_id)
        release = entry.get("version") if isinstance(entry, Mapping) else None
        rows.append(
            UpdateCenterEvidence(
                plugin_id=plugin_id,
                installed_version=_version_label(version_by_id.get(plugin_id)),
                update_center_version=_version_label(release),
            )
        )
    return tuple(rows)


def build_impact_report(
    inventory: Iterable[InventoryPlugin],
    plugin_id: str,
    *,
    update_center: Mapping[str, object] | None = None,
) -> PluginImpactReport:
    """
    Report which plugins are affected when the selected plugin is disabled.

    Args:
        inventory (Iterable[InventoryPlugin]): Plugins on one controller.
        plugin_id (str): Plugin ID of the selected plugin.
        update_center: Optional decoded local Update Center snapshot. Only
            installed declarations determine impact, even for matching versions.

    Returns:
        PluginImpactReport: Affected plugins and the dependencies between them.

    Raises:
        ValueError: If the selected plugin ID is not a non-empty string without
            whitespace, or if the inventory does not contain only
            InventoryPlugin entries, or if a snapshot lacks a plugins map.
    """
    _require_plugin_id(plugin_id)
    inventory = _to_entry_tuple(inventory, InventoryPlugin, "inventory")
    enabled_by_id = _index_enabled_states(inventory)
    edges = _collect_edges(inventory)
    dependents = _find_dependents(edges, enabled_by_id, plugin_id)
    for understated_id in _find_understated_ids(inventory, edges, dependents, plugin_id):
        dependents[understated_id] = replace(
            dependents[understated_id], may_be_stronger=True
        )

    entry_counts = Counter(plugin.plugin_id for plugin in inventory)
    version_by_id = {
        plugin.plugin_id: plugin.version
        for plugin in inventory
        if entry_counts[plugin.plugin_id] == 1
    }
    affected_ids = set(dependents)
    if plugin_id in enabled_by_id:
        affected_ids.add(plugin_id)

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
        unknowns=tuple(_collect_unknowns(inventory, plugin_id, entry_counts, version_by_id)),
        update_center_evidence=_update_center_evidence(update_center, affected_ids, version_by_id),
    )
