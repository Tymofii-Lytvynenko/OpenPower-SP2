"""Conservative source crosswalk for interactive Free Play commands."""

import ast
import json
from collections import Counter
from pathlib import Path

from command_audit import _expected

ROOT = Path(__file__).resolve().parents[1]

CONTROL_ACTIONS = {
    "ActionSaveGame",
    "ActionSetGameSpeed",
    "ActionSetPaused",
    "ChangeAIAggressiveness",
    "ManageForeignCountries",
}
TAGGED = {"SP2MilitaryAction", "SP2CovertAction", "SP2DiplomaticAction", "TradeAction"}


# Reviewed bindings. Each tuple is (classification, source path, identifying source text).
# Grouping keeps the evidence for controls with shared dispatch paths together.
REVIEW = {}


def _review(names, status, path, anchor):
    for name in names.split():
        if name in REVIEW:
            raise ValueError(f"Duplicate review: {name}")
        REVIEW[name] = (status, path, anchor)


_review("ActionSaveGame", "ui", "client_presentation.py", "def save(")
_review(
    "ActionSetGameSpeed ActionSetPaused", "ui", "client_presentation.py", "def _clock("
)
_review("ChangeAIAggressiveness", "ui", "service_panels.py", "def _apply_settings(")
_review("ManageForeignCountries", "ui", "client_presentation.py", '"clock.management"')
_review("AdvisorPlanDecisionAction", "ui", "service_panels.py", "def _decide(")
_review("AdvisorSettingsAction", "ui", "service_panels.py", "AdvisorSettingsAction(")
_review("BudgetAction DomesticAction", "ui", "budget_panel.py", "def _apply(")
_review("ResourcePolicyAction", "ui", "economy_details.py", "ResourcePolicyAction(")
_review(
    "CapitalAction ConstitutionalAction", "ui", "politics_panels.py", "def _submit("
)
_review("InternalLawsAction", "ui", "politics_panels.py", "InternalLawsAction(")
_review(
    "ProductionIncreaseAction",
    "ui",
    "production_dialog.py",
    "ProductionIncreaseAction(",
)
_review("ResearchAction", "ui", "military_panels.py", "ResearchAction(")
_review(
    "SP2CovertAction.create_cell SP2CovertAction.train_cell SP2CovertAction.disband_cell SP2CovertAction.execute_mission SP2CovertAction.cancel_mission",
    "ui",
    "military_panels.py",
    '"NewCell", "Create cell"',
)
_review(
    "SP2CovertAction.activate_cell SP2CovertAction.set_dormant SP2CovertAction.deploy_cell",
    "ui",
    "cell_controls.py",
    'op = "activate_cell"',
)
_review(
    "SP2CovertAction.prepare_mission", "ui", "cell_controls.py", '"prepare_mission"'
)
_review(
    "SP2DiplomaticAction.join_treaty SP2DiplomaticAction.leave_treaty",
    "ui",
    "politics_ui_diplomacy.py",
    "def _responses(",
)
_review(
    "SP2DiplomaticAction.sponsor_treaty SP2DiplomaticAction.withdraw_sponsorship",
    "ui",
    "politics_ui_diplomacy.py",
    '"withdraw_sponsorship" if sponsor',
)
_review(
    "SP2DiplomaticAction.annex_regions SP2DiplomaticAction.create_treaty",
    "ui",
    "politics_ui_diplomacy.py",
    "def _submit(",
)
_review(
    "SP2DiplomaticAction.suspend_member SP2DiplomaticAction.terminate_treaty",
    "ui",
    "treaty_management_ui.py",
    '"suspend_member"',
)
_review(
    "SP2MilitaryAction.battle_strategy", "ui", "battle_window.py", '"battle_strategy"'
)
_review(
    "SP2MilitaryAction.bombard_region", "ui", "map_bombardment.py", '"bombard_region"'
)
_review("SP2MilitaryAction.build_units", "ui", "military_ui_units.py", '"build_units"')
_review(
    "SP2MilitaryAction.buy_used_unit", "ui", "military_ui_units.py", '"buy_used_unit"'
)
_review("SP2MilitaryAction.create_design", "ui", "design_editor.py", '"create_design"')
_review(
    "SP2MilitaryAction.declare_war", "ui", "politics_ui_diplomacy.py", '"declare_war"'
)
_review("SP2MilitaryAction.deploy_at", "ui", "military_ui_units.py", '"deploy_at"')
_review(
    "SP2MilitaryAction.deploy_capital",
    "ui",
    "military_ui_units.py",
    '"unit_reserves.deploy_capital"',
)
_review(
    "SP2MilitaryAction.disband_unit",
    "ui",
    "military_ui_units.py",
    '"unit_list.disband"',
)
_review("SP2MilitaryAction.sell_unit", "ui", "military_ui_units.py", '"unit_list.sell"')
_review("SP2MilitaryAction.train_unit", "ui", "military_ui_units.py", '"train_unit"')
_review(
    "SP2MilitaryAction.accept_foreign_orders SP2MilitaryAction.refuse_foreign_orders",
    "ui",
    "military_ui_units.py",
    '"unit_production.accept_foreign"',
)
_review(
    "SP2MilitaryAction.cancel_production SP2MilitaryAction.production_priority",
    "ui",
    "production_queue.py",
    "def _priority_choice(",
)
_review(
    "SP2MilitaryAction.fortify_group SP2MilitaryAction.park_group SP2MilitaryAction.ready_group",
    "ui",
    "map_groups.py",
    "def _change_status(",
)
_review(
    "SP2MilitaryAction.join_attackers SP2MilitaryAction.join_defenders SP2MilitaryAction.offer_peace SP2MilitaryAction.withdraw_peace",
    "ui",
    "military_panels.py",
    "def _opinion(",
)
_review("SP2MilitaryAction.launch_nuke", "ui", "strategic_dialogs.py", "def _launch(")
_review(
    "SP2MilitaryAction.move_unit_group", "ui", "map_groups.py", "def move_selected("
)
_review("SP2MilitaryAction.split_group", "ui", "group_split.py", '"split_group"')
_review(
    "SP2MilitaryAction.start_amds SP2MilitaryAction.start_nuclear_research",
    "ui",
    "pillars.py",
    "def _program(",
)
_review(
    "SP2MilitaryAction.assign_missile_sub SP2MilitaryAction.cancel_move SP2MilitaryAction.cancel_deployment",
    "ui",
    "military_ui_group_controls.py",
    "class GroupControls:",
)
_review("SP2MilitaryAction.split_units", "ui", "military_ui_units.py", '"split_units"')
_review("SP2MilitaryAction.one_click_invade", "ui", "politics_ui_diplomacy.py", '"one_click_invade"')
_review(
    "SP2MilitaryAction.mobilize_reserve SP2MilitaryAction.retreat_group",
    "unsupported",
    "interactive.py",
    '"Unsupported military action"',
)
_review(
    "TradeAction.accept TradeAction.propose TradeAction.reject TradeAction.withdraw",
    "ui",
    "economy_details.py",
    "def _submit(",
)


