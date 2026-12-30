"""Unit_Production_Window queue using the installed lstUnitProductionItem layout."""

from collections.abc import Iterator
from typing import TypedDict, cast

from sp2.country_labels import country_label
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import production_status
from src.shared.ui_sdk import Frame, LayoutSlots, RowLayout, RowSlot, Snapshot

# SDK sp2_unit_production_window.cpp:773–844, 894–930 and 1000–1038.
PRODUCTION_ROW = RowLayout(
    "lstUnitProductionItem", 522, 18,
    (
        RowSlot("picFlagTo", 236, 2, 22, 13),
        RowSlot("picFlagFrom", 186, 2, 22, 13),
        RowSlot("cboPriority", 448, 1, 72, 16),
        RowSlot("picType", 1, 1, 22, 16),
        RowSlot("txtUnit", 72, 1, 113, 16),
        RowSlot("txtQty", 24, 1, 47, 16),
        RowSlot("frmProgress", 285, 1, 162, 16),
        RowSlot("frmProgress/btnUnfilled", 288, 4, 81, 10),
        RowSlot("frmProgress/lblValue", 370, 3, 77, 12),
        RowSlot("frmProgress/btnFill", 288, 5, 80, 8),
        RowSlot("txtCodeTo", 258, 1, 26, 16),
        RowSlot("txtCodeFrom", 208, 1, 26, 16),
    ),
)
_PRIORITY = ("High", "Normal", "Low", "Hold")
_PATH = "frmRight/frmProduction/"


class _Request(TypedDict):
    request_id: int
    design_id: int
    builder_country_id: int
    destination_country_id: int
    qty_wanted: int
    qty_shipped: int
    qty_accumulated: float
    priority: int


def _priority_choice(
    frame: Frame, ui: LayoutSlots, row: _Request, key: str, country: int, pending: bool,
) -> SP2MilitaryAction | None:
    builder = row["builder_country_id"]
    # An importing player may cancel but cannot reschedule another country's factory.
    index = 3 - row["priority"]
    options = _PRIORITY if country == builder else (_PRIORITY[index],)
    changed, selected = ui.combo_at(
        "cboPriority", "##priority", index if country == builder else 0,
        (*options, "Cancel"), key, enabled=not pending,
    )
    if not changed or pending:
        return None
    actor = frame.net_client.player_id
    if selected == len(options):
        return SP2MilitaryAction(actor, "cancel_production", country, request_id=row["request_id"])
    if country == builder and selected != index:
        return SP2MilitaryAction(
            actor, "production_priority", country, request_id=row["request_id"], priority=3 - selected
        )
    return None


def draw_queue(
    state: Snapshot, frame: Frame, slots: LayoutSlots, country: int, pending: bool,
) -> SP2MilitaryAction | None:
    queue = state.tables.get("sp2_production_queue")
    rows = [] if queue is None else [
        r for r in cast(Iterator[_Request], queue.iter_rows(named=True))
        if country in (r["builder_country_id"], r["destination_country_id"])
    ]
    slots.text(_PATH + "lblTitle", "PRODUCTION QUEUE", test_id="unit_production.queue.title")
    if not rows:
        slots.text_at(
            _PATH + "lstProduction", "No production requests available",
            offset=(10, 10), test_id="unit_production.queue.empty",
        )
        return None
    for slot, text in (
        ("lblNbType", "QTY / DESIGN"), ("lblNbType1", "FROM"), ("lblNbType2", "TO"),
        ("lblPriority", "PRIORITY"),
    ):
        slots.text(_PATH + slot, text)
    slots.text_at(_PATH + "lblProgress", "PROGRESS", font_size=9)
    designs = state.tables.get("sp2_unit_designs")
    names = dict(designs.select("design_id", "name").iter_rows()) if designs is not None else {}
    keys = tuple(f"unit_production.queue.{r['request_id']}" for r in rows)
    forecasts = {
        builder: production_status(state.tables, builder) for builder in {row["builder_country_id"] for row in rows}
    }
    command: SP2MilitaryAction | None = None

    def draw(i: int, ui: LayoutSlots) -> None:
        nonlocal command
        row = rows[i]
        builder = row["builder_country_id"]
        quantity = row["qty_wanted"]
        design = names.get(row["design_id"], str(row["design_id"]))
        shipped = f"{row['qty_shipped']}/{quantity}"
        ui.text_at("txtQty", shipped, max_width=46, font_size=10, tooltip=f"Shipped / ordered: {shipped}")
        ui.text_at("txtUnit", design, max_width=111, tooltip=design, font_size=12)
        for side, cid in (("From", builder), ("To", row["destination_country_id"])):
            label = country_label(state, cid)
            code = label.rpartition("(")[2].rstrip(")") if label.endswith(")") else str(cid)
            frame.ui.image_at(f"{PRODUCTION_ROW.name}/picFlag{side}", str(cid))
            ui.text_at("txtCode" + side, code, max_width=26, tooltip=label, font_size=12)
        status = forecasts[builder].get(row["request_id"])
        days = status.days if status else None
        preparing = status is not None and status.preparing
        meter = status.fraction if status else row["qty_shipped"] / quantity if quantity else 0.0
        ui.meter("frmProgress/btnUnfilled", meter, (0.85, 0.69, 0.16, 0.25 if preparing else 1.0))
        phase = "Preparing" if preparing else "Producing"
        hint = "On hold" if row["priority"] == 0 else "Delivery estimate unavailable"
        if days is not None:
            hint = f"{phase}. Estimated delivery in {days:,} days at current capacity."
        ui.text_at(
            "frmProgress/lblValue", f"~{days} days" if days is not None else "N/A",
            max_width=76, tooltip=hint, font_size=11, test_id=keys[i] + ".days",
        )
        change = _priority_choice(frame, ui, row, keys[i], country, pending or command is not None)
        if change is not None:
            command = change

    frame.ui.row_list("Unit_Production_Window/" + _PATH + "lstProduction", PRODUCTION_ROW, keys, draw)
    return command
