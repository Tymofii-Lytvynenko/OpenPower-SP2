"""Unit_List_Window_New controls and the installed frmUnitListItem row."""

from dataclasses import dataclass
from math import isfinite
from typing import NotRequired, TypedDict

from sp2.pillars import country_row
from sp2.systems.roster_costs import (
    FOR_SALE,
    IN_TRAINING,
    compute_country_military_upkeep,
)
from src.shared.ui_sdk import Frame, LayoutSlots, RowLayout, RowSlot, Snapshot

# SDK sp2_unit_list_window_new.cpp:47–69. tests/audit_ui_layouts.py checks the
# coordinates against the player's installed row, including both pictures.
UNIT_ROW = RowLayout(
    "frmUnitListItem",
    753,
    16,
    (
        RowSlot("txtType", 0, 0, 150, 16),
        RowSlot("txtQty", 149, 0, 60, 16),
        RowSlot("picTraining", 209, 2, 7, 11),
        RowSlot("txtName", 217, 0, 148, 16),
        RowSlot("txtPosition", 364, 0, 139, 16),
        RowSlot("txtStatus", 502, 0, 80, 16),
        RowSlot("txtUpkeep", 581, 0, 80, 16),
        RowSlot("txtValue", 660, 0, 80, 16),
        RowSlot("picSell", 741, 2, 9, 11),
    ),
)
_ROOT = "frmInner/frmList/"
_LIST = "Unit_List_Window_New/" + _ROOT + "frmList"
_SORT = (
    ("Type", "Type"),
    ("Qty", "Qty"),
    ("Training", "Training"),
    ("Name", "Name"),
    ("Status", "Status"),
    ("Upkeep", "Upkeep"),
    ("Value", "Value"),
    ("ForSale", "For sale"),
)
_TRAINING = ("Recruit", "Regular", "Veteran", "Elite")

# SDK 1.5.7 EMilitaryStatus. Only the group records describe deployment.
_STATUSES = (
    "Parked",
    "Ready",
    "Fortified",
    "Moving",
    "Deploying",
    "Attacking",
    "Training",
    "Upgrading",
    "For sale",
    "In transit",
    "Ready to deploy",
)


class Unit(TypedDict):
    unit_id: int
    group_id: int
    owner_id: int
    design_id: int
    name: str
    qty: int
    training: int
    region_id: int | None
    status: int | None
    readiness_days: NotRequired[float | None]
    readiness_target: NotRequired[int | None]
    type_id: NotRequired[int | None]
    cost: NotRequired[float | None]
    longitude: NotRequired[float | None]
    latitude: NotRequired[float | None]


def status_label(row: Unit) -> str:
    target = row.get("readiness_target")
    remaining = row.get("readiness_days")
    if target in (0, 1, 2) and remaining is not None:
        return f"→{_STATUSES[target]} {remaining:g}d"
    value = row.get("status")
    return (
        _STATUSES[value]
        if isinstance(value, int) and 0 <= value < len(_STATUSES)
        else "N/A"
    )


def _upkeep(row: Unit, country: dict, listed: bool, training: bool) -> float | None:
    hdi = country.get("human_development")
    government = country.get("gvt_type")
    status = row["status"]
    cost = row.get("cost")
    if (
        hdi is None
        or not 0 <= hdi <= 1
        or government is None
        or status is None
        or row["training"] not in range(4)
        or cost is None
        or not 0 < cost < float("inf")
    ):
        return None
    actor = row["owner_id"]
    design = row["design_id"]
    base = compute_country_military_upkeep(
        [(actor, status, design, row["qty"], row["training"])],
        {design: cost},
        {actor: hdi},
        {actor: government},
    )[actor]
    # SDK sp2_unit_list_window_new.cpp:1417–1484 and sp2_constants.h:628–629.
    # This is a per-row quote. The annual budget retains its own settlement.
    return base * (FOR_SALE if listed else IN_TRAINING if training else 1.0)


def _position(row: Unit) -> str:
    x, y = row.get("longitude"), row.get("latitude")
    if x is not None and y is not None and isfinite(x) and isfinite(y):
        return f"{x:.2f} / {y:.2f}"
    return f"#{row['region_id']}" if row.get("region_id") else "N/A"


