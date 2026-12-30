"""Reproduce a synthetic, headless Free Play control inventory as JSON."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from _sp2_synthetic_world import build_synthetic_sp2_world
from sp2.client_presentation import build_ui
from src.shared.ui_sdk import Resources
from src.shared.ui_testing import CrawlContext, HeadlessUICrawler

ROOT = Path(__file__).resolve().parents[1]


def _summary(surfaces):
    reachable = set()
    pending = ["__hud__", "__context__"]
    while pending:
        source = pending.pop()
        if source in reachable or source not in surfaces:
            continue
        reachable.add(source)
        pending.extend(target for _, _, target in surfaces[source]["navigation"])
    controls = [item for surface in surfaces.values() for item in surface["controls"]]
    return {
        "controls": len(controls),
        "disabled": sum(not item["enabled"] for item in controls),
        "no_observed_effect": sum(
            len(v["no_observed_effect"]) for v in surfaces.values()
        ),
        "outside_navigation_graph": sorted(surfaces.keys() - reachable),
    }


def audit():
    crawler = HeadlessUICrawler.from_factory(lambda: build_ui(Resources(ROOT)))
    state = build_synthetic_sp2_world()
    contexts = {
        "own": CrawlContext(
            player_id="player",
            target_tag="1",
            is_own_country=True,
            selected_region_id=1,
            selected_unit_id="101",
            selected_unit_ids=frozenset({"101"}),
        ),
        "foreign": CrawlContext(
            player_id="player",
            target_tag="2",
            is_own_country=False,
            selected_region_id=2,
        ),
    }
    results = {}
    for name, context in contexts.items():
        report = crawler.crawl_all(state, context=context)
        surfaces = {}
        for discovery in report.discoveries:
            surface = discovery.surface
            probes = [p for p in report.probes if p.control.surface == surface]
            surfaces[surface] = {
                "controls": [asdict(c) for c in discovery.controls],
                "no_observed_effect": [
                    asdict(p.control) for p in probes if not p.has_observable_effect
                ],
                "navigation": [
                    list(e) for e in report.navigation_edges if e[0] == surface
                ],
                "actions": [
                    [s, c, type(a).__name__, getattr(a, "action_type", None)]
                    for s, c, a in report.action_edges
                    if s == surface
                ],
                "state_mutated_on_render": discovery.state_mutated,
            }
        results[name] = {
            "surfaces": surfaces,
            "summary": _summary(surfaces),
            "broken_panel_links": report.broken_panel_links,
        }
    return {"registered_panels": list(crawler.panel_ids), "contexts": results}


if __name__ == "__main__":
    print(json.dumps(audit(), indent=2, sort_keys=True))
