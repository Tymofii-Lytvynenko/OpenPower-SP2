"""Read-only presentation of an arena for non-participants."""

from sp2.battle_map import formations
from sp2.country_labels import country_label
from sp2.systems.battle_orders import side_members
from src.shared.ui_sdk import Frame, Snapshot

_ROOT = "Battle_Info_Window"
_INFO = "frmInner/frmInner/frmBattleInfo/"


def _counts(state: Snapshot, arena: dict) -> dict[str, list[int]] | None:
    required = {
        "sp2_arena_unit_positions": {"arena_id", "country_id", "unit_type_id", "side"},
        "sp2_unit_groups": {"group_id", "owner_id", "region_id", "status"},
        "sp2_units": {"group_id", "owner_id", "design_id", "qty"},
        "sp2_unit_designs": {"design_id", "unit_type_id", "cost"},
        "sp2_unit_type_defs": {"id", "category"},
    }
    if (
        "arena_id" not in arena
        or "region_id" not in arena
        or any(
            (table := state.tables.get(name)) is None
            or not columns <= set(table.columns)
            for name, columns in required.items()
        )
    ):
        return None
    types = state.tables["sp2_unit_type_defs"]
    categories = dict(types.select("id", "category").iter_rows())
    positions = state.tables["sp2_arena_unit_positions"]
    expected = {
        (row["country_id"], row["unit_type_id"], row["side"])
        for row in positions.iter_rows(named=True)
        if row["arena_id"] == arena["arena_id"]
    }
    rows = formations(state, arena)
    actual = {(row["country_id"], row["unit_type_id"], row["side"]) for row in rows}
    if not expected or actual != expected or len(actual) != len(rows):
        return None
    counts = {"attacker": [0] * 4, "defender": [0] * 4}
    for row in rows:
        category = categories.get(row["unit_type_id"])
        if category not in range(5) or row["side"] not in counts or row["qty"] is None:
            return None
        if category in range(4):
            counts[row["side"]][category] += row["qty"]
    return counts


def render_observer(state: Snapshot, frame: Frame, arena: dict) -> bool:
    """Render the original observer window and return whether it remains open."""
    with frame.ui.window(
        "BATTLE INFO",
        x=max(0, (int(frame.ui.viewport_width()) - 225) // 2),
        y=max(0, (int(frame.ui.viewport_height()) - 203) // 2),
        w=225,
        h=203,
        layout_template=_ROOT,
        test_id="battle.observer",
    ) as opened:
        if not opened:
            return False
        slots = frame.ui.slots(_ROOT)
        counts = _counts(state, arena)
        for letter, role in (("A", "defender"), ("B", "attacker")):
            if role + "_countries" in arena or role + "_country_id" in arena:
                participants = sorted(side_members(arena, role))
            else:
                participants = []
            slots.text(_INFO + "lblSide" + letter, "Side " + letter)
            labels = [country_label(state, cid) for cid in participants]
            frame.ui.table(
                "battle.observer." + role,
                ("Country",),
                tuple(
                    (label.rsplit("(", 1)[-1].removesuffix(")"),) for label in labels
                ),
                anchor=_ROOT + "/" + _INFO + "lstCountries" + letter,
                height=46,
            )
            for index, category in enumerate("IGAN"):
                slots.text(_INFO + "lbl" + category + letter, category)
                slots.text(
                    _INFO + "txt" + category + "Perc" + letter,
                    f"{counts[role][index]:,}" if counts is not None else "—",
                    right=True,
                    test_id=f"battle.observer.count.{role}.{category}",
                )
        return True
