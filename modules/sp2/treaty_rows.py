"""Country rows for the installed treaty details and proposal lists."""

from sp2.country_labels import country_label
from src.shared.ui_sdk import LayoutSlots, RowLayout, RowSlot, Snapshot, Widgets

ELIGIBLE_ROW = "lstTreatyEligibleCountryItem"
PRESSURE_ROW = RowLayout(
    "lstTreatyPressureItem", 264, 16,
    (
        RowSlot("picFlag", 1, 1, 22, 13),
        RowSlot("txtCode", 23, 1, 45, 13),
        RowSlot("txtValue", 71, 0, 39, 16),
        RowSlot("frmGradient", 111, 0, 151, 16),
        RowSlot("frmGradient/btnUnfilled", 115, 4, 143, 8),
        RowSlot("frmGradient/btnFill", 115, 4, 1, 8),
    ),
)
PRESSURE_COLOR = (0.88, 0.21, 0.2, 1.0)

SINGLE_ROW = RowLayout(
    "lstCountryFlagCodeStatusItem", 125, 15,
    (
        RowSlot("picFlag", 1, 1, 22, 13),
        RowSlot("txtCode", 23, 1, 26, 13),
        RowSlot("txtStatus", 50, 1, 73, 13),
    ),
)
DOUBLE_ROW = RowLayout(
    "lstCountryFlagCodeStatusDoubleItem", 250, 15,
    (
        RowSlot("picFlag", 1, 1, 22, 13),
        RowSlot("txtCode", 23, 1, 26, 13),
        RowSlot("txtStatus", 49, 1, 74, 13),
        RowSlot("picFlag1", 126, 1, 22, 13),
        RowSlot("txtCode1", 148, 1, 26, 13),
        RowSlot("txtStatus1", 174, 1, 74, 13),
    ),
)


def _code(label: str, cid: int) -> str:
    _, sep, tag = label.rpartition(" (")
    return tag[:-1] if sep and tag.endswith(")") and len(tag) == 4 else str(cid)


def _by_code(state: Snapshot, countries: tuple[int, ...]) -> list[tuple[str, int, str]]:
    # Never drop a country on a duplicate display code in imported data.
    labels = ((cid, country_label(state, cid)) for cid in countries)
    return sorted((_code(label, cid), cid, label) for cid, label in labels)


def eligible_rows(state: Snapshot, ui: Widgets, anchor: str, countries: tuple[int, ...]) -> None:
    # SDK GTreatyDetailsWindow::ApplyCountryConditions packs five flags per row.
    ordered = _by_code(state, countries)
    keys = tuple(f"treaties.eligible.{cid}" for _, cid, _ in ordered[::5])

    def draw(index: int, slots: LayoutSlots) -> None:
        first = index * 5
        for cell, (code, cid, label) in enumerate(ordered[first:first + 5]):
            suffix = str(cell) if cell else ""
            ui.image_at(f"{ELIGIBLE_ROW}/picFlag{suffix}", str(cid))
            slots.text_at(
                "txtCode" + suffix, code, offset=(2, 0), max_width=24, tooltip=label, font_size=12,
                test_id=f"treaties.eligible.{cid}",
            )

    ui.row_list(anchor, ELIGIBLE_ROW, keys, draw)


def pressure_rows(
    state: Snapshot, ui: Widgets, anchor: str, sponsors: tuple[int, ...], shares: dict[int, float] | None,
) -> None:
    # SDK FillPressure uses each sponsor's fraction of worldwide unit value.
    ordered = _by_code(state, sponsors)
    keys = tuple(f"treaties.pressure.{cid}" for _, cid, _ in ordered)

    def draw(index: int, slots: LayoutSlots) -> None:
        code, cid, label = ordered[index]
        value = shares.get(cid, 0.0) if shares is not None else None
        ui.image_at(f"{PRESSURE_ROW.name}/picFlag", str(cid))
        slots.text_at(
            "txtCode", code, offset=(2, 0), max_width=43, tooltip=label, font_size=12, test_id=keys[index] + ".code",
        )
        slots.text_at(
            "txtValue", "N/A" if value is None else f"{value:.1%}",
            max_width=39, font_size=10, test_id=keys[index] + ".value",
        )
        if value is not None:
            slots.meter("frmGradient/btnUnfilled", value, PRESSURE_COLOR)

    ui.row_list(anchor, PRESSURE_ROW, keys, draw)


def member_rows(
    state: Snapshot, ui: Widgets, anchor: str, key: str, members: dict[int, str],
    *, paired: bool, invalid: set[int] | None = None,
) -> None:
    # SDK sp2_treaties_detailed_window.cpp:359–386, 1308–1360, 1502–1698.
    # A single side uses both cells in a wide row, including an odd last entry.
    layout = DOUBLE_ROW if paired else SINGLE_ROW
    stride = 2 if paired else 1
    countries = tuple(sorted(members))
    if anchor.endswith("/lstCountriesA"):
        ui.adjust_layout(anchor, width=283 if paired else 141)
    identities = tuple(f"{key}.{cid}" for cid in countries[::stride])

    def draw(index: int, slots: LayoutSlots) -> None:
        first = index * stride
        for cell, cid in enumerate(countries[first:first + stride]):
            suffix = "1" if cell else ""
            label = country_label(state, cid)
            code = _code(label, cid)
            ui.image_at(f"{layout.name}/picFlag{suffix}", str(cid))
            slots.text_at(
                "txtCode" + suffix, code, offset=(2, 0), max_width=24, tooltip=label, font_size=12,
                color=(0.85, 0.15, 0.15, 1.0) if invalid and cid in invalid else None,
                test_id=f"{key}.{cid}.code",
            )
            if members[cid]:
                slots.text_at(
                    "txtStatus" + suffix, members[cid], max_width=73, font_size=12,
                    test_id=f"{key}.{cid}.status",
                )

    ui.row_list(anchor, layout, identities, draw)
