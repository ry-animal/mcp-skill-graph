"""Validation engine for the Skill Graph Builder MCP Server — Phase C."""

from __future__ import annotations

import re
from typing import Literal

from skill_graph.graph import SkillGraph
from skill_graph.models import GraphValidationReport, NodeType, ValidationError
from skill_graph.parser import extract_wikilinks, get_wikilink_context

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_ALL_RULES = [1, 2, 3, 4, 5, 6, 7]

# Patterns for "wikilink-only" lines (Rule 5)
_WIKILINK_ONLY_RE = re.compile(r"^-\s*\[\[.*\]\]$|^\[\[.*\]\]$")

# Conditional prose keywords (Rule 7)
_CONDITIONAL_PHRASES = ("if ", "when ", "unless ", "only if")


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------


class Validator:
    """Runs the 7 validation rules against a SkillGraph."""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def validate(self, graph: SkillGraph) -> GraphValidationReport:
        """Run all 7 rules and return a GraphValidationReport."""
        all_items: list[ValidationError] = []
        rule_items: dict[int, list[ValidationError]] = {r: [] for r in _ALL_RULES}

        for rule_id in _ALL_RULES:
            items = self._run_rule(graph, rule_id)
            rule_items[rule_id] = items
            all_items.extend(items)

        errors = [i for i in all_items if i.severity == "error"]
        warnings = [i for i in all_items if i.severity == "warning"]
        passed_rules = [r for r in _ALL_RULES if not rule_items[r]]
        failed_rules = [r for r in _ALL_RULES if rule_items[r]]

        return GraphValidationReport(
            graph_name=graph.name,
            errors=errors,
            warnings=warnings,
            passed_rules=passed_rules,
            failed_rules=failed_rules,
        )

    def validate_single(
        self,
        graph: SkillGraph,
        node_name: str,
        rules: list[int] | None = None,
    ) -> list[ValidationError]:
        """Run the specified rules (or all) and return errors for *node_name* only."""
        rules_to_run = rules if rules is not None else _ALL_RULES
        results: list[ValidationError] = []
        for rule_id in rules_to_run:
            items = self._run_rule(graph, rule_id)
            results.extend(i for i in items if i.node_name == node_name)
        return results

    # ------------------------------------------------------------------
    # Rule dispatch
    # ------------------------------------------------------------------

    def _run_rule(self, graph: SkillGraph, rule_id: int) -> list[ValidationError]:
        method = getattr(self, f"_rule{rule_id}")
        return method(graph)

    # ------------------------------------------------------------------
    # Rule 1 — No orphan nodes
    # ------------------------------------------------------------------

    def _rule1(self, graph: SkillGraph) -> list[ValidationError]:
        reachable = graph.reachable_from_root()
        items: list[ValidationError] = []
        for node in graph._nodes:
            if node not in reachable:
                items.append(
                    ValidationError(
                        rule_id=1,
                        node_name=node,
                        message=f'"{node}" is unreachable from any map-of-content',
                        severity="error",
                    )
                )
        return items

    # ------------------------------------------------------------------
    # Rule 2 — No dead-end MoCs
    # ------------------------------------------------------------------

    def _rule2(self, graph: SkillGraph) -> list[ValidationError]:
        items: list[ValidationError] = []
        for name, node_spec in graph._nodes.items():
            if node_spec.frontmatter.type == NodeType.MAP_OF_CONTENT:
                if len(graph.get_neighbors(name)) == 0:
                    items.append(
                        ValidationError(
                            rule_id=2,
                            node_name=name,
                            message=f'map-of-content "{name}" has no outbound links',
                            severity="error",
                        )
                    )
        return items

    # ------------------------------------------------------------------
    # Rule 3 — Shared concepts are actually shared
    # ------------------------------------------------------------------

    def _rule3(self, graph: SkillGraph) -> list[ValidationError]:
        items: list[ValidationError] = []
        for name, node_spec in graph._nodes.items():
            if node_spec.frontmatter.type == NodeType.SHARED_CONCEPT:
                n = len(graph.get_referrers(name))
                if n < 2:
                    items.append(
                        ValidationError(
                            rule_id=3,
                            node_name=name,
                            message=(
                                f'"{name}" is shared-concept but only referenced by '
                                f"{n} node(s) — consider inlining"
                            ),
                            severity="warning",
                        )
                    )
        return items

    # ------------------------------------------------------------------
    # Rule 4 — Wikilinks carry context
    # ------------------------------------------------------------------

    def _rule4(self, graph: SkillGraph) -> list[ValidationError]:
        items: list[ValidationError] = []
        for node_name, node_spec in graph._nodes.items():
            body = node_spec.body or ""
            for wl in extract_wikilinks(body):
                target = wl.target
                context = wl.context
                if context is None or len(context.split()) < 5:
                    items.append(
                        ValidationError(
                            rule_id=4,
                            node_name=node_name,
                            message=(
                                f'wikilink "[[{target}]]" in "{node_name}" '
                                f"has no surrounding prose context"
                            ),
                            severity="warning",
                        )
                    )
        return items

    # ------------------------------------------------------------------
    # Rule 5 — Leaf skills are self-contained
    # ------------------------------------------------------------------

    def _rule5(self, graph: SkillGraph) -> list[ValidationError]:
        items: list[ValidationError] = []
        for node_name, node_spec in graph._nodes.items():
            if node_spec.frontmatter.type != NodeType.LEAF_SKILL:
                continue
            body = node_spec.body or ""
            lines = body.splitlines()
            has_section_header = any(line.strip().startswith("##") for line in lines)
            non_link_prose = [
                line
                for line in lines
                if line.strip() and not _WIKILINK_ONLY_RE.match(line.strip())
            ]
            if not has_section_header and len(non_link_prose) < 3:
                items.append(
                    ValidationError(
                        rule_id=5,
                        node_name=node_name,
                        message=(
                            f'leaf-skill "{node_name}" may not be self-contained '
                            f"(no substantial procedure section)"
                        ),
                        severity="warning",
                    )
                )
        return items

    # ------------------------------------------------------------------
    # Rule 6 — Depth ≤ 4
    # ------------------------------------------------------------------

    def _rule6(self, graph: SkillGraph) -> list[ValidationError]:
        items: list[ValidationError] = []
        for node_name in graph._nodes:
            depth = graph.depth_from_root(node_name)
            if depth > 4:
                items.append(
                    ValidationError(
                        rule_id=6,
                        node_name=node_name,
                        message=(
                            f'"{node_name}" is {depth} hops from index '
                            f"— max depth is 4"
                        ),
                        severity="error",
                    )
                )
        return items

    # ------------------------------------------------------------------
    # Rule 7 — No circular dependencies without escape
    # ------------------------------------------------------------------

    def _rule7(self, graph: SkillGraph) -> list[ValidationError]:
        items: list[ValidationError] = []
        for cycle in graph.find_cycles():
            if not self._cycle_has_conditional_escape(graph, cycle):
                items.append(
                    ValidationError(
                        rule_id=7,
                        node_name=cycle[0],
                        message=(
                            f"circular link between {cycle} without escape condition"
                        ),
                        severity="warning",
                    )
                )
        return items

    def _cycle_has_conditional_escape(
        self, graph: SkillGraph, cycle: list[str]
    ) -> bool:
        """Return True if at least one edge in the cycle has conditional prose."""
        # Build edge pairs from the cycle (each consecutive pair + wrap-around)
        n = len(cycle)
        for i in range(n):
            a = cycle[i]
            b = cycle[(i + 1) % n]
            try:
                body = graph.get_node(a).body or ""
            except Exception:
                continue
            context = get_wikilink_context(body, b)
            if context is not None:
                context_lower = context.lower()
                if any(phrase in context_lower for phrase in _CONDITIONAL_PHRASES):
                    return True
        return False