@dataclass
class UnitListRows:
    kind: int | None = None
    sort: str = "Type"
    ascending: bool = True

    def headers(self, slots: LayoutSlots) -> None:
        slots.text_at(_ROOT + "btnPosition", "Position", offset=(32, 0), font_size=12)
        for name, label in _SORT:
            key = "unit_list.sort." + name.lower()
            slot = _ROOT + "btn" + name
            icon_only = name in ("Training", "ForSale")
            clicked = not icon_only and slots.button(slot, label, key)
            icon = (
                ("↑" if self.ascending else "↓")
                if self.sort == name
                else ("T" if name == "Training" else "$" if name == "ForSale" else "·")
            )
            if (
                slots.button(
                    slot + "Icon",
                    icon,
                    key if icon_only else key + ".icon",
                    tooltip="Sort by " + label.lower(),
                )
                or clicked
            ):
                # SDK Sort toggles direction even when changing columns.
                self.sort = name
                self.ascending = not self.ascending

    def render(
        self,
        state: Snapshot,
        frame: Frame,
        slots: LayoutSlots,
        rows: list[Unit],
        sold: set[int],
        training: set[int],
        selected: tuple[int, ...],
    ) -> tuple[list[Unit], int | None]:
        labels = state.globals.get("sp2_unit_type_labels", {})
        kinds = sorted(
            int(k) for k, label in labels.items() if str(k).isdecimal() and label
        )
        self.kind = self.kind if self.kind in kinds else None
        slots.text(_ROOT + "lblUnitType", "UNIT TYPE", test_id="unit_list.filter.label")
        changed, index = slots.combo_at(
            _ROOT + "cboUnitType",
            "##unit_list.filter",
            kinds.index(self.kind) + 1 if self.kind is not None else 0,
            ("All", *(labels[str(k)] for k in kinds)),
            "unit_list.filter",
            enabled=bool(kinds),
        )
        if changed:
            self.kind = kinds[index - 1] if index else None
        if self.kind is not None:
            rows = [row for row in rows if row.get("type_id") == self.kind]
        self.headers(slots)
        if not rows:
            slots.text_at(
                _ROOT + "frmList",
                "No units available",
                offset=(12, 10),
                test_id="unit_list.empty",
            )
            return [], None

        country = country_row(state, frame)

        def kind(row: Unit) -> str:
            return labels.get(str(row.get("type_id")), "N/A")

        def quote(row: Unit) -> float | None:
            return _upkeep(
                row, country, row["unit_id"] in sold, row["unit_id"] in training
            )

        def sort_key(row: Unit) -> str | int | float:
            match self.sort:
                case "Type":
                    return kind(row).casefold()
                case "Name":
                    return row["name"].casefold()
                case "Qty":
                    return row["qty"]
                case "Training":
                    return row["training"]
                case "Status":
                    return status_label(row)
                case "ForSale":
                    return row["unit_id"] in sold
                case "Upkeep":
                    return quote(row) or 0
                case "Value":
                    return row.get("cost") or 0
                case _:
                    raise ValueError(self.sort)

        rows.sort(key=sort_key, reverse=not self.ascending)
        keys = tuple(f"unit_list.view_design.{r['unit_id']}" for r in rows)
        clicked = None

        def draw(index: int, ui: LayoutSlots) -> None:
            nonlocal clicked
            row = rows[index]
            uid = row["unit_id"]
            level = row["training"]
            rank = _TRAINING[level] if level in range(4) else "N/A"
            unit_type = kind(row)
            tooltip = f"#{uid} {row['name']} — {rank} · {status_label(row)}"
            if uid in training:
                tooltip += " (training)"
            if uid in sold:
                tooltip += " (for sale)"
            tooltip += f"\n{unit_type}"
            upkeep = quote(row)
            price = row.get("cost")
            upkeep_text = f"{upkeep:,.0f}" if upkeep is not None else "N/A"
            price_text = (
                f"{price:,.0f}" if price and isfinite(price) and price > 0 else "N/A"
            )
            if max(len(upkeep_text), len(price_text)) > 10:
                tooltip += f"\nUpkeep {upkeep_text} · Value {price_text}"
            if ui.button_at(
                "txtType",
                f"##unit{uid}",
                keys[index],
                offset=(0, 0),
                size=(UNIT_ROW.width, UNIT_ROW.height),
                tooltip=tooltip,
            ):
                clicked = index
            color = (0.50, 0.91, 1.0, 1.0) if uid in selected else None
            for slot, text, width in (
                ("txtType", unit_type, 144),
                ("txtQty", f"{row['qty']:,}", 55),
                ("txtName", row["name"], 142),
                ("txtPosition", _position(row), 133),
                ("txtStatus", status_label(row), 76),
                ("txtUpkeep", upkeep_text, 76),
                ("txtValue", price_text, 76),
            ):
                ui.text_at(
                    slot,
                    text,
                    offset=(3, 0),
                    max_width=width,
                    color=color,
                    font_size=12,
                    fallback_font_sizes=(11, 10, 9, 8),
                )
            badge = "+" if uid in training else str(level) if level in range(4) else "?"
            ui.text_at("picTraining", badge, font_size=11)
            if uid in sold:
                ui.text_at("picSell", "$", font_size=11)

        # SDK sp2_unit_list_window_new.cpp:47–78 uses a separate scrList.
        # ImGui draws it inside the child. Include its layout extent so the
        # scrollbar cannot cover picSell at the right edge of the row.
        frame.ui.adjust_layout(_LIST, width=762 + 14 - 10)
        frame.ui.row_list(_LIST, UNIT_ROW, keys, draw)
        return rows, clicked