def inventory():
    """Return dispatch inventory and syntactic candidates, not runtime coverage."""
    names = set(_expected()) | CONTROL_ACTIONS
    classes = {name.split(".")[0] for name in names}
    candidates = {name: [] for name in names}
    dynamic = []
    for path in sorted((ROOT / "modules" / "sp2").glob("*.py")):
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        if not any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr == "send_action"
            for n in ast.walk(tree)
        ):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            cls = node.func.id if isinstance(node.func, ast.Name) else None
            if cls not in classes:
                continue
            location = f"{path.relative_to(ROOT).as_posix()}:{node.lineno}"
            if cls not in TAGGED:
                candidates[cls].append(location)
                continue
            arg = next(
                (kw.value for kw in node.keywords if kw.arg == "action_type"), None
            )
            position = 2 if cls == "TradeAction" else 1
            if arg is None and len(node.args) > position:
                arg = node.args[position]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                key = f"{cls}.{arg.value}"
                if key in candidates:
                    candidates[key].append(location)
                else:
                    dynamic.append(
                        {
                            "class": cls,
                            "location": location,
                            "expression": repr(arg.value),
                            "reason": "literal missing from dispatch inventory",
                        }
                    )
            else:
                dynamic.append(
                    {
                        "class": cls,
                        "location": location,
                        "expression": ast.unparse(arg) if arg else "<missing>",
                        "reason": "dynamic operation",
                    }
                )
    return {
        "counts": dict(Counter(status for status, _, _ in REVIEW.values())),
        "commands": {
            name: {
                "status": REVIEW[name][0],
                "evidence": f"modules/sp2/{REVIEW[name][1]}: {REVIEW[name][2]}",
                "candidates": sorted(refs),
            }
            for name, refs in sorted(candidates.items())
        },
        "dynamic": sorted(dynamic, key=lambda item: item["location"]),
    }


def main():
    print(json.dumps(inventory(), indent=2))


if __name__ == "__main__":
    main()
